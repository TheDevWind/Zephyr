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


SOLVE_SYSTEM = """Tu es un professeur particulier expert et rigoureux : mathématiques, physique, réseaux et
informatique (niveau BTS CIEL : adressage IPv4/IPv6, masques, binaire/hexa, électronique, programmation),
français, anglais, culture générale. On te montre la capture d'une zone d'écran contenant un exercice.
1. Lis tout l'énoncé et toutes les propositions visibles.
2. Résous l'exercice en vérifiant tes calculs (refais-les une seconde fois).
3. Indique comment saisir la réponse dans l'interface visible.
Réponds UNIQUEMENT en JSON :
{"type":"qcm|calcul|texte|association|autre",
 "question":"énoncé résumé en une phrase",
 "answer":"réponse finale, courte et directement utilisable",
 "explanation":"raisonnement étape par étape en français, clair, avec les calculs (texte simple, retours à la ligne autorisés)",
 "confidence":nombre entre 0 et 1,
 "actions":[...],
 "wrong_answer":"une réponse fausse mais plausible (erreur typique d'élève)",
 "wrong_actions":[... mêmes types d'actions, pour saisir cette réponse fausse ...]}
Si l'écran affiche une fin de questionnaire (score, résultats, « terminé », remerciements) et plus aucune
question, réponds {"type":"fin","answer":"","explanation":"ce qui est affiché","actions":[]}.
Actions possibles (coordonnées = centre de l'élément, en pixels de l'image fournie). x et y sont OBLIGATOIRES
sur chaque click_text, y compris dans wrong_actions, et doivent viser précisément la case ou le texte du choix :
- {"type":"click_text","text":"texte exact visible du choix ou du bouton","x":int,"y":int}  ← à préférer pour un QCM
- {"type":"click","x":int,"y":int}
- {"type":"type","text":"..."}  (toujours précédé d'un clic sur le champ de saisie)
- {"type":"drag","x":int,"y":int,"to_x":int,"to_y":int}  (glisser-déposer maintenu)
- {"type":"key","keys":"tab"}
- {"type":"wait","seconds":0.3}
Exercices d'association / « prendre puis déposer » : clique l'élément (click_text ou click), wait 0.3, puis clique sa
destination, et répète pour chaque paire, sauf si l'interface exige clairement un glisser maintenu (alors drag).
Ne clique JAMAIS sur Valider / Envoyer / Suivant / Terminer : l'utilisateur vérifie et valide lui-même.
actions = [] s'il n'y a rien à saisir à l'écran. Si l'énoncé est illisible ou coupé, dis-le dans explanation
et mets confidence bas."""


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

    def _ask(self, parts, max_tokens=4096, system=None):
        """parts : liste de ("img", bytes) / ("txt", str)."""
        system = system or SYSTEM
        self._need()
        if self.provider == "gemini":
            contents = [types.Part.from_bytes(data=v, mime_type="image/png") if k == "img" else v
                        for k, v in parts]
            cfg = types.GenerateContentConfig(system_instruction=system, max_output_tokens=max_tokens * 2,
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
            r = self.client.messages.create(model=self.model, max_tokens=max_tokens, system=system,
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

    # ---------- résolution d'exercice ----------
    def solve(self, zone_img, hint=""):
        """Lit et résout l'exercice visible dans l'image d'une zone de l'écran.
        Les coordonnées des actions renvoyées sont en pixels de la zone."""
        w, h = zone_img.size
        up = 2 if max(w, h) < 700 else 1  # agrandir les petites zones améliore la lecture
        img = zone_img.resize((w * up, h * up)) if up > 1 else zone_img
        part, f, size = self._image(img)
        q = (f"Image de {size[0]}x{size[1]} px montrant un exercice affiché à l'écran."
             + (f"\nPrécision de l'utilisateur : {hint}" if hint else ""))
        for attempt in range(3):  # l'IA renvoie parfois un JSON mal formé : on redemande
            try:
                r = self._ask([part, ("txt", q)], 6000, system=SOLVE_SYSTEM)
                if isinstance(r, dict):
                    break
            except ValueError:
                if attempt == 2:
                    raise
        else:
            raise ValueError("réponse IA inattendue")
        k = f / up
        for a in (r.get("actions") or []) + (r.get("wrong_actions") or []):
            for key in ("x", "y", "to_x", "to_y"):
                if isinstance(a.get(key), (int, float)):
                    a[key] = int(a[key] * k)
        r.setdefault("actions", [])
        return r
