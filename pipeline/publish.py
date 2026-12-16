"""Assemble le site à publier : site/ + données calculées → _site/

Lance : python -m pipeline.publish   (après python -m pipeline.compute)
Refuse de publier si les données manquent, si la validation n'est pas verte ou si un fichier est trop lourd.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE_SRC = ROOT / "site"
DERIVED = ROOT / "data" / "derived"
OUT = ROOT / "_site"
MAX_JSON_BYTES = 400_000  # objectif : page complète de moins de 500 Ko


def build(require_valid: bool = True) -> list[str]:
    problems: list[str] = []
    climat, manifest = DERIVED / "climat.json", DERIVED / "manifest.json"
    for f in (climat, manifest):
        if not f.exists():
            problems.append(f"fichier manquant : {f.relative_to(ROOT)}")
    if problems:
        return problems
    m = json.loads(manifest.read_text(encoding="utf-8"))
    if not m.get("data_until"):
        problems.append("manifest.json : date des données absente")
    if require_valid and not m.get("validation_ok"):
        problems.append("validation non verte : publication refusée")
    data = json.loads(climat.read_text(encoding="utf-8"))
    for key in ("indicators", "monthly", "zones", "stations", "reference", "validations"):
        if key not in data:
            problems.append(f"climat.json : clé « {key} » absente")
    if climat.stat().st_size > MAX_JSON_BYTES:
        problems.append(f"climat.json trop lourd ({climat.stat().st_size} octets > {MAX_JSON_BYTES})")
    if problems:
        return problems

    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(SITE_SRC, OUT)
    (OUT / "data").mkdir(exist_ok=True)
    shutil.copy2(climat, OUT / "data" / "climat.json")
    shutil.copy2(manifest, OUT / "data" / "manifest.json")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")  # servir les fichiers tels quels
    total = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"Site assemblé dans {OUT.relative_to(ROOT)} : {total / 1000:.0f} Ko")
    return []


if __name__ == "__main__":
    errs = build(require_valid="--allow-invalid" not in sys.argv)
    for e in errs:
        print(f"ERREUR : {e}", file=sys.stderr)
    sys.exit(1 if errs else 0)
