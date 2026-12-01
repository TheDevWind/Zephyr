# Zéphyr ✦ by Windy Project

*L'automatisation douce.* Zéphyr enchaîne pour toi des tâches sous Windows, comme un autoclicker. Il comprend aussi des consignes en français et s'adapte à ce qu'il voit à l'écran.

## Installation

Télécharge **`Zephyr-Setup-X.Y.Z.exe`** sur la page des versions : https://github.com/TheDevWind/Zephyr/releases/latest, puis lance-le. Pas besoin des droits administrateur.

- Le programme s'installe dans `%LOCALAPPDATA%\Programs\Zephyr`.
- Tes scénarios sont dans `Documents\Zéphyr`, tes réglages dans `%APPDATA%\Zephyr`. Ils sont conservés lors des mises à jour.
- Pour désinstaller : Paramètres Windows → Applications → Zéphyr.

**Mises à jour :** au démarrage, Zéphyr vérifie s'il existe une nouvelle version. Si c'est le cas, il affiche les nouveautés et propose « Mettre à jour » : il télécharge l'installateur, l'installe sans rien demander et redémarre. Tu peux aussi choisir « Plus tard » ou « Ignorer cette version ». Tout ça se règle dans ⚙ Paramètres.

**Facultatif :**
- *Clic sur du texte* : installe [Tesseract-OCR](https://github.com/UB-Mannheim/tesseract/wiki) en cochant la langue **French**.
- *IA* : dans ⚙ Paramètres, choisis **Gemini (gratuit)**, avec une clé à créer sur https://aistudio.google.com/apikey, ou **Claude**, avec une clé de https://console.anthropic.com.

## Publier une nouvelle version (développeur)

1. Modifie le code, change `__version__` dans `version.py`, puis ajoute une section `## X.Y.Z` en haut de `CHANGELOG.md`. Son contenu s'affichera dans la fenêtre de mise à jour.
2. Envoie le code sur `main` : `git commit -am "Zéphyr X.Y.Z"` puis `git push`.
3. Dès que `version.py` change, GitHub Actions construit `Zephyr-Setup-X.Y.Z.exe` et le publie dans les Releases, en 5 à 10 minutes. Toutes les installations le proposeront à leur prochain démarrage.

**Ton logo :** dépose `assets/logo.png` dans le dépôt. Il sert alors d'icône à l'exe, à l'installateur et à la barre latérale (via `tools/make_assets.py`).

**Lancer depuis le code :** `py -m pip install -r requirements.txt` puis `py main.py`. Pour construire l'installateur sur ton PC, utilise `build_installer.bat` (il faut [Inno Setup 6](https://jrsoftware.org/isdl.php)).

## L'interface

- **Barre latérale :** nouveau, ouvrir, enregistrer, annuler, paramètres.
- **Au centre :** les étapes du scénario sous forme de cartes numérotées. Les blocs `ALORS`, `SINON` et `À RÉPÉTER` sont indentés. Quand une étape est sélectionnée, ses actions apparaissent : monter, descendre, dupliquer, supprimer.
- **À droite :**
  - **Étape** : un formulaire pour régler l'étape choisie. « Viser » capte la position de la souris, « Capturer à l'écran » enregistre l'image d'un bouton. Un mode JSON est disponible pour les cas avancés.
  - **Assistant** : une discussion avec l'IA pour créer un scénario ou modifier celui en cours. Tu peux dicter ta consigne (🎤) et joindre ton écran.
  - **Exécution** : nombre de répétitions, vitesse, plan B par l'IA et raccourcis.
  - **Journal** : l'historique de ce qui s'est passé.
- **Mini-barre :** pendant une exécution ou un enregistrement, Zéphyr se réduit et une petite barre en bas à droite affiche l'étape en cours, avec un bouton Stop.

## Trois façons de commencer

| | |
|---|---|
| **Décris-la** | Dans l'onglet Assistant, écris par exemple « ouvre Chrome, va sur Gmail et clique sur Nouveau message ». |
| **Montre-la une fois** | Clique sur ⏺ Enregistrer une macro, fais ta tâche, puis appuie sur **F9**. Chaque clic est enregistré avec une image de l'élément cliqué. |
| **Construis-la** | Clique sur ＋ Ajouter une étape et choisis dans la palette : clics, clavier, pauses, conditions, boucles… |

## Comment il s'adapte

- **Il voit l'écran.** Il retrouve un bouton par son image, un texte par OCR, ou un élément que tu décris (l'IA le cherche).
- **Conditions et boucles.** Il peut faire « si un texte est visible », « attendre que… » ou « répéter jusqu'à ce que… ». Une condition peut être inversée.
- **Corrections en langage naturel.** Par exemple : « ajoute une pause de 2 s après chaque clic ». Ctrl+Z annule.
- **Plan B.** Si une étape échoue, il réessaie, puis utilise la position de secours. S'il n'y arrive toujours pas, l'IA regarde l'écran et propose une autre manière de faire.

## Résoudre un exercice (F7)

Appuie sur **F7** n'importe où, ou clique sur l'icône du chapeau dans la barre latérale, puis encadre l'exercice. Une fenêtre affiche :
- la **réponse**, et l'**explication** étape par étape ;
- **Saisir la réponse** : Zéphyr coche le bon choix d'un QCM, tape le résultat dans le champ, ou fait les clics « prendre puis déposer » d'une association. Il ne clique jamais sur Valider : c'est toi qui vérifies.
- **Exercice suivant** : relit la même zone, une fois que tu es passé à la question suivante.
- Le champ **Précision** sert à guider l'IA, par exemple « réponds en hexadécimal ».
- **Enchaîner les questions…** : Zéphyr répond question après question et clique « Suivant » tout seul. Pour tester un questionnaire à vérification statistique, règle le temps de réponse aléatoire (minimum et maximum) et le pourcentage d'erreurs volontaires. Chaque session est enregistrée en CSV dans `Documents\Zéphyr\sessions`.

## Raccourcis

**F5** lancer · **F7** résoudre un exercice · **F8** arrêter · **F9** fin d'enregistrement · **Ctrl+S** enregistrer · **Ctrl+Z** annuler · **Suppr** supprimer l'étape · **souris dans le coin haut-gauche** = arrêt d'urgence

## Bon à savoir

- Seul l'écran principal est pris en charge.
- Les captures d'écran envoyées à l'IA passent par l'API Anthropic. Fais attention si des données sensibles sont affichées.
- Les polices Fraunces et Work Sans sont chargées uniquement pour Zéphyr : rien n'est installé sur le PC. Elles sont sous licence OFL, les icônes viennent de Tabler (licence MIT).
