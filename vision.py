"""Vision : captures d'écran, recherche d'image (OpenCV) et de texte (OCR Tesseract)."""
import os
import sys
import unicodedata

import pyautogui

try:
    import pytesseract
except ImportError:  # OCR optionnel
    pytesseract = None


def set_dpi_aware():
    """Windows : coordonnées en pixels réels même avec un zoom d'affichage à 125/150 %."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return "".join(c for c in s if c.isalnum() or c.isspace()).strip()


class Vision:
    def __init__(self, tesseract_cmd=None, ocr_lang="fra+eng"):
        self.ocr_lang = ocr_lang
        if pytesseract:
            default = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
            if tesseract_cmd:
                pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
            elif sys.platform == "win32" and os.path.exists(default):
                pytesseract.pytesseract.tesseract_cmd = default

    @property
    def ocr_available(self):
        return pytesseract is not None

    def screenshot(self, region=None):
        return pyautogui.screenshot(region=tuple(region) if region else None)

    # ---------- image ----------
    def find_image(self, path, confidence=0.8, region=None, grayscale=False):
        """Centre (x, y) de l'image trouvée à l'écran, ou None."""
        if not os.path.exists(path):
            raise FileNotFoundError(f"Image introuvable : {path}")
        try:
            box = pyautogui.locateOnScreen(
                path, confidence=confidence, grayscale=grayscale,
                region=tuple(region) if region else None)
        except Exception as e:
            if type(e).__name__ == "ImageNotFoundException":
                return None
            raise
        if not box:
            return None
        c = pyautogui.center(box)
        return int(c.x), int(c.y)

    # ---------- texte ----------
    def find_text(self, text, region=None, near=None):
        """Centre (x, y) du texte trouvé par OCR, ou None. Tolérant aux accents/majuscules.
        S'il apparaît plusieurs fois, prend l'occurrence la plus proche de `near` (x, y)."""
        if not pytesseract:
            raise RuntimeError("OCR indisponible : pip install pytesseract + installer Tesseract-OCR")
        img = self.screenshot(region)
        scale = 2  # agrandir améliore nettement l'OCR sur les petites polices
        img = img.resize((img.width * scale, img.height * scale))
        target = _norm(text).split()
        if not target:
            return None
        # 1er passage : lecture normale ; 2e : « texte épars », meilleur pour les choix courts (« 8 », « B »)
        for cfg in ("", "--psm 11"):
            d = pytesseract.image_to_data(img, lang=self.ocr_lang, config=cfg, output_type=pytesseract.Output.DICT)
            found = self._match(d, target, scale, region)
            if found:
                if near:
                    return min(found, key=lambda p: (p[0] - near[0]) ** 2 + (p[1] - near[1]) ** 2)
                return found[0]
        return None

    @staticmethod
    def _match(d, target, scale, region):
        lines = {}
        for i, w in enumerate(d["text"]):
            if w.strip():
                key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
                lines.setdefault(key, []).append(i)
        n = len(target)
        short_t = n == 1 and len(target[0]) <= 2  # « 8 » ne doit pas matcher « 1/8 » ou « 80 »
        found = []
        for idxs in lines.values():
            words = [_norm(d["text"][i]) for i in idxs]
            for s in range(len(words) - n + 1):
                if (words[s] == target[0]) if short_t else all(target[k] in words[s + k] for k in range(n)):
                    sel = idxs[s:s + n]
                    x1 = min(d["left"][i] for i in sel)
                    y1 = min(d["top"][i] for i in sel)
                    x2 = max(d["left"][i] + d["width"][i] for i in sel)
                    y2 = max(d["top"][i] + d["height"][i] for i in sel)
                    ox, oy = (region[0], region[1]) if region else (0, 0)
                    found.append((int((x1 + x2) / 2 / scale + ox), int((y1 + y2) / 2 / scale + oy)))
        return found

    def read_text(self, region=None):
        if not pytesseract:
            raise RuntimeError("OCR indisponible")
        return pytesseract.image_to_string(self.screenshot(region), lang=self.ocr_lang)
