"""Inventaire réel des données disponibles pour Climat La Côte.

Lance : python -m pipeline.inventory
Produit : report/inventory.md et report/inventory.json
(et le résumé de la tâche GitHub Actions si GITHUB_STEP_SUMMARY est défini).

Ne calcule aucun indicateur : il vérifie seulement ce qui existe, depuis quand,
et où sont les trous. C'est la base pour figer stations et indicateurs.
"""

from __future__ import annotations

import csv
import io
import json
import os
import sys
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from pipeline.stac import Asset, StacClient, StacError

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
REPORT = ROOT / "report"
# Encodage : Windows-1252 pour les séries de mesure, UTF-8 pour certaines métadonnées (CH2025).
# On essaie UTF-8 strict d'abord : un fichier Windows-1252 avec accents n'est presque jamais de l'UTF-8 valide.
ENCODINGS = ("utf-8-sig", "cp1252")
TS_COL = "reference_timestamp"


# ---------------------------------------------------------------------------
# Lecture des CSV MétéoSuisse
# ---------------------------------------------------------------------------

def decode(raw: bytes) -> str:
    for enc in ENCODINGS:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("encodage inconnu")


def read_csv(path: Path) -> list[dict]:
    return list(csv.DictReader(io.StringIO(decode(path.read_bytes())), delimiter=";"))


def parse_day(ts: str) -> date:
    # format « jj.mm.aaaa HH:MM », UTC ; pour les valeurs journalières, début du jour
    return datetime.strptime(ts.strip(), "%d.%m.%Y %H:%M").date()


def daily_coverage(rows: list[dict], params: list[str], yearly: bool = False) -> dict:
    """Pour chaque paramètre : premier et dernier jour (ou année) avec valeur, nombre de valeurs,
    valeurs manquantes entre les deux, plus long trou (en jours, ou en années si yearly)."""
    out: dict[str, dict] = {}
    if not rows:
        return out
    if TS_COL not in rows[0]:
        raise ValueError(f"Colonne {TS_COL} absente ; colonnes : {list(rows[0])[:8]}")
    present_cols = set(rows[0])
    for p in params:
        if p not in present_cols:
            out[p] = {"status": "colonne absente"}
            continue
        days = sorted({parse_day(r[TS_COL]) for r in rows if (r.get(p) or "").strip() != ""})
        if not days:
            out[p] = {"status": "colonne vide (non mesuré)"}
            continue
        if yearly:
            steps = [d.year for d in days]
            expected = steps[-1] - steps[0] + 1
        else:
            steps = [d.toordinal() for d in days]
            expected = steps[-1] - steps[0] + 1
        longest_gap, gap_start = 0, None
        for a, b in zip(days, days[1:]):
            g = (b.year - a.year - 1) if yearly else (b - a).days - 1
            if g > longest_gap:
                longest_gap = g
                gap_start = date(a.year + 1, 1, 1) if yearly else a + timedelta(days=1)
        out[p] = {
            "status": "ok",
            "first": days[0].isoformat(),
            "last": days[-1].isoformat(),
            "n_values": len(days),
            "missing_days": expected - len(days),
            "completeness_pct": round(100 * len(days) / expected, 2),
            "longest_gap_days": longest_gap,
            "gap_unit": "an" if yearly else "j",
            "longest_gap_start": gap_start.isoformat() if gap_start else None,
        }
    return out


# ---------------------------------------------------------------------------
# Inventaire
# ---------------------------------------------------------------------------

def pick_meta(assets: dict[str, Asset], kind: str) -> Asset | None:
    for name, a in assets.items():
        if name.endswith(f"_meta_{kind}.csv"):
            return a
    return None


def station_file(assets: dict[str, Asset], station: str, suffix: str) -> Asset | None:
    target = f"_{station.lower()}_{suffix}.csv"
    for name, a in assets.items():
        if name.lower().endswith(target):
            return a
    return None


def run() -> int:
    cfg = tomllib.loads((ROOT / "config" / "sources.toml").read_text(encoding="utf-8"))
    api = cfg["api"]
    client = StacClient(api["stac_root"], api["user_agent"], api["timeout_s"], api["max_retries"])

    report: dict = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "collections": {},
        "errors": [],
    }

    for key, col in cfg["collections"].items():
        cid = col["id"]
        print(f"== {key} ({cid})", flush=True)
        entry: dict = {"id": cid, "title": col["title"], "meta": {}, "stations": {}}
        report["collections"][key] = entry
        coll_dir = RAW / key

        # 1. Métadonnées de la collection
        try:
            c_assets = client.collection_assets(cid)
        except (StacError, FileNotFoundError) as e:
            report["errors"].append(f"{key}: collection illisible ({e})")
            continue
        meta_rows: dict[str, list[dict]] = {}
        for kind in ("stations", "parameters", "datainventory"):
            a = pick_meta(c_assets, kind)
            if not a:
                entry["meta"][kind] = "absent"
                continue
            try:
                info = client.download(a, coll_dir / "meta" / Path(a.href).name)
                entry["meta"][kind] = info
                meta_rows[kind] = read_csv(coll_dir / "meta" / Path(a.href).name)
            except (StacError, FileNotFoundError, ValueError) as e:
                entry["meta"][kind] = f"erreur : {e}"
                report["errors"].append(f"{key}/meta_{kind}: {e}")

        for st in col["stations"]:
            print(f"   - {st}", flush=True)
            s: dict = {}
            entry["stations"][st] = s

            # 2. Ce que disent les métadonnées
            s["meta_station"] = next(
                (r for r in meta_rows.get("stations", [])
                 if (r.get("station_abbr") or next(iter(r.values()), "") or "").strip().upper() == st),
                None,
            )
            inv = [r for r in meta_rows.get("datainventory", []) if r.get("station_abbr", "").upper() == st]
            wanted = set(col["params_daily"]) | set(col.get("params_yearly", []))
            s["meta_inventory"] = {
                r.get("parameter_shortname"): {"data_since": r.get("data_since"), "data_till": r.get("data_till")}
                for r in inv
                if not wanted or r.get("parameter_shortname") in wanted
            }
            s["meta_inventory_param_count"] = len(inv)

            # 3. Fichiers réellement publiés
            try:
                assets = client.item_assets(cid, st)
            except StacError as e:
                s["error"] = str(e)
                report["errors"].append(f"{key}/{st}: {e}")
                continue
            if assets is None:
                s["published"] = False
                continue
            s["published"] = True
            s["asset_names"] = sorted(assets)

            # 4. Téléchargement et couverture réelle des valeurs journalières
            daily_rows: list[dict] = []
            yearly_rows: list[dict] = []
            s["files"] = {}
            for suffix in col["files"]:
                a = station_file(assets, st, suffix)
                if not a:
                    s["files"][suffix] = "absent"
                    continue
                dest = coll_dir / st.lower() / Path(a.href).name
                try:
                    s["files"][suffix] = client.download(a, dest)
                except (StacError, FileNotFoundError) as e:
                    s["files"][suffix] = f"erreur : {e}"
                    report["errors"].append(f"{key}/{st}/{suffix}: {e}")
                    continue
                if suffix.startswith("d_"):
                    daily_rows.extend(read_csv(dest))
                elif suffix == "y":
                    yearly_rows.extend(read_csv(dest))
            if col["params_daily"]:
                try:
                    s["daily_coverage"] = daily_coverage(daily_rows, col["params_daily"])
                except ValueError as e:
                    s["daily_coverage"] = {"error": str(e)}
                    report["errors"].append(f"{key}/{st}: {e}")
            if col.get("params_yearly"):
                try:
                    s["yearly_coverage"] = daily_coverage(yearly_rows, col["params_yearly"], yearly=True)
                except ValueError as e:
                    s["yearly_coverage"] = {"error": str(e)}
                    report["errors"].append(f"{key}/{st}: {e}")

    REPORT.mkdir(exist_ok=True)
    (REPORT / "inventory.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    md = to_markdown(report)
    (REPORT / "inventory.md").write_text(md, encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(md)
    print(md)
    # Inventaire détaillé des scénarios CH2025 (téléchargement et lecture des séries)
    if "--sans-ch2025" not in sys.argv:
        from pipeline import ch2025
        ch2025.run()
    return 0


# ---------------------------------------------------------------------------
# Rapport
# ---------------------------------------------------------------------------

def _meta_station_line(row: dict | None) -> str:
    if not row:
        return "absente des métadonnées"
    name = next((v for k, v in row.items() if k.startswith("station_name")), "")
    since = next((v for k, v in row.items() if "data_since" in k), "")
    alt = next((v for k, v in row.items() if "height" in k), "")
    return f"{name}, données depuis {since}, altitude {alt} m"


def to_markdown(rep: dict) -> str:
    L = ["# Inventaire des données Climat La Côte", "", f"Généré le {rep['generated_utc']} (UTC).", ""]
    if rep["errors"]:
        L += ["## Erreurs", ""] + [f"- {e}" for e in rep["errors"]] + [""]
    for key, col in rep["collections"].items():
        L += [f"## {col['title']} (`{col['id']}`)", ""]
        for st, s in col["stations"].items():
            L += [f"### {st} : {_meta_station_line(s.get('meta_station'))}", ""]
            if s.get("published") is False:
                L += ["Pas d'item STAC pour cette station dans cette collection.", ""]
                continue
            if "error" in s:
                L += [f"Erreur : {s['error']}", ""]
                continue
            files = s.get("files", {})
            if files:
                L += ["Fichiers : " + ", ".join(
                    f"`{k}` {'ok' if isinstance(v, dict) else v}" for k, v in files.items()), ""]
            elif s.get("asset_names"):
                L += [f"{len(s['asset_names'])} fichiers publiés, par ex. : "
                      + ", ".join(f"`{n}`" for n in s["asset_names"][:6]), ""]
            for cov_key, label in (("daily_coverage", "jour"), ("yearly_coverage", "année")):
                cov = s.get(cov_key) or {}
                if not cov:
                    continue
                L += [f"| Paramètre ({label}) | Métadonnées : depuis | Données : début | Fin | Complétude | Plus long trou |",
                      "|---|---|---|---|---|---|"]
                for p, c in cov.items():
                    since = (s["meta_inventory"].get(p) or {}).get("data_since") or "—"
                    if not isinstance(c, dict) or c.get("status") != "ok":
                        status = c.get("status", c) if isinstance(c, dict) else c
                        L.append(f"| `{p}` | {since} | {status} | | | |")
                    else:
                        gap = (f"{c['longest_gap_days']} {c['gap_unit']} dès {c['longest_gap_start']}"
                               if c["longest_gap_days"] else "aucun")
                        L.append(f"| `{p}` | {since} | {c['first']} | {c['last']} | "
                                 f"{c['completeness_pct']} % | {gap} |")
                L.append("")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    sys.exit(run())
