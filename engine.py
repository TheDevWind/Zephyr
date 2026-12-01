"""Moteur d'exécution des scénarios (thread séparé, arrêt propre, plan B par IA)."""
import os
import subprocess
import sys
import threading
import time

import pyautogui

pyautogui.FAILSAFE = True   # souris dans le coin haut-gauche = arrêt d'urgence
pyautogui.PAUSE = 0.05


class StepFailed(Exception):
    pass


class Stopped(Exception):
    pass


class Runner(threading.Thread):
    def __init__(self, scenario, vision, log, ai=None, recovery=True, speed=1.0,
                 repeat=1, base_dir=".", on_step=None, on_done=None):
        super().__init__(daemon=True)
        self.scenario = scenario
        self.vision = vision
        self.log = log
        self.ai = ai
        self.recovery = recovery
        self.speed = max(0.1, float(speed))
        self.repeat = max(1, int(repeat))
        self.base_dir = base_dir
        self.on_step = on_step or (lambda s: None)
        self.on_done = on_done or (lambda ok: None)
        self.stop_event = threading.Event()
        self.vars = {}

    # ---------- contrôle ----------
    def stop(self):
        self.stop_event.set()

    def check(self):
        if self.stop_event.is_set():
            raise Stopped()

    def sleep(self, seconds, scaled=True):
        s = max(0.0, float(seconds)) / (self.speed if scaled else 1)
        if self.stop_event.wait(s):
            raise Stopped()

    def wait_until(self, fn, timeout, poll=0.5):
        end = time.time() + float(timeout)
        while True:
            self.check()
            r = fn()
            if r:
                return r
            if time.time() >= end:
                return None
            self.sleep(poll, scaled=False)

    def path(self, p):
        return p if os.path.isabs(p) else os.path.join(self.base_dir, p)

    def fmt(self, text):
        try:
            return str(text).format(**self.vars)
        except (KeyError, IndexError, ValueError):
            return str(text)

    # ---------- boucle principale ----------
    def run(self):
        ok = False
        try:
            for n in range(self.repeat):
                if self.repeat > 1:
                    self.log(f"🔁 Passage {n + 1}/{self.repeat}")
                self.vars["passage"] = n + 1
                self.run_steps(self.scenario.get("steps", []))
            ok = True
            self.log("✅ Scénario terminé")
        except Stopped:
            self.log("⏹ Arrêté")
        except pyautogui.FailSafeException:
            self.log("⏹ Arrêt d'urgence (souris dans le coin haut-gauche)")
        except StepFailed as e:
            self.log(f"❌ Échec : {e}")
        except Exception as e:
            self.log(f"💥 Erreur inattendue : {e!r}")
        finally:
            self.on_done(ok)

    def run_steps(self, steps, allow_recovery=True):
        for step in steps:
            self.check()
            self.run_step(step, allow_recovery)

    def run_step(self, step, allow_recovery=True):
        retries = int(step.get("retries", 0))
        err = None
        for attempt in range(retries + 1):
            try:
                self.on_step(step)
                self.execute(step)
                return
            except StepFailed as e:
                err = e
                if attempt < retries:
                    self.log(f"↻ Nouvel essai ({attempt + 2}/{retries + 1}) : {e}")
                    self.sleep(1, scaled=False)
        if step.get("optional"):
            self.log(f"⤼ Étape facultative ignorée : {err}")
            return
        if allow_recovery and self.recovery and self.ai and self.ai.available:
            self.log(f"🤖 Échec ({err}) — l'IA analyse l'écran…")
            try:
                fix = self.ai.recover(self.scenario, step, str(err), self.vision.screenshot())
            except Exception as e:
                self.log(f"🤖 IA indisponible : {e}")
                fix = None
            if fix and fix.get("steps"):
                self.log(f"🤖 Plan B : {fix.get('explanation', '')}")
                self.run_steps(fix["steps"], allow_recovery=False)
                return
            self.log("🤖 Aucun plan B trouvé")
        raise err

    def execute(self, s):
        handler = getattr(self, "do_" + str(s.get("type")), None)
        if not handler:
            raise StepFailed(f"type d'étape inconnu : {s.get('type')}")
        handler(s)

    # ---------- conditions ----------
    def cond(self, c):
        if "image_visible" in c:
            return self.vision.find_image(self.path(c["image_visible"]), c.get("confidence", 0.8)) is not None
        if "text_visible" in c:
            return self.vision.find_text(self.fmt(c["text_visible"]), c.get("region")) is not None
        if "ai_check" in c:
            if not (self.ai and self.ai.available):
                raise StepFailed("condition ai_check sans clé API")
            return self.ai.check(self.fmt(c["ai_check"]), self.vision.screenshot())
        if "not" in c:
            return not self.cond(c["not"])
        if "all" in c:
            return all(self.cond(x) for x in c["all"])
        if "any" in c:
            return any(self.cond(x) for x in c["any"])
        raise StepFailed(f"condition inconnue : {c}")

    # ---------- actions ----------
    def _click(self, x, y, s):
        x += int(s.get("offset_x", 0))
        y += int(s.get("offset_y", 0))
        pyautogui.click(x, y, clicks=int(s.get("clicks", 1)),
                        button=s.get("button", "left"), interval=0.1)

    def do_click(self, s):
        if s.get("x") is None:
            x, y = pyautogui.position()
        else:
            x, y = int(s["x"]), int(s["y"])
        self._click(x, y, s)

    def _locate_then_click(self, s, finder, label):
        pos = self.wait_until(finder, s.get("timeout", 10))
        if not pos and s.get("x") is not None:
            self.log(f"   ↳ {label} introuvable, position enregistrée utilisée")
            pos = (int(s["x"]), int(s["y"]))
        if not pos:
            raise StepFailed(f"{label} introuvable à l'écran")
        self._click(pos[0], pos[1], s)

    def do_click_image(self, s):
        p = self.path(s["image"])
        self._locate_then_click(
            s, lambda: self.vision.find_image(p, s.get("confidence", 0.8), s.get("region")),
            f"image {s['image']}")

    def do_click_text(self, s):
        t = self.fmt(s["text"])
        if not self.vision.ocr_available and s.get("x") is not None:  # pas d'OCR : position fournie
            self._click(int(s["x"]), int(s["y"]), s)
            return
        near = (int(s["x"]), int(s["y"])) if s.get("x") is not None else None
        self._locate_then_click(s, lambda: self.vision.find_text(t, s.get("region"), near), f"texte « {t} »")

    def do_click_ai(self, s):
        if not (self.ai and self.ai.available):
            raise StepFailed("click_ai nécessite une clé API")
        target = self.fmt(s["target"])
        pos = self.ai.locate(target, self.vision.screenshot())
        if not pos:
            raise StepFailed(f"l'IA ne trouve pas « {target} »")
        self._click(pos[0], pos[1], s)

    def do_move(self, s):
        pyautogui.moveTo(int(s["x"]), int(s["y"]), duration=float(s.get("duration", 0.2)))

    def do_drag(self, s):
        pyautogui.moveTo(int(s["x"]), int(s["y"]))
        pyautogui.dragTo(int(s["to_x"]), int(s["to_y"]), duration=float(s.get("duration", 0.5)),
                         button=s.get("button", "left"))

    def do_scroll(self, s):
        pyautogui.scroll(int(s.get("amount", -3)), x=s.get("x"), y=s.get("y"))

    def do_key(self, s):
        keys = [k.strip() for k in str(s["keys"]).lower().split("+") if k.strip()]
        for _ in range(int(s.get("times", 1))):
            self.check()
            pyautogui.hotkey(*keys)

    def do_type(self, s):
        text = self.fmt(s["text"])
        if text.isascii():
            pyautogui.write(text, interval=float(s.get("interval", 0.02)))
        else:  # accents : passage par le presse-papiers
            import pyperclip
            pyperclip.copy(text)
            pyautogui.hotkey("ctrl", "v")
        if s.get("enter"):
            pyautogui.press("enter")

    def do_wait(self, s):
        self.sleep(s.get("seconds", 1))

    def do_wait_for(self, s):
        if not self.wait_until(lambda: self.cond(s["condition"]), s.get("timeout", 30)):
            raise StepFailed(f"délai dépassé en attendant {s['condition']}")

    def do_if(self, s):
        branch = "then" if self.cond(s["condition"]) else "else"
        self.run_steps(s.get(branch, []))

    def do_loop(self, s):
        var = s.get("var", "i")
        for i in range(int(s.get("count", 1))):
            self.vars[var] = i + 1
            self.run_steps(s.get("steps", []))

    def do_repeat_until(self, s):
        for n in range(int(s.get("max", 100))):
            if self.cond(s["condition"]):
                return
            self.vars[s.get("var", "i")] = n + 1
            self.run_steps(s.get("steps", []))
            self.sleep(s.get("interval", 0.3))
        if not self.cond(s["condition"]):
            raise StepFailed(f"condition jamais remplie après {s.get('max', 100)} tours")

    def do_set(self, s):
        self.vars[s["var"]] = self.fmt(s.get("value", ""))

    def do_run(self, s):
        cmd = self.fmt(s["command"])
        if sys.platform == "win32":
            os.startfile(cmd) if os.path.exists(cmd) else subprocess.Popen(cmd, shell=True)
        else:
            subprocess.Popen(cmd, shell=True)
        self.sleep(s.get("wait", 1))

    def do_screenshot(self, s):
        name = self.fmt(s.get("file", "captures/capture_{passage}.png"))
        p = self.path(name)
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        self.vision.screenshot().save(p)
        self.log(f"📸 {p}")

    def do_log(self, s):
        self.log("📝 " + self.fmt(s.get("message", "")))
