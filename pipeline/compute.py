"""Calcul des indicateurs définis dans config/indicators.toml, et validation contre MétéoSuisse.

Lance : python -m pipeline.compute
Produit :
  data/derived/indicators.json   séries annuelles par indicateur et par station
  report/validation.md / .json   comparaison avec les valeurs officielles MétéoSuisse

Code de sortie 1 si une validation officielle échoue : rien ne doit être publié dans ce cas.
Règles (voir indicators.toml) : année valide si ≥ 95 % des jours ont une valeur, aucune interpolation,
année en cours exclue des séries annuelles.
"""

from __future__ import annotations

import calendar
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from pipeline.data import ROOT, DataStore, load_config
from pipeline.stac import StacClient

DERIVED = ROOT / "data" / "derived"
REPORT = ROOT / "report"

OPS = {
    ">=": lambda v, t: v >= t,
    ">": lambda v, t: v > t,
    "<": lambda v, t: v < t,
    "<=": lambda v, t: v <= t,
}


# ---------------------------------------------------------------------------
# Périodes : année civile ou hiver (1er juillet → 30 juin, étiqueté par l'année de fin)
# ---------------------------------------------------------------------------

def period_of(d: date, season: str | None) -> int:
    if season == "winter":
        return d.year + 1 if d.month >= 7 else d.year
    return d.year


def period_days(p: int, season: str | None) -> int:
    if season == "winter":
        return (date(p, 7, 1) - date(p - 1, 7, 1)).days
    return 366 if calendar.isleap(p) else 365


def period_end(p: int, season: str | None) -> date:
    return date(p, 6, 30) if season == "winter" else date(p, 12, 31)


# ---------------------------------------------------------------------------
# Agrégations (fonctions pures, testées)
# ---------------------------------------------------------------------------

def aggregate(
    daily: dict[date, float],
    aggregation: str,
    *,
    condition: dict | None = None,
    season: str | None = None,
    start: int,
    last_complete: date,
    min_pct: float,
    scale: float = 1.0,
) -> dict:
    """Renvoie {"values": {période: valeur}, "excluded": {période: raison}}."""
    by_period: dict[int, list[tuple[date, float]]] = {}
    for d, v in daily.items():
        by_period.setdefault(period_of(d, season), []).append((d, v))

    test = None
    if condition:
        op, thr = OPS[condition["op"]], float(condition["threshold"])
        test = lambda v: op(v, thr)  # noqa: E731

    # plus longue série : calculée sur toute la chronologie, attribuée à la période où elle se termine
    runs_by_period: dict[int, int] = {}
    if aggregation == "longest_run":
        # Une série s'arrête à un jour qui ne remplit pas la condition ou à un jour manquant
        # (règle prudente : un trou n'est jamais compté comme sec).
        run, last_ok = 0, None

        def close() -> None:
            if run and last_ok is not None:
                p = period_of(last_ok, season)
                runs_by_period[p] = max(runs_by_period.get(p, 0), run)

        for d in sorted(daily):
            contiguous = last_ok is not None and (d - last_ok).days == 1
            if test(daily[d]):
                if not contiguous:
                    close()
                    run = 0
                run += 1
                last_ok = d
            else:
                close()
                run, last_ok = 0, None
        close()

    values: dict[int, float] = {}
    excluded: dict[int, str] = {}
    for p in sorted(by_period):
        if p < start:
            continue
        if period_end(p, season) > last_complete:
            excluded[p] = "période en cours"
            continue
        days = by_period[p]
        pct = 100 * len(days) / period_days(p, season)
        if pct < min_pct:
            excluded[p] = f"incomplète ({pct:.1f} % des jours)"
            continue
        vals = [v for _, v in days]
        if aggregation == "mean":
            r = sum(vals) / len(vals)
        elif aggregation == "sum":
            r = sum(vals)
        elif aggregation == "max":
            r = max(vals)
        elif aggregation == "count":
            r = sum(1 for v in vals if test(v))
        elif aggregation == "longest_run":
            r = runs_by_period.get(p, 0)
        else:
            raise ValueError(f"agrégation inconnue : {aggregation}")
        values[p] = round(r * scale, 4)
    return {"values": values, "excluded": excluded}


def compare(ours: dict[int, float], official: dict[int, float], tolerance: float) -> dict:
    years = sorted(set(ours) & set(official))
    diffs = [
        {"year": y, "ours": ours[y], "official": official[y], "diff": round(ours[y] - official[y], 4)}
        for y in years
        if abs(ours[y] - official[y]) > tolerance + 1e-9
    ]
    return {
        "years_compared": len(years),
        "first": years[0] if years else None,
        "last": years[-1] if years else None,
        "tolerance": tolerance,
        "mismatches": diffs,
        "ok": bool(years) and not diffs,
    }


# ---------------------------------------------------------------------------
# Exécution
# ---------------------------------------------------------------------------

def run(store: DataStore | None = None, today: date | None = None) -> int:
    sources = load_config("sources.toml")
    cfg = load_config("indicators.toml")
    defaults = cfg["defaults"]
    if store is None:
        api = sources["api"]
        client = StacClient(api["stac_root"], api["user_agent"], api["timeout_s"], api["max_retries"])
        store = DataStore(client, sources["collections"], ROOT / "data" / "raw")
    today = today or datetime.now(timezone.utc).date()
    last_complete = today - timedelta(days=1)  # « recent » s'arrête à hier

    out: dict = {"indicators": {}}
    validations: dict = {}
    errors: list[str] = []

    for ind in cfg["indicators"]:
        iid = ind["id"]
        print(f"== {iid}", flush=True)
        res: dict = {"name": ind["name"], "unit": ind["unit"], "series": {}, "official_long": {}}
        for s in ind["series"]:
            st = s["station"]
            try:
                daily = store.daily(s["collection"], st, s["param"])
            except (FileNotFoundError, OSError, ValueError) as e:
                errors.append(f"{iid}/{st}: {e}")
                continue
            agg = aggregate(
                daily,
                ind["aggregation"],
                condition=ind.get("condition"),
                season=ind.get("season"),
                start=s["start"],
                last_complete=last_complete,
                min_pct=defaults["min_completeness_year_pct"],
                scale=ind.get("scale", 1.0),
            )
            res["series"][st] = {
                "collection": s["collection"],
                "param": s["param"],
                "homogeneous": s.get("homogeneous", False),
                "manual_era_until": None if s.get("homogeneous") else defaults["manual_era_until"],
                **agg,
            }
        extra = ind.get("official_long", [])
        for o in extra if isinstance(extra, list) else [extra]:
            try:
                y = store.yearly(o["collection"], o["station"], o["param"])
            except (FileNotFoundError, OSError, ValueError) as e:
                errors.append(f"{iid}/officiel/{o['station']}: {e}")
                continue
            scale = ind.get("scale", 1.0)
            res["official_long"][o["station"]] = {
                "collection": o["collection"],
                "param": o["param"],
                "values": {yr: round(v * scale, 4) for yr, v in sorted(y.items()) if yr >= o["start"]},
            }
        if "validate" in ind:
            v = ind["validate"]
            ours = res["series"].get(v["station"], {}).get("values", {})
            try:
                official = store.yearly(v["collection"], v["station"], v["param"])
                validations[iid] = {"station": v["station"], "param": v["param"],
                                    **compare(ours, official, v["tolerance"])}
            except (FileNotFoundError, OSError, ValueError) as e:
                errors.append(f"{iid}/validation: {e}")
                validations[iid] = {"station": v["station"], "param": v["param"], "ok": False, "error": str(e)}
        out["indicators"][iid] = res

    out["generated_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out["last_complete_day"] = last_complete.isoformat()
    out["sources"] = store.provenance
    out["source_credit"] = "Source : MétéoSuisse"

    DERIVED.mkdir(parents=True, exist_ok=True)
    REPORT.mkdir(exist_ok=True)
    (DERIVED / "indicators.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    (REPORT / "validation.json").write_text(
        json.dumps({"validations": validations, "errors": errors}, ensure_ascii=False, indent=1, sort_keys=True),
        encoding="utf-8")
    md = report_md(out, validations, errors)
    (REPORT / "validation.md").write_text(md, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    print(md)
    failed = errors or any(not v.get("ok") for v in validations.values())
    return 1 if failed else 0


def report_md(out: dict, validations: dict, errors: list[str]) -> str:
    L = ["# Calcul des indicateurs et validation", "",
         f"Généré le {out['generated_utc']} (UTC), données jusqu'au {out['last_complete_day']}.", ""]
    if errors:
        L += ["## Erreurs", ""] + [f"- {e}" for e in errors] + [""]
    L += ["## Validation contre les valeurs officielles MétéoSuisse (Genève, série homogénéisée)", "",
          "| Indicateur | Officiel | Années comparées | Tolérance | Écarts | Résultat |",
          "|---|---|---|---|---|---|"]
    for iid, v in validations.items():
        if "error" in v:
            L.append(f"| {iid} | `{v['param']}` | — | — | — | erreur : {v['error']} |")
            continue
        span = f"{v['first']}–{v['last']} ({v['years_compared']})" if v["years_compared"] else "aucune"
        L.append(f"| {iid} | `{v['param']}` | {span} | {v['tolerance']} | {len(v['mismatches'])} | "
                 f"{'OK' if v['ok'] else 'ÉCHEC'} |")
    L.append("")
    for iid, v in validations.items():
        if v.get("mismatches"):
            L += [f"### Écarts : {iid}", "", "| Année | Nous | Officiel | Différence |", "|---|---|---|---|"]
            L += [f"| {m['year']} | {m['ours']} | {m['official']} | {m['diff']:+} |" for m in v["mismatches"][:30]]
            if len(v["mismatches"]) > 30:
                L.append(f"| … | {len(v['mismatches']) - 30} autres | | |")
            L.append("")
    L += ["## Aperçu des séries calculées", "",
          "| Indicateur | Station | Années | Première | Dernière | Exclues | Moyenne 1981–2010 | Moyenne 2015–2024 |",
          "|---|---|---|---|---|---|---|---|"]
    for iid, ind in out["indicators"].items():
        for st, s in ind["series"].items():
            vals = s["values"]
            if not vals:
                L.append(f"| {iid} | {st} | 0 | | | {len(s['excluded'])} | | |")
                continue
            ref = [x for y, x in vals.items() if 1981 <= y <= 2010]
            rec = [x for y, x in vals.items() if 2015 <= y <= 2024]
            m = lambda xs: f"{sum(xs) / len(xs):.2f} ({len(xs)} ans)" if xs else "—"  # noqa: E731
            L.append(f"| {iid} | {st} | {len(vals)} | {min(vals)} | {max(vals)} | "
                     f"{len(s['excluded'])} | {m(ref)} | {m(rec)} |")
    L.append("")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    sys.exit(run())
