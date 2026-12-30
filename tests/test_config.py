"""Cohérence des fichiers de configuration. Lance : python -m unittest discover -s tests"""

import tomllib
import unittest
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config"


def load(name: str) -> dict:
    return tomllib.loads((CONFIG / name).read_text(encoding="utf-8"))


class TestConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = load("sources.toml")["collections"]
        cls.zones = load("zones.toml")
        cls.ind = load("indicators.toml")

    def _check_series(self, where: str, s: dict):
        col = self.sources.get(s["collection"])
        self.assertIsNotNone(col, f"{where} : collection inconnue {s['collection']}")
        self.assertIn(s["station"], col["stations"], f"{where} : {s['station']} absente de {s['collection']}")
        params = set(col["params_daily"]) | set(col.get("params_yearly", [])) | set(col.get("params_monthly", []))
        self.assertIn(s["param"], params, f"{where} : {s['param']} non récolté dans {s['collection']}")

    def test_indicator_ids_unique(self):
        ids = [i["id"] for i in self.ind["indicators"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_series_is_harvested(self):
        for i in self.ind["indicators"]:
            extra = i.get("official_long", [])
            extra = extra if isinstance(extra, list) else [extra]
            val = i.get("validate", [])
            val = val if isinstance(val, list) else [val]
            for s in i["series"] + extra + val:
                self._check_series(i["id"], s)

    def test_counts_have_condition(self):
        for i in self.ind["indicators"]:
            if i["aggregation"] in ("count", "longest_run"):
                self.assertIn("condition", i, i["id"])
                self.assertIn(i["condition"]["op"], (">=", ">", "<", "<="), i["id"])

    def test_homogeneous_only_from_nbcn(self):
        for i in self.ind["indicators"]:
            for s in i["series"]:
                if s.get("homogeneous"):
                    self.assertIn(s["collection"], ("nbcn", "nbcn_precip"), i["id"])

    def test_revisions_defined(self):
        for i in self.ind["indicators"]:
            val = i.get("validate", [])
            for v in val if isinstance(val, list) else [val]:
                if "recompute" in v:
                    self._check_series(i["id"], {**v["recompute"], "station": v["station"]})
                if "revision" in v:
                    rev = self.ind["revisions"][v["revision"]]
                    self.assertRegex(rev["sha256"], r"^[0-9a-f]{64}$")
                    self.assertIn(rev["file"], self.sources[rev["collection"]]["files"])
                    self.assertGreater(v["revision_max_diff"], 0, i["id"])

    def test_zone_stations_harvested(self):
        harvested = {st for c in self.sources.values() for st in c["stations"]}
        for z in self.zones["zones"]:
            for st in [z["temperature"], *z["precip_snow"], z["rain_station"], z["snow_station"]]:
                self.assertIn(st, harvested, z["id"])
                self.assertIn(st, self.zones["stations"], f"{st} sans fiche dans zones.toml")
            self._check_series(z["id"], {"station": z["temperature"], **z["monthly"]})


if __name__ == "__main__":
    unittest.main()
