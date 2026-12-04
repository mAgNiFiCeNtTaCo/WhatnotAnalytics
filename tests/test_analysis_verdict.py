"""Tests for the category estimate and the overview: wna/analysis/category.py and verdict.py.
Run: python -m unittest discover -s tests -p "test_analysis_verdict.py" -v

Hand-made numbers; the arithmetic is in the comments.

The alternating series used several times below: weekly values 100, 102, 100, 102, ... Any 8 weeks in a row
hold four of each, so "the median of the 8 weeks before" is always (100 + 102) / 2 = 101. Every past week
was therefore 100/101 - 1 = -0.990% or 102/101 - 1 = +0.990% against its own 8 weeks before:
median of those 0, MAD 1/101, spread = 1.4826 x 1/101. A week at value v then scores
    z = (v/101 - 1) / (1.4826/101) = (v - 101) / 1.4826.
(The z-score first takes off the median of the past changes; here that median is 0.)

Changed by station F2 after review R1 (specs/REVIEW-R1-maths.md): the owner's own tile impressions are no
longer part of the score, the price floor is 1%, the running week is judged only once it has 2 outside
signals, and the unfinished last week of a Google Trends file is left out. The new rules have their own tests
in test_analysis_r1_fixes.py; here the older tests were brought in line.
"""
import json
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fakedata as fd                                               # noqa: E402
from wna.analysis import category, verdict                         # noqa: E402

W0 = fd.THIS_WEEK                                                   # Monday 2026-11-30


def wk(back):
    return W0 - timedelta(weeks=back)


def alternating(low=100, high=102, weeks=34):
    """{week: value} for the `weeks` weeks before this one: even weeks back = low, odd = high."""
    return {wk(k): (low if k % 2 == 0 else high) for k in range(1, weeks + 1)}


class OnePart(unittest.TestCase):
    def part(self, values, floor=category.SPREAD_FLOOR["price"]):
        return category.series_part(values, W0, floor)

    def test_z_of_the_alternating_series(self):
        for value, change_pct, z in [
            (101, 0.0, 0.0),            # exactly the middle
            (99, -1.980, -1.349),       # 99/101 - 1 = -1.980%;  (99 - 101) / 1.4826 = -1.349
            (104, 2.970, 2.023),        # 104/101 - 1 = +2.970%; (104 - 101) / 1.4826 = +2.023
        ]:
            vals = alternating()
            vals[W0] = value
            p = self.part(vals)
            self.assertEqual(p["status"], "ok")
            self.assertEqual(p["usual"], 101)
            self.assertAlmostEqual(p["change"] * 100, change_pct, places=3)
            self.assertAlmostEqual(p["z"], z, places=3)
            self.assertEqual(p["history_weeks"], 34)

    def test_z_is_capped_at_four(self):
        vals = alternating()
        vals[W0] = 80                   # (80 - 101) / 1.4826 = -14.2 -> capped at -4
        self.assertEqual(self.part(vals)["z"], -4.0)

    def test_a_series_that_never_moved_uses_the_floor(self):
        # 20 weeks at 100, then 101: change +1%; the past spread is 0, so the floor is used.
        # Price floor 1% (raised from 0.5% after review R1, M1) -> z = 1; with a floor of 0.5% it would be 2.
        vals = {wk(k): 100 for k in range(1, 21)}
        vals[W0] = 101
        p = self.part(vals)
        self.assertAlmostEqual(p["change"], 0.01)
        self.assertAlmostEqual(p["z"], 1.0)
        self.assertAlmostEqual(self.part(vals, 0.005)["z"], 2.0)

    def test_gaps_are_not_zeros_and_do_not_drag_the_median(self):
        # The weeks 2, 4 and 6 weeks ago have no data (PC off). The 8 weeks before then hold
        #   102 (1 ago), 102 (3), 102 (5), 102 (7), 100 (8)  -> median 102.
        # Counted as zeros they would be 0 0 0 100 102 102 102 102 -> median 101: wrong.
        vals = alternating()
        for k in (2, 4, 6):
            del vals[wk(k)]
        vals[W0] = 102
        p = self.part(vals)
        self.assertEqual(p["status"], "ok")
        self.assertEqual(p["usual"], 102)
        self.assertEqual(p["change"], 0.0)
        self.assertEqual(p["z"], 0.0)
        self.assertEqual(p["history_weeks"], 31)
        # the same with None written in the gap weeks
        for k in (2, 4, 6):
            vals[wk(k)] = None
        self.assertEqual(self.part(vals)["usual"], 102)

    def test_no_value_this_week_is_no_data(self):
        p = self.part(alternating())
        self.assertEqual((p["status"], p["z"], p["change"]), ("no_data", None, None))

    def test_too_little_history_says_how_long(self):
        # 3 earlier weeks: 8 are needed (4 for the usual, 4 more to know the usual spread) -> 5 weeks = 35 days
        vals = {wk(1): 100, wk(2): 102, wk(3): 100, W0: 90}
        p = self.part(vals)
        self.assertEqual((p["status"], p["need_days"], p["z"]), ("not_enough_data", 35, None))
        # 7 earlier weeks -> 1 more week
        vals = alternating(weeks=7)
        vals[W0] = 90
        self.assertEqual(self.part(vals)["need_days"], 7)
        # 8 earlier weeks is enough
        vals = alternating(weeks=8)
        vals[W0] = 90
        self.assertEqual(self.part(vals)["status"], "ok")


class Confidence(unittest.TestCase):
    def parts(self, *pairs):
        return [{"z": z, "history_weeks": h} for z, h in pairs]

    def test_levels(self):
        c = category._confidence
        # three parts point down, each with 8+ weeks behind it
        self.assertEqual(c(self.parts((-2, 10), (-1.5, 8), (-3, 30)), "slower", -2.1), "high")
        # the same three, one with only 5 weeks of history: not high; 3 of 3 agree -> medium
        self.assertEqual(c(self.parts((-2, 10), (-1.5, 5), (-3, 30)), "slower", -2.1), "medium")
        # two parts, both down
        self.assertEqual(c(self.parts((-2, 10), (-1.5, 10)), "slower", -1.8), "medium")
        # two parts that disagree: 1 of 2 is not a majority
        self.assertEqual(c(self.parts((-3, 10), (0.5, 10)), "slower", -1.5), "low")
        # a single part
        self.assertEqual(c(self.parts((-3, 30)), "slower", -3), "low")
        # NORMAL: a part agrees when it is itself between -1 and +1
        self.assertEqual(c(self.parts((0.2, 9), (-0.4, 9), (0.9, 9), (2.5, 9)), "normal", 0.6), "high")
        self.assertEqual(c(self.parts((3.5, 9), (-3.0, 9)), "normal", 0.2), "low")


class PriceIndex(unittest.TestCase):
    """Three sealed products of a new set, priced every Wednesday."""

    def setUp(self):
        self.conn, self.folder = fd.new_db()
        fd.add_group(self.conn, 1, "yugioh", "New set", date(2026, 1, 16))
        fd.add_group(self.conn, 2, "yugioh", "Old set", date(2023, 3, 10))          # older than 2 years
        self.products = [(11, 10000), (12, 20000), (13, 40000)]                      # $100, $200, $400
        for pid, _ in self.products:
            fd.add_product(self.conn, pid, "yugioh", 1, f"Box {pid}", "box")
        fd.add_product(self.conn, 99, "yugioh", 2, "Old box", "box")
        fd.add_product(self.conn, 98, "yugioh", 1, "Chase card", "single", sealed=False)
        fd.add_product(self.conn, 97, "yugioh", 1, "Tin", "tin")                     # sealed, but not box/bundle/case

    def tearDown(self):
        fd.close(self.conn, self.folder)

    def price_week(self, back, factors):
        day = wk(back) + timedelta(days=2)
        for (pid, base), f in zip(self.products, factors):
            if f is not None:
                fd.add_price(self.conn, pid, day, int(round(base * f)))
        # prices that must never touch the index: an old set, a single, a tin, all swinging wildly
        for pid in (99, 98, 97):
            fd.add_price(self.conn, pid, day, 5000 * (back + 1))

    def test_chain_index_heat_and_breadth(self):
        # weeks 10..1 ago: every product at its base price -> each week ratio 1.00 -> index 100
        # this week: 0.97, 0.97, 0.95 of base -> ratios 0.97 0.97 0.95 -> median 0.97 -> index 97
        #   heat = 97 / median(100 x 8) - 1 = -3.0%; none of the 3 rose -> breadth 0%
        #   past weeks never moved -> spread floor 1% -> z = -3.0 / 1 = -3.0
        for back in range(10, 0, -1):
            self.price_week(back, [1, 1, 1])
        self.price_week(0, [0.97, 0.97, 0.95])
        series = category.price_series(self.conn, "yugioh", [wk(k) for k in range(10, -1, -1)])
        self.assertEqual([round(series[wk(k)]["index"], 6) for k in range(10, 0, -1)], [100.0] * 10)
        self.assertAlmostEqual(series[W0]["index"], 97.0)
        self.assertAlmostEqual(series[W0]["ratio"], 0.97)
        self.assertEqual(series[W0]["breadth_pct"], 0.0)
        self.assertEqual(series[W0]["products"], 3)
        data = category.CategoryData(self.conn, fd.NOW)
        heat = data.heat(W0)                                         # this week, asked for by name
        part = heat["parts"][0]
        self.assertEqual((part["key"], part["status"], part["change_pct"], part["z"]),
                         ("price_heat_yugioh", "ok", -3.0, -3.0))
        self.assertEqual(part["weight"], 1.0)
        # the only part with data decides: slower, but with one part the confidence is low
        self.assertEqual((heat["verdict"], heat["score_z"], heat["change_pct"], heat["confidence"]),
                         ("slower", -3.0, -3.0, "low"))
        self.assertEqual(heat["sentence"], "This week Yu-Gi-Oh on Whatnot looks SLOWER (estimate, low confidence): "
                                           "sealed prices -3.0%.")
        # Left to itself the app does not judge this week yet: it has 1 outside signal, 2 are needed. It
        # judges last week (prices flat -> NORMAL) and says so.
        judged = data.heat()
        self.assertEqual((judged["week_start"], judged["is_current_week"], judged["verdict"]),
                         (wk(1).isoformat(), False, "normal"))
        self.assertIn("This week has 1 so far and is judged once it has 2.", judged["judged_note"])

    def test_breadth_counts_products_that_rose(self):
        # this week 1.10, 1.02, 0.99 -> median ratio 1.02 -> index 102; 2 of 3 rose -> 66.7%
        for back in range(3, 0, -1):
            self.price_week(back, [1, 1, 1])
        self.price_week(0, [1.10, 1.02, 0.99])
        cell = category.price_series(self.conn, "yugioh", [wk(k) for k in range(3, -1, -1)])[W0]
        self.assertAlmostEqual(cell["index"], 102.0)
        self.assertAlmostEqual(cell["breadth_pct"], 66.667, places=3)

    def test_weeks_without_prices_are_gaps_and_the_chain_goes_on(self):
        # weeks 10..5 ago at base; 4 and 3 weeks ago nothing was collected; 2 weeks ago +10% (against the last
        # week with prices, 5 weeks ago) -> index 110; then unchanged.
        for back in range(10, 4, -1):
            self.price_week(back, [1, 1, 1])
        for back in (2, 1, 0):
            self.price_week(back, [1.10, 1.10, 1.10])
        series = category.price_series(self.conn, "yugioh", [wk(k) for k in range(10, -1, -1)])
        self.assertIsNone(series[wk(4)]["index"])
        self.assertIsNone(series[wk(3)]["index"])
        self.assertEqual(series[wk(4)]["products"], 0)
        self.assertAlmostEqual(series[wk(5)]["index"], 100.0)
        self.assertAlmostEqual(series[wk(2)]["index"], 110.0)
        self.assertAlmostEqual(series[W0]["index"], 110.0)
        # on the Category page the gap weeks are None (drawn as a gap), never 0
        data = category.trends(self.conn, 12, fd.NOW)
        points = {p["week_start"]: p["value"] for s in data["series"] if s["key"] == "price_index_yugioh"
                  for p in s["points"]}
        self.assertIsNone(points[wk(4).isoformat()])
        self.assertIsNone(points[wk(3).isoformat()])
        self.assertEqual(points[wk(2).isoformat()], 110.0)
        self.assertIsNone(points[wk(11).isoformat()])               # before the first price: also a gap
        # heat this week: the 8 weeks before hold 110 110 (gap) (gap) 100 100 100 100 -> median 100 -> +10.0%
        heat = {p["week_start"]: p["value"] for s in data["series"] if s["key"] == "price_heat_yugioh"
                for p in s["points"]}
        self.assertEqual(heat[W0.isoformat()], 10.0)
        json.dumps(data, allow_nan=False)

    def test_fewer_than_three_products_is_no_data(self):
        for back in range(10, -1, -1):
            self.price_week(back, [1, 1, None])                     # only 2 products priced
        series = category.price_series(self.conn, "yugioh", [wk(k) for k in range(10, -1, -1)])
        self.assertTrue(all(c["index"] is None for c in series.values()))
        heat = category.CategoryData(self.conn, fd.NOW).heat()
        self.assertEqual(heat["parts"][0]["status"], "no_data")
        self.assertEqual((heat["status"], heat["verdict"]), ("no_data", None))

    def test_a_product_missing_one_week_is_skipped_that_week_only(self):
        # 4 products would be needed to lose one and keep 3: here product 13 has no price this week, so only
        # 2 ratios exist -> no value this week (a gap), and last week's index stays the newest.
        for back in range(3, 0, -1):
            self.price_week(back, [1, 1, 1])
        self.price_week(0, [1.05, 1.05, None])
        series = category.price_series(self.conn, "yugioh", [wk(k) for k in range(3, -1, -1)])
        self.assertIsNone(series[W0]["index"])
        self.assertAlmostEqual(series[wk(1)]["index"], 100.0)


class OutsideSignals(unittest.TestCase):
    """Search interest (an outside signal) and the owner's tile impressions (context only), with hand-made
    weekly values. Looked at on Tuesday Dec 8 (fd.LATER), when the week of Nov 30 is the last complete week
    and a Trends file imported on Sunday Dec 6 holds it as a full week."""

    def setUp(self):
        self.conn, self.folder = fd.new_db()

    def tearDown(self):
        fd.close(self.conn, self.folder)

    def add_trends(self, this_week, weeks=34):
        # Google's weeks start on Sunday: the row for our Monday week is dated the day before.
        # 48, 52, 48, 52 ...: usual 50, each past week -4% or +4% -> spread 1.4826 x 0.04 = 0.0593
        values = {wk(k) - timedelta(days=1): (48.0 if k % 2 == 0 else 52.0) for k in range(1, weeks + 1)}
        values[W0 - timedelta(days=1)] = float(this_week)
        return fd.add_trends(self.conn, {"yugioh": values}, imported_at=fd.TRENDS_COMPLETE)

    def add_shows(self, this_week_impressions):
        # one 2-hour show every Tuesday; impressions 5000, 5200, 5000 ... -> 2500 / 2600 an hour:
        # usual 2550, each past week -+50/2550 = -+1.961% -> spread 1.4826 x 0.01961 = 0.02907
        for k in range(34, 0, -1):
            fd.add_show(self.conn, f"w{k}", fd.local(wk(k) + timedelta(days=1), 19), 120, 40, 50000, 25,
                        5000 if k % 2 == 0 else 5200)
        fd.add_show(self.conn, "w0", fd.local(W0 + timedelta(days=1), 19), 120, 40, 50000, 25,
                    this_week_impressions)

    def heat(self):
        return category.CategoryData(self.conn, fd.LATER).heat()

    def test_score_comes_from_the_outside_signal(self):
        # searches 44: 44/50 - 1 = -12%  -> z = -0.12 / 0.0593 = -2.023 -> below -1 -> SLOWER
        # my impressions 5100 -> 2550 an hour: 0% -> z = 0: shown, weight 0, not in the score
        # (before review R1 they were: (1.0 x -2.023 + 0.75 x 0) / 1.75 = -1.16)
        # one outside signal -> low confidence; "change" = the middle of the outside changes = -12.0%
        self.add_trends(44)
        self.add_shows(5100)
        heat = self.heat()
        parts = {p["key"]: p for p in heat["parts"]}
        self.assertEqual((parts["trends_yugioh"]["change_pct"], parts["trends_yugioh"]["z"]), (-12.0, -2.02))
        self.assertEqual((parts["my_impressions"]["change_pct"], parts["my_impressions"]["z"]), (0.0, 0.0))
        self.assertEqual(parts["my_impressions"]["value"], 2550)
        self.assertEqual(parts["my_impressions"]["usual"], 2550)
        self.assertEqual((parts["my_impressions"]["weight"], parts["my_impressions"]["in_score"]), (0.0, False))
        self.assertEqual(parts["price_heat_yugioh"]["status"], "no_data")
        self.assertEqual(parts["notes_yugioh"]["status"], "no_data")
        self.assertEqual((heat["verdict"], heat["score_z"], heat["change_pct"], heat["confidence"]),
                         ("slower", -2.02, -12.0, "low"))
        self.assertEqual((heat["week_start"], heat["is_current_week"]), (W0.isoformat(), False))

    def test_searches_up(self):
        # searches 56: +12% -> z = +2.023 -> BUSIER (one outside signal: low confidence)
        # my impressions 5406 -> 2703 an hour: 2703/2550 - 1 = +6.0% -> z = 0.06 / 0.02907 = +2.064:
        #   pointing the same way, noted beside the score
        self.add_trends(56)
        self.add_shows(5406)
        heat = self.heat()
        self.assertEqual((heat["verdict"], heat["score_z"], heat["change_pct"], heat["confidence"]),
                         ("busier", 2.02, 12.0, "low"))
        self.assertEqual((heat["my_impressions"]["change_pct"], heat["my_impressions"]["z"],
                          heat["my_impressions"]["agrees"]), (6.0, 2.06, True))

    def test_small_moves_are_normal(self):
        # searches 51: +2% -> z = 0.02 / 0.0593 = 0.337 -> NORMAL
        self.add_trends(51)
        self.add_shows(5000)
        heat = self.heat()
        self.assertEqual((heat["verdict"], heat["score_z"], heat["confidence"]), ("normal", 0.34, "low"))

    def test_an_old_trends_file_is_not_used(self):
        # the newest file ends 3 weeks ago: no value for this week or last week -> that part is no data.
        # Nothing else from outside either: no verdict, however the owner's impressions look.
        values = {wk(k) - timedelta(days=1): 50.0 for k in range(3, 40)}
        fd.add_trends(self.conn, {"yugioh": values})
        self.add_shows(5100)
        heat = category.CategoryData(self.conn, fd.NOW).heat()
        parts = {p["key"]: p for p in heat["parts"]}
        self.assertEqual(parts["trends_yugioh"]["status"], "no_data")
        self.assertIn("download a fresh one", parts["trends_yugioh"]["detail"])
        self.assertEqual(parts["my_impressions"]["status"], "ok")
        self.assertEqual((heat["status"], heat["verdict"]), ("not_enough_data", None))

    def test_values_of_two_files_are_never_mixed(self):
        # An older file on another scale (all 10s) also covers the past weeks. The newest file that covers
        # the judged week is used for the whole comparison: usual 50, not 10 or a mix.
        old = {wk(k) - timedelta(days=1): 10.0 for k in range(1, 40)}
        fd.add_trends(self.conn, {"yugioh": old}, file_name="old.csv")
        self.add_trends(44)
        part = self.heat()["parts"][1]
        self.assertEqual((part["usual"], part["change_pct"]), (50, -12.0))

    def test_last_week_is_judged_when_this_week_has_nothing_yet(self):
        # Monday morning: nothing of this week is in. The newest file ends with last week.
        values = {wk(k) - timedelta(days=1): (48.0 if k % 2 == 0 else 52.0) for k in range(2, 40)}
        values[wk(1) - timedelta(days=1)] = 44.0
        fd.add_trends(self.conn, {"yugioh": values})
        heat = category.CategoryData(self.conn, fd.NOW).heat()
        self.assertEqual(heat["week_start"], wk(1).isoformat())
        self.assertIs(heat["is_current_week"], False)
        self.assertTrue(heat["sentence"].startswith("Last week (Nov 23 to Nov 29) Yu-Gi-Oh on Whatnot looks SLOWER"))


class Notes(unittest.TestCase):
    def setUp(self):
        self.conn, self.folder = fd.new_db()

    def tearDown(self):
        fd.close(self.conn, self.folder)

    def earlier(self, counts=(20, 20, 22, 18)):
        for i, live in enumerate(counts):                           # last week, Mon..Thu at 8 PM
            fd.add_note(self.conn, fd.local(wk(1) + timedelta(days=i), 20), live, 150)

    def test_notes_against_similar_hours(self):
        # earlier notes at 8 PM: 20 20 22 18 -> median 20
        # this week at 8 PM and 9 PM: 10 and 12 -> 10/20 = 0.50, 12/20 = 0.60 -> median 0.55 -> -45%
        # a note at 8 AM (5 shows) has no earlier note within 2 hours: it is not used
        # spread: too few past weeks, so from the single earlier counts: MAD of 20 20 22 18 = 1
        #   -> 1.4826 x 1 / 20 = 0.0741 -> z = -0.45 / 0.0741 = -6.07 -> capped -4
        self.earlier()
        fd.add_note(self.conn, fd.local(W0, 20), 10, 90)
        fd.add_note(self.conn, fd.local(W0 + timedelta(days=1), 21), 12, 95)
        fd.add_note(self.conn, fd.local(W0 + timedelta(days=2), 8), 5, 30)
        heat = category.CategoryData(self.conn, fd.NOW).heat()
        part = heat["parts"][3]
        self.assertEqual((part["key"], part["status"], part["change_pct"], part["z"], part["weight"]),
                         ("notes_yugioh", "ok", -45.0, -4.0, 1.5))
        self.assertIn("2 notes this week", part["detail"])
        self.assertEqual(heat["verdict"], "slower")

    def test_one_note_this_week_is_not_enough(self):
        self.earlier()
        fd.add_note(self.conn, fd.local(W0, 20), 10, 90)
        part = category.CategoryData(self.conn, fd.NOW).heat()["parts"][3]
        self.assertEqual((part["status"], part["z"], part["change_pct"]), ("not_enough_data", None, None))

    def test_three_earlier_notes_are_not_enough(self):
        self.earlier((20, 20, 22))
        fd.add_note(self.conn, fd.local(W0, 20), 10, 90)
        fd.add_note(self.conn, fd.local(W0 + timedelta(days=1), 20), 12, 95)
        part = category.CategoryData(self.conn, fd.NOW).heat()["parts"][3]
        self.assertEqual(part["status"], "not_enough_data")
        self.assertIn("have 2 and 3", part["detail"])

    def test_a_note_without_a_count_is_not_a_zero(self):
        # "didn't count" (None) notes are skipped: the two real counts still give 21/20 and 19/20 -> median 1.0
        self.earlier()
        fd.add_note(self.conn, fd.local(W0, 20), None, 300)
        fd.add_note(self.conn, fd.local(W0 + timedelta(days=1), 20), 21, 150)
        fd.add_note(self.conn, fd.local(W0 + timedelta(days=2), 20), 19, 150)
        part = category.CategoryData(self.conn, fd.NOW).heat()["parts"][3]
        self.assertEqual((part["status"], part["change_pct"], part["z"]), ("ok", 0.0, 0.0))

    def test_notes_by_hour_on_the_category_page(self):
        self.earlier()                                              # Mon, Tue, Wed, Thu of last week at 8 PM
        fd.add_note(self.conn, fd.local(W0, 20), 10, 90)            # Monday 8 PM again
        data = category.trends(self.conn, 8, fd.NOW)
        cells = {(c["weekday"], c["hour"]): c for c in data["notes_by_hour"]}
        # Monday 8 PM: 20 and 10 live shows -> median 15; top viewers 150 and 90 -> median 120
        self.assertEqual(cells[(0, 20)], {"weekday": 0, "hour": 20, "live_shows_median": 15,
                                          "top_viewers_median": 120, "notes": 2})
        self.assertEqual(cells[(3, 20)]["live_shows_median"], 18)
        series = {s["key"]: s for s in data["series"]}
        # weekly medians: last week 20 20 22 18 -> 20; this week 10
        self.assertEqual([p["value"] for p in series["notes_live_shows_yugioh"]["points"][-2:]], [20, 10])
        self.assertIsNone(series["notes_live_shows_yugioh"]["points"][0]["value"])


class WhoIsIt(unittest.TestCase):
    """The four answers, from the rule table alone."""

    SIGNALS = "2 outside signals: 2 down, 0 up; middle of their changes -8.0%"

    def who(self, me_verdict, cat_verdict, confidence="medium"):
        me_block = {"verdict": me_verdict, "status": "ok" if me_verdict else "not_enough_data",
                    "change_pct": -45.0, "which": ["viewers", "sales"],
                    "which_text": "viewers (-30%) and sales (-45%)"}
        cat_block = {"verdict": cat_verdict, "status": "ok" if cat_verdict else "not_enough_data",
                     "change_pct": -8.0, "signals_short": self.SIGNALS, "confidence": confidence}
        return verdict.who(me_block, cat_block)

    def test_rule_table(self):
        self.assertEqual(self.who("below", "normal")["answer"], "your_streams")
        self.assertEqual(self.who("below", "busier")["answer"], "your_streams")
        self.assertEqual(self.who("below", "slower")["answer"], "category")
        for cat in ("slower", "normal", "busier", None):
            self.assertEqual(self.who("usual", cat)["answer"], "neither")
            self.assertEqual(self.who("above", cat)["answer"], "neither")
        self.assertEqual(self.who("below", None)["answer"], "unknown")
        for cat in ("slower", "normal", "busier", None):
            self.assertEqual(self.who(None, cat)["answer"], "unknown")

    def test_sentences_carry_the_numbers(self):
        s = self.who("below", "normal")["sentence"]
        self.assertIn("Most likely your streams, not the category", s)
        self.assertIn("viewers (-30%) and sales (-45%)", s)           # which of your numbers is down
        self.assertIn(self.SIGNALS, s)                                # the outside signals, counted
        s = self.who("below", "slower")["sentence"]
        self.assertIn("Mostly the category", s)
        self.assertIn(self.SIGNALS, s)
        self.assertIn("viewers (-30%) and sales (-45%)", s)
        # no "the category is down 8%" (a blend of unlike things read as a measurement: review R1, L3), and
        # no comparing your percent with it
        self.assertNotIn("(-8.0%, estimate)", s)
        self.assertNotIn("a bit of both", s)
        # a category reading that rests on one signal, or on signals that disagree: it may be both
        self.assertIn("so it may be a bit of both", self.who("below", "slower", "low")["sentence"])
        self.assertIn("not enough outside category data", self.who("below", None)["sentence"])


class Overview(unittest.TestCase):
    """Whole fake databases through verdict.overview."""

    def run_overview(self, pair):
        conn, folder = pair
        self.addCleanup(fd.close, conn, folder)
        out = verdict.overview(conn, fd.NOW)
        json.dumps(out, allow_nan=False)
        return out

    def test_slow_category_says_slower(self):
        # Thursday Dec 3: this week has prices (Wednesday) and 3 notes -> 2 outside signals, so it is judged.
        # The Google Trends file was downloaded this week: its last, unfinished week is left out.
        o = self.run_overview(fd.slow(me="below"))
        self.assertEqual(o["status"], "ok")
        self.assertEqual(o["category"]["verdict"], "slower")
        self.assertLess(o["category"]["score_z"], -1)
        self.assertEqual(o["category"]["confidence"], "medium")
        self.assertEqual([(p["key"], p["status"]) for p in o["category"]["parts"]],
                         [("price_heat_yugioh", "ok"), ("trends_yugioh", "no_data"), ("my_impressions", "ok"),
                          ("notes_yugioh", "ok")])
        self.assertTrue(all(p["z"] < 0 for p in o["category"]["parts"] if p["status"] == "ok"))
        self.assertEqual((o["category"]["signals_used"], o["category"]["signals_down"],
                          o["category"]["signals_up"]), (2, 2, 0))
        self.assertEqual(o["category"]["judged_note"],
                         "Judged: this week so far (Nov 30 to Dec 6), on 2 outside signals.")
        self.assertEqual(o["me"]["verdict"], "below")
        self.assertEqual(o["who"]["answer"], "category")
        # the headline is ONE short sentence; the sentences with the numbers are in headline_details
        self.assertEqual(o["headline"],
                         "Yu-Gi-Oh on Whatnot looks SLOWER this week; your last 3 streams were below your usual.")
        details = " ".join(o["headline_details"])
        self.assertTrue(details.startswith(
            "This week Yu-Gi-Oh on Whatnot looks SLOWER (estimate, medium confidence)"))
        self.assertIn("Your last 3 streams were BELOW your usual on viewers and sales", details)
        self.assertIn("Mostly the category", details)

    def test_slow_week_with_three_outside_signals_is_high_confidence(self):
        # The same database looked at on Tuesday Dec 8, with a Trends file imported on Sunday Dec 6: the week
        # of Nov 30 is now the last complete week and has prices, searches and notes, all down.
        conn, folder = fd.slow(me="below", trends_imported=fd.TRENDS_COMPLETE)
        self.addCleanup(fd.close, conn, folder)
        o = verdict.overview(conn, fd.LATER)
        cat = o["category"]
        self.assertEqual((cat["verdict"], cat["confidence"], cat["signals_used"], cat["signals_down"]),
                         ("slower", "high", 3, 3))
        self.assertEqual([p["status"] for p in cat["parts"]], ["ok"] * 4)
        self.assertEqual((cat["week_start"], cat["is_current_week"]), ("2026-11-30", False))
        self.assertEqual(o["headline"],
                         "Yu-Gi-Oh on Whatnot looked SLOWER last week; your last 3 streams were below your usual.")
        self.assertEqual(o["who"]["answer"], "category")

    def test_normal_category_says_normal(self):
        o = self.run_overview(fd.normal(me="usual"))
        self.assertEqual(o["category"]["verdict"], "normal")
        self.assertTrue(-1 <= o["category"]["score_z"] <= 1)
        self.assertEqual(o["me"]["verdict"], "usual")
        self.assertEqual(o["who"]["answer"], "neither")
        self.assertEqual(o["headline"],
                         "Yu-Gi-Oh on Whatnot looks NORMAL this week; your last 3 streams were at your usual.")
        self.assertIn("looks NORMAL (estimate, ", " ".join(o["headline_details"]))

    def test_busy_category_says_busier(self):
        o = self.run_overview(fd.busy(me="above"))
        self.assertEqual(o["category"]["verdict"], "busier")
        self.assertGreater(o["category"]["score_z"], 1)
        self.assertEqual(o["me"]["verdict"], "above")
        self.assertEqual(o["who"]["answer"], "neither")
        self.assertEqual(o["headline"],
                         "Yu-Gi-Oh on Whatnot looks BUSIER this week; your last 3 streams were above your usual.")
        self.assertIn("looks BUSIER (estimate, ", " ".join(o["headline_details"]))

    def test_who_all_four_answers_on_whole_databases(self):
        # me below + category normal -> your streams
        o = self.run_overview(fd.normal(me="below"))
        self.assertEqual((o["me"]["verdict"], o["category"]["verdict"], o["who"]["answer"]),
                         ("below", "normal", "your_streams"))
        self.assertIn("Most likely your streams, not the category", " ".join(o["headline_details"]))
        self.assertLessEqual(len(o["headline"]), 140)
        # me below + category busier -> your streams
        o = self.run_overview(fd.busy(me="below"))
        self.assertEqual((o["category"]["verdict"], o["who"]["answer"]), ("busier", "your_streams"))
        # me below + category slower -> the category
        o = self.run_overview(fd.slow(me="below"))
        self.assertEqual(o["who"]["answer"], "category")
        # me at usual + category slower -> neither
        o = self.run_overview(fd.slow(me="usual"))
        self.assertEqual((o["me"]["verdict"], o["category"]["verdict"], o["who"]["answer"]),
                         ("usual", "slower", "neither"))
        # too little of everything -> unknown
        o = self.run_overview(fd.little(me="below"))
        self.assertEqual(o["who"]["answer"], "unknown")
        # me below, no category data at all -> unknown
        o = self.run_overview(fd.build(me="below", market_weeks=None, trends_weeks=None, notes_weeks=None,
                                       weeks=3))
        self.assertEqual((o["me"]["verdict"], o["category"]["verdict"], o["who"]["answer"]),
                         ("below", None, "unknown"))
        # (the only category signal is the owner's own impressions, with too little history)
        self.assertEqual(o["headline"], "Not enough category data yet to say how busy Yu-Gi-Oh on Whatnot is; "
                                        "your last 3 streams were below your usual.")

    def test_headline_has_best_time_and_next_bump(self):
        o = self.run_overview(fd.normal())
        # every fake show runs 7-10 PM on Tue / Thu / Sat
        self.assertIn(o["best_time"]["weekday"], (1, 3, 5))
        self.assertIn(o["best_time"]["hour"], (19, 20, 21))
        self.assertIn(f"Best time so far: {o['best_time']['label']} (from {o['best_time']['shows']} of your "
                      "own past streams).", o["headline_details"])
        self.assertGreaterEqual(o["best_time"]["shows"], 3)
        # the next Yu-Gi-Oh release that counts is Dec 11; the small reprint on Dec 5 (weight 0.3) and the
        # Pokemon set on Dec 4 are passed over
        self.assertEqual(o["next_bump"], {"title": "Test Winter Set (fake)", "date": "2026-12-11",
                                          "kind": "release", "game": "yugioh", "days_away": 8})
        self.assertEqual(o["headline_details"][-1], "Next demand bump: Test Winter Set (fake) releases on Dec 11.")

    def test_too_little_data(self):
        o = self.run_overview(fd.little())
        cat = o["category"]
        self.assertEqual((cat["status"], cat["verdict"], cat["confidence"]), ("not_enough_data", None, None))
        # 2 earlier weeks of prices and of searches; 8 are needed -> 6 more weeks = 42 days
        self.assertEqual(cat["need_days"], 42)
        self.assertEqual(cat["sentence"], "Not enough data yet to say how busy Yu-Gi-Oh on Whatnot is: "
                                          "about 42 more days needed.")
        parts = {p["key"]: p for p in cat["parts"]}
        self.assertEqual(parts["price_heat_yugioh"]["need_days"], 42)
        # the Trends file was downloaded this week, so its last row is an unfinished week and is left out;
        # waiting is never the answer for a file (review R1, L4)
        self.assertEqual((parts["trends_yugioh"]["status"], parts["trends_yugioh"]["need_days"]), ("no_data", None))
        self.assertEqual(parts["my_impressions"]["need_days"], 49)      # 1 earlier week with a stream
        self.assertEqual((o["me"]["status"], o["me"]["need_days"]), ("not_enough_data", 6))
        self.assertEqual(o["status"], "not_enough_data")
        self.assertEqual(o["need_days"], 6)                              # the nearer of the two
        self.assertIn("Not enough data yet", o["headline"])
        self.assertNotIn("NORMAL", o["headline"])

    def test_empty_database(self):
        o = self.run_overview(fd.empty())
        self.assertEqual((o["status"], o["need_days"]), ("no_data", None))
        self.assertEqual((o["category"]["status"], o["me"]["status"], o["who"]["answer"]),
                         ("no_data", "no_data", "unknown"))
        self.assertIsNone(o["best_time"])
        self.assertIsNone(o["next_bump"])
        self.assertEqual(o["headline"], "No data yet.")
        self.assertEqual(len(o["headline_details"]), 1)
        self.assertTrue(all(s["last_updated"] is None and s["stale_since"] is None for s in o["sources"]))

    def test_weeks_with_the_pc_off(self):
        # nothing collected 5 and 6 weeks ago: the verdict still works and stays NORMAL
        conn, folder = fd.gappy()
        self.addCleanup(fd.close, conn, folder)
        o = verdict.overview(conn, fd.NOW)
        self.assertEqual((o["category"]["verdict"], o["me"]["verdict"]), ("normal", "usual"))
        data = category.trends(conn, 12, fd.NOW)
        for key in ("price_index_yugioh", "price_heat_pokemon", "my_impressions_per_hour",
                    "notes_live_shows_yugioh"):
            points = {p["week_start"]: p["value"] for s in data["series"] if s["key"] == key for p in s["points"]}
            self.assertIsNone(points[wk(5).isoformat()], key)
            self.assertIsNone(points[wk(6).isoformat()], key)
            self.assertIsNotNone(points[wk(4).isoformat()], key)
            self.assertIsNotNone(points[wk(7).isoformat()], key)

    def test_all_card_games_or_only_yugioh(self):
        o = self.run_overview(fd.slow())
        self.assertEqual([g["game"] for g in o["category"]["other_games"]], ["pokemon", "onepiece"])
        self.assertIn("for Yu-Gi-Oh only", o["category"]["market_note"])
        o = self.run_overview(fd.slow(market_wide=True))
        self.assertTrue(all(g["z"] < -1 for g in o["category"]["other_games"]))
        self.assertIn("market-wide", o["category"]["market_note"])

    def test_envelope_and_parts_shape(self):
        o = self.run_overview(fd.normal(stale=True))
        for key in ("status", "need_days", "message", "estimate", "sources", "generated_at", "headline", "headline_details",
                    "category", "me", "who", "best_time", "next_bump"):
            self.assertIn(key, o)
        self.assertIs(o["estimate"], True)
        self.assertEqual(o["generated_at"], "2026-12-03T21:00:00Z")
        src = {s["source"]: s for s in o["sources"]}
        self.assertEqual(src["tcgcsv_daily"]["stale_since"], "2026-12-02T21:00:00Z")
        for p in o["category"]["parts"]:
            for key in ("key", "label", "change_pct", "z", "status", "detail", "source", "last_updated"):
                self.assertIn(key, p)
        self.assertEqual(o["category"]["parts"][0]["last_updated"], "2026-11-28T21:01:00Z")
        self.assertEqual(o["category"]["week_start"], "2026-11-30")

    def test_same_seed_same_result(self):
        a = self.run_overview(fd.slow())
        b = self.run_overview(fd.slow())
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
