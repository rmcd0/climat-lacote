"""Calcul des indicateurs définis dans config/indicators.toml, et validation contre MétéoSuisse.

Lance : python -m pipeline.compute
Produit :
  data/derived/climat.json       ce que lit le site : indicateurs, séries mensuelles, stations, zones,
                                 validations. Contenu stable : ne change que si les données changent.
  data/derived/manifest.json     date de génération, version du code, fichiers sources et empreintes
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
    run_boundary: str = "end",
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
        # run_boundary : « end » = série attribuée à l'année où elle se termine ;
        # « start » = à l'année où elle commence ; « split » = coupée au 31 décembre.
        state = {"run": 0, "first": None, "last": None}

        def close() -> None:
            if state["run"]:
                anchor = state["first"] if run_boundary == "start" else state["last"]
                p = period_of(anchor, season)
                runs_by_period[p] = max(runs_by_period.get(p, 0), state["run"])
            state.update(run=0, first=None, last=None)

        for d in sorted(daily):
            last = state["last"]
            contiguous = last is not None and (d - last).days == 1
            if run_boundary == "split" and contiguous and period_of(d, season) != period_of(last, season):
                contiguous = False
            if test(daily[d]):
                if not contiguous:
                    close()
                    state["first"] = d
                state["run"] += 1
                state["last"] = d
            else:
                close()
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


def compare(ours: dict[int, float], official: dict[int, float], tolerance: float,
            known: dict[int, str] | None = None) -> dict:
    """Compare deux séries annuelles. « known » : écarts connus et documentés (année → raison),
    signalés à part ; tout autre écart fait échouer la validation."""
    known = known or {}
    years = sorted(set(ours) & set(official))
    all_diffs = [
        {"year": y, "ours": ours[y], "official": official[y], "diff": round(ours[y] - official[y], 4)}
        for y in years
        if abs(ours[y] - official[y]) > tolerance + 1e-9
    ]
    diffs = [d for d in all_diffs if d["year"] not in known]
    known_hit = [{**d, "reason": known[d["year"]]} for d in all_diffs if d["year"] in known]
    return {
        "years_compared": len(years),
        "first": years[0] if years else None,
        "last": years[-1] if years else None,
        "tolerance": tolerance,
        "mismatches": diffs,
        "known_differences": known_hit,
        "ok": bool(years) and not diffs,
    }


def apply_revision(cmp: dict, revision: dict, sha256: str, max_diff: float) -> dict:
    """Révision MétéoSuisse en cours : tant que le fichier désigné est celui d'avant la révision (même
    empreinte), les écarts jusqu'à max_diff sont signalés (« pending ») sans bloquer. Au-delà, ou dès que
    le fichier a changé, la comparaison stricte s'applique."""
    if sha256 != revision["sha256"]:
        return {**cmp, "revision_expired": True}
    pending = [d for d in cmp["mismatches"] if abs(d["diff"]) <= max_diff]
    left = [d for d in cmp["mismatches"] if abs(d["diff"]) > max_diff]
    if not pending:
        return cmp
    return {**cmp, "mismatches": left, "ok": bool(cmp["years_compared"]) and not left,
            "pending": pending, "pending_since": revision["since"], "pending_reason": revision["reason"]}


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
    diagnostics: dict = {}
    errors: list[str] = []

    for ind in cfg["indicators"]:
        iid = ind["id"]
        print(f"== {iid}", flush=True)
        res: dict = {
            "name": ind["name"], "unit": ind["unit"], "aggregation": ind["aggregation"],
            "condition": ind.get("condition"), "season": ind.get("season"),
            "run_boundary": ind.get("run_boundary") if ind["aggregation"] == "longest_run" else None,
            "series": {}, "official_long": {},
        }
        def compute_series(s: dict) -> dict:
            if s.get("yearly"):
                # valeur annuelle officielle utilisée telle quelle (ex. moyenne homogénéisée NBCN)
                y = store.yearly(s["collection"], s["station"], s["param"])
                last_year = last_complete.year if last_complete.month == 12 and last_complete.day == 31 \
                    else last_complete.year - 1
                return {"values": {yr: round(v * ind.get("scale", 1.0), 4) for yr, v in sorted(y.items())
                                   if s["start"] <= yr <= last_year},
                        "excluded": {}}
            daily = store.daily(s["collection"], s["station"], s["param"])
            return aggregate(
                daily,
                ind["aggregation"],
                condition=ind.get("condition"),
                season=ind.get("season"),
                start=s["start"],
                last_complete=last_complete,
                min_pct=defaults["min_completeness_year_pct"],
                scale=ind.get("scale", 1.0),
                run_boundary=s.get("run_boundary", ind.get("run_boundary", "end")),
            )

        for s in ind["series"]:
            st = s["station"]
            try:
                agg = compute_series(s)
            except (FileNotFoundError, OSError, ValueError) as e:
                errors.append(f"{iid}/{st}: {e}")
                continue
            res["series"][st] = {
                "collection": s["collection"],
                "param": s["param"],
                "start": s["start"],
                "official_value": bool(s.get("yearly")),
                "homogeneous": s.get("homogeneous", False),
                # relevés manuels avant l'automatisation : ne concerne que les stations automatiques (SMN)
                "manual_era_until": defaults["manual_era_until"] if s["collection"] == "smn" else None,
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
        vlist = ind.get("validate", [])
        for v in vlist if isinstance(vlist, list) else [vlist]:
            vkey = f"{iid} ({v['station']})"
            official = None
            try:
                if "recompute" in v:
                    # contrôle de cohérence : notre calcul depuis les jours, face à la valeur officielle publiée
                    ours = compute_series({**v["recompute"], "station": v["station"]})["values"]
                else:
                    ours = res["series"].get(v["station"], {}).get("values", {})
                official = store.yearly(v["collection"], v["station"], v["param"])
                known = {int(k): r for k, r in v.get("known_differences", {}).items()}
                cmp = compare(ours, official, v["tolerance"], known)
                if "revision" in v:
                    rev = cfg["revisions"][v["revision"]]
                    cmp = apply_revision(cmp, rev, store.sha256(rev["collection"], rev["station"], rev["file"]),
                                         v["revision_max_diff"])
                validations[vkey] = {"station": v["station"], "param": v["param"], **cmp}
            except (FileNotFoundError, OSError, ValueError) as e:
                errors.append(f"{vkey}/validation: {e}")
                validations[vkey] = {"station": v["station"], "param": v["param"], "ok": False, "error": str(e)}
            # Variantes de diagnostic : même indicateur, autre source ou autre règle, comparé au même officiel.
            # Sert à trouver la règle de MétéoSuisse ; n'influence ni les résultats ni le succès de l'exécution.
            for var in ind.get("diagnose", []) if official is not None else []:
                base = next((s for s in ind["series"] if s["station"] == v["station"]), None)
                if base is None:
                    continue
                spec = {**base, **var}
                label = ", ".join(f"{k}={val}" for k, val in var.items())
                try:
                    cmp = compare(compute_series(spec)["values"], official, v["tolerance"])
                    diagnostics.setdefault(vkey, []).append({"variant": label, **cmp})
                except (FileNotFoundError, OSError, ValueError) as e:
                    diagnostics.setdefault(vkey, []).append({"variant": label, "error": str(e)})
        out["indicators"][iid] = res

    # Séries mensuelles officielles de température (saisons, « Où en est l'année ? »)
    zones_cfg = load_config("zones.toml")
    out["monthly"] = {}
    for z in zones_cfg["zones"]:
        st, m = z["temperature"], z["monthly"]
        try:
            out["monthly"][st] = {"collection": m["collection"], "param": m["param"],
                                  "values": dict(sorted(store.monthly(m["collection"], st, m["param"]).items()))}
        except (FileNotFoundError, OSError, ValueError) as e:
            errors.append(f"mensuel/{st}: {e}")
    out["zones"] = zones_cfg["zones"]
    out["stations"] = zones_cfg["stations"]
    out["reference"] = zones_cfg["reference"]
    out["defaults"] = defaults
    out["validations"] = {
        k: {"station": v["station"], "param": v["param"], "ok": v.get("ok", False),
            "first": v.get("first"), "last": v.get("last"), "years_compared": v.get("years_compared", 0),
            "tolerance": v.get("tolerance"), "mismatches": len(v.get("mismatches", [])),
            "known_differences": v.get("known_differences", []),
            **({"pending": len(v["pending"]), "pending_since": v["pending_since"],
                "pending_reason": v["pending_reason"]} if v.get("pending") else {})}
        for k, v in validations.items()
    }
    out["order"] = [i["id"] for i in cfg["indicators"]]  # ordre d'affichage = ordre de indicators.toml
    out["source_credit"] = "Source : MétéoSuisse"

    manifest = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_until": last_complete.isoformat(),
        "code_version": os.environ.get("GITHUB_SHA", "local"),
        "run_url": (f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/"
                    f"{os.environ['GITHUB_RUN_ID']}") if os.environ.get("GITHUB_RUN_ID") else None,
        "validation_ok": not errors and all(v.get("ok") for v in validations.values()),
        "sources": sorted(store.provenance, key=lambda x: (x.get("collection", ""), x.get("station", ""),
                                                           x.get("file", ""))),
        "source_credit": "Source : MétéoSuisse",
    }
    out["generated_utc"] = manifest["generated_utc"]  # pour le rapport seulement, retirés avant écriture :
    out["data_until"] = manifest["data_until"]        # climat.json ne doit changer que si les chiffres changent

    DERIVED.mkdir(parents=True, exist_ok=True)
    REPORT.mkdir(exist_ok=True)
    stable = {k: v for k, v in out.items() if k not in ("generated_utc", "data_until")}
    (DERIVED / "climat.json").write_text(
        json.dumps(stable, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    (DERIVED / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    (REPORT / "validation.json").write_text(
        json.dumps({"validations": validations, "diagnostics": diagnostics, "errors": errors}, ensure_ascii=False, indent=1, sort_keys=True),
        encoding="utf-8")
    md = report_md(out, validations, errors, diagnostics)
    (REPORT / "validation.md").write_text(md, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    print(md)
    failed = errors or any(not v.get("ok") for v in validations.values())
    return 1 if failed else 0


def report_md(out: dict, validations: dict, errors: list[str], diagnostics: dict | None = None) -> str:
    L = ["# Calcul des indicateurs et validation", "",
         f"Généré le {out['generated_utc']} (UTC), données jusqu'au {out['data_until']}.", ""]
    if errors:
        L += ["## Erreurs", ""] + [f"- {e}" for e in errors] + [""]
    L += ["## Validation contre les valeurs officielles MétéoSuisse", "",
          "| Indicateur | Officiel | Années comparées | Tolérance | Écarts | Écarts connus | Révision en cours | Résultat |",
          "|---|---|---|---|---|---|---|---|"]
    for iid, v in validations.items():
        if "error" in v:
            L.append(f"| {iid} | `{v['param']}` | — | — | — | — | — | erreur : {v['error']} |")
            continue
        span = f"{v['first']}–{v['last']} ({v['years_compared']})" if v["years_compared"] else "aucune"
        L.append(f"| {iid} | `{v['param']}` | {span} | {v['tolerance']} | {len(v['mismatches'])} | "
                 f"{len(v.get('known_differences', []))} | {len(v.get('pending', []))} | "
                 f"{'ÉCHEC' if not v['ok'] else 'OK, révision en cours' if v.get('pending') else 'OK'} |")
    L.append("")
    if any(v.get("revision_expired") for v in validations.values()):
        L += ["**Le fichier journalier concerné par une révision en cours a été remplacé par MétéoSuisse : contrôle "
              "strict rétabli.** Si tout est OK, retirer la révision de `config/indicators.toml`. Sinon, "
              "examiner les écarts ci-dessous.", ""]
    for iid, v in validations.items():
        if v.get("pending"):
            L += [f"### Révision en cours : {iid}", "",
                  f"Depuis le {v['pending_since']} : {v['pending_reason']}. Le site affiche l'officiel.", "",
                  "| Année | Recalcul | Officiel | Différence |", "|---|---|---|---|"]
            L += [f"| {m['year']} | {m['ours']} | {m['official']} | {m['diff']:+} |" for m in v["pending"]]
            L.append("")
        if v.get("known_differences"):
            L += [f"### Écarts connus : {iid}", "", "| Année | Nous | Officiel | Raison |", "|---|---|---|---|"]
            L += [f"| {m['year']} | {m['ours']} | {m['official']} | {m['reason']} |" for m in v["known_differences"]]
            L.append("")
        if v.get("mismatches"):
            L += [f"### Écarts : {iid}", "", "| Année | Nous | Officiel | Différence |", "|---|---|---|---|"]
            L += [f"| {m['year']} | {m['ours']} | {m['official']} | {m['diff']:+} |" for m in v["mismatches"][:30]]
            if len(v["mismatches"]) > 30:
                L.append(f"| … | {len(v['mismatches']) - 30} autres | | |")
            L.append("")
    if diagnostics:
        L += ["## Diagnostic : variantes de règle ou de source (informatif)", "",
              "| Validation | Variante | Années | Écarts | Résultat |", "|---|---|---|---|---|"]
        for vkey, variants in diagnostics.items():
            for d in variants:
                if "error" in d:
                    L.append(f"| {vkey} | {d['variant']} | — | — | erreur : {d['error']} |")
                else:
                    L.append(f"| {vkey} | {d['variant']} | {d['years_compared']} | {len(d['mismatches'])} | "
                             f"{'OK' if d['ok'] else 'échec'} |")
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
