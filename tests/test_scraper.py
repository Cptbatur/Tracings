"""python -m unittest test_scraper"""
import copy
import json
import unittest
from datetime import date, datetime, timedelta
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
        self.assertEqual(ns[0]["cancelled_by"], "Not in UKHO in-force list of 18 December 2026")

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


class Positions(unittest.TestCase):
    def test_longitude_decimals_on_the_next_line(self):  # 3362(T)/26, 2330(T)/26
        self.assertEqual(s.extract_coordinates("Missing 14° 44´·42N., 74° 07´·\n57E."), [[14.740333, 74.126167]])
        self.assertEqual(s.extract_coordinates("shape 29° 32´·14N., 34° 56´·\nunknown 73E."), [[29.535667, 34.9455]])


class Cancels(unittest.TestCase):
    def test_every_sentence_counts(self):
        refs, own = s.extract_cancel_info("Former Notice 1(T)/25 is cancelled. x. Former Notice 2(P)/25 is cancelled.")
        self.assertEqual((refs, own), (["1(T)/25", "2(P)/25"], False))

    def test_bulletin_cancellations(self):
        d = date(2026, 7, 30)
        text = ("Note:Former Notices GB2206(T)/26 and 1064 (P)/25 are cancelled. "
                "On publication of this New Edition former Notices 921(P)25, 7(T)/24 and 8(T)/24 are cancelled. "
                "This chart remains affected by Notices 9(T)/24 and 10(T)/24. "
                "JP54 Nippon. 30th July 2026 On withdrawal of this chart former Notice 11(T)/15 is cancelled. "
                "JP55 Nippon. 1st October 2026 On withdrawal of this chart former Notice 12(T)/15 is cancelled.")
        self.assertEqual(s.bulletin_cancellations(text, d), [
            ("2206(T)/26", "notice", d), ("1064(P)/25", "notice", d), ("921(P)/25", "edition", d),
            ("7(T)/24", "edition", d), ("8(T)/24", "edition", d), ("11(T)/15", "withdrawal", d),
            ("12(T)/15", "withdrawal", date(2026, 10, 1))])

    def test_withdrawn_chart_is_marked_and_future_date_waits(self):
        ns = [notice("1(T)/20"), notice("2(T)/20"), notice("3(T)/20")]
        past, future = date(2026, 1, 1), date(2027, 1, 1)
        found = [("1(T)/20", "withdrawal", past, "W"), ("2(T)/20", "withdrawal", past, "W"),
                 ("2(T)/20", "edition", past, "E"), ("3(T)/20", "withdrawal", future, "W")]
        self.assertEqual(s.apply_bulletin_cancellations(ns, found, date(2026, 6, 1)), 2)
        self.assertEqual([(n["status"], n.get("cancel_reason"), n["cancelled_by"]) for n in ns],
                         [("cancelled", "chart-withdrawn", "W"), ("cancelled", None, "E"), ("active", None, None)])

class FullTitle(unittest.TestCase):
    def test_title_over_two_lines(self):
        def title(text, title="NORTH SEA - Works. Submarine"):
            return s.full_title({"id": "1(P)/26", "title": title, "text": text})
        self.assertEqual(title("1(P)/26 NORTH SEA - Works. Submarine\ncable.\nSource: X\n1. Text"), "NORTH SEA - Works. Submarine cable.")
        for text in ("1(P)/26 NORTH SEA - Works. Submarine\nSource: X", "1(P)/26 NORTH SEA - Works. Submarine\ncable.\n1. Text",
                     "1(P)/26 Other\ncable.\nSource: X"):
            self.assertEqual(title(text), "NORTH SEA - Works. Submarine")


class LastCheckBeforeWriting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(Path("data/tp_notices.json").read_text(encoding="utf-8"))

    def test_present_data_passes(self):
        self.assertEqual(s.check_result(self.data, self.data), [])

    def test_damaged_data_is_refused(self):
        def part(**change):
            n = copy.deepcopy(next(n for n in self.data["notices"] if n["coordinates"]))
            return {"total_notices": 1, "notices": [{**n, **change}]}
        self.assertEqual(s.check_result(part()), [])
        for change in ({"id": "1'(T)/26"}, {"title": None}, {"status": "?"}, {"coordinates": [[91, 0]]}, {"coordinates": [[None, 0]]},
                       {"coordinates": []}, {"shapes": [{"type": "AREA", "points": []}]},
                       {"shapes": [{"type": "LINE", "points": [[0, 0]], "width_nm": float("nan")}]}, {"gaps": [[[0, 0]]]}):
            self.assertEqual(len(s.check_result(part(**change))), 1, change)
        self.assertTrue(s.check_result({"total_notices": 0, "notices": []}))
        few = [n for n in self.data["notices"] if n["status"] == "active"][:500]
        self.assertIn("in force", s.check_result({"total_notices": 500, "notices": few}, self.data)[0])

    def test_nothing_new_keeps_the_file(self):
        now = datetime.fromisoformat(self.data["last_updated"])
        again = {**self.data, "last_updated": "x"}
        self.assertTrue(s.same_content(again, self.data, now + timedelta(days=3)))
        self.assertFalse(s.same_content(again, self.data, now + timedelta(days=6)))
        self.assertFalse(s.same_content({**again, "data_warnings": ["x"]}, self.data, now))
        self.assertFalse(s.same_content(again, None, now))

    def test_only_ukho_links(self):
        self.assertEqual(s._build_full_url("/a?b=1"), "https://msi.admiralty.co.uk/a?b=1")
        for bad in ("https://example.com/a.pdf", "//example.com/a", "http://msi.admiralty.co.uk/a", "https://msi.admiralty.co.uk.example.com/a"):
            self.assertRaises(ValueError, s._build_full_url, bad)

    def test_old_bulletin_gives_a_warning(self):
        newest = (date(2027, 1, 7), 1)
        self.assertEqual(s.old_bulletin(newest, date(2027, 1, 7)), [])
        self.assertIn("01/27", s.old_bulletin(newest, date(2027, 1, 8))[0])
        self.assertEqual(s.old_bulletin(None, date(2027, 1, 8)), [])

    def test_week_is_in_the_first_kilobyte(self):
        r = s.build_result([], (date(2027, 1, 7), 1), date(2026, 12, 24), ["x" * 200] * 20)
        self.assertIn('"latest_bulletin": "01/27"', json.dumps(r, indent=2)[:1024])
        self.assertEqual(list(s.build_result([], None, None, [])), ["last_updated", "total_notices", "notices"])


if __name__ == "__main__":
    unittest.main()
