"""Couche IA (Claude ou Gemini) : consignes -> scénario, corrections, localisation à l'écran, plan B."""
import base64
import io
import json
import os
import re

try:
    import anthropic
except ImportError:
    anthropic = None
try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = types = None

SCHEMA = """Un scénario est un objet JSON : {"name": "...", "steps": [ ...étapes... ]}.
Types d'étapes (champs facultatifs entre crochets) :
- {"type":"click","x":int,"y":int,["button":"left|right|middle"],["clicks":1|2]}
- {"type":"click_image","image":"img/xxx.png",["confidence":0.8],["timeout":10],["x":int,"y":int (position de secours)]}
- {"type":"click_text","text":"Texte visible à l'écran",["timeout":10],["button"],["clicks"]}
- {"type":"click_ai","target":"description de l'élément, ex: le bouton bleu Envoyer en bas à droite"}
- {"type":"move","x":int,"y":int} / {"type":"drag","x","y","to_x","to_y"}
- {"type":"scroll","amount":int (négatif = vers le bas)}
- {"type":"type","text":"texte à écrire (variables {i}, {passage})",["enter":true]}
- {"type":"key","keys":"ctrl+s" | "enter" | "alt+tab" | "win+r",["times":int]}
- {"type":"wait","seconds":nombre}
- {"type":"wait_for","condition":COND,["timeout":30]}
- {"type":"if","condition":COND,"then":[étapes],"else":[étapes]}
- {"type":"loop","count":int,"steps":[étapes],["var":"i"]}
- {"type":"repeat_until","condition":COND,"steps":[étapes],["max":100]}
- {"type":"run","command":"notepad.exe"}  (lance un programme/URL)
- {"type":"set","var":"nom","value":"..."} / {"type":"log","message":"..."} / {"type":"screenshot"}
Toute étape accepte ["retries":int] et ["optional":true].
COND = {"text_visible":"..."} | {"image_visible":"img/x.png"} | {"ai_check":"question oui/non sur l'écran"}
     | {"not":COND} | {"all":[COND...]} | {"any":[COND...]}
Règles : préfère click_text (texte visible) ou click_ai (description) aux coordonnées fixes, sauf si
on te donne des coordonnées. Ajoute des wait/wait_for raisonnables après les actions qui chargent.
Système : Windows, clavier AZERTY français. Pour ouvrir un programme : key win, type nom, key enter."""

SYSTEM = ("Tu es le moteur de Zéphyr (by Windy Project), un outil d'automatisation de tâches Windows. "
          "Tu réponds UNIQUEMENT avec du JSON valide, sans texte autour.\n\n" + SCHEMA)


def parse_json(text):
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise ValueError("Réponse IA sans JSON : " + text[:200])
    end = max(text.rfind("}"), text.rfind("]"))
    return json.loads(text[start:end + 1])


def _rescale(steps, f):
    """Ramène des coordonnées exprimées dans l'image réduite vers l'écran réel."""
    for s in steps:
        for k in ("x", "y", "to_x", "to_y"):
            if isinstance(s.get(k), (int, float)):
                s[k] = int(s[k] * f)
        for k in ("steps", "then", "else"):
            if isinstance(s.get(k), list):
                _rescale(s[k], f)
    return steps


DEFAULT_MODELS = {"claude": "claude-sonnet-5-5", "gemini": "gemini-3.5-flash"}
# si le modèle choisi est saturé (503) ou à court de quota gratuit (429), on essaie ceux-ci
GEMINI_FALLBACKS = ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"]


class AI:
    """Fournisseur au choix : Claude (Anthropic) ou Gemini (Google, offre gratuite)."""

    def __init__(self, api_key=None, model=None, provider="claude"):
        self.provider = provider if provider in DEFAULT_MODELS else "claude"
        self.model = model or DEFAULT_MODELS[self.provider]
        self.client = None
        if self.provider == "gemini":
            key = api_key or os.environ.get("GEMINI_API_KEY")
            if genai and key:
                self.client = genai.Client(api_key=key)
        else:
            key = api_key or os.environ.get("ANTHROPIC_API_KEY")
            if anthropic and key:
                self.client = anthropic.Anthropic(api_key=key)

    @property
    def available(self):
        return self.client is not None

    @property
    def label(self):
        return "Gemini" if self.provider == "gemini" else "Claude"

    def _need(self):
        if not self.client:
            lib = "google-genai" if self.provider == "gemini" else "anthropic"
            raise RuntimeError(f"IA non configurée : ajoute ta clé {self.label} dans ⚙ Paramètres "
                               f"(et pip install {lib})")

    @staticmethod
    def _image(pil, max_side=1568):
        """-> (("img", png_bytes), facteur image->écran, taille de l'image envoyée)"""
        w, h = pil.size
        f = min(1.0, max_side / max(w, h))
        img = pil.convert("RGB")
        if f < 1:
            img = img.resize((int(w * f), int(h * f)))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return ("img", buf.getvalue()), 1 / f, img.size

    def _ask(self, parts, max_tokens=4096):
        """parts : liste de ("img", bytes) / ("txt", str)."""
        self._need()
        if self.provider == "gemini":
            contents = [types.Part.from_bytes(data=v, mime_type="image/png") if k == "img" else v
                        for k, v in parts]
            cfg = types.GenerateContentConfig(system_instruction=SYSTEM, max_output_tokens=max_tokens * 2,
                                              response_mime_type="application/json")
            models = [self.model] + [m for m in GEMINI_FALLBACKS if m != self.model]
            for i, m in enumerate(models):
                try:
                    r = self.client.models.generate_content(model=m, contents=contents, config=cfg)
                    break
                except Exception as e:
                    code = getattr(e, "code", None)
                    if code not in (429, 503, 404) or i == len(models) - 1:
                        raise
            text = r.text or ""
        else:
            content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                     "data": base64.b64encode(v).decode()}}
                       if k == "img" else {"type": "text", "text": v} for k, v in parts]
            r = self.client.messages.create(model=self.model, max_tokens=max_tokens, system=SYSTEM,
                                            messages=[{"role": "user", "content": content}])
            text = "".join(b.text for b in r.content if b.type == "text")
        return parse_json(text)

    def _with_screen(self, text, screenshot):
        if screenshot is None:
            return [("txt", text)], 1.0
        part, f, size = self._image(screenshot)
        note = (f"\n\nCapture de l'écran actuel jointe ({size[0]}x{size[1]} px). "
                "Si tu utilises des coordonnées, exprime-les dans les pixels de CETTE image.")
        return [part, ("txt", text + note)], f

    def _fix_scenario(self, data, f):
        if isinstance(data, list):
            data = {"name": "Scénario IA", "steps": data}
        data.setdefault("steps", [])
        _rescale(data["steps"], f)
        return data

    # ---------- API publique ----------
    def generate(self, instruction, screenshot=None):
        content, f = self._with_screen(f"Crée un scénario pour cette consigne :\n{instruction}", screenshot)
        return self._fix_scenario(self._ask(content), f)

    def modify(self, scenario, instruction, screenshot=None):
        text = ("Voici le scénario actuel :\n" + json.dumps(scenario, ensure_ascii=False, indent=1) +
                f"\n\nModifie-le selon cette consigne : {instruction}\n"
                "Garde tout ce qui n'est pas concerné. Renvoie le scénario COMPLET.")
        content, f = self._with_screen(text, screenshot)
        return self._fix_scenario(self._ask(content, 8000), f)

    def locate(self, description, screenshot):
        part, f, size = self._image(screenshot)
        q = (f"Image de {size[0]}x{size[1]} px. Trouve : « {description} ». Réponds "
             '{"found":true,"x":int,"y":int} (centre de l\'élément, en pixels de l\'image) '
             'ou {"found":false}.')
        r = self._ask([part, ("txt", q)], 300)
        if not r.get("found"):
            return None
        return int(r["x"] * f), int(r["y"] * f)

    def check(self, question, screenshot):
        part, _, _ = self._image(screenshot)
        q = f'Question sur cette capture d\'écran : {question}\nRéponds {{"answer":true}} ou {{"answer":false}}.'
        return bool(self._ask([part, ("txt", q)], 200).get("answer"))

    def recover(self, scenario, step, error, screenshot):
        text = ("Pendant l'exécution de ce scénario :\n" + json.dumps(scenario, ensure_ascii=False) +
                "\n\nL'étape suivante a échoué :\n" + json.dumps(step, ensure_ascii=False) +
                f"\nErreur : {error}\n\nRegarde la capture d'écran et propose des étapes de remplacement "
                "pour accomplir le but de cette étape (ex : fermer une popup puis recliquer, chercher autrement). "
                'Réponds {"explanation":"courte explication en français","steps":[...]} '
                'ou {"explanation":"...","steps":[]} si rien n\'est possible.')
        content, f = self._with_screen(text, screenshot)
        r = self._ask(content, 2000)
        if isinstance(r, dict) and isinstance(r.get("steps"), list):
            _rescale(r["steps"], f)
            return r
        return None
