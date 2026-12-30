"""Tests du calcul des indicateurs, sur des séries construites à la main. Sans réseau."""

import unittest
from datetime import date, timedelta

from pipeline.compute import aggregate, apply_revision, compare, period_of


def year_series(y: int, value=10.0) -> dict:
    d, out = date(y, 1, 1), {}
    while d.year == y:
        out[d] = value
        d += timedelta(days=1)
    return out


COMMON = dict(start=1900, last_complete=date(2026, 12, 15), min_pct=95)


class TestAggregate(unittest.TestCase):
    def test_count_heat_days_threshold_inclusive(self):
        s = year_series(2003, 25.0)
        s[date(2003, 8, 1)] = 30.0   # exactement au seuil : compte
        s[date(2003, 8, 2)] = 29.9   # sous le seuil
        s[date(2003, 8, 3)] = 35.2
        r = aggregate(s, "count", condition={"op": ">=", "threshold": 30.0}, **COMMON)
        self.assertEqual(r["values"], {2003: 2})

    def test_incomplete_year_excluded_not_interpolated(self):
        s = year_series(2010)
        for i in range(20):  # 20 jours manquants → 94,5 % < 95 %
            del s[date(2010, 3, 1) + timedelta(days=i)]
        r = aggregate(s, "mean", **COMMON)
        self.assertEqual(r["values"], {})
        self.assertIn("incomplète", r["excluded"][2010])

    def test_current_year_excluded(self):
        s = year_series(2026)
        r = aggregate(s, "mean", **COMMON)
        self.assertEqual(r["excluded"], {2026: "période en cours"})

    def test_start_year_respected(self):
        s = {**year_series(1958), **year_series(1959)}
        r = aggregate(s, "mean", **{**COMMON, "start": 1959})
        self.assertEqual(list(r["values"]), [1959])

    def test_mean_sum_max_scale(self):
        s = year_series(2001, 60.0)
        s[date(2001, 6, 1)] = 600.0
        self.assertEqual(aggregate(s, "max", **COMMON)["values"][2001], 600.0)
        total_h = aggregate(s, "sum", scale=1 / 60, **COMMON)["values"][2001]
        self.assertAlmostEqual(total_h, (364 * 60 + 600) / 60, places=3)

    def test_longest_dry_run_crossing_years_goes_to_end_year(self):
        s = {**year_series(2019, 5.0), **year_series(2020, 5.0)}  # tout pluvieux
        for i in range(10):  # 26.12.2019 → 04.01.2020 : 10 jours secs
            s[date(2019, 12, 26) + timedelta(days=i)] = 0.0
        for i in range(4):   # 4 jours secs en juin 2019
            s[date(2019, 6, 1) + timedelta(days=i)] = 0.2
        r = aggregate(s, "longest_run", condition={"op": "<", "threshold": 1.0}, **COMMON)
        self.assertEqual(r["values"], {2019: 4, 2020: 10})

    def test_dry_run_boundary_rules(self):
        s = {**year_series(2019, 5.0), **year_series(2020, 5.0)}
        for i in range(10):  # 26.12.2019 → 04.01.2020 : 6 jours en 2019, 4 en 2020
            s[date(2019, 12, 26) + timedelta(days=i)] = 0.0
        cond = {"op": "<", "threshold": 1.0}
        get = lambda rb: aggregate(s, "longest_run", condition=cond, run_boundary=rb, **COMMON)["values"]  # noqa: E731
        self.assertEqual(get("end"), {2019: 0, 2020: 10})  # année sans période sèche = 0
        self.assertEqual(get("start"), {2019: 10, 2020: 0})
        self.assertEqual(get("split"), {2019: 6, 2020: 4})

    def test_dry_run_broken_by_missing_day(self):
        s = year_series(2021, 0.0)
        del s[date(2021, 7, 1)]  # un trou coupe la série
        r = aggregate(s, "longest_run", condition={"op": "<", "threshold": 1.0}, **COMMON)
        self.assertEqual(r["values"][2021], (date(2021, 12, 31) - date(2021, 7, 2)).days + 1)

    def test_winter_season(self):
        self.assertEqual(period_of(date(2020, 12, 1), "winter"), 2021)
        self.assertEqual(period_of(date(2021, 3, 1), "winter"), 2021)
        self.assertEqual(period_of(date(2021, 7, 1), "winter"), 2022)
        s = {}
        d = date(2020, 7, 1)
        while d < date(2021, 7, 1):
            s[d] = 0.0
            d += timedelta(days=1)
        s[date(2021, 1, 10)] = 12.0
        s[date(2021, 2, 3)] = 1.0
        r = aggregate(s, "count", condition={"op": ">=", "threshold": 1.0}, season="winter", **COMMON)
        self.assertEqual(r["values"], {2021: 2})


class TestCompare(unittest.TestCase):
    def test_exact_counts(self):
        r = compare({2000: 5, 2001: 7, 2002: 3}, {2000: 5, 2001: 8, 2003: 1}, tolerance=0)
        self.assertEqual((r["years_compared"], r["ok"]), (2, False))
        self.assertEqual(r["mismatches"], [{"year": 2001, "ours": 7, "official": 8, "diff": -1}])

    def test_known_differences(self):
        r = compare({1960: 24, 1961: 10}, {1960: 13, 1961: 10}, tolerance=0, known={1960: "raison"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["known_differences"][0]["year"], 1960)
        r = compare({1960: 24, 1961: 11}, {1960: 13, 1961: 10}, tolerance=0, known={1960: "raison"})
        self.assertFalse(r["ok"])  # un nouvel écart fait toujours échouer

    def test_tolerance(self):
        self.assertTrue(compare({2000: 10.04}, {2000: 10.0}, tolerance=0.05)["ok"])
        self.assertFalse(compare({}, {2000: 10.0}, tolerance=0.05)["ok"])  # rien à comparer = échec


class TestRevision(unittest.TestCase):
    REV = {"sha256": "aa", "since": "2026-12-25", "reason": "raison"}

    def cmp(self, ours=75):
        return compare({1968: ours, 1969: 10}, {1968: 88, 1969: 10}, tolerance=0)

    def test_same_file_reports_without_blocking(self):
        r = apply_revision(self.cmp(), self.REV, "aa", 15)
        self.assertTrue(r["ok"])
        self.assertEqual((len(r["pending"]), r["mismatches"]), (1, []))

    def test_new_file_restores_strict_check(self):
        r = apply_revision(self.cmp(), self.REV, "bb", 15)
        self.assertFalse(r["ok"])
        self.assertTrue(r["revision_expired"])
        self.assertTrue(apply_revision(self.cmp(88), self.REV, "bb", 15)["ok"])  # fichiers de nouveau cohérents

    def test_large_difference_still_blocks(self):
        r = apply_revision(self.cmp(10), self.REV, "aa", 15)
        self.assertFalse(r["ok"])
        self.assertEqual(len(r["mismatches"]), 1)

    def test_nothing_compared_still_fails(self):
        self.assertFalse(apply_revision(compare({}, {1968: 1}, 0), self.REV, "aa", 15)["ok"])


if __name__ == "__main__":
    unittest.main()
