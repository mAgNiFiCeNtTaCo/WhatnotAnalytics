"""Tests for wna/analysis/forecast.py and future.py.
Run: python -m unittest discover -s tests -p "test_analysis_forecast.py" -v

The hand-made history: one show a week (Tuesday 7 PM), sales per week in dollars, oldest first:

  weeks ago:  10    9     8     7    6    5     4      3     2    1
  sales:      1200  1200  1200  800  0    1000  (none) 1200  800  1400

6 weeks ago there was a stream that sold nothing (a real 0). 4 weeks ago there was no stream (not a 0).
There are 9 streamed weeks.

Middle of the forecast = median of the last 8 streamed weeks:
  1200 1200 800 0 1000 1200 800 1400 -> sorted 0 800 800 1000 | 1200 1200 1200 1400 -> (1000 + 1200) / 2 = $1,100
  (If the week without a stream counted as 0 it would be $900; if the 0-sale week were dropped, $1,200.)

Each past week against the median of the streamed weeks before it (needs 3 before):
  7 ago:  800 / median(1200 1200 1200)                 =  800 / 1200 = 0.6667
  6 ago:    0 / median(1200 1200 1200 800)             =    0 / 1200 = 0
  5 ago: 1000 / median(1200 1200 1200 800 0)           = 1000 / 1200 = 0.8333
  3 ago: 1200 / median(1200 1200 1200 800 0 1000)      = 1200 / 1100 = 1.0909
  2 ago:  800 / median(... 7 values, the middle 1200)  =  800 / 1200 = 0.6667
  1 ago: 1400 / median(... 8 values, 1000 and 1200)    = 1400 / 1100 = 1.2727
  sorted: 0, 0.6667, 0.6667, 0.8333, 1.0909, 1.2727
  10th percentile: position 0.5 -> halfway 0 .. 0.6667      = 0.3333
  90th percentile: position 4.5 -> halfway 1.0909 .. 1.2727 = 1.1818
"""
import json
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fakedata as fd                                               # noqa: E402
from wna.analysis import forecast, future                           # noqa: E402

HISTORY = {10: 1200, 9: 1200, 8: 1200, 7: 800, 6: 0, 5: 1000, 3: 1200, 2: 800, 1: 1400}


def make(history=HISTORY, this_week=True):
    conn, folder = fd.new_db()
    for back, dollars in history.items():
        fd.add_show(conn, f"w{back}", fd.local(fd.monday(back) + timedelta(days=1), 19), 120, 40,
                    dollars * 100, dollars // 20, 6000)
    if this_week:
        # a show in the week still running: it must not enter the history (the week is not over)
        fd.add_show(conn, "now", fd.local(fd.monday(0) + timedelta(days=1), 19), 120, 40, 500000, 100, 6000)
    return conn, folder


class OwnerForecast(unittest.TestCase):
    def setUp(self):
        self.conn, self.folder = make()

    def tearDown(self):
        fd.close(self.conn, self.folder)

    def sales(self, data):
        return next(s for s in data["series"] if s["key"] == "my_sales_cents")

    def test_plain_week(self):
        # no event next week: middle $1,100; low = 1100 x 0.3333 = $366.67; high = 1100 x 1.1818 = $1,300
        data = forecast.forecast(self.conn, 4, fd.NOW)
        json.dumps(data, allow_nan=False)
        self.assertEqual(data["status"], "ok")
        self.assertIs(data["estimate"], True)
        self.assertEqual(data["weeks"], ["2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28"])
        s = self.sales(data)
        self.assertEqual(s["streamed_weeks"], 9)
        self.assertEqual(s["points"][0], {"week_start": "2026-12-07", "low": 36667, "mid": 110000, "high": 130000,
                                          "events": [], "multiplier": 1.0, "multiplier_from": None,
                                          "no_examples_for": []})
        self.assertEqual(len(s["points"]), 4)
        self.assertIn("median of your last 8 weeks", data["method"])
        self.assertIn("estimate", data["method"].lower())

    def test_history_keeps_gaps_and_zeros_apart(self):
        s = self.sales(forecast.forecast(self.conn, 4, fd.NOW))
        hist = {p["week_start"]: p["value"] for p in s["history"]}
        self.assertEqual(hist[fd.monday(6).isoformat()], 0)            # streamed, sold nothing: a real 0
        self.assertIsNone(hist[fd.monday(4).isoformat()])              # no stream: no data
        self.assertIsNone(hist[fd.monday(11).isoformat()])             # before the first show
        self.assertEqual(hist[fd.monday(1).isoformat()], 140000)
        self.assertNotIn(fd.monday(0).isoformat(), hist)               # the running week is not history

    def test_event_without_examples_widens_the_range(self):
        # A Whatnot promo falls in the week of Dec 14; no past week had one -> multiplier stays 1.0 and the
        # range is made 1.5 times as wide around the middle:
        #   low  = 1100 - (1100 - 366.67) x 1.5 = 1100 - 1100 = $0
        #   high = 1100 + (1300 - 1100) x 1.5   = $1,400
        fd.add_event(self.conn, "promo", "Whatnot promo day", date(2026, 12, 15), game="all", source="rules")
        data = forecast.forecast(self.conn, 4, fd.NOW)
        s = self.sales(data)
        plain, promo = s["points"][0], s["points"][1]
        self.assertEqual(promo, {"week_start": "2026-12-14", "low": 0, "mid": 110000, "high": 140000,
                                 "events": ["promo"], "multiplier": 1.0, "multiplier_from": None,
                                 "no_examples_for": ["promo"]})
        self.assertGreater(promo["high"] - promo["low"], plain["high"] - plain["low"])   # 140000 > 93333
        effect = {e["kind"]: e for e in data["calendar_effects"]}["promo"]
        self.assertEqual((effect["multiplier"], effect["examples"], effect["learned"], effect["coming_up"]),
                         (1.0, 0, False, True))

    def test_event_with_two_examples_moves_the_middle(self):
        # Holidays fell in the weeks 3 and 1 weeks ago (ratios 1.0909 and 1.2727 -> median 1.1818).
        # Christmas week (Dec 21): middle = 1100 x 1.1818 = $1,300
        #   low  = 1300 x 0.3333 = $433.33;  high = 1300 x 1.1818 = $1,536.36;  not widened (2 examples)
        fd.add_event(self.conn, "holiday", "Veterans Day", fd.monday(3) + timedelta(days=2), game="all",
                     source="rules")
        fd.add_event(self.conn, "holiday", "Thanksgiving", fd.monday(1) + timedelta(days=3), game="all",
                     source="rules")
        fd.add_event(self.conn, "holiday", "Christmas Day", date(2026, 12, 25), game="all", source="rules")
        data = forecast.forecast(self.conn, 4, fd.NOW)
        s = self.sales(data)
        self.assertEqual(s["points"][2], {"week_start": "2026-12-21", "low": 43333, "mid": 130000, "high": 153636,
                                          "events": ["holiday"], "multiplier": 1.18, "multiplier_from": "holiday",
                                          "no_examples_for": []})
        self.assertEqual(s["points"][0]["mid"], 110000)                # weeks without the event are unchanged
        effect = {e["kind"]: e for e in data["calendar_effects"]}["holiday"]
        self.assertEqual((effect["multiplier"], effect["examples"], effect["learned"]), (1.18, 2, True))

    def test_one_example_is_not_enough_to_learn_from(self):
        fd.add_event(self.conn, "holiday", "Thanksgiving", fd.monday(1) + timedelta(days=3), game="all",
                     source="rules")
        fd.add_event(self.conn, "holiday", "Christmas Day", date(2026, 12, 25), game="all", source="rules")
        point = self.sales(forecast.forecast(self.conn, 4, fd.NOW))["points"][2]
        self.assertEqual((point["mid"], point["multiplier"], point["no_examples_for"]), (110000, 1.0, ["holiday"]))
        self.assertEqual((point["low"], point["high"]), (0, 140000))   # widened, like the promo week

    def test_small_and_other_game_releases_are_not_events(self):
        fd.add_event(self.conn, "release", "Small reprint", date(2026, 12, 8), weight=0.3)
        fd.add_event(self.conn, "release", "Pokemon set", date(2026, 12, 9), game="pokemon")
        fd.add_event(self.conn, "payday", "Payday", date(2026, 12, 11), game="all", source="rules")
        point = self.sales(forecast.forecast(self.conn, 4, fd.NOW))["points"][0]
        self.assertEqual((point["events"], point["low"], point["high"]), ([], 36667, 130000))

    def test_viewers_series(self):
        # every show peaked at 40: every ratio is 1 -> low = middle = high = 40
        data = forecast.forecast(self.conn, 2, fd.NOW)
        s = next(x for x in data["series"] if x["key"] == "my_peak_viewers")
        self.assertEqual(len(s["points"]), 2)
        self.assertEqual((s["points"][0]["low"], s["points"][0]["mid"], s["points"][0]["high"]), (40, 40, 40))

    def test_future_page(self):
        fd.add_event(self.conn, "release", "Test Winter Set", date(2026, 12, 11))
        fd.add_event(self.conn, "tax_season", "Tax refund season", date(2027, 2, 15), date(2027, 4, 15),
                     game="all", source="rules")
        fd.add_event(self.conn, "holiday", "Labor Day", date(2026, 9, 7), game="all", source="rules")
        fd.add_event(self.conn, "promo", "Promo days", date(2026, 11, 27), date(2026, 12, 4), game="all",
                     source="rules")
        data = future.future(self.conn, 60, fd.NOW)
        json.dumps(data, allow_nan=False)
        # today is Dec 3: the promo that is still running and the release are in; the past holiday and the
        # tax season that starts after 60 days (Feb 1) are out
        self.assertEqual([e["title"] for e in data["events"]], ["Promo days", "Test Winter Set"])
        self.assertEqual(set(data["events"][0]), {"id", "kind", "title", "start_date", "end_date", "game",
                                                  "weight", "source", "created_by"})
        self.assertEqual(data["forecast"]["status"], "ok")
        self.assertEqual((data["from_date"], data["to_date"]), ("2026-12-03", "2027-02-01"))
        self.assertEqual(len(future.future(self.conn, 120, fd.NOW)["events"]), 3)


class NotEnough(unittest.TestCase):
    def test_five_streamed_weeks(self):
        # 5 weeks with a stream, 6 needed -> 1 more week = 7 days
        conn, folder = make({5: 1000, 4: 1100, 3: 900, 2: 1000, 1: 1200})
        self.addCleanup(fd.close, conn, folder)
        data = forecast.forecast(conn, 4, fd.NOW)
        self.assertEqual((data["status"], data["need_days"]), ("not_enough_data", 7))
        self.assertIn("about 7 more days", data["message"])
        s = data["series"][0]
        self.assertEqual((s["status"], s["points"]), ("not_enough_data", []))
        self.assertEqual(s["history"][-1]["value"], 120000)            # what there is, is still shown

    def test_the_running_week_does_not_count(self):
        # 5 finished weeks plus a show this week is still 5
        conn, folder = make({5: 1000, 4: 1100, 3: 900, 2: 1000, 1: 1200}, this_week=True)
        self.addCleanup(fd.close, conn, folder)
        self.assertEqual(forecast.forecast(conn, 4, fd.NOW)["series"][0]["streamed_weeks"], 5)

    def test_six_streamed_weeks_are_enough(self):
        conn, folder = make({9: 1000, 5: 1000, 4: 1100, 3: 900, 2: 1000, 1: 1200})
        self.addCleanup(fd.close, conn, folder)
        self.assertEqual(forecast.forecast(conn, 4, fd.NOW)["status"], "ok")

    def test_empty_database(self):
        conn, folder = fd.empty()
        self.addCleanup(fd.close, conn, folder)
        data = forecast.forecast(conn, 4, fd.NOW)
        self.assertEqual((data["status"], data["need_days"]), ("no_data", 42))
        self.assertTrue(all(s["points"] == [] for s in data["series"]))
        fut = future.future(conn, 60, fd.NOW)
        self.assertEqual((fut["status"], fut["events"]), ("no_data", []))


class PriceIndexForecast(unittest.TestCase):
    def test_straight_line(self):
        # three boxes, every week 1% of the base price dearer: index 100, 101, ... 107 over the last 8 full
        # weeks (8 to 1 weeks ago). A straight line, +1 a week, no misses:
        #   week of Dec 7 is 2 weeks after the last point (107) -> 109; Dec 14 -> 110; range of width 0.
        conn, folder = fd.new_db()
        self.addCleanup(fd.close, conn, folder)
        fd.add_group(conn, 1, "yugioh", "New set", date(2026, 1, 16))
        for pid, base in ((1, 10000), (2, 20000), (3, 40000)):
            fd.add_product(conn, pid, "yugioh", 1, f"Box {pid}", "box")
            for back in range(8, 0, -1):
                fd.add_price(conn, pid, fd.monday(back) + timedelta(days=2), base * (100 + 8 - back) // 100)
        data = forecast.forecast(conn, 2, fd.NOW)
        s = next(x for x in data["series"] if x["key"] == "category_price_index_yugioh")
        self.assertEqual(s["status"], "ok")
        self.assertEqual([p["value"] for p in s["history"][-8:]], [100.0, 101.0, 102.0, 103.0, 104.0, 105.0,
                                                                  106.0, 107.0])
        self.assertIsNone(s["history"][0]["value"])
        self.assertEqual(s["points"], [{"week_start": "2026-12-07", "low": 109.0, "mid": 109.0, "high": 109.0},
                                       {"week_start": "2026-12-14", "low": 110.0, "mid": 110.0, "high": 110.0}])
        # the owner has no shows: the whole forecast says so, the price line is still there
        self.assertEqual(data["status"], "no_data")

    def test_four_weeks_of_prices_are_not_enough(self):
        conn, folder = fd.build(market_weeks=4, weeks=None, trends_weeks=None, notes_weeks=None)
        self.addCleanup(fd.close, conn, folder)
        s = forecast.forecast(conn, 4, fd.NOW)["series"][2]
        self.assertEqual((s["status"], s["need_days"], s["points"]), ("not_enough_data", 7, []))


class Ranges(unittest.TestCase):
    """Whatever the data, every range holds its middle."""

    def test_ranges_contain_the_middle(self):
        for maker in (fd.slow, fd.normal, fd.busy, fd.gappy, fd.with_outliers, fd.with_zero_sale):
            conn, folder = maker()
            try:
                data = forecast.forecast(conn, 4, fd.NOW)
                self.assertEqual(data["status"], "ok", maker.__name__)
                for s in data["series"]:
                    self.assertEqual(len(s["points"]), 4, (maker.__name__, s["key"]))
                    for p in s["points"]:
                        self.assertLessEqual(p["low"], p["mid"], (maker.__name__, s["key"]))
                        self.assertLessEqual(p["mid"], p["high"], (maker.__name__, s["key"]))
                        self.assertGreaterEqual(p["low"], 0)
            finally:
                fd.close(conn, folder)

    def test_a_growing_seller_still_gets_a_range_around_the_middle(self):
        # sales grow every week, so every past ratio is above 1 (the 10th percentile too): the low end is
        # pulled down to the middle instead of sitting above it
        conn, folder = make({8: 500, 7: 600, 6: 700, 5: 800, 4: 900, 3: 1000, 2: 1100, 1: 1200}, this_week=False)
        self.addCleanup(fd.close, conn, folder)
        p = forecast.forecast(conn, 1, fd.NOW)["series"][0]["points"][0]
        # middle = median of 500..1200 = (800 + 900) / 2 = $850
        self.assertEqual(p["mid"], 85000)
        self.assertEqual(p["low"], 85000)
        self.assertGreater(p["high"], p["mid"])

    def test_the_fake_calendar_widens_release_week(self):
        # the fake calendar has a release on Dec 11 and no earlier release week to learn from
        conn, folder = fd.normal()
        self.addCleanup(fd.close, conn, folder)
        pts = forecast.forecast(conn, 4, fd.NOW)["series"][0]["points"]
        self.assertEqual(pts[0]["no_examples_for"], ["release"])
        self.assertEqual(pts[1]["no_examples_for"], [])
        self.assertEqual(pts[0]["mid"], pts[1]["mid"])
        self.assertGreater(pts[0]["high"] - pts[0]["low"], pts[1]["high"] - pts[1]["low"])


if __name__ == "__main__":
    unittest.main()
