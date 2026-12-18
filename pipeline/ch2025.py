"""Lecture des scénarios Climat CH2025 (DAILY-LOCAL, séries journalières par station) et inventaire.

Format (documentation CH2025 v1.1) : un CSV par station, variable et niveau de réchauffement mondial
(GWL1.5, 2.0, 2.5, 3.0) plus la période de référence 1991–2020 (ref91-20). En-tête de métadonnées
(≈ 23 lignes), puis une colonne de dates et une colonne par chaîne de modèles (RCM_GCM), séparateur « ; »,
valeurs manquantes « NA ». Chaque fichier couvre 30 ans dans un calendrier générique sans années
bissextiles (0001-01-01 → 0030-12-31) : les périodes GWL ne se mettent pas bout à bout.

Lance : python -m pipeline.ch2025   →   report/ch2025.md, report/ch2025.json
"""

from __future__ import annotations

import json
import os
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.data import ROOT, DataStore, load_config
from pipeline.inventory import decode
from pipeline.stac import StacClient, StacError

COLLECTION = "ch.meteoschweiz.ogd-climate-scenarios-ch2025"
PERIODS = ["ref91-20", "gwl1.5", "gwl2.0", "gwl2.5", "gwl3.0"]
DATE_RE = re.compile(r"^\s*\"?(\d{1,4})-(\d{2})-(\d{2})")
RAW = ROOT / "data" / "raw" / "ch2025"
REPORT = ROOT / "report"


@dataclass
class Scenario:
    meta: list[str]                       # lignes d'en-tête (métadonnées)
    chains: list[str]                     # noms des chaînes de modèles
    days: list[tuple[int, int, int]]      # (année générique, mois, jour)
    values: dict[str, list[float | None]] = field(default_factory=dict)  # chaîne → valeurs


def parse(text: str) -> Scenario:
    """Trouve la première ligne de données (date en 1re colonne) ; la ligne précédente donne les colonnes."""
    lines = text.splitlines()
    first = next((i for i, l in enumerate(lines) if DATE_RE.match(l.split(";")[0])), None)
    if first is None or first == 0:
        raise ValueError("aucune ligne de données datée trouvée")
    header = [c.strip().strip('"') for c in lines[first - 1].split(";")]
    chains = header[1:]
    sc = Scenario(meta=[l for l in lines[: first - 1] if l.strip()], chains=chains, days=[],
                  values={c: [] for c in chains})
    for l in lines[first:]:
        if not l.strip():
            continue
        cells = l.split(";")
        m = DATE_RE.match(cells[0])
        if not m:
            continue
        sc.days.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
        for c, raw in zip(chains, cells[1:]):
            raw = raw.strip().strip('"')
            try:
                sc.values[c].append(None if raw in ("", "NA") else float(raw))
            except ValueError:
                sc.values[c].append(None)
    return sc


def per_year(sc: Scenario, chain: str, fn) -> list[float]:
    """Applique fn à chaque année (générique) complète de la chaîne ; renvoie la liste des valeurs annuelles."""
    by_year: dict[int, list[float]] = {}
    missing: dict[int, int] = {}
    for (y, _, _), v in zip(sc.days, sc.values[chain]):
        if v is None:
            missing[y] = missing.get(y, 0) + 1
        else:
            by_year.setdefault(y, []).append(v)
    # même règle que les observations : au moins 95 % des 365 jours
    return [fn(v) for y, v in sorted(by_year.items()) if len(v) >= 0.95 * 365]


def ensemble(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    q = statistics.quantiles(values, n=20, method="inclusive") if len(values) >= 2 else [values[0]] * 19
    return {"n": len(values), "median": statistics.median(values), "p10": q[1], "p90": q[17],
            "min": min(values), "max": max(values)}


# Indicateurs d'aperçu (mêmes seuils que les observations)
PREVIEW = {
    "tas": [("temp_moyenne_annuelle", "Température moyenne annuelle (°C)", lambda v: sum(v) / len(v))],
    "tasmax": [("jours_ete", "Jours d'été (max ≥ 25 °C)", lambda v: sum(x >= 25.0 for x in v)),
               ("jours_canicule", "Jours de canicule (max ≥ 30 °C)", lambda v: sum(x >= 30.0 for x in v))],
    "tasmin": [("nuits_tropicales", "Nuits tropicales (min ≥ 20 °C)", lambda v: sum(x >= 20.0 for x in v)),
               ("jours_gel", "Jours de gel (min < 0 °C)", lambda v: sum(x < 0.0 for x in v))],
    "pr": [("pluie_annuelle", "Cumul annuel de pluie (mm)", sum),
           ("pluie_max_journaliere", "Plus forte pluie en un jour (mm)", max)],
}


def observed_1991_2020(store: DataStore) -> dict:
    """Moyennes observées 1991–2020 des mêmes indicateurs, pour la comparaison avec ref91-20."""
    from datetime import date
    from pipeline.compute import aggregate
    cfg = {i["id"]: i for i in load_config("indicators.toml")["indicators"]}
    out: dict = {}
    for iid in ("temp_moyenne_annuelle", "jours_ete", "jours_canicule", "nuits_tropicales", "jours_gel",
                "pluie_annuelle", "pluie_max_journaliere"):
        ind = cfg[iid]
        for s in ind["series"]:
            try:
                if s.get("yearly"):
                    vals = store.yearly(s["collection"], s["station"], s["param"])
                else:
                    vals = aggregate(store.daily(s["collection"], s["station"], s["param"]), ind["aggregation"],
                                     condition=ind.get("condition"), start=1991, last_complete=date(2020, 12, 31),
                                     min_pct=95)["values"]
            except (FileNotFoundError, OSError, ValueError, StacError):
                continue
            v = [x for y, x in vals.items() if 1991 <= int(y) <= 2020]
            if len(v) >= 24:
                out.setdefault(s["station"], {})[iid] = sum(v) / len(v)
    return out


def run() -> int:
    sources = load_config("sources.toml")
    api = sources["api"]
    client = StacClient(api["stac_root"], api["user_agent"], api["timeout_s"], api["max_retries"])
    stations = {"GVE": ["tas", "tasmax", "tasmin", "pr"], "CGI": ["tas", "tasmax", "tasmin", "pr"],
                "DOL": ["tas", "tasmax", "tasmin", "pr"], "LON": ["pr"]}
    rep: dict = {"stations": {}, "errors": []}
    for st, variables in stations.items():
        print(f"== {st}", flush=True)
        srep: dict = {"files": {}, "preview": {}}
        rep["stations"][st] = srep
        assets = client.item_assets(COLLECTION, st)
        if assets is None:
            rep["errors"].append(f"{st}: station absente de CH2025")
            continue
        srep["variables_published"] = sorted({n.split("_")[-2] for n in assets if n.endswith(".csv")})
        for var in variables:
            for per in PERIODS:
                name = f"ogd-climate-scenarios-ch2025_{st.lower()}_{var}_{per}.csv"
                a = assets.get(name)
                key = f"{var}_{per}"
                if a is None:
                    srep["files"][key] = {"status": "absent"}
                    continue
                try:
                    info = client.download(a, RAW / st.lower() / name)
                    sc = parse(decode((RAW / st.lower() / name).read_bytes()))
                except (StacError, FileNotFoundError, ValueError) as e:
                    srep["files"][key] = {"status": f"erreur : {e}"}
                    rep["errors"].append(f"{st}/{key}: {e}")
                    continue
                na = {c: sum(v is None for v in sc.values[c]) for c in sc.chains}
                srep["files"][key] = {
                    "status": "ok", "bytes": info["bytes"], "chains": len(sc.chains), "chain_names": sc.chains,
                    "days": len(sc.days), "first": "%04d-%02d-%02d" % sc.days[0], "last": "%04d-%02d-%02d" % sc.days[-1],
                    "na_max_per_chain": max(na.values()) if na else 0, "meta": sc.meta[:30],
                }
                for iid, label, fn in PREVIEW.get(var, []):
                    chain_means = []
                    for c in sc.chains:
                        yv = per_year(sc, c, fn)
                        if len(yv) >= 24:
                            chain_means.append(sum(yv) / len(yv))
                    srep["preview"].setdefault(iid, {"label": label})[per] = ensemble(chain_means)
        # tasmin > tasmax (signalé par la documentation)
        try:
            for per in PERIODS:
                tn = parse(decode((RAW / st.lower() / f"ogd-climate-scenarios-ch2025_{st.lower()}_tasmin_{per}.csv").read_bytes()))
                tx = parse(decode((RAW / st.lower() / f"ogd-climate-scenarios-ch2025_{st.lower()}_tasmax_{per}.csv").read_bytes()))
                bad = sum(1 for c in tn.chains if c in tx.values
                          for a, b in zip(tn.values[c], tx.values[c]) if a is not None and b is not None and a > b)
                srep.setdefault("tasmin_gt_tasmax", {})[per] = bad
        except (FileNotFoundError, ValueError):
            pass

    store = DataStore(client, sources["collections"], ROOT / "data" / "raw")
    try:
        rep["observed_1991_2020"] = observed_1991_2020(store)
    except Exception as e:  # l'aperçu observé ne doit pas bloquer l'inventaire
        rep["errors"].append(f"observations 1991–2020 : {e}")
        rep["observed_1991_2020"] = {}

    REPORT.mkdir(exist_ok=True)
    (REPORT / "ch2025.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    md = to_md(rep)
    (REPORT / "ch2025.md").write_text(md, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    print(md)
    return 0


def to_md(rep: dict) -> str:
    f = lambda x, d=1: "—" if x is None else f"{x:.{d}f}"  # noqa: E731
    L = ["# Inventaire Climat CH2025 (DAILY-LOCAL)", ""]
    if rep["errors"]:
        L += ["## Erreurs", ""] + [f"- {e}" for e in rep["errors"]] + [""]
    obs = rep.get("observed_1991_2020", {})
    for st, s in rep["stations"].items():
        L += [f"## {st}", "", f"Variables publiées : {', '.join(s.get('variables_published', []))}", "",
              "| Fichier | Chaînes | Jours | Du | Au | NA max / chaîne |", "|---|---|---|---|---|---|"]
        for k, v in s["files"].items():
            if v.get("status") != "ok":
                L.append(f"| {k} | {v.get('status')} | | | | |")
            else:
                L.append(f"| {k} | {v['chains']} | {v['days']} | {v['first']} | {v['last']} | {v['na_max_per_chain']} |")
        if s.get("tasmin_gt_tasmax"):
            L += ["", "Jours où tasmin > tasmax (toutes chaînes) : " +
                  ", ".join(f"{p} {n}" for p, n in s["tasmin_gt_tasmax"].items())]
        if s["preview"]:
            L += ["", "Aperçu (moyenne sur 30 ans de chaque chaîne, puis médiane [p10–p90] de l'ensemble) :", "",
                  "| Indicateur | Observé 1991–2020 | ref91-20 | +1,5 °C | +2 °C | +2,5 °C | +3 °C |",
                  "|---|---|---|---|---|---|---|"]
            for iid, p in s["preview"].items():
                d = 1 if iid != "pluie_annuelle" else 0
                cells = [f"{f(p[per]['median'], d)} [{f(p[per]['p10'], d)}–{f(p[per]['p90'], d)}] (n={p[per]['n']})"
                         if per in p and p[per].get("n") else "—" for per in PERIODS]
                L.append(f"| {p['label']} | {f(obs.get(st, {}).get(iid), d)} | " + " | ".join(cells) + " |")
        first_ok = next((v for v in s["files"].values() if v.get("status") == "ok"), None)
        if first_ok:
            L += ["", "<details><summary>Chaînes et métadonnées d'en-tête (premier fichier)</summary>", "",
                  "Chaînes : " + ", ".join(first_ok["chain_names"]), "", "```"] + first_ok["meta"] + ["```", "</details>"]
        L.append("")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    sys.exit(run())
