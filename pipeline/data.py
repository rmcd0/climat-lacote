"""Chargement des séries MétéoSuisse : téléchargement (avec cache local) et lecture par paramètre.

Une station d'une collection = des fichiers « d_historical » + « d_recent » (journalier)
et « y » (annuel). On les télécharge une fois par exécution, dans data/raw/ (hors git).
"""

from __future__ import annotations

import hashlib
import tomllib
from datetime import date
from pathlib import Path

from pipeline.inventory import parse_day, read_csv, station_file
from pipeline.stac import StacClient

ROOT = Path(__file__).resolve().parent.parent
TS_COL = "reference_timestamp"


def load_config(name: str) -> dict:
    return tomllib.loads((ROOT / "config" / name).read_text(encoding="utf-8"))


def to_float(raw: str | None) -> float | None:
    raw = (raw or "").strip()
    if raw == "":
        return None
    try:
        return float(raw)
    except ValueError:
        return None  # valeur non numérique : traitée comme manquante (et comptée par la validation)


class DataStore:
    """Accès aux séries par (collection, station, paramètre), avec cache en mémoire et sur disque."""

    def __init__(self, client: StacClient | None, sources: dict, raw_dir: Path):
        self.client = client
        self.sources = sources  # [collections] de sources.toml
        self.raw_dir = raw_dir
        self._rows: dict[tuple[str, str, str], list[dict]] = {}
        self.provenance: list[dict] = []  # fichiers utilisés : URL, empreinte, date

    # -- fichiers -------------------------------------------------------------

    def _files(self, key: str, station: str, kind: str) -> list[Path]:
        """kind = 'd' (historical + recent), 'm' ou 'y'."""
        suffixes = ["d_historical", "d_recent"] if kind == "d" else [kind]
        col = self.sources[key]
        out: list[Path] = []
        assets = None
        for suffix in suffixes:
            local = sorted((self.raw_dir / key / station.lower()).glob(f"*_{station.lower()}_{suffix}.csv"))
            if local and self.client is None:
                out.append(local[0])
                continue
            if self.client is None:
                raise FileNotFoundError(f"{key}/{station}/{suffix} absent et pas d'accès réseau")
            if assets is None:
                assets = self.client.item_assets(col["id"], station) or {}
            a = station_file(assets, station, suffix)
            if a is None:
                raise FileNotFoundError(f"{key}/{station}/{suffix} non publié")
            dest = self.raw_dir / key / station.lower() / Path(a.href).name
            if not dest.exists():
                info = self.client.download(a, dest)
                self.provenance.append({"collection": key, "station": station, "file": dest.name, **info})
            out.append(dest)
        return out

    def _rows_for(self, key: str, station: str, kind: str) -> list[dict]:
        k = (key, station, kind)
        if k not in self._rows:
            rows: list[dict] = []
            for f in self._files(key, station, kind):
                rows.extend(read_csv(f))
            self._rows[k] = rows
        return self._rows[k]

    def sha256(self, key: str, station: str, suffix: str) -> str:
        """Empreinte du fichier réellement lu (suffix : d_historical, d_recent, m ou y)."""
        for f in self._files(key, station, "d" if suffix.startswith("d_") else suffix):
            if f.stem.endswith(f"_{suffix}"):
                return hashlib.sha256(f.read_bytes()).hexdigest()
        raise FileNotFoundError(f"{key}/{station}/{suffix}")

    # -- séries ---------------------------------------------------------------

    def daily(self, key: str, station: str, param: str) -> dict[date, float]:
        """Valeurs journalières {jour: valeur}, jours manquants absents du dictionnaire.
        Un jour présent dans « historical » et « recent » : la valeur de « recent » l'emporte."""
        out: dict[date, float] = {}
        for r in self._rows_for(key, station, "d"):
            v = to_float(r.get(param))
            if v is not None:
                out[parse_day(r[TS_COL])] = v
        return out

    def monthly(self, key: str, station: str, param: str) -> dict[str, float]:
        """Valeurs mensuelles {"AAAA-MM": valeur}."""
        out: dict[str, float] = {}
        for r in self._rows_for(key, station, "m"):
            v = to_float(r.get(param))
            if v is not None:
                d = parse_day(r[TS_COL])
                out[f"{d.year:04d}-{d.month:02d}"] = v
        return out

    def yearly(self, key: str, station: str, param: str) -> dict[int, float]:
        out: dict[int, float] = {}
        for r in self._rows_for(key, station, "y"):
            v = to_float(r.get(param))
            if v is not None:
                out[parse_day(r[TS_COL]).year] = v
        return out
