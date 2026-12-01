"""Affiche la section du CHANGELOG correspondant à une version (pour la Release GitHub)."""
import os
import re
import sys

v = sys.argv[1] if len(sys.argv) > 1 else ""
path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "CHANGELOG.md")
text = open(path, encoding="utf-8").read()
m = re.search(rf"^## \[?v?{re.escape(v)}\]?.*?$(.*?)(?=^## |\Z)", text, re.M | re.S)
sys.stdout.reconfigure(encoding="utf-8")
print(m.group(1).strip() if m else "Améliorations et corrections.")
