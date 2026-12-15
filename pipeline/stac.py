"""Accès à l'API STAC de data.geo.admin.ch (open data MétéoSuisse).

Bibliothèque standard uniquement. Règles suivies :
- reprises avec attente croissante et aléa (recommandation MétéoSuisse / swisstopo) ;
- User-Agent qui identifie le projet ;
- écriture atomique : fichier temporaire, contrôle de l'empreinte, puis renommage ;
- contrôle de l'empreinte SHA-256 publiée par l'API (« file:checksum », multihash 1220…).
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path


class StacError(RuntimeError):
    pass


@dataclass
class Asset:
    name: str
    href: str
    checksum: str | None  # multihash hexadécimal, ex. "1220<sha256>"
    updated: str | None


class StacClient:
    def __init__(self, root: str, user_agent: str, timeout_s: int = 60, max_retries: int = 4):
        self.root = root.rstrip("/")
        self.user_agent = user_agent
        self.timeout_s = timeout_s
        self.max_retries = max_retries

    # -- HTTP ---------------------------------------------------------------

    def _request(self, url: str) -> bytes:
        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    return resp.read()
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise FileNotFoundError(url) from e
                if e.code < 500 and e.code != 429:
                    raise StacError(f"HTTP {e.code} pour {url}") from e
                last_err = e
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last_err = e
            if attempt < self.max_retries:
                # attente tronquée exponentielle avec aléa : 1, 2, 4, 8 s (+ jusqu'à 1 s)
                time.sleep(min(2**attempt, 30) + random.random())
        raise StacError(f"Échec après {self.max_retries + 1} essais : {url} ({last_err})")

    def get_json(self, url: str) -> dict:
        return json.loads(self._request(url))

    # -- STAC ---------------------------------------------------------------

    def collection_assets(self, collection_id: str) -> dict[str, Asset]:
        """Fichiers rattachés à la collection elle-même (métadonnées)."""
        data = self.get_json(f"{self.root}/collections/{collection_id}")
        assets = data.get("assets") or {}
        if not assets:
            try:
                listing = self.get_json(f"{self.root}/collections/{collection_id}/assets")
                assets = {a["id"]: a for a in listing.get("assets", []) if "id" in a}
            except FileNotFoundError:
                assets = {}
        return {name: _asset(name, a) for name, a in assets.items()}

    def item_assets(self, collection_id: str, station: str) -> dict[str, Asset] | None:
        """Fichiers d'une station. None si la station n'existe pas dans la collection."""
        url = f"{self.root}/collections/{collection_id}/items/{station.lower()}"
        try:
            data = self.get_json(url)
        except FileNotFoundError:
            return None
        return {name: _asset(name, a) for name, a in (data.get("assets") or {}).items()}

    # -- Téléchargement -----------------------------------------------------

    def download(self, asset: Asset, dest: Path) -> dict:
        """Télécharge un fichier, vérifie son empreinte, l'écrit de façon atomique."""
        body = self._request(asset.href)
        sha256 = hashlib.sha256(body).hexdigest()
        checksum_ok = None
        if asset.checksum:
            expected = asset.checksum.lower()
            if expected.startswith("1220"):
                expected = expected[4:]
            checksum_ok = expected == sha256
            if not checksum_ok:
                raise StacError(f"Empreinte incorrecte pour {asset.href}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        tmp.write_bytes(body)
        os.replace(tmp, dest)
        return {
            "url": asset.href,
            "bytes": len(body),
            "sha256": sha256,
            "checksum_verified": checksum_ok,
            "updated": asset.updated,
            "downloaded_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }


def _asset(name: str, a: dict) -> Asset:
    return Asset(
        name=name,
        href=a.get("href", ""),
        checksum=a.get("file:checksum"),
        updated=a.get("updated"),
    )
