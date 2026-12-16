"""Tests de l'assemblage du site (sans réseau)."""

import json
import tempfile
import unittest
from pathlib import Path

from pipeline import publish

CLIMAT = {"indicators": {}, "monthly": {}, "zones": [], "stations": {}, "reference": {}, "validations": {}}


class TestPublish(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.old = (publish.ROOT, publish.SITE_SRC, publish.DERIVED, publish.OUT)
        publish.ROOT, publish.SITE_SRC = root, root / "site"
        publish.DERIVED, publish.OUT = root / "data" / "derived", root / "_site"
        publish.SITE_SRC.mkdir()
        (publish.SITE_SRC / "index.html").write_text("<!DOCTYPE html>", encoding="utf-8")
        publish.DERIVED.mkdir(parents=True)

    def tearDown(self):
        publish.ROOT, publish.SITE_SRC, publish.DERIVED, publish.OUT = self.old
        self.tmp.cleanup()

    def write(self, climat=CLIMAT, valid=True, until="2026-12-15"):
        (publish.DERIVED / "climat.json").write_text(json.dumps(climat), encoding="utf-8")
        (publish.DERIVED / "manifest.json").write_text(
            json.dumps({"validation_ok": valid, "data_until": until}), encoding="utf-8")

    def test_builds_site_with_data(self):
        self.write()
        self.assertEqual(publish.build(), [])
        for f in ("index.html", "data/climat.json", "data/manifest.json", ".nojekyll"):
            self.assertTrue((publish.OUT / f).exists(), f)

    def test_refuses_when_validation_failed(self):
        self.write(valid=False)
        self.assertTrue(publish.build())
        self.assertFalse(publish.OUT.exists())

    def test_refuses_missing_keys_or_files(self):
        self.assertTrue(publish.build())  # aucun fichier
        self.write(climat={"indicators": {}})
        self.assertTrue(any("monthly" in p for p in publish.build()))

    def test_refuses_too_heavy(self):
        self.write(climat={**CLIMAT, "pad": "x" * (publish.MAX_JSON_BYTES + 1)})
        self.assertTrue(any("trop lourd" in p for p in publish.build()))


if __name__ == "__main__":
    unittest.main()
