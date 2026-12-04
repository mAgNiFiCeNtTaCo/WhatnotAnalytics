"""Tests for wna/analysis/besttimes.py. Run: python -m unittest discover -s tests -p "test_analysis_besttimes.py" -v

Hand-made shows, all one hour long at 7 PM Central, so sales per hour = the show's sales:
  Wednesday, 8 shows: $80 90 100 100 100 100 110 120   -> cell median $100
  Tuesday,   6 shows: $130 140 150 150 160 170         -> cell median $150
  Friday,    1 show:  $180  (the one lucky night)      -> cell median $180
Overall median of the 15 shows (sorted 80 90 100 100 100 100 110 120 130 ...) = the 8th = $120.
Shrunk scores, (n x cell median + 2 x overall) / (n + 2):
  Tuesday   (6 x 150 + 2 x 120) / 8  = 1140 / 8  = $142.50
  Friday    (1 x 180 + 2 x 120) / 3  =  420 / 3  = $140.00
  Wednesday (8 x 100 + 2 x 120) / 10 = 1040 / 10 = $104.00
Unshrunk, Friday's single $180 night would top the map; shrunk, steady Tuesday does.

After review R1 (station F2): a slot needs 3 shows to be a "best time" at all, so Friday stays on the map,
marked "few", and is not in `top`; the crowding adjustment needs 3 notes in the slot and stays between 0.7
and 1.4. More tests of those rules are in test_analysis_r1_fixes.py.
"""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fakedata as fd                                               # noqa: E402
from wna.analysis import besttimes                                  # noqa: E402
from wna.timeutil import UTC                                        # noqa: E402

WED = [80, 90, 100, 100, 100, 100, 110, 120]        # 8 weeks ago ... last week
TUE = [130, 140, 150, 150, 160, 170]                # 6 weeks ago ... last week


def make():
    conn, folder = fd.new_db()
    for i, dollars in enumerate(WED):
        day = fd.monday(8 - i) + timedelta(days=2)
        fd.add_show(conn, f"wed{i}", fd.local(day, 19), 60, 40, dollars * 100, dollars // 10, 3000)
    for i, dollars in enumerate(TUE):
        day = fd.monday(6 - i) + timedelta(days=1)
        fd.add_show(conn, f"tue{i}", fd.local(day, 19), 60, 50, dollars * 100, dollars // 10, 3000)
    # 55 peak viewers: more than usual, but not far enough from the others to be thrown out as an outlier
    fd.add_show(conn, "fri", fd.local(fd.monday(1) + timedelta(days=4), 19), 60, 55, 18000, 18, 3000)
    return conn, folder


class CoveredHours(unittest.TestCase):
    def test_plain_show(self):
        # Tuesday 7:00 PM, 3 hours -> 7 PM, 8 PM, 9 PM
        start = fd.local(fd.monday(1) + timedelta(days=1), 19)
        self.assertEqual(besttimes.covered_cells(start, 180, fd.TZ), [(1, 19), (1, 20), (1, 21)])

    def test_short_ends_do_not_count(self):
        # 7:50 PM for 80 minutes = 7:50 to 9:10: 10 minutes of the 7 PM hour, all of 8 PM, 10 minutes of 9 PM
        # -> only the 8 PM hour has 15 minutes or more
        start = fd.local(fd.monday(1) + timedelta(days=1), 19, 50)
        self.assertEqual(besttimes.covered_cells(start, 80, fd.TZ), [(1, 20)])
        # a 5-minute show still counts for the hour it started in
        self.assertEqual(besttimes.covered_cells(start, 5, fd.TZ), [(1, 19)])

    def test_past_midnight(self):
        # Saturday 11 PM, 2 hours -> Saturday 11 PM and Sunday 12 AM
        start = fd.local(fd.monday(1) + timedelta(days=5), 23)
        self.assertEqual(besttimes.covered_cells(start, 120, fd.TZ), [(5, 23), (6, 0)])

    def test_night_the_clocks_go_back(self):
        # Sat 2026-10-31 11 PM daylight time = 04:00 UTC Nov 1. Four real hours: 11 PM, 12 AM, 1 AM (daylight),
        # 1 AM again (standard). The repeated 1 AM is one cell, so 3 cells for 4 hours.
        start = datetime(2026, 11, 1, 4, 0, tzinfo=UTC)
        self.assertEqual(besttimes.covered_cells(start, 240, fd.TZ), [(5, 23), (6, 0), (6, 1)])

    def test_night_the_clocks_go_forward(self):
        # Sat 2026-03-07 11 PM standard time = 05:00 UTC Mar 8. Four real hours: 11 PM, 12 AM, 1 AM, then
        # 3 AM (2 AM does not exist that night).
        start = datetime(2026, 3, 8, 5, 0, tzinfo=UTC)
        self.assertEqual(besttimes.covered_cells(start, 240, fd.TZ), [(5, 23), (6, 0), (6, 1), (6, 3)])


class Heatmap(unittest.TestCase):
    def setUp(self):
        self.conn, self.folder = make()

    def tearDown(self):
        fd.close(self.conn, self.folder)

    def cells(self, data):
        return {(c["weekday"], c["hour"]): c for c in data["cells"]}

    def test_one_lucky_show_does_not_top_the_map(self):
        data = besttimes.heatmap(self.conn, fd.NOW)
        json.dumps(data, allow_nan=False)
        self.assertEqual(data["status"], "ok")
        self.assertEqual((data["shows_used"], data["outliers_left_out"]), (15, 0))
        self.assertEqual(data["overall_sales_per_hour_cents"], 12000)
        cells = self.cells(data)
        self.assertEqual(len(data["cells"]), 7 * 24)
        tue, fri, wed = cells[(1, 19)], cells[(4, 19)], cells[(2, 19)]
        self.assertEqual((tue["shows"], tue["sales_per_hour_cents"], tue["score"], tue["status"]),
                         (6, 15000, 14250, "ok"))
        self.assertEqual((fri["shows"], fri["sales_per_hour_cents"], fri["score"], fri["status"]),
                         (1, 18000, 14000, "few"))
        self.assertEqual((wed["shows"], wed["sales_per_hour_cents"], wed["score"], wed["status"]),
                         (8, 10000, 10400, "ok"))
        # the raw numbers put Friday first, the scores do not
        self.assertGreater(fri["sales_per_hour_cents"], tue["sales_per_hour_cents"])
        self.assertGreater(tue["score"], fri["score"])
        # Friday has 1 show: on the map, marked "few", never a best time
        self.assertEqual([(t["label"], t["score"]) for t in data["top"]],
                         [("Tuesday 7 PM", 14250), ("Wednesday 7 PM", 10400)])
        # peak viewers: the middle show of the cell
        self.assertEqual((tue["peak_viewers_median"], fri["peak_viewers_median"]), (50, 55))

    def test_never_streamed_slots_are_no_data_not_zero(self):
        data = besttimes.heatmap(self.conn, fd.NOW)
        empty = [c for c in data["cells"] if c["status"] == "no_data"]
        self.assertEqual(len(empty), 168 - 3)
        for c in empty:
            self.assertEqual((c["shows"], c["notes"]), (0, 0))
            self.assertIsNone(c["score"])
            self.assertIsNone(c["sales_per_hour_cents"])
            self.assertIsNone(c["peak_viewers_median"])
            self.assertIsNone(c["competition_median"])

    def test_a_crowded_slot_scores_lower(self):
        # notes: Tuesday 7 PM had 40 live shows on three evenings; four quiet mornings had 10 each.
        # overall competition = median of 40 40 40 10 10 10 10 = 10; Tuesday 7 PM = 40 -> 4 times as crowded
        # adjustment 1 / sqrt(40 / 10) = 0.5, limited to 0.7 -> Tuesday score = 14250 x 0.7 = 9975.
        # Friday has no note: still 14000. Wednesday (10400) now leads the slots that may be a best time.
        for k in (1, 2, 3):
            fd.add_note(self.conn, fd.local(fd.monday(k) + timedelta(days=1), 19, 30), 40, 300)
        for day, hour in ((0, 10), (6, 10), (0, 11), (6, 11)):
            fd.add_note(self.conn, fd.local(fd.monday(1) + timedelta(days=day), hour), 10, 80)
        data = besttimes.heatmap(self.conn, fd.NOW)
        cells = self.cells(data)
        self.assertEqual(data["overall_competition"], 10)
        self.assertEqual((cells[(1, 19)]["competition_median"], cells[(1, 19)]["crowding_factor"],
                          cells[(1, 19)]["score"]), (40, 0.7, 9975))
        self.assertEqual(cells[(4, 19)]["score"], 14000)
        self.assertEqual([t["label"] for t in data["top"]], ["Wednesday 7 PM", "Tuesday 7 PM"])
        # a slot with a note but no show of the owner: competition known, no score, marked "few"
        monday10 = cells[(0, 10)]
        self.assertEqual((monday10["shows"], monday10["notes"], monday10["score"], monday10["status"],
                          monday10["competition_median"]), (0, 1, None, "few", 10))

    def test_a_zero_sale_show_counts_as_zero(self):
        # one more Friday show that sold nothing: Friday cell = median of 180 and 0 = $90
        # overall: 16 shows, sorted 0 80 90 100 100 100 100 110 | 120 130 ... -> (110 + 120) / 2 = $115
        # Friday score = (2 x 90 + 2 x 115) / 4 = $102.50
        fd.add_show(self.conn, "fri0", fd.local(fd.monday(2) + timedelta(days=4), 19), 60, 15, 0, 0, 3000)
        data = besttimes.heatmap(self.conn, fd.NOW)
        fri = self.cells(data)[(4, 19)]
        self.assertEqual(data["overall_sales_per_hour_cents"], 11500)
        self.assertEqual((fri["shows"], fri["sales_per_hour_cents"], fri["score"]), (2, 9000, 10250))

    def test_a_show_without_sales_numbers_is_left_out(self):
        fd.add_show(self.conn, "unknown", fd.local(fd.monday(2) + timedelta(days=4), 19), 60, 15, None, None, 3000)
        data = besttimes.heatmap(self.conn, fd.NOW)
        self.assertEqual(data["shows_used"], 15)
        self.assertEqual(self.cells(data)[(4, 19)]["shows"], 1)

    def test_a_long_show_counts_for_every_hour(self):
        # a 3-hour Sunday show, $120 -> $40 an hour in each of 2 PM, 3 PM, 4 PM
        fd.add_show(self.conn, "sun", fd.local(fd.monday(1) + timedelta(days=6), 14), 180, 30, 12000, 12, 9000)
        cells = self.cells(besttimes.heatmap(self.conn, fd.NOW))
        for hour in (14, 15, 16):
            self.assertEqual((cells[(6, hour)]["shows"], cells[(6, hour)]["sales_per_hour_cents"]), (1, 4000))
        self.assertEqual(cells[(6, 17)]["status"], "no_data")


class FewOrNone(unittest.TestCase):
    def test_empty_database(self):
        conn, folder = fd.empty()
        self.addCleanup(fd.close, conn, folder)
        data = besttimes.heatmap(conn, fd.NOW)
        self.assertEqual((data["status"], data["top"]), ("no_data", []))
        self.assertEqual(len(data["cells"]), 168)
        self.assertTrue(all(c["status"] == "no_data" and c["score"] is None for c in data["cells"]))

    def test_three_shows_are_not_enough(self):
        # 3 weekly shows, 4 needed -> 1 more at 7 days apart = 7 days
        conn, folder = fd.new_db()
        self.addCleanup(fd.close, conn, folder)
        for k in (3, 2, 1):
            fd.add_show(conn, f"s{k}", fd.local(fd.monday(k) + timedelta(days=1), 19), 60, 40, 10000, 10, 3000)
        data = besttimes.heatmap(conn, fd.NOW)
        self.assertEqual((data["status"], data["need_days"], data["top"]), ("not_enough_data", 7, []))
        self.assertIn("about 7 more days", data["message"])

    def test_outlier_shows_are_left_out(self):
        conn, folder = fd.with_outliers()
        self.addCleanup(fd.close, conn, folder)
        data = besttimes.heatmap(conn, fd.NOW)
        self.assertEqual(data["outliers_left_out"], 2)
        self.assertEqual(data["status"], "ok")
        # every fake show is around $600 in 3 hours = $200 an hour; the x8 show must not lift any slot far
        # above that (its $1,600 an hour would otherwise show in Tuesday's cells)
        self.assertTrue(all(c["score"] < 26000 for c in data["cells"] if c["score"] is not None))


if __name__ == "__main__":
    unittest.main()
