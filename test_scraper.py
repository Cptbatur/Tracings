"""python -m unittest test_scraper"""
import unittest
from datetime import date
from pathlib import Path
import scraper as s


def notice(i, status="active"):
    return {"id": i, "status": status, "cancelled_by": None}


class YearRollover(unittest.TestCase):
    LIST = date(2026, 12, 18)

    def test_only_older_unlisted_notices_are_dropped(self):
        ns = [notice("100(T)/26"), notice("200(T)/26"), notice("6000(T)/26"), notice("5(T)/27"), notice("9(P)/20")]
        pub = {"100(T)/26": date(2026, 1, 8), "200(T)/26": date(2026, 2, 5),
               "6000(T)/26": date(2026, 12, 24), "5(T)/27": date(2027, 1, 7)}
        self.assertEqual(s.apply_inforce(ns, pub, {"200(T)/26"}, self.LIST), (1, 3))
        self.assertEqual([n["status"] for n in ns], ["cancelled", "active", "active", "active", "active"])
        self.assertEqual(ns[0]["cancelled_by"], "in-force 18 DECEMBER 2026")

    def test_weekly_cover(self):
        self.assertEqual(s.weekly_edition("(1 Notice per Page)\nWeekly Edition 53\n31 December 2026\nCONTENTS"),
                         (53, date(2026, 12, 31)))
        self.assertEqual(s.weekly_edition("x"), (None, None))

    def test_cached_files_validate(self):
        annual = Path("pdf_cache/annual_tp_2026.pdf").read_bytes()
        self.assertTrue(s._is_expected_annual(annual, 2026))
        self.assertFalse(s._is_expected_annual(annual, 2027))
        week = Path("pdf_cache/week_2026_52.pdf").read_bytes()
        self.assertTrue(s._is_expected_weekly(week, 2026, 52))
        self.assertFalse(s._is_expected_weekly(week, 2027, 1))


class Cancels(unittest.TestCase):
    def test_every_sentence_counts(self):
        refs, own = s.extract_cancel_info("Former Notice 1(T)/25 is cancelled. x. Former Notice 2(P)/25 is cancelled.")
        self.assertEqual((refs, own), (["1(T)/25", "2(P)/25"], False))


if __name__ == "__main__":
    unittest.main()
