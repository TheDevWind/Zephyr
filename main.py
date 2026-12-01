"""Zéphyr — automatisation douce de tâches Windows. Une création Windy Project."""
import copy
import glob
import json
import os
import queue
import shutil
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox

from vision import Vision, set_dpi_aware

set_dpi_aware()  # avant toute fenêtre / capture

from version import __version__  # noqa: E402

APP_NAME = "Zéphyr"
FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
ASSETS = os.path.join(RES_DIR, "assets")
if FROZEN:  # version installée : les données vivent hors du dossier du programme (survivent aux mises à jour)
    DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Zephyr")
    SCEN_DIR = os.path.join(os.path.expanduser("~"), "Documents", "Zéphyr")
else:
    DATA_DIR = APP_DIR
    SCEN_DIR = os.path.join(APP_DIR, "scenarios")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
for _d in (DATA_DIR, SCEN_DIR):
    os.makedirs(_d, exist_ok=True)
if FROZEN:  # premier lancement : copier les exemples
    _src = os.path.join(RES_DIR, "scenarios")
    for _f in glob.glob(os.path.join(_src, "*.json")):
        _dst = os.path.join(SCEN_DIR, os.path.basename(_f))
        if not os.path.exists(_dst):
            shutil.copy2(_f, _dst)


def register_fonts():
    """Charge Fraunces et Work Sans pour ce programme seulement (rien n'est installé sur le PC)."""
    if sys.platform != "win32":
        return
    import ctypes
    for f in glob.glob(os.path.join(ASSETS, "fonts", "*.ttf")):
        try:
            ctypes.windll.gdi32.AddFontResourceExW(f, 0x10, 0)  # FR_PRIVATE
        except Exception:
            pass


register_fonts()

import customtkinter as ctk  # noqa: E402
import updater  # noqa: E402
import pyautogui  # noqa: E402
from PIL import Image  # noqa: E402
from pynput import keyboard  # noqa: E402

from ai import AI  # noqa: E402
from engine import Runner, StepFailed, Stopped  # noqa: E402
from recorder import Recorder  # noqa: E402

# ======================= Windy Design System =======================
C = {
    "cream": "#FDF8F2", "card": "#FFFDFA", "line": "#EDE6F5",
    "violet": "#7566C2", "violet_hover": "#64569F",
    "lilas": "#D9CEF2", "lilas_soft": "#F2EDFB",
    "sage": "#C3D4A8", "sage_soft": "#EBF2E1", "sage_ink": "#5D7A3E",
    "ink": "#2F2944", "ink_soft": "#443C5E", "muted": "#8A84A3",
    "rose": "#C2566B", "rose_soft": "#F8E5E9",
}
_fonts, _icons, FAM = {}, {}, {}


def init_fonts(root):
    fams = set(tkfont.families(root))
    FAM["display"] = "Fraunces SemiBold" if "Fraunces SemiBold" in fams else (
        "Fraunces" if "Fraunces" in fams else "Georgia")
    FAM["body"] = "Work Sans" if "Work Sans" in fams else "Segoe UI"
    FAM["bold"] = "Work Sans SemiBold" if "Work Sans SemiBold" in fams else FAM["body"]


def F(size, kind="body"):
    key = (size, kind)
    if key not in _fonts:
        fam = FAM.get(kind, FAM.get("body", "Segoe UI"))
        weight = "bold" if kind == "bold" and fam == FAM.get("body") else "normal"
        _fonts[key] = ctk.CTkFont(family=fam, size=size, weight=weight)
    return _fonts[key]


def ICON(name, color="ink", size=18):
    key = (name, color, size)
    if key not in _icons:
        p = os.path.join(ASSETS, "icons", f"{name}_{color}.png")
        img = Image.open(p) if os.path.exists(p) else Image.new("RGBA", (48, 48), (0, 0, 0, 0))
        _icons[key] = ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
    return _icons[key]


def find_logo():
    for d in (DATA_DIR, APP_DIR, RES_DIR):
        for n in ("logo.png", "logo_sans_ffont.png"):
            p = os.path.join(d, "assets", n)
            if os.path.exists(p):
                return p
    return None


# ======================= étapes =======================
TEMPLATES = {
    "click": {"type": "click", "x": 0, "y": 0, "button": "left"},
    "click_image": {"type": "click_image", "image": "", "confidence": 0.8, "timeout": 10},
    "click_text": {"type": "click_text", "text": "Valider", "timeout": 10},
    "click_ai": {"type": "click_ai", "target": "le bouton Envoyer"},
    "type": {"type": "type", "text": "Bonjour"},
    "key": {"type": "key", "keys": "ctrl+s"},
    "wait": {"type": "wait", "seconds": 1},
    "wait_for": {"type": "wait_for", "condition": {"text_visible": "Terminé"}, "timeout": 30},
    "if": {"type": "if", "condition": {"text_visible": "Erreur"}, "then": [], "else": []},
    "loop": {"type": "loop", "count": 5, "steps": []},
    "repeat_until": {"type": "repeat_until", "condition": {"text_visible": "Fin"}, "steps": [], "max": 50},
    "scroll": {"type": "scroll", "amount": -5},
    "move": {"type": "move", "x": 0, "y": 0},
    "drag": {"type": "drag", "x": 0, "y": 0, "to_x": 100, "to_y": 100},
    "run": {"type": "run", "command": "notepad.exe", "wait": 2},
    "set": {"type": "set", "var": "nom", "value": "valeur"},
    "screenshot": {"type": "screenshot", "file": "captures/capture_{passage}.png"},
    "log": {"type": "log", "message": "Étape atteinte"},
}
META = {  # type -> (icône, catégorie)
    "click": ("click", "Clic à une position"), "click_image": ("photo", "Clic sur une image"),
    "click_text": ("text", "Clic sur un texte"), "click_ai": ("robot", "Clic guidé par l'IA"),
    "type": ("keyboard", "Saisie de texte"), "key": ("keyboard", "Touche / raccourci"),
    "wait": ("clock", "Pause"), "wait_for": ("hourglass", "Attente"),
    "if": ("branch", "Condition"), "loop": ("repeat", "Boucle"), "repeat_until": ("loop", "Boucle"),
    "scroll": ("mouse", "Molette"), "move": ("move", "Souris"), "drag": ("drag", "Glisser-déposer"),
    "run": ("rocket", "Programme"), "set": ("variable", "Variable"),
    "screenshot": ("camera", "Capture d'écran"), "log": ("note", "Note"),
}
PALETTE = [
    ("Cliquer", [("click_text", "Sur un texte", "Trouve un mot à l'écran"),
                 ("click_image", "Sur une image", "Reconnaît un bouton capturé"),
                 ("click_ai", "Sur un élément décrit", "L'IA le cherche pour toi"),
                 ("click", "À une position", "Coordonnées fixes")]),
    ("Clavier", [("type", "Écrire du texte", "Accents acceptés"),
                 ("key", "Touche ou raccourci", "Entrée, Ctrl+S, Alt+Tab…")]),
    ("Attendre", [("wait", "Faire une pause", "Quelques secondes"),
                  ("wait_for", "Attendre que…", "Un texte ou une image apparaît")]),
    ("Logique", [("if", "Si… sinon", "Agir selon l'écran"),
                 ("loop", "Répéter N fois", "Avec un compteur {i}"),
                 ("repeat_until", "Répéter jusqu'à…", "S'arrête tout seul")]),
    ("Souris", [("scroll", "Molette", "Faire défiler"), ("move", "Déplacer", "Sans cliquer"),
                ("drag", "Glisser-déposer", "D'un point à un autre")]),
    ("Divers", [("run", "Lancer un programme", "Appli, fichier ou URL"),
                ("set", "Variable", "Réutilisable avec {nom}"),
                ("screenshot", "Capture d'écran", "Enregistrée en PNG"),
                ("log", "Note", "Message dans le journal")]),
]
CHILDREN = {"if": (("then", "ALORS"), ("else", "SINON")),
            "loop": (("steps", "À RÉPÉTER"),), "repeat_until": (("steps", "À RÉPÉTER"),)}
GROUP_COLORS = {"then": ("sage_soft", "sage_ink"), "else": ("rose_soft", "rose"), "steps": ("lilas_soft", "violet")}
BTN = {"left": "gauche", "right": "droit", "middle": "milieu"}
CLICKS = ("click", "click_image", "click_text", "click_ai")


def short(t, n=60):
    t = str(t)
    return t if len(t) <= n else t[:n - 1] + "…"


def cond_desc(c, subj=False):
    est, nest = ("soit", "ne soit plus") if subj else ("est", "n'est plus")
    if not isinstance(c, dict):
        return "?"
    if "text_visible" in c:
        return f"« {c['text_visible']} » {est} visible"
    if "image_visible" in c:
        return f"l'image {os.path.basename(str(c['image_visible']))} {est} visible"
    if "ai_check" in c:
        return f"l'IA confirme : {c['ai_check']}"
    if "not" in c:
        inner = c["not"]
        if isinstance(inner, dict) and "text_visible" in inner:
            return f"« {inner['text_visible']} » {nest} visible"
        if isinstance(inner, dict) and "image_visible" in inner:
            return f"l'image {os.path.basename(str(inner['image_visible']))} {nest} visible"
        return f"NON ({cond_desc(inner, subj)})"
    if "all" in c:
        return " ET ".join(cond_desc(x, subj) for x in c["all"])
    if "any" in c:
        return " OU ".join(cond_desc(x, subj) for x in c["any"])
    return json.dumps(c, ensure_ascii=False)


def title(s):
    t = s.get("type")
    return short({
        "click": lambda: f"Cliquer en ({s.get('x')}, {s.get('y')})",
        "click_image": lambda: f"Cliquer sur l'image {os.path.basename(str(s.get('image') or '…'))}",
        "click_text": lambda: f"Cliquer sur « {s.get('text')} »",
        "click_ai": lambda: f"Cliquer sur {s.get('target')}",
        "type": lambda: f"Écrire « {s.get('text')} »",
        "key": lambda: f"Appuyer sur {str(s.get('keys', '')).title()}",
        "wait": lambda: f"Pause de {s.get('seconds')} s",
        "wait_for": lambda: f"Attendre que {cond_desc(s.get('condition'), True)}",
        "if": lambda: f"Si {cond_desc(s.get('condition'))}",
        "loop": lambda: f"Répéter {s.get('count')} fois",
        "repeat_until": lambda: f"Répéter jusqu'à ce que {cond_desc(s.get('condition'), True)}",
        "scroll": lambda: f"Molette {'↓' if int(s.get('amount', 0)) < 0 else '↑'} {abs(int(s.get('amount', 0)))} crans",
        "move": lambda: f"Déplacer la souris en ({s.get('x')}, {s.get('y')})",
        "drag": lambda: f"Glisser de ({s.get('x')}, {s.get('y')}) à ({s.get('to_x')}, {s.get('to_y')})",
        "run": lambda: f"Lancer {s.get('command')}",
        "set": lambda: f"{s.get('var')} = {s.get('value')}",
        "screenshot": lambda: "Prendre une capture d'écran",
        "log": lambda: f"Note : {s.get('message')}",
    }.get(t, lambda: f"Étape inconnue ({t})")(), 70)


def detail(s):
    t = s.get("type")
    parts = [META.get(t, ("", "Étape"))[1]]
    if t in CLICKS:
        if s.get("button", "left") != "left":
            parts.append(f"clic {BTN.get(s['button'], s['button'])}")
        if int(s.get("clicks", 1)) == 2:
            parts.append("double-clic")
    if "timeout" in s and t in ("click_image", "click_text", "wait_for"):
        parts.append(f"max {s['timeout']} s")
    if t in ("click_image", "click_text") and s.get("x") is not None:
        parts.append("position de secours")
    if t == "type" and s.get("enter"):
        parts.append("+ Entrée")
    if s.get("retries"):
        parts.append(f"{int(s['retries']) + 1} essais")
    if s.get("optional"):
        parts.append("facultative")
    return " · ".join(parts)


def describe(s):
    return title(s)


def image_refs(steps, out=None):
    out = set() if out is None else out

    def walk(c):
        if isinstance(c, dict):
            if isinstance(c.get("image_visible"), str):
                out.add(c["image_visible"])
            for v in c.values():
                if isinstance(v, (dict, list)):
                    walk(v)
        elif isinstance(c, list):
            for x in c:
                walk(x)

    for s in steps:
        if isinstance(s.get("image"), str) and s["image"]:
            out.add(s["image"])
        walk(s.get("condition"))
        for k in ("steps", "then", "else"):
            if isinstance(s.get(k), list):
                image_refs(s[k], out)
    return out


# ======================= petits composants =======================
class Tip:
    def __init__(self, widget, text):
        self.w, self.text, self.tw = widget, text, None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")

    def show(self, _=None):
        if self.tw:
            return
        x = self.w.winfo_rootx() + self.w.winfo_width() + 8
        y = self.w.winfo_rooty() + self.w.winfo_height() // 2 - 13
        self.tw = tk.Toplevel(self.w)
        self.tw.overrideredirect(True)
        self.tw.attributes("-topmost", True)
        tk.Label(self.tw, text=self.text, bg=C["ink"], fg=C["cream"], padx=10, pady=4,
                 font=(FAM.get("body", "Segoe UI"), 10)).pack()
        self.tw.geometry(f"+{x}+{y}")

    def hide(self, _=None):
        if self.tw:
            self.tw.destroy()
            self.tw = None


def primary(master, text, icon=None, command=None, **kw):
    return ctk.CTkButton(master, text=text, image=ICON(icon, "cream") if icon else None, compound="left",
                         fg_color=C["violet"], hover_color=C["violet_hover"], text_color=C["cream"],
                         corner_radius=12, height=kw.pop("height", 40), font=F(14, "bold"), command=command, **kw)


def secondary(master, text, icon=None, command=None, color="violet", **kw):
    return ctk.CTkButton(master, text=text, image=ICON(icon, color) if icon else None, compound="left",
                         fg_color=kw.pop("fg_color", C["card"]), hover_color=C["lilas_soft"],
                         text_color=kw.pop("text_color", C["ink"]), border_width=1, border_color=C["lilas"],
                         corner_radius=12, height=kw.pop("height", 40), font=F(13, "bold"), command=command, **kw)


def ghost(master, icon, command, tip=None, color="muted", size=30, hover=None):
    b = ctk.CTkButton(master, text="", image=ICON(icon, color, 17), width=size, height=size, corner_radius=9,
                      fg_color="transparent", hover_color=hover or C["lilas_soft"], command=command)
    if tip:
        Tip(b, tip)
    return b


def entry(master, value="", width=None, **kw):
    e = ctk.CTkEntry(master, font=F(13), fg_color=C["card"], border_color=C["lilas"], border_width=1,
                     text_color=C["ink"], corner_radius=10, height=36, **({"width": width} if width else {}), **kw)
    if value not in (None, ""):
        e.insert(0, str(value))
    return e


def switch(master, text, var, command=None):
    return ctk.CTkSwitch(master, text=text, variable=var, command=command, font=F(13), text_color=C["ink"],
                         progress_color=C["violet"], button_color="#FFFFFF", button_hover_color=C["lilas_soft"],
                         fg_color="#CBC1E3", switch_width=40, switch_height=20)


def label(master, text, size=12, kind="body", color="muted", **kw):
    return ctk.CTkLabel(master, text=text, font=F(size, kind), text_color=C[color], **kw)


def section(master, text):
    label(master, text.upper(), 11, "bold", "muted", anchor="w").pack(fill="x", padx=18, pady=(16, 6))


class MiniBar:
    """Petite barre flottante pendant l'exécution / l'enregistrement."""

    def __init__(self, root, on_stop):
        self.root, self.on_stop, self.win, self.bbox = root, on_stop, None, None

    def show(self, text, mode="run"):
        self.hide()
        w = ctk.CTkToplevel(self.root, fg_color=C["ink"])
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        try:
            w.attributes("-alpha", 0.95)
        except tk.TclError:
            pass
        dot = C["rose"] if mode == "record" else C["sage"]
        ctk.CTkLabel(w, text="●", text_color=dot, font=F(16)).pack(side="left", padx=(14, 6))
        box = ctk.CTkFrame(w, fg_color="transparent")
        box.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(box, text=APP_NAME + (" · enregistrement" if mode == "record" else " · en cours"),
                     font=F(11, "bold"), text_color=C["lilas"], anchor="w").pack(fill="x")
        self.lbl = ctk.CTkLabel(box, text=text, font=F(13), text_color=C["cream"], anchor="w")
        self.lbl.pack(fill="x")
        ctk.CTkButton(w, text="Stop " + ("F9" if mode == "record" else "F8"), image=ICON("stop", "cream", 16),
                      width=86, height=32, corner_radius=10, fg_color=C["rose"], hover_color="#A9475B",
                      text_color=C["cream"], font=F(12, "bold"), command=self.on_stop).pack(side="right", padx=10)
        width, height = 440, 58
        x = w.winfo_screenwidth() - width - 24
        y = w.winfo_screenheight() - height - 72
        w.geometry(f"{width}x{height}+{x}+{y}")
        self.bbox = (x, y, x + width, y + height)
        self.win = w

    def set(self, text):
        if self.win:
            self.lbl.configure(text=short(text, 48))

    def hide(self):
        if self.win:
            self.win.destroy()
            self.win = None


SOLVE_ALLOWED = {"click", "click_text", "type", "drag", "key", "wait"}


def to_screen(actions, zone):
    """Actions de l'IA (pixels de la zone) -> étapes Zéphyr en coordonnées écran."""
    x0, y0, x1, y1 = zone
    out = []
    for a in actions or []:
        if not isinstance(a, dict) or a.get("type") not in SOLVE_ALLOWED:
            continue
        st = dict(a)
        for k in ("x", "to_x"):
            if isinstance(st.get(k), (int, float)):
                st[k] = int(st[k]) + x0
        for k in ("y", "to_y"):
            if isinstance(st.get(k), (int, float)):
                st[k] = int(st[k]) + y0
        if st["type"] == "click_text":
            st.update(region=[x0, y0, x1 - x0, y1 - y0], timeout=2)
        if st["type"] in ("click", "drag") and st.get("x") is None:
            continue
        out.append(st)
    return out


def img_signature(img):
    w, h = img.size
    k = min(1.0, 400 / max(w, h))
    return list(img.convert("L").resize((max(1, int(w * k)), max(1, int(h * k)))).getdata())


def same_screen(a, b):
    """Vrai si moins de 0,2 % des pixels ont nettement changé (la question n'a pas bougé)."""
    if a is None or b is None or len(a) != len(b):
        return False
    changed = sum(1 for x, y in zip(a, b) if abs(x - y) > 24)
    return changed / len(a) < 0.002


class ChainRunner(threading.Thread):
    """Enchaîne : lire la zone → résoudre → saisir → passer à la suivante, avec un profil « humain »."""

    def __init__(self, app, zone, opts, on_progress, on_done):
        super().__init__(daemon=True)
        self.app, self.zone, self.o = app, zone, opts
        self.on_progress, self.on_done = on_progress, on_done
        self.r = Runner({"name": "Enchaînement", "steps": []}, app.vision, app.log, recovery=False,
                        base_dir=app.base_dir)
        self.rows = []

    def stop(self):
        self.r.stop()

    def run(self):
        import csv
        import random
        import time as _t
        o, zone = self.o, self.zone
        x0, y0, x1, y1 = zone
        reason, prev = "nombre de questions atteint", None
        try:
            for n in range(1, int(o["max"]) + 1):
                self.r.check()
                img = self.app.vision.screenshot((x0, y0, x1 - x0, y1 - y0))
                sig = img_signature(img)
                if same_screen(sig, prev):
                    reason = "la question n'a pas changé après « suivant » (bouton introuvable ?)"
                    break
                t0 = _t.time()
                self.on_progress(n, "lecture de la question…", None)
                res = self.app.ai.solve(img, o.get("hint", ""))
                if res.get("type") == "fin":
                    reason = "fin du questionnaire détectée"
                    break
                wrong = bool(res.get("wrong_actions")) and random.random() < o["error_rate"] / 100
                steps = to_screen(res.get("wrong_actions") if wrong else res.get("actions"), zone)
                answer = res.get("wrong_answer") if wrong else res.get("answer")
                target = random.uniform(o["tmin"], max(o["tmin"], o["tmax"]))
                self.on_progress(n, f"réponse « {short(answer, 40)} »" + (" (erreur volontaire)" if wrong else ""),
                                 res)
                wait = target - (_t.time() - t0)
                if wait > 0:
                    self.r.sleep(wait, scaled=False)
                self.r.run_steps(steps, allow_recovery=False)
                self.r.sleep(0.4, scaled=False)
                self.go_next()
                spent = round(_t.time() - t0, 1)
                self.rows.append({"n": n, "question": res.get("question", ""), "reponse_donnee": answer,
                                  "bonne_reponse": res.get("answer", ""), "erreur_volontaire": "oui" if wrong else "non",
                                  "confiance": res.get("confidence", ""), "temps_s": spent})
                self.r.sleep(o["after"], scaled=False)
                prev = sig
        except Stopped:
            reason = "arrêté (F8)"
        except StepFailed as e:
            reason = f"échec : {e}"
        except Exception as e:
            reason = f"erreur : {e}"
        path = None
        if self.rows:
            d = os.path.join(SCEN_DIR, "sessions")
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, _t.strftime("session_%Y%m%d_%H%M%S.csv"))
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=list(self.rows[0]), delimiter=";")
                w.writeheader()
                w.writerows(self.rows)
        self.on_done(self.rows, reason, path)

    def go_next(self):
        o = self.o
        mode = o["next_mode"]
        if mode == "text" and o["next_text"].strip():
            self.r.execute({"type": "click_text", "text": o["next_text"].strip(), "timeout": 5})
        elif mode == "enter":
            self.r.execute({"type": "key", "keys": "enter"})
        elif mode == "ai":
            pos = self.app.ai.locate("le bouton pour valider ou passer à la question suivante",
                                     self.app.vision.screenshot())
            if not pos:
                raise StepFailed("bouton « suivant » introuvable")
            self.r._click(pos[0], pos[1], {})
        # mode "none" : le questionnaire passe tout seul à la suite


class SolvePanel:
    """Fenêtre flottante : lit l'exercice d'une zone, affiche la solution expliquée et peut la saisir."""

    def __init__(self, app):
        self.app, self.win, self.zone, self.result, self.busy = app, None, None, None, False

    # ---- construction ----
    def build(self):
        a = self.app
        w = ctk.CTkToplevel(a.root, fg_color=C["cream"])
        w.title("Zéphyr · Exercice")
        w.attributes("-topmost", True)
        sw = w.winfo_screenwidth()
        w.geometry(f"470x750+{sw - 500}+20")
        w.protocol("WM_DELETE_WINDOW", self.close)
        head = ctk.CTkFrame(w, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(18, 6))
        ctk.CTkLabel(head, text="", image=ICON("school", "violet", 22), width=46, height=46, corner_radius=14,
                     fg_color=C["lilas_soft"]).pack(side="left")
        t = ctk.CTkFrame(head, fg_color="transparent")
        t.pack(side="left", padx=12, fill="x", expand=True)
        label(t, "Exercice", 20, "display", "ink", anchor="w").pack(fill="x")
        self.sub = label(t, "", 12, anchor="w")
        self.sub.pack(fill="x")

        hint = ctk.CTkFrame(w, fg_color="transparent")
        hint.pack(fill="x", padx=20, pady=(4, 0))
        self.hint = entry(hint, placeholder_text="Précision (facultatif) : ex. « réponds en binaire »")
        self.hint.pack(fill="x")
        self.hint.bind("<Return>", lambda _e: self.again())

        card = ctk.CTkFrame(w, fg_color=C["sage_soft"], corner_radius=14)
        card.pack(fill="x", padx=20, pady=(12, 0))
        label(card, "RÉPONSE", 11, "bold", "sage_ink", anchor="w").pack(fill="x", padx=14, pady=(10, 0))
        self.answer = ctk.CTkTextbox(card, height=64, font=F(16, "bold"), fg_color=C["sage_soft"],
                                     text_color=C["ink"], border_width=0, wrap="word")
        self.answer.pack(fill="x", padx=8, pady=(0, 8))

        label(w, "EXPLICATION", 11, "bold", anchor="w").pack(fill="x", padx=22, pady=(12, 4))
        self.expl = ctk.CTkTextbox(w, height=220, font=F(13), fg_color=C["card"], text_color=C["ink"],
                                   corner_radius=12, border_width=1, border_color=C["line"], wrap="word")
        self.expl.pack(fill="both", expand=True, padx=20)

        label(w, "SAISIE À L'ÉCRAN", 11, "bold", anchor="w").pack(fill="x", padx=22, pady=(12, 2))
        self.acts = label(w, "", 12, color="ink_soft", anchor="w", justify="left", wraplength=420)
        self.acts.pack(fill="x", padx=22)

        foot = ctk.CTkFrame(w, fg_color="transparent")
        foot.pack(fill="x", padx=20, pady=(12, 6))
        self.b_apply = primary(foot, "Saisir la réponse", "click", self.apply)
        self.b_apply.pack(side="left", fill="x", expand=True)
        self.b_copy = secondary(foot, "Copier", "copy", self.copy, width=100)
        self.b_copy.pack(side="left", padx=(8, 0))
        foot2 = ctk.CTkFrame(w, fg_color="transparent")
        foot2.pack(fill="x", padx=20, pady=(0, 16))
        self.b_again = secondary(foot2, "Exercice suivant", "loop", self.again)
        self.b_again.pack(side="left", fill="x", expand=True)
        Tip(self.b_again, "Relit la même zone (après être passé à la question suivante)")
        self.b_new = secondary(foot2, "Nouvelle zone (F7)", "crop", self.app.solve_start)
        self.b_new.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.b_chain = primary(w, "Enchaîner les questions…", "repeat", self.chain_dialog, height=38)
        self.b_chain.pack(fill="x", padx=20, pady=(0, 18))
        self.win = w

    def close(self):
        if self.win:
            self.win.destroy()
        self.win = None

    def _set(self, box, text):
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.configure(state="disabled")

    def _buttons(self, on):
        st = "normal" if on else "disabled"
        for b in (self.b_apply, self.b_copy, self.b_again, self.b_new, self.b_chain):
            b.configure(state=st)
        if on and not self.screen_steps():
            self.b_apply.configure(state="disabled")

    # ---- résolution ----
    def solve(self, img, box):
        if self.busy:
            return
        if not self.win:
            self.build()
        self.win.deiconify()
        self.win.lift()
        self.zone, self.result, self.busy = box, None, True
        self.sub.configure(text=f"Zone {box[2] - box[0]}×{box[3] - box[1]} px · {self.app.ai.label} réfléchit…")
        self._set(self.answer, "Je lis l'exercice…")
        self._set(self.expl, "")
        self.acts.configure(text="")
        self._buttons(False)
        hint = self.hint.get().strip()

        def work():
            try:
                r = self.app.ai.solve(img, hint)
                self.app.ui(lambda: self.show(r))
            except Exception as e:
                msg = str(e)
                self.app.ui(lambda: self.fail(msg))
        threading.Thread(target=work, daemon=True).start()

    def fail(self, msg):
        self.busy = False
        if not self.win:
            return
        self._set(self.answer, "Impossible de résoudre")
        self._set(self.expl, msg)
        self.sub.configure(text="Erreur")
        self._buttons(True)
        self.b_apply.configure(state="disabled")

    def show(self, r):
        self.busy = False
        self.result = r
        if not self.win:
            return
        conf = r.get("confidence")
        types_fr = {"qcm": "QCM", "calcul": "Calcul", "texte": "Question", "association": "Association"}
        sub = types_fr.get(str(r.get("type")), "Exercice")
        if isinstance(conf, (int, float)):
            sub += f" · confiance {int(conf * 100)} %"
        self.sub.configure(text=sub, text_color=C["rose"] if isinstance(conf, (int, float)) and conf < 0.6
                           else C["muted"])
        self._set(self.answer, str(r.get("answer", "")).strip() or "—")
        q = str(r.get("question", "")).strip()
        self._set(self.expl, (f"{q}\n\n" if q else "") + str(r.get("explanation", "")).strip())
        steps = self.screen_steps()
        lines = [f"{i + 1}. {title(st)}" for i, st in enumerate(s for s in steps if s["type"] != "wait")]
        self.acts.configure(text="\n".join(lines[:8]) + ("\n…" if len(lines) > 8 else "") if lines
                            else "Rien à saisir : la réponse est à recopier ou à lire.")
        self._buttons(True)
        self.app.log(f"🎓 Exercice résolu : {short(r.get('answer', ''), 60)}")
        if steps and self.app.var_auto_solve.get():
            self.apply()

    def screen_steps(self):
        """Actions de l'IA converties en étapes Zéphyr, en coordonnées écran."""
        if not self.result or not self.zone:
            return []
        return to_screen(self.result.get("actions"), self.zone)

    def apply(self):
        steps = self.screen_steps()
        if not steps or (self.app.runner and self.app.runner.is_alive()):
            return
        self.win.withdraw()
        if self.app.root.state() == "normal":
            self.app.root.iconify()

        def done(ok):
            def fin():
                if self.win:
                    self.win.deiconify()
                    self.sub.configure(text="Réponse saisie ✓ — vérifie puis valide toi-même" if ok
                                       else "La saisie n'a pas abouti (voir le journal)",
                                       text_color=C["sage_ink"] if ok else C["rose"])
            self.app.ui(fin)

        def go():
            self.app.runner = Runner({"name": "Exercice", "steps": steps}, self.app.vision, self.app.log,
                                     recovery=False, base_dir=self.app.base_dir, on_done=done)
            self.app.runner.start()
        self.app.root.after(350, go)

    def again(self):
        if not self.zone or self.busy:
            return
        self.win.withdraw()

        def shoot():
            x0, y0, x1, y1 = self.zone
            img = self.app.vision.screenshot((x0, y0, x1 - x0, y1 - y0))
            self.solve(img, self.zone)
        self.app.root.after(300, shoot)

    # ---- enchaînement ----
    def chain_dialog(self):
        cfg = {"max": 20, "next_mode": "text", "next_text": "Suivant", "tmin": 4.0, "tmax": 12.0,
               "error_rate": 0, "after": 1.5}
        cfg.update(self.app.config.get("chain", {}))
        d = ctk.CTkToplevel(self.app.root, fg_color=C["cream"])
        d.title("Enchaîner les questions")
        d.attributes("-topmost", True)
        d.geometry(f"480x660+{self.win.winfo_rootx() - 500 if self.win else 300}+40")
        d.resizable(False, False)
        label(d, "Enchaîner les questions", 20, "display", "ink", anchor="w").pack(fill="x", padx=24, pady=(20, 0))
        label(d, "Zéphyr lit la zone, répond, passe à la suivante… jusqu'à la fin. F8 pour arrêter.", 12,
              anchor="w", wraplength=430, justify="left").pack(fill="x", padx=24)
        body = ctk.CTkScrollableFrame(d, fg_color="transparent", scrollbar_button_color=C["lilas"])
        body.pack(fill="both", expand=True, padx=6, pady=(6, 0))

        section(body, "Passer à la question suivante")
        modes = {"text": "Cliquer un bouton", "enter": "Touche Entrée", "ai": "L'IA trouve le bouton",
                 "none": "Automatique"}
        rev = {v: k for k, v in modes.items()}
        mv = tk.StringVar(value=modes.get(cfg["next_mode"], modes["text"]))
        ctk.CTkSegmentedButton(body, values=list(modes.values()), variable=mv, font=F(11, "bold"), height=32,
                               selected_color=C["violet"], selected_hover_color=C["violet_hover"],
                               unselected_color=C["lilas_soft"], unselected_hover_color=C["lilas"],
                               fg_color=C["lilas_soft"], text_color=C["ink"]).pack(fill="x", padx=18)
        f = ctk.CTkFrame(body, fg_color="transparent")
        f.pack(fill="x", padx=18, pady=(8, 0))
        label(f, "Texte du bouton (mode « Cliquer un bouton »)", 12, "bold", "ink_soft", anchor="w").pack(fill="x")
        e_next = entry(f, cfg["next_text"])
        e_next.pack(fill="x", pady=(4, 0))

        def num_row(parent, text, val, hint=None):
            r = ctk.CTkFrame(parent, fg_color="transparent")
            r.pack(fill="x", padx=18, pady=(8, 0))
            label(r, text, 12, "bold", "ink_soft", anchor="w").pack(fill="x")
            if hint:
                label(r, hint, 11, anchor="w", wraplength=400, justify="left").pack(fill="x")
            e = entry(r, val, width=110)
            e.pack(anchor="w", pady=(4, 0))
            return e

        section(body, "Profil « humain »")
        rr = ctk.CTkFrame(body, fg_color="transparent")
        rr.pack(fill="x", padx=18)
        label(rr, "Temps de réponse par question (secondes)", 12, "bold", "ink_soft", anchor="w").pack(fill="x")
        label(rr, "Tiré au hasard entre le minimum et le maximum.", 11, anchor="w").pack(fill="x")
        r2 = ctk.CTkFrame(rr, fg_color="transparent")
        r2.pack(anchor="w", pady=(4, 0))
        e_tmin, e_tmax = entry(r2, cfg["tmin"], width=80), entry(r2, cfg["tmax"], width=80)
        label(r2, "de", 12).pack(side="left", padx=(0, 6))
        e_tmin.pack(side="left")
        label(r2, "à", 12).pack(side="left", padx=6)
        e_tmax.pack(side="left")
        er = ctk.CTkFrame(body, fg_color="transparent")
        er.pack(fill="x", padx=18, pady=(10, 0))
        label(er, "Erreurs volontaires", 12, "bold", "ink_soft", anchor="w").pack(fill="x")
        label(er, "Part des questions où Zéphyr donne exprès une réponse fausse plausible.", 11,
              anchor="w").pack(fill="x")
        rowe = ctk.CTkFrame(er, fg_color="transparent")
        rowe.pack(fill="x", pady=(4, 0))
        val = label(rowe, f"{int(cfg['error_rate'])} %", 12, "bold", "violet", width=48)
        sl = ctk.CTkSlider(rowe, from_=0, to=60, number_of_steps=60, button_color=C["violet"],
                           button_hover_color=C["violet_hover"], progress_color=C["lilas"], fg_color=C["line"],
                           command=lambda v: val.configure(text=f"{int(v)} %"))
        sl.set(cfg["error_rate"])
        sl.pack(side="left", fill="x", expand=True)
        val.pack(side="left", padx=6)

        section(body, "Limites")
        e_max = num_row(body, "Nombre maximum de questions", cfg["max"],
                        "S'arrête aussi tout seul en fin de questionnaire, ou si la question ne change plus.")
        e_after = num_row(body, "Pause après « suivant » (secondes)", cfg["after"],
                          "Le temps que la page suivante se charge.")
        label(body, "Un fichier CSV (temps, réponses, erreurs volontaires) est enregistré dans "
                    "Documents › Zéphyr › sessions, pour comparer avec tes statistiques.", 11, anchor="w",
              wraplength=420, justify="left").pack(fill="x", padx=18, pady=(14, 6))

        def start():
            def fnum(e, default):
                try:
                    return float(e.get().replace(",", "."))
                except ValueError:
                    return default
            o = {"max": max(1, int(fnum(e_max, 20))), "next_mode": rev[mv.get()], "next_text": e_next.get(),
                 "tmin": max(0.0, fnum(e_tmin, 4)), "tmax": max(0.0, fnum(e_tmax, 12)),
                 "error_rate": int(sl.get()), "after": max(0.0, fnum(e_after, 1.5))}
            self.app.config["chain"] = o
            self.app.save_config()
            o["hint"] = self.hint.get().strip() if self.win else ""
            d.destroy()
            self.start_chain(o)
        row = ctk.CTkFrame(d, fg_color="transparent")
        row.pack(fill="x", padx=24, pady=16)
        primary(row, "Démarrer", "play", start, width=150).pack(side="right")
        secondary(row, "Annuler", None, d.destroy, width=100).pack(side="right", padx=8)

    def start_chain(self, o):
        if not self.zone:
            def done(shot, box):
                if box:
                    self.zone = box
                    self.start_chain(o)
            self.app.select_region(done, "Encadre la zone où s'affichent les questions", restore=False)
            return
        if self.app.runner and self.app.runner.is_alive():
            return
        if self.win:
            self.win.withdraw()
        if self.app.root.state() == "normal":
            self.app.root.iconify()
        self.app.minibar.show("Départ dans 2 secondes…")
        mb = self.app.minibar

        def progress(n, text, res):
            self.app.ui(lambda: mb.set(f"Q{n}/{o['max']} · {text}"))

        def done(rows, reason, path):
            def fin():
                mb.hide()
                if not self.win:
                    self.build()
                self.win.deiconify()
                nb = len(rows)
                errs = sum(r["erreur_volontaire"] == "oui" for r in rows)
                avg = sum(r["temps_s"] for r in rows) / nb if nb else 0
                self.sub.configure(text=f"Enchaînement terminé : {reason}", text_color=C["sage_ink"])
                self._set(self.answer, f"{nb} question{'s' if nb > 1 else ''} · {errs} erreur(s) volontaire(s) · "
                                       f"{avg:.1f} s en moyenne")
                lines = [f"Q{r['n']} — {short(r['question'], 70)}\n   → {r['reponse_donnee']}"
                         + (" (erreur volontaire)" if r["erreur_volontaire"] == "oui" else "")
                         + f"  ·  {r['temps_s']} s" for r in rows]
                self._set(self.expl, "\n\n".join(lines) + (f"\n\nCSV : {path}" if path else ""))
                self.acts.configure(text="")
                self._buttons(True)
                self.app.log(f"🎓 Enchaînement : {nb} questions ({reason})" + (f" · {path}" if path else ""))
            self.app.ui(fin)

        def go():
            self.app.runner = ChainRunner(self.app, self.zone, o, progress, done)
            self.app.runner.start()
        self.app.root.after(2000, go)

    def copy(self):
        if self.result:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(str(self.result.get("answer", "")))
            self.sub.configure(text="Réponse copiée ✓", text_color=C["sage_ink"])


# ======================= application =======================
class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.config = self.load_config()
        self.vision = Vision(self.config.get("tesseract_cmd"))
        self.ai = self.make_ai()
        self.scenario = {"name": "Nouveau scénario", "steps": []}
        self.file, self.dirty = None, False
        self.history = []
        self.sel = None
        self.rows, self.step_meta, self.commits = {}, {}, []
        self.advanced = False
        self.runner = self.recorder = None
        self.minibar = MiniBar(root, self.stop_all)
        self.solver = None

        init_fonts(root)
        self.build()
        self.render_steps()
        self.render_inspector()
        self.show_tab("Étape")
        self.root.after(100, self.poll)
        keyboard.Listener(on_press=self.hotkey, daemon=True).start()
        self.log("Bienvenue dans Zéphyr ✦ F8 arrête une exécution, F9 un enregistrement.")
        if not self.vision.ocr_available:
            self.log("Info : l'OCR (Tesseract) n'est pas installé, les clics sur texte ne marcheront pas.", "warn")
        if self.config.get("auto_update", True):
            self.root.after(2500, lambda: self.check_updates(silent=True))

    # ---------------- config ----------------
    def load_config(self):
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {"model": "claude-sonnet-5-5"}

    def save_config(self):
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(self.config, f, indent=2, ensure_ascii=False)

    @property
    def base_dir(self):
        return os.path.dirname(self.file) if self.file else SCEN_DIR

    # ---------------- threads -> UI ----------------
    def ui(self, fn):
        self.q.put(fn)

    def poll(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.root.after(80, self.poll)

    def log(self, msg, level=None):
        if level is None:
            level = "err" if msg.startswith(("❌", "💥")) else "ok" if msg.startswith("✅") else "info"

        def add():
            self.journal.configure(state="normal")
            self.journal.insert("end", msg + "\n")
            self.journal.see("end")
            self.journal.configure(state="disabled")
            col = {"err": C["rose"], "ok": C["sage_ink"], "warn": "#C08A2E"}.get(level, C["violet"])
            self.status_dot.configure(text_color=col)
            self.status_lbl.configure(text=short(msg, 120))
        self.ui(add)

    def hotkey(self, key):
        if key == keyboard.Key.f8 and self.runner and self.runner.is_alive():
            self.runner.stop()
        elif key == keyboard.Key.f9 and self.recorder and self.recorder.running:
            self.ui(self.stop_record)
        elif key == keyboard.Key.f7:
            self.ui(self.solve_start)

    def stop_all(self):
        if self.recorder and self.recorder.running:
            self.stop_record()
        elif self.runner and self.runner.is_alive():
            self.runner.stop()

    # ================= construction =================
    def build(self):
        r = self.root
        r.title(f"{APP_NAME} {__version__} — by Windy Project")
        r.geometry("1280x800")
        r.minsize(1040, 660)
        r.configure(fg_color=C["cream"])
        logo = find_logo()
        if logo:
            try:
                self._icon_photo = tk.PhotoImage(file=logo)
                r.iconphoto(True, self._icon_photo)
            except tk.TclError:
                pass

        r.grid_columnconfigure(0, minsize=70)
        r.grid_columnconfigure(1, weight=1)
        r.grid_columnconfigure(2, minsize=390)
        r.grid_rowconfigure(0, weight=1)

        # ---- barre latérale encre (navbar option C) ----
        side = ctk.CTkFrame(r, width=70, corner_radius=0, fg_color=C["ink"])
        side.grid(row=0, column=0, rowspan=2, sticky="ns")
        side.pack_propagate(False)
        if logo:
            img = Image.open(logo)
            ctk.CTkLabel(side, text="", image=ctk.CTkImage(img, img, size=(40, 40 * img.height // img.width))
                         ).pack(pady=(18, 22))
        else:
            ctk.CTkLabel(side, text="Z", width=42, height=42, corner_radius=12, fg_color=C["violet"],
                         text_color=C["cream"], font=F(22, "display")).pack(pady=(18, 22))

        def nav(icon, tip, cmd):
            b = ctk.CTkButton(side, text="", image=ICON(icon, "cream", 20), width=46, height=46, corner_radius=14,
                              fg_color="transparent", hover_color=C["ink_soft"], command=cmd)
            b.pack(pady=3)
            Tip(b, tip)
            return b
        nav("new", "Nouveau scénario", self.new)
        nav("open", "Ouvrir…", self.open)
        nav("save", "Enregistrer (Ctrl+S)", self.save)
        nav("save_as", "Enregistrer sous…", lambda: self.save(True))
        ctk.CTkFrame(side, height=1, width=34, fg_color=C["ink_soft"]).pack(pady=10)
        nav("undo", "Annuler (Ctrl+Z)", self.undo)
        ctk.CTkFrame(side, height=1, width=34, fg_color=C["ink_soft"]).pack(pady=10)
        nav("school", "Résoudre un exercice (F7)", self.solve_start)
        b = ctk.CTkButton(side, text="", image=ICON("settings", "cream", 20), width=46, height=46,
                          corner_radius=14, fg_color="transparent", hover_color=C["ink_soft"], command=self.settings)
        b.pack(side="bottom", pady=16)
        Tip(b, "Paramètres")

        # ---- zone centrale ----
        center = ctk.CTkFrame(r, fg_color="transparent")
        center.grid(row=0, column=1, sticky="nsew")
        center.grid_columnconfigure(0, weight=1)
        center.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(center, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=28, pady=(22, 8))
        head.grid_columnconfigure(0, weight=1)
        self.var_name = tk.StringVar(value=self.scenario["name"])
        name = ctk.CTkEntry(head, textvariable=self.var_name, font=F(26, "display"), fg_color=C["cream"],
                            border_width=0, text_color=C["ink"], height=42)
        name.grid(row=0, column=0, sticky="ew")
        name.bind("<FocusOut>", lambda _: self._rename())
        name.bind("<Return>", lambda _: (self._rename(), self.root.focus_set()))
        self.meta_lbl = label(head, "", 12, anchor="w")
        self.meta_lbl.grid(row=1, column=0, sticky="w", padx=6)
        btns = ctk.CTkFrame(head, fg_color="transparent")
        btns.grid(row=0, column=1, rowspan=2, sticky="e")
        self.btn_rec = secondary(btns, "Enregistrer une macro", "record", self.start_record, color="rose")
        self.btn_rec.pack(side="left", padx=6)
        self.btn_run = primary(btns, "Lancer", "play", self.run, width=120)
        self.btn_run.pack(side="left")

        self.list = ctk.CTkScrollableFrame(center, width=300, fg_color=C["cream"], scrollbar_button_color=C["lilas"],
                                           scrollbar_button_hover_color=C["violet"])
        self.list.grid(row=1, column=0, sticky="nsew", padx=12)

        # ---- panneau droit ----
        right = ctk.CTkFrame(r, width=390, corner_radius=0, fg_color=C["card"], border_width=0)
        right.grid(row=0, column=2, sticky="ns")
        right.pack_propagate(False)
        ctk.CTkFrame(right, width=1, fg_color=C["line"], corner_radius=0).pack(side="left", fill="y")
        inner = ctk.CTkFrame(right, fg_color="transparent")
        inner.pack(side="left", fill="both", expand=True)
        self.tabs = ctk.CTkSegmentedButton(
            inner, values=["Étape", "Assistant", "Exécution", "Journal"], command=self.show_tab,
            font=F(12, "bold"), height=34, corner_radius=10, fg_color=C["lilas_soft"],
            selected_color=C["violet"], selected_hover_color=C["violet_hover"], unselected_color=C["lilas_soft"],
            unselected_hover_color=C["lilas"], text_color=C["ink"], text_color_disabled=C["muted"])
        self.tabs.pack(fill="x", padx=16, pady=(22, 6))
        self.pages = {}
        for n in ("Étape", "Assistant", "Exécution", "Journal"):
            self.pages[n] = ctk.CTkFrame(inner, fg_color="transparent")
        self.insp = ctk.CTkScrollableFrame(self.pages["Étape"], fg_color="transparent",
                                           scrollbar_button_color=C["lilas"])
        self.insp.pack(fill="both", expand=True)
        self.build_assistant(self.pages["Assistant"])
        self.build_run(self.pages["Exécution"])
        self.journal = ctk.CTkTextbox(self.pages["Journal"], font=("Consolas", 12), fg_color=C["cream"],
                                      text_color=C["ink"], corner_radius=12, border_width=1,
                                      border_color=C["line"], wrap="word", state="disabled")
        self.journal.pack(fill="both", expand=True, padx=16, pady=(8, 16))

        # ---- barre d'état ----
        status = ctk.CTkFrame(r, height=34, corner_radius=0, fg_color=C["card"])
        status.grid(row=1, column=1, columnspan=2, sticky="ew")
        self.status_dot = ctk.CTkLabel(status, text="●", text_color=C["violet"], font=F(12))
        self.status_dot.pack(side="left", padx=(20, 6))
        self.status_lbl = label(status, "", 12, color="ink_soft", anchor="w")
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.status_lbl.bind("<Button-1>", lambda _: self.show_tab("Journal"))
        label(status, "F7 exercice · F8 stop · F9 fin d'enregistrement · coin haut-gauche = arrêt d'urgence",
              11).pack(side="right", padx=20)

        r.bind("<Control-z>", lambda e: None if self._typing(e) else self.undo())
        r.bind("<Control-s>", lambda _: self.save())
        r.bind("<F5>", lambda _: self.run())
        r.bind("<Delete>", lambda e: None if self._typing(e) else self.delete())

    def _typing(self, e):
        return isinstance(e.widget, (tk.Entry, tk.Text))

    def _rename(self):
        n = self.var_name.get().strip() or "Sans titre"
        if n != self.scenario.get("name"):
            self.scenario["name"] = n
            self.mark_dirty()

    def show_tab(self, name):
        self.tabs.set(name)
        for n, p in self.pages.items():
            p.pack_forget()
        self.pages[name].pack(fill="both", expand=True)
        if name == "Assistant":
            self.prompt.focus_set()

    def mark_dirty(self, dirty=True):
        self.dirty = dirty
        self.update_header()

    def update_header(self):
        self.var_name.set(self.scenario.get("name", ""))
        n = self.count_steps(self.scenario["steps"])
        where = os.path.basename(self.file) if self.file else "pas encore enregistré"
        self.meta_lbl.configure(text=f"{n} étape{'s' if n > 1 else ''} · {where}" + (" · modifié" if self.dirty else ""))

    def count_steps(self, steps):
        return sum(1 + sum(self.count_steps(s.get(k, [])) for k in ("steps", "then", "else")
                           if isinstance(s.get(k), list)) for s in steps)

    # ================= liste des étapes =================
    def get_list(self, path):
        obj = self.scenario
        for p in path:
            obj = obj[p]
        return obj

    def selected_step(self):
        m = self.sel
        if m and m[0] == "step":
            try:
                return self.get_list(m[1])[m[2]]
            except (IndexError, KeyError, TypeError):
                return None
        return None

    def render_steps(self):
        for w in self.list.winfo_children():
            w.destroy()
        self.rows, self.step_meta = {}, {}
        self.update_header()
        if not self.scenario["steps"]:
            self.sel = None
            self.render_empty()
            return
        if self.sel and self.sel[0] == "step" and self.selected_step() is None:
            self.sel = None
        self._render(("steps",), 0, "")
        add = ctk.CTkButton(self.list, text="Ajouter une étape", image=ICON("plus", "violet"), compound="left",
                            fg_color="transparent", hover_color=C["lilas_soft"], text_color=C["violet"],
                            border_width=1, border_color=C["lilas"], corner_radius=14, height=46,
                            font=F(13, "bold"), command=self.open_palette)
        add.pack(fill="x", padx=16, pady=(10, 24))
        self.restyle()

    def _render(self, path, depth, prefix):
        for i, st in enumerate(self.get_list(path)):
            num = f"{prefix}{i + 1}"
            meta = ("step", path, i)
            self.step_meta[id(st)] = meta
            self._row(st, meta, depth, num)
            for key, lbl in CHILDREN.get(st.get("type"), ()):
                if not isinstance(st.get(key), list):
                    st[key] = []
                g = ("group", path + (i, key), None)
                self._group(lbl, key, g, depth + 1, not st[key])
                self._render(path + (i, key), depth + 1, num + ".")

    def _row(self, st, meta, depth, num):
        row = ctk.CTkFrame(self.list, fg_color=C["card"], corner_radius=14, border_width=1, border_color=C["line"])
        row.pack(fill="x", padx=(16 + 30 * depth, 16), pady=4)
        row.grid_columnconfigure(2, weight=1)
        n = label(row, num, 11, "bold", width=30)
        n.grid(row=0, column=0, rowspan=2, padx=(10, 0))
        icon = META.get(st.get("type"), ("info", ""))[0]
        ic = ctk.CTkLabel(row, text="", image=ICON(icon, "violet", 19), width=38, height=38, corner_radius=11,
                          fg_color=C["lilas_soft"])
        ic.grid(row=0, column=1, rowspan=2, padx=(4, 12), pady=10)
        t = ctk.CTkLabel(row, text=title(st), font=F(14, "bold"), text_color=C["ink"], anchor="w")
        t.grid(row=0, column=2, sticky="sw", pady=(10, 0))
        d = label(row, detail(st), 12, anchor="w")
        d.grid(row=1, column=2, sticky="nw", pady=(0, 10))
        for w in (row, n, ic, t, d):
            w.bind("<Button-1>", lambda _e, m=meta: self.select(m))
        self.rows[meta] = row

    def _group(self, lbl, key, meta, depth, empty):
        g = ctk.CTkFrame(self.list, fg_color="transparent")
        g.pack(fill="x", padx=(16 + 30 * depth, 16), pady=(4, 0))
        bg, fg = GROUP_COLORS.get(key, ("lilas_soft", "violet"))
        pill = ctk.CTkLabel(g, text=f"  {lbl}  ", font=F(11, "bold"), fg_color=C[bg], text_color=C[fg],
                            corner_radius=8, height=24)
        pill.pack(side="left")
        pill.bind("<Button-1>", lambda _e: self.select(meta))
        ctk.CTkButton(g, text="ajouter ici", image=ICON("plus", "muted", 14), compound="left", width=10,
                      height=24, fg_color="transparent", hover_color=C["lilas_soft"], text_color=C["muted"],
                      font=F(12), corner_radius=8,
                      command=lambda: (self.select(meta), self.open_palette())).pack(side="left", padx=6)
        if empty:
            label(g, "vide", 12).pack(side="left", padx=4)
        self.rows[meta] = pill

    def restyle(self):
        for meta, w in self.rows.items():
            on = meta == self.sel
            if meta[0] == "step":
                w.configure(fg_color=C["lilas_soft"] if on else C["card"],
                            border_color=C["violet"] if on else C["line"], border_width=2 if on else 1)
                if getattr(w, "_actions", None):
                    w._actions.destroy()
                    w._actions = None
                if on:
                    a = ctk.CTkFrame(w, fg_color="transparent")
                    a.grid(row=0, column=3, rowspan=2, padx=8)
                    ghost(a, "up", lambda: self.move(-1), "Monter").pack(side="left")
                    ghost(a, "down", lambda: self.move(1), "Descendre").pack(side="left")
                    ghost(a, "copy", self.duplicate, "Dupliquer").pack(side="left")
                    ghost(a, "trash", self.delete, "Supprimer (Suppr)", color="rose", hover=C["rose_soft"]
                          ).pack(side="left")
                    w._actions = a
            else:
                key = meta[1][-1]
                bg, fg = GROUP_COLORS.get(key, ("lilas_soft", "violet"))
                w.configure(fg_color=C["violet"] if on else C[bg], text_color=C["cream"] if on else C[fg])

    def select(self, meta, inspector=True, scroll=False):
        self.commit_inspector()
        self.sel = meta
        self.advanced = False
        self.restyle()
        if inspector:
            self.render_inspector()
            if meta and meta[0] == "step":
                self.show_tab("Étape")
        if scroll and meta in self.rows:
            self.scroll_to(self.rows[meta])

    def scroll_to(self, w):
        try:
            canvas = self.list._parent_canvas
            self.root.update_idletasks()
            total = max(1, self.list.winfo_height())
            y = w.winfo_y()
            canvas.yview_moveto(max(0, (y - 80) / total))
        except Exception:
            pass

    def render_empty(self):
        box = ctk.CTkFrame(self.list, fg_color="transparent")
        box.pack(fill="both", expand=True, pady=(50, 20))
        ctk.CTkLabel(box, text="", image=ICON("sparkles", "violet", 30), width=72, height=72, corner_radius=22,
                     fg_color=C["lilas_soft"]).pack()
        label(box, "Que veux-tu automatiser ?", 24, "display", "ink").pack(pady=(16, 4))
        label(box, "Choisis ta façon de commencer — tu pourras toujours mélanger les trois.", 13).pack()
        cards = ctk.CTkFrame(box, fg_color="transparent")
        cards.pack(pady=26)
        for icon, ttl, txt, cmd in (
            ("message", "Décris-la", "Écris ou dicte ta tâche en français, l'IA crée les étapes.",
             lambda: self.show_tab("Assistant")),
            ("record", "Montre-la une fois", "Fais la tâche normalement, Zéphyr l'enregistre et la rejoue.",
             self.start_record),
            ("list", "Construis-la", "Ajoute les étapes une à une : clics, textes, conditions, boucles.",
             self.open_palette),
        ):
            c = ctk.CTkFrame(cards, fg_color=C["card"], corner_radius=18, border_width=1, border_color=C["line"],
                             width=230, height=190)
            c.pack(side="left", padx=8)
            c.pack_propagate(False)
            a = ctk.CTkLabel(c, text="", image=ICON(icon, "rose" if icon == "record" else "violet", 22), width=46,
                             height=46, corner_radius=14,
                             fg_color=C["rose_soft"] if icon == "record" else C["lilas_soft"])
            a.pack(anchor="w", padx=18, pady=(20, 10))
            b = label(c, ttl, 17, "display", "ink", anchor="w")
            b.pack(fill="x", padx=18)
            d = label(c, txt, 12, anchor="w", justify="left", wraplength=190)
            d.pack(fill="x", padx=18, pady=(4, 0))
            for w in (c, a, b, d):
                w.bind("<Button-1>", lambda _e, f=cmd: f())
        link = ctk.CTkButton(box, text="ou ouvrir un exemple", image=ICON("open", "violet", 16), compound="left",
                             fg_color="transparent", hover_color=C["lilas_soft"], text_color=C["violet"],
                             font=F(13), command=self.open, width=10)
        link.pack()

    # ================= modifications =================
    def push(self):
        self.history.append(copy.deepcopy(self.scenario))
        self.history = self.history[-60:]
        self.mark_dirty()

    def undo(self):
        self.commits = []
        if self.history:
            self.scenario = self.history.pop()
            self.sel = None
            self.render_steps()
            self.render_inspector()
            self.log("↶ Modification annulée")

    def insert_steps(self, steps):
        m = self.sel
        if m and m[0] == "group":
            path, idx = m[1], len(self.get_list(m[1]))
        elif m and m[0] == "step" and self.selected_step() is not None:
            path, idx = m[1], m[2] + 1
        else:
            path, idx = ("steps",), len(self.scenario["steps"])
        lst = self.get_list(path)
        lst[idx:idx] = steps
        self.sel = ("step", path, idx + len(steps) - 1)
        self.render_steps()
        self.select(self.sel, scroll=True)

    def add_step(self, t):
        self.commit_inspector()
        self.push()
        self.insert_steps([copy.deepcopy(TEMPLATES[t])])

    def delete(self):
        m = self.sel
        if m and m[0] == "step" and self.selected_step() is not None:
            self.commits = []
            self.push()
            del self.get_list(m[1])[m[2]]
            n = len(self.get_list(m[1]))
            self.sel = ("step", m[1], min(m[2], n - 1)) if n else None
            self.render_steps()
            self.render_inspector()

    def move(self, d):
        m = self.sel
        if not m or m[0] != "step":
            return
        self.commit_inspector()
        lst, i = self.get_list(m[1]), m[2]
        j = i + d
        if 0 <= j < len(lst):
            self.push()
            lst[i], lst[j] = lst[j], lst[i]
            self.sel = ("step", m[1], j)
            self.render_steps()

    def duplicate(self):
        st = self.selected_step()
        if st is not None:
            self.commit_inspector()
            self.push()
            self.insert_steps([copy.deepcopy(st)])

    # ================= palette d'ajout =================
    def open_palette(self):
        self.commit_inspector()
        w = ctk.CTkToplevel(self.root, fg_color=C["cream"])
        w.title("Ajouter une étape")
        w.transient(self.root)
        w.geometry(f"720x590+{self.root.winfo_rootx() + 220}+{self.root.winfo_rooty() + 70}")
        w.resizable(False, False)
        label(w, "Ajouter une étape", 22, "display", "ink", anchor="w").pack(fill="x", padx=26, pady=(22, 0))
        m = self.sel
        if m and m[0] == "group":
            where = f"Elle ira dans le bloc « {dict(sum(CHILDREN.values(), ())).get(m[1][-1], '')} »."
        elif m and m[0] == "step":
            where = "Elle sera placée juste après l'étape sélectionnée."
        else:
            where = "Elle sera placée à la fin du scénario."
        label(w, where, 12, anchor="w").pack(fill="x", padx=26, pady=(2, 8))
        body = ctk.CTkScrollableFrame(w, fg_color="transparent", scrollbar_button_color=C["lilas"])
        body.pack(fill="both", expand=True, padx=12, pady=(0, 16))

        def pick(t):
            w.destroy()
            self.add_step(t)
        for cat, items in PALETTE:
            label(body, cat.upper(), 11, "bold", anchor="w").pack(fill="x", padx=14, pady=(12, 4))
            grid = ctk.CTkFrame(body, fg_color="transparent")
            grid.pack(fill="x", padx=8)
            for k, (t, ttl, hint) in enumerate(items):
                tile = ctk.CTkFrame(grid, fg_color=C["card"], corner_radius=12, border_width=1,
                                    border_color=C["line"], height=60)
                tile.grid(row=k // 2, column=k % 2, sticky="ew", padx=5, pady=4)
                tile.grid_propagate(False)
                tile.grid_columnconfigure(1, weight=1)
                ic = ctk.CTkLabel(tile, text="", image=ICON(META[t][0], "violet", 19), width=36, height=36,
                                  corner_radius=10, fg_color=C["lilas_soft"])
                ic.grid(row=0, column=0, rowspan=2, padx=(12, 10), pady=12)
                a = label(tile, ttl, 13, "bold", "ink", anchor="w")
                a.grid(row=0, column=1, sticky="sw", pady=(10, 0))
                b = label(tile, hint, 11, anchor="w")
                b.grid(row=1, column=1, sticky="nw", pady=(0, 10))
                for wdg in (tile, ic, a, b):
                    wdg.bind("<Button-1>", lambda _e, tt=t: pick(tt))
                    wdg.bind("<Enter>", lambda _e, tl=tile: tl.configure(fg_color=C["lilas_soft"],
                                                                         border_color=C["lilas"]))
                    wdg.bind("<Leave>", lambda _e, tl=tile: tl.configure(fg_color=C["card"],
                                                                         border_color=C["line"]))
            grid.grid_columnconfigure((0, 1), weight=1, uniform="c")
        w.bind("<Escape>", lambda _: w.destroy())
        w.after(80, lambda: (w.lift(), w.focus_force()))

    # ================= inspecteur =================
    def commit_inspector(self):
        fns, self.commits = self.commits, []
        changed = False
        for fn in fns:
            try:
                changed |= bool(fn(False))
            except tk.TclError:
                pass
        if changed:
            self.render_steps()
        return changed

    def set_field(self, st, key, value, rerender=True):
        if st.get(key) == value or (value is None and key not in st):
            return False
        self.push()
        if value is None:
            st.pop(key, None)
        else:
            st[key] = value
        if rerender:
            self.render_steps()
        return True

    def render_inspector(self):
        self.commits = []
        for w in self.insp.winfo_children():
            w.destroy()
        st = self.selected_step()
        p = self.insp
        if st is None:
            box = ctk.CTkFrame(p, fg_color="transparent")
            box.pack(fill="x", pady=60)
            ctk.CTkLabel(box, text="", image=ICON("click", "violet", 26), width=60, height=60, corner_radius=18,
                         fg_color=C["lilas_soft"]).pack()
            if self.sel and self.sel[0] == "group":
                label(box, "Bloc sélectionné", 18, "display", "ink").pack(pady=(14, 4))
                label(box, "Les étapes ajoutées iront dans ce bloc.", 12).pack()
                primary(box, "Ajouter une étape ici", "plus", self.open_palette).pack(pady=16)
            else:
                label(box, "Aucune étape sélectionnée", 18, "display", "ink").pack(pady=(14, 4))
                label(box, "Clique sur une étape pour la régler.", 12).pack()
            return

        t = st.get("type")
        head = ctk.CTkFrame(p, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(head, text="", image=ICON(META.get(t, ("info",))[0], "violet", 22), width=46, height=46,
                     corner_radius=14, fg_color=C["lilas_soft"]).pack(side="left")
        txt = ctk.CTkFrame(head, fg_color="transparent")
        txt.pack(side="left", fill="x", expand=True, padx=12)
        label(txt, META.get(t, ("", "Étape"))[1].upper(), 11, "bold", anchor="w").pack(fill="x")
        label(txt, title(st), 16, "display", "ink", anchor="w", justify="left", wraplength=230).pack(fill="x")

        if self.advanced:
            self._json_editor(p, st)
        else:
            self._form(p, st, t)

        foot = ctk.CTkFrame(p, fg_color="transparent")
        foot.pack(fill="x", padx=16, pady=(18, 10))
        ctk.CTkButton(foot, text="Formulaire" if self.advanced else "Mode avancé (JSON)",
                      image=ICON("list" if self.advanced else "code", "muted", 16), compound="left",
                      fg_color="transparent", hover_color=C["lilas_soft"], text_color=C["muted"], font=F(12),
                      width=10, command=self._toggle_adv).pack(side="left")
        ghost(foot, "trash", self.delete, "Supprimer", color="rose", hover=C["rose_soft"]).pack(side="right")
        ghost(foot, "copy", self.duplicate, "Dupliquer").pack(side="right")

    def _toggle_adv(self):
        self.commit_inspector()
        self.advanced = not self.advanced
        self.render_inspector()

    def _json_editor(self, p, st):
        section(p, "JSON de l'étape")
        box = ctk.CTkTextbox(p, height=300, font=("Consolas", 12), fg_color=C["cream"], text_color=C["ink"],
                             border_width=1, border_color=C["lilas"], corner_radius=12)
        box.pack(fill="x", padx=16)
        box.insert("1.0", json.dumps(st, ensure_ascii=False, indent=2))

        def apply():
            try:
                data = json.loads(box.get("1.0", "end"))
                assert isinstance(data, dict) and "type" in data, "il faut un objet avec un champ \"type\""
            except Exception as e:
                messagebox.showerror("JSON invalide", str(e))
                return
            m = self.sel
            self.push()
            self.get_list(m[1])[m[2]] = data
            self.render_steps()
            self.render_inspector()
        primary(p, "Appliquer", "check", apply, height=36).pack(anchor="e", padx=16, pady=8)

    # ---- champs ----
    def _field_box(self, p, text, hint=None):
        f = ctk.CTkFrame(p, fg_color="transparent")
        f.pack(fill="x", padx=18, pady=(8, 0))
        label(f, text, 12, "bold", "ink_soft", anchor="w").pack(fill="x")
        if hint:
            label(f, hint, 11, anchor="w", justify="left", wraplength=320).pack(fill="x")
        return f

    def _bind_commit(self, widget, fn):
        self.commits.append(fn)
        widget.bind("<Return>", lambda _e: fn(True), add="+")
        widget.bind("<FocusOut>", lambda _e: self.root.after_idle(lambda: self._safe(fn)), add="+")

    def _safe(self, fn):
        try:
            if fn in self.commits:
                fn(True)
        except tk.TclError:
            pass

    @staticmethod
    def _num(v):
        v = str(v).strip().replace(",", ".")
        if v == "":
            return None
        try:
            f = float(v)
            return int(f) if f.is_integer() else f
        except ValueError:
            return "invalid"

    def f_text(self, p, st, key, text, hint=None, default=""):
        f = self._field_box(p, text, hint)
        e = entry(f, st.get(key, default))
        e.pack(fill="x", pady=(4, 0))

        def commit(re=True):
            v = e.get()
            if key not in st and v == default:
                return False
            return self.set_field(st, key, v, re)
        self._bind_commit(e, commit)
        return e

    def f_num(self, p, st, key, text, hint=None, default=None):
        f = self._field_box(p, text, hint)
        e = entry(f, st.get(key, default), width=120)
        e.pack(anchor="w", pady=(4, 0))

        def commit(re=True):
            v = self._num(e.get())
            if v == "invalid":
                e.configure(border_color=C["rose"])
                return False
            e.configure(border_color=C["lilas"])
            if key not in st and v == default:
                return False
            return self.set_field(st, key, v, re)
        self._bind_commit(e, commit)

    def f_bool(self, p, st, key, text, value_on=True):
        var = tk.BooleanVar(value=bool(st.get(key)))
        f = ctk.CTkFrame(p, fg_color="transparent")
        f.pack(fill="x", padx=18, pady=(10, 0))
        switch(f, text, var, lambda: self.set_field(st, key, value_on if var.get() else None)).pack(anchor="w")

    def f_pos(self, p, st, kx, ky, text, hint=None):
        f = self._field_box(p, text, hint)
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.pack(fill="x", pady=(4, 0))
        ex, ey = entry(row, st.get(kx), width=68, placeholder_text="X"), entry(row, st.get(ky), width=68,
                                                                              placeholder_text="Y")
        label(row, "X", 12).pack(side="left", padx=(0, 4))
        ex.pack(side="left")
        label(row, "Y", 12).pack(side="left", padx=(10, 4))
        ey.pack(side="left")

        def commit(re=True):
            a, b = self._num(ex.get()), self._num(ey.get())
            if "invalid" in (a, b):
                return False
            c1 = self.set_field(st, kx, a, False)
            c2 = self.set_field(st, ky, b, False)
            if (c1 or c2) and re:
                self.render_steps()
            return c1 or c2
        self._bind_commit(ex, commit)
        self._bind_commit(ey, commit)
        secondary(row, "Viser", "target", lambda: self.capture_pos(st, kx, ky), height=36, width=96
                  ).pack(side="left", padx=(10, 0))

    def f_image(self, p, st, key, text, cond=None):
        holder = cond if cond is not None else st
        f = self._field_box(p, text, "Encadre à l'écran l'élément à reconnaître.")
        rel = holder.get(key) or ""
        path = os.path.join(self.base_dir, rel) if rel else ""
        if path and os.path.exists(path):
            img = Image.open(path)
            w, h = img.size
            s = min(1.0, 300 / w, 90 / h)
            prev = ctk.CTkFrame(f, fg_color=C["cream"], corner_radius=12, border_width=1, border_color=C["line"])
            prev.pack(fill="x", pady=(6, 0))
            ctk.CTkLabel(prev, text="", image=ctk.CTkImage(img, img, size=(max(1, int(w * s)), max(1, int(h * s))))
                         ).pack(pady=10)
        elif rel:
            label(f, f"⚠ {rel} introuvable", 12, color="rose", anchor="w").pack(fill="x")
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.pack(fill="x", pady=(6, 0))
        primary(row, "Capturer à l'écran", "crop", lambda: self.capture_image(holder, key), height=36
                ).pack(side="left")
        if rel:
            label(row, os.path.basename(rel), 11).pack(side="left", padx=10)

    def f_button(self, p, st):
        f = self._field_box(p, "Bouton de la souris")
        names = {"left": "Gauche", "right": "Droit", "middle": "Milieu"}
        rev = {v: k for k, v in names.items()}
        seg = ctk.CTkSegmentedButton(f, values=list(names.values()), font=F(12), height=32,
                                     selected_color=C["violet"], selected_hover_color=C["violet_hover"],
                                     unselected_color=C["lilas_soft"], unselected_hover_color=C["lilas"],
                                     fg_color=C["lilas_soft"], text_color=C["ink"],
                                     command=lambda v: self.set_field(st, "button", None if v == "Gauche" else rev[v]))
        seg.set(names.get(st.get("button", "left"), "Gauche"))
        seg.pack(anchor="w", pady=(4, 0))
        var = tk.BooleanVar(value=int(st.get("clicks", 1)) == 2)
        switch(p, "Double-clic", var, lambda: self.set_field(st, "clicks", 2 if var.get() else None)
               ).pack(anchor="w", padx=18, pady=(10, 0))

    def f_conf(self, p, st):
        f = self._field_box(p, "Ressemblance minimale",
                            "Plus bas = plus tolérant, mais risque de cliquer au mauvais endroit.")
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.pack(fill="x", pady=(4, 0))
        val = label(row, f"{int(float(st.get('confidence', 0.8)) * 100)} %", 12, "bold", "violet", width=48)
        sl = ctk.CTkSlider(row, from_=0.5, to=1.0, number_of_steps=50, button_color=C["violet"],
                           button_hover_color=C["violet_hover"], progress_color=C["lilas"], fg_color=C["line"],
                           command=lambda v: val.configure(text=f"{int(v * 100)} %"))
        sl.set(float(st.get("confidence", 0.8)))
        sl.pack(side="left", fill="x", expand=True)
        val.pack(side="left", padx=6)
        sl.bind("<ButtonRelease-1>", lambda _e: self.set_field(st, "confidence", round(sl.get(), 2)), add="+")

    def f_cond(self, p, st, key="condition", text="Condition"):
        c = st.get(key) or {}
        neg = False
        if isinstance(c, dict) and "not" in c and isinstance(c["not"], dict):
            inner, neg = c["not"], True
        else:
            inner = c
        kinds = [("text_visible", "Un texte est visible"), ("image_visible", "Une image est visible"),
                 ("ai_check", "L'IA répond oui à…")]
        found = next((k for k, _ in kinds if isinstance(inner, dict) and k in inner and len(inner) <= 2), None)
        f = self._field_box(p, text)
        if not found:
            label(f, "Condition avancée (ET / OU) : modifie-la en mode JSON.", 12, color="rose", anchor="w",
                  wraplength=320, justify="left").pack(fill="x", pady=4)
            label(f, cond_desc(c), 12, "bold", "ink", anchor="w", wraplength=320, justify="left").pack(fill="x")
            return
        labels = dict(kinds)
        rev = {v: k for k, v in kinds}
        var = tk.StringVar(value=labels[found])

        def write(kind, value, negate):
            new = {kind: value}
            if kind == "image_visible" and "confidence" in inner:
                new["confidence"] = inner["confidence"]
            if negate:
                new = {"not": new}
            return self.set_field(st, key, new, True)

        def change_kind(v):
            k = rev[v]
            write(k, "" if k != "text_visible" else (inner.get(found) if found == "text_visible" else "Texte"), neg)
            self.render_inspector()
        ctk.CTkOptionMenu(f, values=[lbl for _, lbl in kinds], variable=var, command=change_kind, font=F(13),
                          dropdown_font=F(13), fg_color=C["lilas_soft"], button_color=C["lilas"],
                          button_hover_color=C["violet"], text_color=C["ink"], dropdown_fg_color=C["card"],
                          dropdown_text_color=C["ink"], dropdown_hover_color=C["lilas_soft"], corner_radius=10,
                          height=34).pack(fill="x", pady=(4, 0))
        if found == "image_visible":
            self.f_image(p, st, "image_visible", "Image", cond=inner)
        else:
            e = entry(f, inner.get(found, ""),
                      placeholder_text="ex : Erreur" if found == "text_visible" else "ex : une popup est ouverte ?")
            e.pack(fill="x", pady=(6, 0))

            def commit(re=True):
                if e.get() == inner.get(found):
                    return False
                return write(found, e.get(), neg)
            self._bind_commit(e, commit)
        nvar = tk.BooleanVar(value=neg)
        switch(p, "Inverser (quand ce n'est pas le cas)", nvar,
               lambda: write(found, inner.get(found, ""), nvar.get())).pack(anchor="w", padx=18, pady=(10, 0))

    def _form(self, p, st, t):
        section(p, "Réglages")
        if t == "click":
            self.f_pos(p, st, "x", "y", "Position à l'écran", "« Viser » : place ta souris, capture en 3 s.")
        elif t == "click_image":
            self.f_image(p, st, "image", "Image à trouver")
            self.f_conf(p, st)
            self.f_num(p, st, "timeout", "Chercher pendant (secondes)", default=10)
        elif t == "click_text":
            self.f_text(p, st, "text", "Texte à trouver", "Tolérant aux majuscules et aux accents.")
            self.f_num(p, st, "timeout", "Chercher pendant (secondes)", default=10)
        elif t == "click_ai":
            self.f_text(p, st, "target", "Décris l'élément", "ex : le bouton bleu « Envoyer » en bas à droite")
        elif t == "type":
            self.f_text(p, st, "text", "Texte à écrire", "Variables : {i} (tour de boucle), {passage}…")
            self.f_bool(p, st, "enter", "Appuyer sur Entrée ensuite")
        elif t == "key":
            self.f_text(p, st, "keys", "Touche ou raccourci", "ex : enter · ctrl+s · alt+tab · win+r · f5")
            self.f_num(p, st, "times", "Nombre d'appuis", default=1)
        elif t == "wait":
            self.f_num(p, st, "seconds", "Durée (secondes)", default=1)
        elif t == "wait_for":
            self.f_cond(p, st, text="Attendre que")
            self.f_num(p, st, "timeout", "Abandonner après (secondes)", default=30)
        elif t == "if":
            self.f_cond(p, st, text="Si")
            label(p, "Les étapes ALORS / SINON se gèrent dans la liste.", 11, anchor="w").pack(fill="x", padx=18,
                                                                                              pady=(8, 0))
        elif t == "loop":
            self.f_num(p, st, "count", "Nombre de répétitions", default=5)
            self.f_text(p, st, "var", "Nom du compteur", "Utilisable dans les textes : {i}", default="i")
        elif t == "repeat_until":
            self.f_cond(p, st, text="Répéter jusqu'à ce que")
            self.f_num(p, st, "max", "Tours maximum (sécurité)", default=100)
        elif t == "scroll":
            self.f_num(p, st, "amount", "Crans", "Négatif = vers le bas, positif = vers le haut.", default=-3)
        elif t == "move":
            self.f_pos(p, st, "x", "y", "Position")
        elif t == "drag":
            self.f_pos(p, st, "x", "y", "Départ")
            self.f_pos(p, st, "to_x", "to_y", "Arrivée")
        elif t == "run":
            self.f_text(p, st, "command", "Programme, fichier ou URL", "ex : notepad.exe · https://…")
            self.f_num(p, st, "wait", "Attendre ensuite (secondes)", default=1)
        elif t == "set":
            self.f_text(p, st, "var", "Nom de la variable")
            self.f_text(p, st, "value", "Valeur")
        elif t == "screenshot":
            self.f_text(p, st, "file", "Fichier", "Relatif au dossier du scénario.")
        elif t == "log":
            self.f_text(p, st, "message", "Message")
        if t in CLICKS:
            section(p, "Clic")
            self.f_button(p, st)
        if t in ("click_image", "click_text"):
            self.f_pos(p, st, "x", "y", "Position de secours", "Utilisée si l'élément n'est pas trouvé.")
        section(p, "Si ça échoue")
        self.f_num(p, st, "retries", "Nouveaux essais", default=0)
        self.f_bool(p, st, "optional", "Continuer même si elle échoue")

    # ================= captures =================
    def capture_pos(self, st, kx="x", ky="y"):
        self.commit_inspector()
        self.root.iconify()
        self.log("📍 Place ta souris sur la cible… capture dans 3 secondes")

        def grab():
            x, y = pyautogui.position()
            self.root.deiconify()
            self.push()
            st[kx], st[ky] = x, y
            self.log(f"📍 Position ({x}, {y}) enregistrée")
            self.render_steps()
            self.render_inspector()
        self.root.after(3000, grab)

    def capture_image(self, holder=None, key="image"):
        self.commit_inspector()

        def done(shot, box):
            if not box:
                return
            x1, y1, x2, y2 = box
            d = os.path.join(self.base_dir, "img")
            os.makedirs(d, exist_ok=True)
            n = len(os.listdir(d)) + 1
            while os.path.exists(os.path.join(d, f"capture_{n}.png")):
                n += 1
            rel = f"img/capture_{n}.png"
            shot.crop(box).save(os.path.join(self.base_dir, rel))
            self.push()
            if holder is not None:
                holder[key] = rel
                if holder.get("type") == "click_image" and holder.get("x") is None:
                    holder["x"], holder["y"] = (x1 + x2) // 2, (y1 + y2) // 2
                self.render_steps()
                self.render_inspector()
            else:
                self.insert_steps([{"type": "click_image", "image": rel, "confidence": 0.8, "timeout": 10,
                                    "x": (x1 + x2) // 2, "y": (y1 + y2) // 2}])
            self.log(f"✂ Image enregistrée : {rel}")
        self.select_region(done, "Encadre l'élément à reconnaître")

    def select_region(self, on_done, prompt, restore=True):
        """Assombrit l'écran, laisse encadrer une zone, puis appelle on_done(capture, (x1, y1, x2, y2) | None)."""
        was_visible = self.root.state() == "normal"
        self.root.withdraw()
        self.root.after(350, lambda: self._overlay(on_done, prompt, restore and was_visible))

    def _overlay(self, on_done, prompt, restore):
        from PIL import ImageEnhance, ImageTk
        shot = pyautogui.screenshot()
        top = tk.Toplevel(self.root)
        top.attributes("-fullscreen", True)
        top.attributes("-topmost", True)
        photo = ImageTk.PhotoImage(ImageEnhance.Brightness(shot).enhance(0.55))
        c = tk.Canvas(top, cursor="cross", highlightthickness=0, bg=C["ink"])
        c.pack(fill="both", expand=True)
        c.create_image(0, 0, image=photo, anchor="nw")
        c.photo = photo
        c.create_rectangle(shot.width // 2 - 280, 18, shot.width // 2 + 280, 60, fill=C["ink"], outline="")
        c.create_text(shot.width // 2, 39, text=f"{prompt}  ·  Échap pour annuler",
                      fill=C["cream"], font=(FAM.get("bold", "Segoe UI"), 14))
        state = {}

        def press(e):
            state["x0"], state["y0"] = e.x, e.y
            state["rect"] = c.create_rectangle(e.x, e.y, e.x, e.y, outline=C["lilas"], width=2)

        def drag(e):
            if "rect" in state:
                c.coords(state["rect"], state["x0"], state["y0"], e.x, e.y)

        def close(box=None):
            top.destroy()
            if restore:
                self.root.deiconify()
            on_done(shot, box)

        def release(e):
            x1, x2 = sorted((state.get("x0", e.x), e.x))
            y1, y2 = sorted((state.get("y0", e.y), e.y))
            close((x1, y1, x2, y2) if x2 - x1 >= 5 and y2 - y1 >= 5 else None)

        c.bind("<ButtonPress-1>", press)
        c.bind("<B1-Motion>", drag)
        c.bind("<ButtonRelease-1>", release)
        top.bind("<Escape>", lambda _: close())
        top.focus_force()

    # ================= résolution d'exercice (F7) =================
    def solve_start(self):
        if (self.runner and self.runner.is_alive()) or (self.recorder and self.recorder.running):
            return
        if not self.ai.available:
            self.show_tab("Assistant")
            self.bubble("zephyr", "Pour résoudre un exercice, il me faut une clé IA (Gemini gratuite ou Claude).",
                        ("Ouvrir les paramètres", "settings", self.settings))
            self.root.deiconify()
            return
        if self.solver and self.solver.win:
            self.solver.win.withdraw()

        def done(shot, box):
            if not box:
                if self.solver and self.solver.win:
                    self.solver.win.deiconify()
                return
            self.solver_open().solve(shot.crop(box), box)
        self.select_region(done, "Encadre l'exercice à résoudre", restore=False)

    def solver_open(self):
        if not self.solver:
            self.solver = SolvePanel(self)
        return self.solver

    # ================= fichiers =================    # ================= fichiers =================
    def confirm_discard(self):
        if not self.dirty or not self.scenario["steps"]:
            return True
        r = messagebox.askyesnocancel(APP_NAME, "Enregistrer les modifications du scénario actuel ?")
        if r is None:
            return False
        if r:
            return self.save()
        return True

    def new(self):
        if not self.confirm_discard():
            return
        self.scenario, self.file, self.sel, self.history = {"name": "Nouveau scénario", "steps": []}, None, None, []
        self.mark_dirty(False)
        self.render_steps()
        self.render_inspector()

    def open(self):
        if not self.confirm_discard():
            return
        p = filedialog.askopenfilename(initialdir=SCEN_DIR, filetypes=[("Scénario Zéphyr", "*.json")])
        if not p:
            return
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            data.setdefault("steps", [])
            data.setdefault("name", os.path.splitext(os.path.basename(p))[0])
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Fichier illisible : {e}")
            return
        self.scenario, self.file, self.sel, self.history = data, p, None, []
        self.mark_dirty(False)
        self.render_steps()
        self.render_inspector()
        self.log(f"📂 {os.path.basename(p)} ouvert")

    def save(self, ask=False):
        self.commit_inspector()
        self._rename()
        p = self.file
        if ask or not p:
            safe = "".join(ch for ch in self.scenario["name"] if ch.isalnum() or ch in " -_").strip() or "scenario"
            p = filedialog.asksaveasfilename(initialdir=SCEN_DIR, initialfile=safe + ".json",
                                             defaultextension=".json", filetypes=[("Scénario Zéphyr", "*.json")])
            if not p:
                return False
        old_dir, new_dir = self.base_dir, os.path.dirname(p)
        if os.path.abspath(old_dir) != os.path.abspath(new_dir):
            for rel in image_refs(self.scenario["steps"]):
                src, dst = os.path.join(old_dir, rel), os.path.join(new_dir, rel)
                if os.path.exists(src) and not os.path.exists(dst):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(self.scenario, f, indent=2, ensure_ascii=False)
        self.file = p
        self.mark_dirty(False)
        self.log(f"💾 Enregistré : {os.path.basename(p)}")
        return True

    # ================= macro =================
    def start_record(self):
        if self.recorder and self.recorder.running:
            return self.stop_record()
        if self.runner and self.runner.is_alive():
            return
        self.commit_inspector()
        self.root.iconify()
        self.minibar.show("Départ dans 2 secondes…", "record")

        def begin():
            self.recorder = Recorder(self.base_dir, capture_images=self.var_rec_img.get())
            self.recorder.start()
            self.minibar.set("Fais ta tâche normalement — F9 pour terminer")
            self.log("⏺ Enregistrement en cours…")
        self.root.after(2000, begin)

    def stop_record(self):
        if not self.recorder:
            self.minibar.hide()
            self.root.deiconify()
            return
        steps = self.recorder.stop()
        bbox = self.minibar.bbox
        self.minibar.hide()
        self.recorder = None
        # retirer le clic sur le bouton Stop de la mini-barre
        while steps and bbox and steps[-1]["type"] in ("click", "click_image") and \
                bbox[0] <= steps[-1]["x"] <= bbox[2] and bbox[1] <= steps[-1]["y"] <= bbox[3]:
            steps.pop()
            while steps and steps[-1]["type"] == "wait":
                steps.pop()
        self.root.deiconify()
        self.root.lift()
        if not steps:
            self.log("⏺ Rien n'a été enregistré")
            return
        self.push()
        if self.scenario["steps"]:
            rep = messagebox.askyesnocancel(
                "Macro enregistrée", f"{len(steps)} étapes enregistrées.\n\n"
                "Oui : les ajouter au scénario actuel\nNon : remplacer tout le scénario")
            if rep is None:
                self.history.pop()
                return
            if rep is False:
                self.scenario["steps"] = []
                self.sel = None
        self.insert_steps(steps)
        self.log(f"⏺ {len(steps)} étapes ajoutées depuis la macro")

    # ================= exécution =================
    def build_run(self, p):
        section(p, "Répétitions")
        row = ctk.CTkFrame(p, fg_color="transparent")
        row.pack(fill="x", padx=18)
        self.var_repeat = tk.StringVar(value="1")

        def bump(d):
            try:
                v = max(1, int(self.var_repeat.get()) + d)
            except ValueError:
                v = 1
            self.var_repeat.set(str(v))
        secondary(row, "−", None, lambda: bump(-1), width=36, height=36).pack(side="left")
        ctk.CTkEntry(row, textvariable=self.var_repeat, width=70, height=36, justify="center", font=F(14, "bold"),
                     fg_color=C["card"], border_color=C["lilas"], text_color=C["ink"], corner_radius=10
                     ).pack(side="left", padx=6)
        secondary(row, "+", None, lambda: bump(1), width=36, height=36).pack(side="left")
        label(row, "fois le scénario entier", 12).pack(side="left", padx=10)

        section(p, "Vitesse")
        self.var_speed = tk.StringVar(value="×1")
        ctk.CTkSegmentedButton(p, values=["×0.5", "×1", "×2", "×4"], variable=self.var_speed, font=F(12, "bold"),
                               height=34, selected_color=C["violet"], selected_hover_color=C["violet_hover"],
                               unselected_color=C["lilas_soft"], unselected_hover_color=C["lilas"],
                               fg_color=C["lilas_soft"], text_color=C["ink"]).pack(fill="x", padx=18)
        label(p, "Agit sur les pauses ; les recherches à l'écran gardent leur durée.", 11, anchor="w"
              ).pack(fill="x", padx=18, pady=(4, 0))

        section(p, "Intelligence")
        self.var_recovery = tk.BooleanVar(value=self.config.get("recovery", True))
        switch(p, "Plan B par l'IA si une étape échoue", self.var_recovery).pack(anchor="w", padx=18, pady=4)
        section(p, "Confort")
        self.var_minimize = tk.BooleanVar(value=True)
        switch(p, "Réduire Zéphyr pendant l'exécution", self.var_minimize).pack(anchor="w", padx=18, pady=4)
        self.var_rec_img = tk.BooleanVar(value=True)
        switch(p, "Macro : capturer l'image de chaque clic", self.var_rec_img).pack(anchor="w", padx=18, pady=4)
        self.var_auto_solve = tk.BooleanVar(value=self.config.get("auto_apply_solution", False))
        switch(p, "Exercices : saisir la réponse tout de suite", self.var_auto_solve,
               lambda: (self.config.__setitem__("auto_apply_solution", self.var_auto_solve.get()),
                        self.save_config())).pack(anchor="w", padx=18, pady=4)

        card = ctk.CTkFrame(p, fg_color=C["sage_soft"], corner_radius=14)
        card.pack(fill="x", padx=16, pady=(22, 8))
        label(card, "RACCOURCIS", 11, "bold", "sage_ink", anchor="w").pack(fill="x", padx=14, pady=(12, 4))
        for k, v in (("F5", "lancer"), ("F7", "résoudre un exercice"), ("F8", "arrêter l'exécution"), ("F9", "terminer l'enregistrement"),
                     ("Ctrl+Z", "annuler"), ("↖ coin", "arrêt d'urgence (souris en haut à gauche)")):
            r = ctk.CTkFrame(card, fg_color="transparent")
            r.pack(fill="x", padx=14, pady=2)
            ctk.CTkLabel(r, text=k, font=F(11, "bold"), fg_color=C["card"], text_color=C["sage_ink"],
                         corner_radius=6, width=58, height=22).pack(side="left")
            label(r, v, 12, color="ink_soft", anchor="w").pack(side="left", padx=8)
        ctk.CTkFrame(card, height=8, fg_color="transparent").pack()
        primary(p, "Lancer le scénario", "play", self.run).pack(fill="x", padx=16, pady=(14, 16))

    def run(self):
        if (self.runner and self.runner.is_alive()) or (self.recorder and self.recorder.running):
            return
        self.commit_inspector()
        if not self.scenario["steps"]:
            self.log("Le scénario est vide : ajoute des étapes d'abord.", "warn")
            return
        self._rename()
        if self.var_minimize.get():
            self.root.iconify()
        self.minibar.show("Départ dans 2 secondes…")
        self.btn_run.configure(state="disabled")
        self.root.after(2000, self._start)

    def _start(self):
        def on_step(step):
            meta = self.step_meta.get(id(step))

            def upd():
                self.minibar.set(title(step))
                if meta:
                    self.select(meta, inspector=False, scroll=True)
            self.ui(upd)

        def on_done(ok):
            def fin():
                self.btn_run.configure(state="normal")
                self.minibar.hide()
                self.root.deiconify()
            self.ui(fin)

        try:
            repeat = max(1, int(self.var_repeat.get()))
        except ValueError:
            repeat = 1
        speed = float(self.var_speed.get().replace("×", ""))
        self.config["recovery"] = self.var_recovery.get()
        self.runner = Runner(self.scenario, self.vision, self.log, ai=self.ai, recovery=self.var_recovery.get(),
                             speed=speed, repeat=repeat, base_dir=self.base_dir, on_step=on_step, on_done=on_done)
        self.log(f"▶ « {self.scenario['name']} » lancé")
        self.runner.start()

    # ================= assistant IA =================
    def build_assistant(self, p):
        self.chat = ctk.CTkScrollableFrame(p, fg_color="transparent", scrollbar_button_color=C["lilas"])
        self.chat.pack(fill="both", expand=True, padx=4, pady=(6, 0))
        self.bubble("zephyr", "Salut ! Décris la tâche à automatiser, ou demande-moi de modifier le scénario "
                              "actuel. Je peux regarder ton écran pour mieux comprendre.")
        self.chips = ctk.CTkFrame(self.chat, fg_color="transparent")
        self.chips.pack(fill="x", padx=10, pady=4)
        for s in ("Ouvre le bloc-notes et écris « bonjour »", "Ajoute une pause de 2 s après chaque clic",
                  "Répète tout 10 fois", "Si une popup s'ouvre, ferme-la"):
            ctk.CTkButton(self.chips, text=s, font=F(12), height=28, corner_radius=14, fg_color=C["card"],
                          hover_color=C["lilas_soft"], text_color=C["violet"], border_width=1,
                          border_color=C["lilas"], anchor="w",
                          command=lambda t=s: (self.prompt.delete("1.0", "end"), self.prompt.insert("1.0", t))
                          ).pack(anchor="w", pady=2)

        box = ctk.CTkFrame(p, fg_color=C["cream"], corner_radius=16, border_width=1, border_color=C["lilas"])
        box.pack(fill="x", padx=14, pady=14)
        self.var_mode = tk.StringVar(value="Nouveau scénario")
        self.mode_seg = ctk.CTkSegmentedButton(
            box, values=["Nouveau scénario", "Modifier l'actuel"], variable=self.var_mode, font=F(12), height=28,
            selected_color=C["violet"], selected_hover_color=C["violet_hover"], unselected_color=C["lilas_soft"],
            unselected_hover_color=C["lilas"], fg_color=C["lilas_soft"], text_color=C["ink"], corner_radius=8)
        self.mode_seg.pack(fill="x", padx=10, pady=(10, 4))
        self.prompt = ctk.CTkTextbox(box, height=84, font=F(13), fg_color=C["cream"], text_color=C["ink"],
                                     border_width=0, wrap="word")
        self.prompt.pack(fill="x", padx=6)
        self.prompt.bind("<Return>", self._prompt_enter)
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(0, 10))
        self.var_ai_shot = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(row, text="Joindre mon écran", variable=self.var_ai_shot, font=F(12), text_color=C["ink_soft"],
                        fg_color=C["violet"], hover_color=C["violet_hover"], border_color=C["lilas"],
                        checkbox_width=18, checkbox_height=18, corner_radius=5).pack(side="left")
        self.btn_send = ctk.CTkButton(row, text="", image=ICON("sparkles", "cream", 18), width=40, height=36,
                                      corner_radius=11, fg_color=C["violet"], hover_color=C["violet_hover"],
                                      command=self.ai_send)
        self.btn_send.pack(side="right")
        Tip(self.btn_send, "Envoyer (Entrée)")
        self.btn_mic = ghost(row, "mic", self.voice, "Dicter", color="violet")
        self.btn_mic.pack(side="right", padx=4)

    def _prompt_enter(self, e):
        if e.state & 0x1:  # Maj+Entrée = retour à la ligne
            return None
        self.ai_send()
        return "break"

    def bubble(self, who, text, action=None):
        mine = who == "me"
        outer = ctk.CTkFrame(self.chat, fg_color="transparent")
        outer.pack(fill="x", padx=10, pady=5)
        b = ctk.CTkFrame(outer, fg_color=C["violet"] if mine else C["card"], corner_radius=14,
                         border_width=0 if mine else 1, border_color=C["line"])
        b.pack(anchor="e" if mine else "w", padx=(30, 0) if mine else (0, 20))
        if not mine:
            label(b, APP_NAME, 11, "bold", "violet", anchor="w").pack(fill="x", padx=12, pady=(8, 0))
        ctk.CTkLabel(b, text=text, font=F(13), text_color=C["cream"] if mine else C["ink"], justify="left",
                     anchor="w", wraplength=240).pack(padx=12, pady=(4 if not mine else 8, 8))
        if action:
            secondary(b, action[0], action[1], action[2], height=30).pack(anchor="w", padx=12, pady=(0, 10))
        self.root.after(60, lambda: self.chat._parent_canvas.yview_moveto(1.0))
        return b

    def ai_send(self):
        text = self.prompt.get("1.0", "end").strip()
        if not text:
            return
        if not self.ai.available:
            self.bubble("zephyr", "Il me faut une clé API pour réfléchir : Gemini (gratuite) ou Claude. Ajoute-la dans les paramètres.",
                        ("Ouvrir les paramètres", "settings", self.settings))
            return
        if hasattr(self, "chips") and self.chips.winfo_exists():
            self.chips.destroy()
        modify = self.var_mode.get().startswith("Modifier") and self.scenario["steps"]
        self.bubble("me", text)
        self.prompt.delete("1.0", "end")
        thinking = self.bubble("zephyr", "Je réfléchis…" + (" (je regarde ton écran)" if self.var_ai_shot.get() else ""))
        self.btn_send.configure(state="disabled")
        snap = copy.deepcopy(self.scenario)

        def work(shot):
            try:
                data = self.ai.modify(snap, text, shot) if modify else self.ai.generate(text, shot)
                self.ui(lambda: self._ai_done(data, modify, thinking))
            except Exception as e:
                msg = str(e)
                self.ui(lambda: (thinking.destroy(), self.bubble("zephyr", f"Oups, ça n'a pas marché : {msg}")))
            finally:
                self.ui(lambda: self.btn_send.configure(state="normal"))

        if self.var_ai_shot.get():
            self.root.iconify()

            def shoot():
                shot = self.vision.screenshot()
                self.root.deiconify()
                threading.Thread(target=work, args=(shot,), daemon=True).start()
            self.root.after(500, shoot)
        else:
            threading.Thread(target=work, args=(None,), daemon=True).start()

    def _ai_done(self, data, modify, thinking):
        try:
            thinking.destroy()
        except tk.TclError:
            pass
        self.commits = []
        self.push()
        name = self.scenario.get("name") if modify else data.get("name", "Scénario IA")
        self.scenario = data
        self.scenario["name"] = name or "Scénario IA"
        self.sel = None
        self.render_steps()
        self.render_inspector()
        n = self.count_steps(data["steps"])
        self.var_mode.set("Modifier l'actuel")
        self.bubble("zephyr", ("C'est corrigé" if modify else "Voilà ton scénario") +
                    f" : {n} étape{'s' if n > 1 else ''}. Jette un œil à la liste, puis lance-le. "
                    "Tu peux encore me demander des ajustements.",
                    ("Annuler ce changement", "undo", self.undo))
        self.log(f"🤖 Scénario {'modifié' if modify else 'créé'} ({n} étapes)")

    def voice(self):
        try:
            import speech_recognition as sr
        except ImportError:
            self.bubble("zephyr", "Pour la dictée, installe : pip install SpeechRecognition pyaudio")
            return
        self.btn_mic.configure(image=ICON("mic", "rose", 17))
        self.log("🎤 Je t'écoute…")

        def work():
            try:
                rec = sr.Recognizer()
                with sr.Microphone() as src:
                    rec.adjust_for_ambient_noise(src, 0.5)
                    audio = rec.listen(src, timeout=6, phrase_time_limit=20)
                text = rec.recognize_google(audio, language="fr-FR")
                self.ui(lambda: (self.prompt.delete("1.0", "end"), self.prompt.insert("1.0", text)))
                self.log(f"🎤 « {text} »")
            except Exception as e:
                self.log(f"🎤 Je n'ai pas compris ({e.__class__.__name__})", "warn")
            finally:
                self.ui(lambda: self.btn_mic.configure(image=ICON("mic", "violet", 17)))
        threading.Thread(target=work, daemon=True).start()

    # ================= mises à jour =================
    def check_updates(self, silent=False):
        def work():
            try:
                info = updater.check()
            except Exception as e:
                if not silent:
                    self.log(f"Mises à jour : impossible de vérifier ({e.__class__.__name__})", "warn")
                return
            if not info:
                if not silent:
                    self.log(f"✅ Tu as la dernière version ({__version__})")
                return
            if silent and self.config.get("skipped_version") == info["version"]:
                return
            self.ui(lambda: self.update_dialog(info))
        threading.Thread(target=work, daemon=True).start()

    def update_dialog(self, info):
        w = ctk.CTkToplevel(self.root, fg_color=C["cream"])
        w.title("Mise à jour disponible")
        w.transient(self.root)
        w.geometry(f"520x500+{self.root.winfo_rootx() + 320}+{self.root.winfo_rooty() + 110}")
        w.resizable(False, False)
        head = ctk.CTkFrame(w, fg_color="transparent")
        head.pack(fill="x", padx=26, pady=(24, 6))
        ctk.CTkLabel(head, text="", image=ICON("sparkles", "violet", 24), width=52, height=52, corner_radius=16,
                     fg_color=C["lilas_soft"]).pack(side="left")
        t = ctk.CTkFrame(head, fg_color="transparent")
        t.pack(side="left", padx=14)
        label(t, "Une mise à jour est disponible", 20, "display", "ink", anchor="w").pack(fill="x")
        label(t, f"Zéphyr {info['version']}  ·  tu as la {__version__}", 12, anchor="w").pack(fill="x")
        label(w, "NOUVEAUTÉS", 11, "bold", anchor="w").pack(fill="x", padx=26, pady=(14, 4))
        notes = ctk.CTkTextbox(w, height=200, font=F(13), fg_color=C["card"], text_color=C["ink"], corner_radius=12,
                               border_width=1, border_color=C["line"], wrap="word")
        notes.pack(fill="x", padx=26)
        notes.insert("1.0", info["notes"] or "Améliorations et corrections.")
        notes.configure(state="disabled")
        bar = ctk.CTkProgressBar(w, progress_color=C["violet"], fg_color=C["lilas_soft"], height=8, corner_radius=4)
        status = label(w, "", 12, anchor="w")
        row = ctk.CTkFrame(w, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=26, pady=20)
        state = {"cancel": False}

        def skip():
            self.config["skipped_version"] = info["version"]
            self.save_config()
            w.destroy()

        def later():
            state["cancel"] = True
            w.destroy()

        def go():
            if not self.confirm_discard():
                return
            for b in (b_up, b_later, b_skip):
                b.configure(state="disabled")
            bar.pack(fill="x", padx=26, pady=(16, 4))
            bar.set(0)
            status.pack(fill="x", padx=26)

            def prog(done, total):
                self.ui(lambda: (bar.set(done / total if total else 0),
                                 status.configure(text=f"Téléchargement… {done / 1e6:.1f} / {total / 1e6:.1f} Mo")))

            def work():
                try:
                    path = updater.download(info, prog, lambda: state["cancel"])
                    self.ui(lambda: status.configure(text="Installation… Zéphyr va redémarrer tout seul."))
                    updater.install(path)
                    self.ui(lambda: self.root.after(800, lambda: os._exit(0)))
                except Exception as e:
                    msg = str(e)
                    self.ui(lambda: (status.configure(text=f"Échec : {msg}", text_color=C["rose"]),
                                     b_later.configure(state="normal")))
            threading.Thread(target=work, daemon=True).start()

        b_up = primary(row, "Mettre à jour", "download", go, width=170)
        b_up.pack(side="right")
        b_later = secondary(row, "Plus tard", None, later, width=110)
        b_later.pack(side="right", padx=8)
        b_skip = ctk.CTkButton(row, text="Ignorer cette version", fg_color="transparent", hover_color=C["lilas_soft"],
                               text_color=C["muted"], font=F(12), width=10, command=skip)
        b_skip.pack(side="left")
        w.protocol("WM_DELETE_WINDOW", later)
        w.after(80, lambda: (w.lift(), w.focus_force()))

    # ================= paramètres =================
    def make_ai(self):
        c = self.config
        if c.get("provider") == "gemini":
            return AI(c.get("gemini_key"), c.get("gemini_model") or None, "gemini")
        return AI(c.get("api_key"), c.get("model") or None, "claude")

    def settings(self):
        w = ctk.CTkToplevel(self.root, fg_color=C["cream"])
        w.title("Paramètres")
        w.transient(self.root)
        w.geometry(f"540x720+{self.root.winfo_rootx() + 300}+{self.root.winfo_rooty() + 30}")
        w.resizable(False, False)
        label(w, "Paramètres", 22, "display", "ink", anchor="w").pack(fill="x", padx=26, pady=(22, 4))
        label(w, "INTELLIGENCE ARTIFICIELLE", 11, "bold", anchor="w").pack(fill="x", padx=26, pady=(10, 6))
        names = {"gemini": "Gemini · gratuit", "claude": "Claude"}
        rev = {v: k for k, v in names.items()}
        prov = tk.StringVar(value=names.get(self.config.get("provider", "claude"), "Claude"))
        holder = ctk.CTkFrame(w, fg_color="transparent")
        entries, frames = {}, {}

        def field(parent, k, lbl, hint, secret=False, default=""):
            f = ctk.CTkFrame(parent, fg_color="transparent")
            f.pack(fill="x", pady=5)
            label(f, lbl, 12, "bold", "ink_soft", anchor="w").pack(fill="x")
            e = entry(f, self.config.get(k) or default, show="•" if secret else "")
            e.pack(fill="x", pady=(4, 0))
            label(f, hint, 11, anchor="w").pack(fill="x")
            entries[k] = e

        fg = ctk.CTkFrame(holder, fg_color="transparent")
        field(fg, "gemini_key", "Clé API Gemini", "À créer gratuitement sur aistudio.google.com/apikey", True)
        field(fg, "gemini_model", "Modèle Gemini", "Change-le si Google renvoie « modèle introuvable ».",
              default="gemini-3.5-flash")
        fc = ctk.CTkFrame(holder, fg_color="transparent")
        field(fc, "api_key", "Clé API Anthropic", "Sur console.anthropic.com (payant à l'usage).", True)
        field(fc, "model", "Modèle Claude", "Par défaut : claude-sonnet-5-5", default="claude-sonnet-5-5")
        frames = {"gemini": fg, "claude": fc}

        def show(v):
            for f in frames.values():
                f.pack_forget()
            frames[rev[v]].pack(fill="x")
        ctk.CTkSegmentedButton(w, values=list(names.values()), variable=prov, command=show, font=F(12, "bold"),
                               height=34, selected_color=C["violet"], selected_hover_color=C["violet_hover"],
                               unselected_color=C["lilas_soft"], unselected_hover_color=C["lilas"],
                               fg_color=C["lilas_soft"], text_color=C["ink"]).pack(fill="x", padx=26, pady=(0, 6))
        holder.pack(fill="x", padx=26)
        show(prov.get())
        label(w, "LECTURE DE TEXTE (OCR)", 11, "bold", anchor="w").pack(fill="x", padx=26, pady=(12, 0))
        of = ctk.CTkFrame(w, fg_color="transparent")
        of.pack(fill="x", padx=26)
        field(of, "tesseract_cmd", "Chemin de tesseract.exe", "Laisse vide si installé à l'emplacement normal.")
        label(w, f"MISES À JOUR · VERSION {__version__}", 11, "bold", anchor="w").pack(fill="x", padx=26, pady=(12, 4))
        uf = ctk.CTkFrame(w, fg_color="transparent")
        uf.pack(fill="x", padx=26)
        auto = tk.BooleanVar(value=self.config.get("auto_update", True))
        switch(uf, "Vérifier au démarrage", auto).pack(side="left")
        secondary(uf, "Rechercher maintenant", "loop",
                  lambda: (self.config.pop("skipped_version", None), self.check_updates()), height=32
                  ).pack(side="right")

        def ok():
            for k, e in entries.items():
                self.config[k] = e.get().strip()
            self.config["provider"] = rev[prov.get()]
            self.config["auto_update"] = auto.get()
            self.save_config()
            self.ai = self.make_ai()
            self.vision = Vision(self.config.get("tesseract_cmd") or None)
            self.log(f"⚙ Paramètres enregistrés · IA : {self.ai.label}" +
                     (" prête" if self.ai.available else " (clé manquante)"),
                     "ok" if self.ai.available else "warn")
            w.destroy()
        row = ctk.CTkFrame(w, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=26, pady=18)
        primary(row, "Enregistrer", "check", ok, width=150).pack(side="right")
        secondary(row, "Annuler", None, w.destroy, width=100).pack(side="right", padx=8)
        w.after(80, lambda: (w.lift(), w.focus_force()))


def main():
    ctk.set_appearance_mode("light")
    root = ctk.CTk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
