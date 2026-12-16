"""Tests de l'inventaire, sans réseau. Lance : python -m unittest discover -s tests"""

import hashlib
import tempfile
import unittest
from pathlib import Path

from pipeline.inventory import daily_coverage, parse_day, read_csv, station_file
from pipeline.stac import Asset, StacClient, StacError

CSV = (
    "station_abbr;reference_timestamp;tre200d0;rre150d0;htoautd0\n"
    "GVE;01.01.2020 00:00;3.1;0.0;\n"
    "GVE;02.01.2020 00:00;2.4;1.2;\n"
    "GVE;05.01.2020 00:00;-0.5;;\n"
    "GVE;06.01.2020 00:00;1.0;4.8;\n"
)


class TestParsing(unittest.TestCase):
    def test_parse_day(self):
        self.assertEqual(parse_day("05.01.2020 00:00").isoformat(), "2020-01-05")

    def test_read_csv_windows_1252(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.csv"
            p.write_bytes("station_name;x\nGenève / Cointrin;1\n".encode("cp1252"))
            self.assertEqual(read_csv(p)[0]["station_name"], "Genève / Cointrin")

    def test_read_csv_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.csv"
            p.write_bytes("station_name;x\nLa Dôle;1\n".encode("utf-8"))
            self.assertEqual(read_csv(p)[0]["station_name"], "La Dôle")

    def test_coverage(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.csv"
            p.write_bytes(CSV.encode("cp1252"))
            cov = daily_coverage(read_csv(p), ["tre200d0", "rre150d0", "htoautd0", "sre000d0"])
        t = cov["tre200d0"]
        self.assertEqual((t["first"], t["last"], t["n_values"]), ("2020-01-01", "2020-01-06", 4))
        self.assertEqual((t["missing_days"], t["longest_gap_days"], t["longest_gap_start"]), (2, 2, "2020-01-03"))
        self.assertEqual(cov["rre150d0"]["n_values"], 3)  # valeur vide le 5 janvier
        self.assertEqual(cov["htoautd0"]["status"], "colonne vide (non mesuré)")
        self.assertEqual(cov["sre000d0"]["status"], "colonne absente")

    def test_yearly_coverage(self):
        rows = [{"reference_timestamp": f"01.01.{y} 00:00", "ths200y0": "" if y in (1990, 1991) else "10.1"}
                for y in range(1864, 2026)]
        c = daily_coverage(rows, ["ths200y0"], yearly=True)["ths200y0"]
        self.assertEqual((c["first"], c["last"]), ("1864-01-01", "2025-01-01"))
        self.assertEqual((c["missing_days"], c["longest_gap_days"], c["gap_unit"]), (2, 2, "an"))
        self.assertEqual(c["longest_gap_start"], "1990-01-01")

    def test_station_file_matching(self):
        assets = {
            "ogd-smn_gve_d_historical.csv": Asset("a", "u1", None, None),
            "ogd-smn_gve_h_historical_2010-2019.csv": Asset("b", "u2", None, None),
            "ogd-smn_gve_m.csv": Asset("c", "u3", None, None),
        }
        self.assertEqual(station_file(assets, "GVE", "d_historical").href, "u1")
        self.assertEqual(station_file(assets, "GVE", "m").href, "u3")
        self.assertIsNone(station_file(assets, "GVE", "d_recent"))


class TestChecksum(unittest.TestCase):
    def _client(self, body: bytes):
        c = StacClient("https://example.invalid", "test")
        c._request = lambda url: body  # pas de réseau
        return c

    def test_checksum_ok_and_atomic_write(self):
        body = b"abc"
        mh = "1220" + hashlib.sha256(body).hexdigest()
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "f.csv"
            info = self._client(body).download(Asset("f", "u", mh, None), dest)
            self.assertTrue(info["checksum_verified"])
            self.assertEqual(dest.read_bytes(), body)
            self.assertFalse(dest.with_suffix(".csv.part").exists())

    def test_checksum_mismatch_raises_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "f.csv"
            with self.assertRaises(StacError):
                self._client(b"abc").download(Asset("f", "u", "1220" + "0" * 64, None), dest)
            self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
