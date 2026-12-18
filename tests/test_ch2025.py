"""Tests de lecture des fichiers CH2025, sans réseau (format d'après la documentation CH2025 v1.1)."""

import unittest
from datetime import date, timedelta

from pipeline.ch2025 import ensemble, parse, per_year


def sample(years=2, chains=("CLMCOM-CCLM4-ECEARTH", "SMHI-RCA-IPSL"), na_day=None):
    meta = [f"# ligne de métadonnées {i}" for i in range(22)]
    lines = meta + ["time;" + ";".join(chains)]
    d = date(2001, 1, 1)  # année 2001 non bissextile : 365 jours, comme le calendrier CH2025
    for y in range(1, years + 1):
        for k in range(365):
            dd = d + timedelta(days=k)
            vals = ["NA" if (na_day == (y, k)) else f"{20 + c + (k % 20):.1f}" for c in range(len(chains))]
            lines.append(f"{y:04d}-{dd.month:02d}-{dd.day:02d};" + ";".join(vals))
    return "\n".join(lines) + "\n"


class TestCH2025(unittest.TestCase):
    def test_parse_header_and_values(self):
        sc = parse(sample())
        self.assertEqual(sc.chains, ["CLMCOM-CCLM4-ECEARTH", "SMHI-RCA-IPSL"])
        self.assertEqual(len(sc.days), 730)
        self.assertEqual(sc.days[0], (1, 1, 1))
        self.assertEqual(len(sc.meta), 22)
        self.assertEqual(sc.values["SMHI-RCA-IPSL"][0], 21.0)

    def test_na_and_year_completeness(self):
        sc = parse(sample(na_day=(1, 10)))
        self.assertIsNone(sc.values["CLMCOM-CCLM4-ECEARTH"][10])
        counts = per_year(sc, "CLMCOM-CCLM4-ECEARTH", lambda v: sum(x >= 30 for x in v))
        self.assertEqual(len(counts), 2)  # 364 jours ≥ 95 % : l'année reste valide

    def test_ensemble_stats(self):
        e = ensemble([float(i) for i in range(1, 27)])
        self.assertEqual((e["n"], e["median"], e["min"], e["max"]), (26, 13.5, 1.0, 26.0))
        self.assertLess(e["p10"], e["median"])
        self.assertGreater(e["p90"], e["median"])

    def test_rejects_file_without_data(self):
        with self.assertRaises(ValueError):
            parse("# meta\n# meta\n")


if __name__ == "__main__":
    unittest.main()
