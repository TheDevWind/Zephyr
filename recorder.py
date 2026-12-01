"""Enregistreur de macro : clics (avec capture de l'image cliquée), molette, clavier, pauses."""
import os
import time

import pyautogui
from pynput import keyboard, mouse

MODS = {
    keyboard.Key.ctrl: "ctrl", keyboard.Key.ctrl_l: "ctrl", keyboard.Key.ctrl_r: "ctrl",
    keyboard.Key.alt: "alt", keyboard.Key.alt_l: "alt", keyboard.Key.alt_gr: "altgr",
    keyboard.Key.shift: "shift", keyboard.Key.shift_l: "shift", keyboard.Key.shift_r: "shift",
    keyboard.Key.cmd: "win", keyboard.Key.cmd_l: "win", keyboard.Key.cmd_r: "win",
}
NAMES = {"esc": "esc", "enter": "enter", "tab": "tab", "backspace": "backspace", "delete": "delete",
         "up": "up", "down": "down", "left": "left", "right": "right", "home": "home", "end": "end",
         "page_up": "pageup", "page_down": "pagedown", "caps_lock": "capslock", "insert": "insert"}
IGNORED = {keyboard.Key.f7, keyboard.Key.f8, keyboard.Key.f9}  # raccourcis de l'outil lui-même


class Recorder:
    def __init__(self, base_dir, capture_images=True, min_wait=0.4, crop=(90, 44)):
        self.base_dir = base_dir
        self.capture_images = capture_images
        self.min_wait = min_wait
        self.crop = crop
        self.steps = []
        self.running = False

    def start(self):
        self.steps, self.buffer, self.mods = [], "", set()
        self.last = time.time()
        self.running = True
        self.ml = mouse.Listener(on_click=self._click, on_scroll=self._scroll)
        self.kl = keyboard.Listener(on_press=self._press, on_release=self._release)
        self.ml.start()
        self.kl.start()

    def stop(self):
        if not self.running:
            return self.steps
        self.running = False
        self.ml.stop()
        self.kl.stop()
        self._flush()
        while self.steps and self.steps[0]["type"] == "wait":  # pause avant la 1re action : inutile
            self.steps.pop(0)
        return self.steps

    # ---------- utilitaires ----------
    def _pause(self):
        now = time.time()
        dt = now - self.last
        self.last = now
        if dt >= self.min_wait:
            self.steps.append({"type": "wait", "seconds": round(min(dt, 30), 1)})

    def _flush(self):
        if self.buffer:
            self.steps.append({"type": "type", "text": self.buffer})
            self.buffer = ""
            self.last = time.time()

    def _snap(self, x, y):
        w, h = self.crop
        sw, sh = pyautogui.size()
        left, top = max(0, min(x - w // 2, sw - w)), max(0, min(y - h // 2, sh - h))
        img = pyautogui.screenshot(region=(left, top, w, h))
        rel = f"img/rec_{int(time.time() * 1000)}.png"
        os.makedirs(os.path.join(self.base_dir, "img"), exist_ok=True)
        img.save(os.path.join(self.base_dir, rel))
        # décalage entre le centre de l'image et le point réellement cliqué
        return rel, x - (left + w // 2), y - (top + h // 2)

    # ---------- souris ----------
    def _click(self, x, y, button, pressed):
        if not pressed or not self.running:
            return
        x, y = int(x), int(y)
        btn = button.name if button.name in ("left", "right", "middle") else "left"
        prev = self.steps[-1] if self.steps else None
        if (not self.buffer and prev and prev.get("type") in ("click", "click_image")
                and time.time() - self.last < 0.35 and abs(prev["x"] - x) < 5 and abs(prev["y"] - y) < 5):
            prev["clicks"] = 2  # double-clic
            self.last = time.time()
            return
        self._flush()
        self._pause()
        step = {"type": "click", "x": x, "y": y, "button": btn}
        if self.capture_images:
            try:
                rel, ox, oy = self._snap(x, y)
                step = {"type": "click_image", "image": rel, "x": x, "y": y, "button": btn,
                        "confidence": 0.8, "timeout": 5}
                if ox or oy:
                    step.update(offset_x=ox, offset_y=oy)
            except Exception:
                pass
        self.steps.append(step)

    def _scroll(self, x, y, dx, dy):
        if not self.running:
            return
        self._flush()
        prev = self.steps[-1] if self.steps else None
        if prev and prev.get("type") == "scroll" and time.time() - self.last < 1:
            prev["amount"] += int(dy)
        else:
            self._pause()
            self.steps.append({"type": "scroll", "amount": int(dy), "x": int(x), "y": int(y)})
        self.last = time.time()

    # ---------- clavier ----------
    def _press(self, key):
        if not self.running or key in IGNORED:
            return
        if key in MODS:
            self.mods.add(MODS[key])
            return
        char = getattr(key, "char", None)
        combo_mods = self.mods - {"shift", "altgr"}
        if combo_mods:  # raccourci type ctrl+s
            vk = getattr(key, "vk", None)
            if char is None or (char and ord(char[0]) < 32):
                char = chr(vk).lower() if vk and 48 <= vk <= 90 else None
            name = char or NAMES.get(getattr(key, "name", ""), getattr(key, "name", None))
            if not name:
                return
            self._flush()
            self._pause()
            order = [m for m in ("ctrl", "alt", "shift", "win") if m in self.mods]
            self.steps.append({"type": "key", "keys": "+".join(order + [name])})
            return
        if key == keyboard.Key.space:
            char = " "
        if char:
            if not self.buffer:
                self._pause()
            self.buffer += char
            return
        name = getattr(key, "name", "")
        if name == "backspace" and self.buffer:
            self.buffer = self.buffer[:-1]
            return
        self._flush()
        self._pause()
        self.steps.append({"type": "key", "keys": NAMES.get(name, name)})

    def _release(self, key):
        if key in MODS:
            self.mods.discard(MODS[key])
