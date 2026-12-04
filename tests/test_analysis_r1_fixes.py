"""Tests for the fixes of review R1 (specs/REVIEW-R1-maths.md), one class per finding.
Run: python -m unittest discover -s tests -p "test_analysis_r1_fixes.py" -v

Every test here failed on the code as it was before station F2 (except the L8 ones, which exist to catch
mistakes planted near the thresholds). Hand-made numbers; the arithmetic is in the comments.

The alternating series used below: weekly values low, high, low, high ... Any 8 weeks in a row hold four of
each, so "the median of the 8 weeks before" is always their middle, every past week was the same distance
above or below it, the median of those past changes is 0 and their spread is 1.4826 x that distance.
  Google searches 48 / 52: usual 50, past changes -+4%, spread 1.4826 x 0.04 = 0.059304
  tile impressions 2500 / 2600 an hour: usual 2550, past changes -+1.961%, spread 0.02907
"""
import json
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fakedata as fd                                               # noqa: E402
from wna.analysis import besttimes, category, forecast, me, products, verdict        # noqa: E402
from wna.analysis import shows as showmod                           # noqa: E402

W0 = fd.THIS_WEEK                                                   # Monday 2026-11-30
LATER = fd.LATER                                                    # Tuesday 2026-12-08: W0 is "last week"
COMPLETE = fd.TRENDS_COMPLETE                                       # Sunday 2026-12-06: W0's row is a full week


def wk(back):
    return W0 - timedelta(weeks=back)


class Db(unittest.TestCase):
    def setUp(self):
        self.conn, self.folder = fd.new_db()

    def tearDown(self):
        fd.close(self.conn, self.folder)

    def also(self, pair):
        self.addCleanup(fd.close, *pair)
        return pair[0]

    # --- hand-made signals -------------------------------------------------------------------------
    def add_trends(self, this_week, weeks=34, imported_at=COMPLETE, file_name="trends.csv", low=48.0, high=52.0):
        """Google's weeks start on Sunday: the row for our Monday week is dated the day before."""
        values = {wk(k) - timedelta(days=1): (low if k % 2 == 0 else high) for k in range(1, weeks + 1)}
        if this_week is not None:
            values[W0 - timedelta(days=1)] = float(this_week)
        return fd.add_trends(self.conn, {"yugioh": values}, file_name=file_name, imported_at=imported_at)

    def add_shows(self, this_week_impressions):
        """One 2-hour show every Tuesday; impressions 5000 / 5200 -> 2500 / 2600 an hour."""
        for k in range(34, 0, -1):
            fd.add_show(self.conn, f"w{k}", fd.local(wk(k) + timedelta(days=1), 19), 120, 40, 50000, 25,
                        5000 if k % 2 == 0 else 5200)
        fd.add_show(self.conn, "w0", fd.local(W0 + timedelta(days=1), 19), 120, 40, 50000, 25,
                    this_week_impressions)

    def add_notes(self, this_week=(10, 12)):
        """Last week Mon..Thu at 8 PM: 20 20 22 18 live shows (median 20). This week Mon 8 PM and Tue 9 PM."""
        for i, live in enumerate((20, 20, 22, 18)):
            fd.add_note(self.conn, fd.local(wk(1) + timedelta(days=i), 20), live, 150)
        fd.add_note(self.conn, fd.local(W0, 20), this_week[0], 90)
        fd.add_note(self.conn, fd.local(W0 + timedelta(days=1), 21), this_week[1], 95)

    def heat(self, now=LATER):
        out = category.CategoryData(self.conn, now).heat()
        json.dumps(out, allow_nan=False)
        return out


ME_BELOW = {"verdict": "below", "status": "ok", "change_pct": -40.0, "which": ["sales"],
            "which_text": "sales (-40%)"}


# =================================================================================================== H1
class H1_OwnImpressionsStayOutOfTheScore(Db):
    def test_a_drop_in_my_own_impressions_does_not_make_the_category_slower(self):
        # searches 51: 51/50 - 1 = +2% -> z = 0.02 / 0.059304 = +0.337 -> NORMAL
        # my impressions 3570 -> 1785 an hour: 1785/2550 - 1 = -30% -> z = -0.30 / 0.02907 = -10 -> capped -4
        # Before: (1.0 x 0.337 + 0.75 x -4) / 1.75 = -1.52 -> SLOWER, from the owner's own bad week.
        # Now: only the outside signal counts -> score +0.34 -> NORMAL.
        self.add_trends(51)
        self.add_shows(3570)
        heat = self.heat()
        parts = {p["key"]: p for p in heat["parts"]}
        self.assertEqual((heat["verdict"], heat["score_z"], heat["signals_used"]), ("normal", 0.34, 1))
        mine = parts["my_impressions"]
        self.assertEqual((mine["status"], mine["change_pct"], mine["z"]), ("ok", -30.0, -4.0))
        self.assertEqual((mine["in_score"], mine["weight"]), (False, 0.0))
        self.assertTrue(mine["detail"].startswith("Not part of the score."))
        self.assertEqual([p["key"] for p in heat["parts"] if p["in_score"]],
                         ["price_heat_yugioh", "trends_yugioh", "notes_yugioh"])
        # still worked out and shown beside the score
        self.assertEqual((heat["my_impressions"]["status"], heat["my_impressions"]["change_pct"]), ("ok", -30.0))
        self.assertIn("Beside the score, not in it", heat["my_impressions"]["sentence"])
        self.assertNotIn("tile impressions", heat["sentence"])

    def test_only_my_impressions_is_no_verdict_and_who_is_unknown(self):
        # no prices, no Trends file, no notes: the owner's impressions fell 30% and are the only thing known.
        # Before: SLOWER at z -4.0 and "mostly the category". Now: not enough data, and nobody is blamed.
        self.add_shows(3570)
        heat = self.heat(fd.NOW)
        self.assertEqual((heat["status"], heat["verdict"], heat["score_z"], heat["confidence"]),
                         ("not_enough_data", None, None, None))
        self.assertIn("no outside signal yet", heat["sentence"])
        self.assertIn("cannot tell the category from your streams", heat["sentence"])
        self.assertEqual(heat["my_impressions"]["change_pct"], -30.0)       # computed, shown, not judged
        self.assertEqual(verdict.who(ME_BELOW, heat)["answer"], "unknown")

    def test_whole_database_without_outside_signals(self):
        # the "slow" fake database (impressions -29%, the owner's streams -40%) with prices, Trends and notes
        # taken out: before, "SLOWER ... mostly the category". Now who = unknown.
        conn = self.also(fd.build(category="slow", me="below", market_weeks=None, trends_weeks=None,
                                  notes_weeks=None))
        o = verdict.overview(conn, fd.NOW)
        self.assertEqual((o["me"]["verdict"], o["category"]["status"], o["category"]["verdict"],
                          o["who"]["answer"]), ("below", "not_enough_data", None, "unknown"))
        self.assertTrue(o["headline"].startswith("Not enough category data yet"))
        self.assertEqual(o["category"]["my_impressions"]["z"], -4.0)

    def test_impressions_that_point_the_other_way_only_lower_the_confidence(self):
        # searches 44: -12% -> z = -0.12 / 0.059304 = -2.023 (weight 1.0)
        # notes 10 and 12 against a usual 20: 0.50 and 0.60 -> median 0.55 -> -45% -> capped -4 (weight 1.5)
        # score = (1.0 x -2.023 + 1.5 x -4) / 2.5 = -3.209 -> SLOWER; 2 signals, both down -> medium.
        self.add_trends(44)
        self.add_notes()
        self.add_shows(5100)                                    # my impressions 0%: nothing to add
        calm = self.heat()
        self.assertEqual((calm["verdict"], calm["score_z"], calm["confidence"], calm["confidence_lowered"]),
                         ("slower", -3.21, "medium", False))
        # my impressions +6% (5406 -> 2703 an hour, z = 0.06 / 0.02907 = +2.06): up, against a SLOWER verdict.
        # The score does not move by a hair; the confidence drops one step.
        self.conn.execute("UPDATE shows SET impressions = 5406 WHERE show_id = 'w0'")
        self.conn.commit()
        loud = self.heat()
        self.assertEqual((loud["verdict"], loud["score_z"], loud["confidence"], loud["confidence_lowered"]),
                         ("slower", -3.21, "low", True))
        self.assertIs(loud["my_impressions"]["agrees"], False)
        self.assertIn("less sure", loud["my_impressions"]["sentence"])


# =================================================================================================== M1
class M1_SteadyDriftIsNotAHugeMove(unittest.TestCase):
    FLOOR = category.SPREAD_FLOOR["price"]

    def test_the_price_floor_is_one_percent(self):
        # 20 weeks at 100, then 101: +1% against a past spread of 0 -> the floor -> z = 0.01 / 0.01 = 1.0
        self.assertEqual(self.FLOOR, 0.01)
        vals = {wk(k): 100 for k in range(1, 21)}
        vals[W0] = 101
        self.assertAlmostEqual(category.series_part(vals, W0, self.FLOOR)["z"], 1.0)

    def drift(self, weekly, wobble=0.0, weeks=40):
        return {wk(k): 100.0 * weekly ** (weeks - k) * (1 + wobble * (1 if k % 2 else -1))
                for k in range(weeks, -1, -1)}

    def test_prices_sliding_half_a_percent_a_week(self):
        # every week is 0.995 x the week before. Against the middle of its 8 weeks before
        # (0.995^-4 and 0.995^-5 -> 1.020252 and 1.025379 -> 1.022816) each week sits at -2.23%, every week.
        # Before: -2.23% / 0.5% -> capped at -4.0, every single week. Now the usual change (-2.23%) is taken
        # off first: (-2.23 - -2.23) / 1% = 0.
        p = category.series_part(self.drift(0.995), W0, self.FLOOR)
        self.assertEqual(p["status"], "ok")
        self.assertAlmostEqual(p["change"] * 100, -2.231, places=3)
        self.assertAlmostEqual(p["usual_change"] * 100, -2.231, places=3)
        self.assertAlmostEqual(p["z"], 0.0, places=6)

    def test_the_same_slide_with_a_small_wobble_stays_far_from_the_cap(self):
        # +-0.1% wobble on top (the reviewer's proof P4): before -4.0 for 7 weeks in a row
        vals = self.drift(0.995, 0.001)
        for back in range(7):
            week = wk(back)
            p = category.series_part({w: v for w, v in vals.items() if w <= week}, week, self.FLOOR)
            self.assertLess(abs(p["z"]), 0.5, back)

    def test_a_growing_seller_is_not_busier_from_their_own_growth(self):
        # impressions growing 2% a week with a +-1% wobble: before +4.0 every week
        vals = self.drift(1.02, 0.01)
        p = category.series_part(vals, W0, category.SPREAD_FLOOR["impressions"])
        self.assertGreater(p["change"], 0.05)                    # still shown as about +9% on the page
        self.assertLess(abs(p["z"]), 1.0)

    def test_a_real_drop_on_top_of_the_slide_still_scores(self):
        # this week 3% under where the slide would put it: 0.97 / 1.022816 - 1 = -5.164%
        # z = (-5.164 - -2.231) / 1% = -2.93
        vals = self.drift(0.995)
        vals[W0] *= 0.97
        p = category.series_part(vals, W0, self.FLOOR)
        self.assertAlmostEqual(p["z"], -2.93, places=2)


# =================================================================================================== M2
class M2_BestTimeNeedsThreeShows(Db):
    def lucky(self):
        # ten Tuesday 7 PM shows of one hour, $420 ... $780 (middle $600), and one Friday 2 PM show of $900
        for i, dollars in enumerate([420, 460, 500, 540, 580, 620, 660, 700, 740, 780]):
            fd.add_show(self.conn, f"tue{i}", fd.local(wk(10 - i) + timedelta(days=1), 19), 60, 40,
                        dollars * 100, dollars // 20, 3000)
        fd.add_show(self.conn, "fri", fd.local(wk(1) + timedelta(days=4), 14), 60, 40, 90000, 45, 3000)

    def test_one_lucky_show_cannot_be_the_best_time(self):
        # overall middle of the 11 shows = $620
        #   Tuesday (10 x 600 + 2 x 620) / 12 = $603.33; Friday (1 x 900 + 2 x 620) / 3 = $713.33
        # Friday's single show still has the higher score, and before it took the top slot.
        self.lucky()
        data = besttimes.heatmap(self.conn, fd.NOW)
        cells = {(c["weekday"], c["hour"]): c for c in data["cells"]}
        self.assertEqual((cells[(1, 19)]["score"], cells[(1, 19)]["status"]), (60333, "ok"))
        self.assertEqual((cells[(4, 14)]["score"], cells[(4, 14)]["status"], cells[(4, 14)]["shows"]),
                         (71333, "few", 1))                      # stays on the map, marked "few"
        self.assertEqual([(t["label"], t["shows"]) for t in data["top"]], [("Tuesday 7 PM", 10)])
        self.assertEqual(data["top_note"], "")
        o = verdict.overview(self.conn, fd.NOW)
        self.assertEqual(o["best_time"]["label"], "Tuesday 7 PM")
        self.assertIn("Best time so far: Tuesday 7 PM (from 10 of your own past streams).", o["headline_details"])

    def test_no_slot_with_three_shows_says_so(self):
        # four shows in four different slots: a map, but nothing may be called a best time
        for i, (day, hour) in enumerate([(1, 19), (2, 19), (3, 19), (4, 14)]):
            fd.add_show(self.conn, f"s{i}", fd.local(wk(1) + timedelta(days=day), hour), 60, 40,
                        (50 + 10 * i) * 1000, 20, 3000)
        data = besttimes.heatmap(self.conn, fd.NOW)
        self.assertEqual((data["status"], data["top"]), ("ok", []))
        self.assertEqual(data["top_note"], "Not enough streams in any slot yet (a slot needs 3 before it can be "
                                           "called a best time).")
        self.assertEqual(sum(1 for c in data["cells"] if c["status"] == "few"), 4)
        o = verdict.overview(self.conn, fd.NOW)
        self.assertIsNone(o["best_time"])
        self.assertIn("Best time so far: not enough streams in any slot yet (a slot needs 3 before it can be "
                      "called a best time).", o["headline_details"])


# =================================================================================================== M3
WED = [80, 90, 100, 100, 100, 100, 110, 120]        # Wednesday 7 PM, 8 weeks ago ... last week -> median $100
TUE = [130, 140, 150, 150, 160, 170]                # Tuesday 7 PM, 6 weeks ago ... last week   -> median $150
# overall median of the 14 shows = (110 + 120) / 2 = $115
#   Tuesday   (6 x 150 + 2 x 115) / 8  = $141.25      Wednesday (8 x 100 + 2 x 115) / 10 = $103.00


class M3_CrowdingNeedsThreeNotesAndIsLimited(Db):
    def setUp(self):
        super().setUp()
        for i, dollars in enumerate(WED):
            fd.add_show(self.conn, f"wed{i}", fd.local(wk(8 - i) + timedelta(days=2), 19), 60, 40,
                        dollars * 100, dollars // 10, 3000)
        for i, dollars in enumerate(TUE):
            fd.add_show(self.conn, f"tue{i}", fd.local(wk(6 - i) + timedelta(days=1), 19), 60, 50,
                        dollars * 100, dollars // 10, 3000)

    def cells(self):
        data = besttimes.heatmap(self.conn, fd.NOW)
        return {(c["weekday"], c["hour"]): c for c in data["cells"]}, data

    def quiet_notes(self):
        for day, hour in ((0, 10), (6, 10), (0, 11), (6, 11)):       # four quiet mornings: 10 live shows each
            fd.add_note(self.conn, fd.local(wk(1) + timedelta(days=day), hour), 10, 80)

    def test_one_note_changes_nothing(self):
        # one note: Tuesday 7 PM had 40 live shows where the usual is 10. Before: score / sqrt(4) = halved,
        # and (the other way round) a single quiet note could multiply a slot by 3. Now: 1 note is not enough.
        cells, _ = self.cells()
        self.assertEqual(cells[(1, 19)]["score"], 14125)
        fd.add_note(self.conn, fd.local(wk(1) + timedelta(days=1), 19, 30), 40, 300)
        self.quiet_notes()
        cells, data = self.cells()
        self.assertEqual(data["overall_competition"], 10)
        tue = cells[(1, 19)]
        self.assertEqual((tue["notes"], tue["competition_median"], tue["crowding_factor"], tue["score"]),
                         (1, 40, None, 14125))
        self.assertEqual(data["top"][0]["label"], "Tuesday 7 PM")

    def test_three_notes_adjust_within_limits(self):
        # Tuesday 7 PM: three notes of 40 live shows. Wednesday 7 PM: three notes of 2. Four quiet notes of 10.
        # overall = median of 2 2 2 10 10 10 10 40 40 40 = 10
        #   Tuesday:   1 / sqrt(40 / 10) = 0.50 -> limited to 0.7 -> 14125 x 0.7 = 9887.5 -> 9888
        #   Wednesday: 1 / sqrt(2 / 10)  = 2.24 -> limited to 1.4 -> 10300 x 1.4 = 14420
        for k in (1, 2, 3):
            fd.add_note(self.conn, fd.local(wk(k) + timedelta(days=1), 19, 30), 40, 300)
            fd.add_note(self.conn, fd.local(wk(k) + timedelta(days=2), 19, 30), 2, 30)
        self.quiet_notes()
        cells, data = self.cells()
        self.assertEqual(data["overall_competition"], 10)
        self.assertEqual((cells[(1, 19)]["crowding_factor"], cells[(1, 19)]["score"]), (0.7, 9888))
        self.assertEqual((cells[(2, 19)]["crowding_factor"], cells[(2, 19)]["score"]), (1.4, 14420))

    def test_the_factor_itself(self):
        f = besttimes.crowding_factor
        self.assertIsNone(f(15, 10, 2))                              # 2 notes: no adjustment
        self.assertAlmostEqual(f(15, 10, 3), 0.8165, places=4)       # 1 / sqrt(1.5), inside the limits
        self.assertEqual(f(1000, 10, 5), 0.7)
        self.assertEqual(f(1, 10, 5), 1.4)
        self.assertIsNone(f(None, 10, 5))
        self.assertIsNone(f(15, None, 5))


# =================================================================================================== M4
class M4_EstimatedLengthStaysOutOfSalesPerHour(Db):
    def imported_show(self, show_id, start, dollars=600):
        """A show known only from an imported file: 3 sales within 20 minutes -> length 'about 20 minutes'."""
        fd.add_show(self.conn, show_id, start, None, None, None, None, None, status=None, source="whatnot_csv",
                    started_estimated=1)
        for i in range(3):
            fd.add_ledger(self.conn, f"{show_id}-L{i}", f"{show_id}-o{i}", show_id,
                          start + timedelta(minutes=10 * i), dollars * 100 // 3)

    def test_an_imported_show_is_counted_but_not_scored(self):
        # eight 3-hour Tuesday shows of $600 = $200 an hour. The imported Friday show: $600 "in 20 minutes"
        # = $1,800 an hour. Before: Friday 2 PM topped the map with a score of $733 an hour from one show.
        for k in range(8, 0, -1):
            fd.add_show(self.conn, f"tue{k}", fd.local(wk(k) + timedelta(days=1), 19), 180, 40, 60000, 30, 9000)
        self.imported_show("csv1", fd.local(wk(1) + timedelta(days=4), 14))
        loaded = {s["show_id"]: s for s in showmod.load_shows(self.conn)}
        self.assertEqual((loaded["csv1"]["minutes"], loaded["csv1"]["minutes_estimated"]), (20, True))
        self.assertEqual(loaded["csv1"]["sales_per_hour_cents"], 180000)
        data = besttimes.heatmap(self.conn, fd.NOW)
        fri = {(c["weekday"], c["hour"]): c for c in data["cells"]}[(4, 14)]
        self.assertEqual((fri["shows"], fri["scored_shows"], fri["length_estimated_shows"]), (1, 0, 1))
        self.assertEqual((fri["score"], fri["sales_per_hour_cents"], fri["status"]), (None, None, "few"))
        self.assertEqual((data["shows_used"], data["length_estimated_left_out"]), (8, 1))
        self.assertEqual(data["overall_sales_per_hour_cents"], 20000)
        self.assertEqual([t["label"] for t in data["top"]], ["Tuesday 7 PM"])
        self.assertTrue(all(c["score"] == 20000 for c in data["cells"] if c["score"] is not None))

    def test_only_imported_shows_says_why_there_is_no_map(self):
        for k in (4, 3, 2, 1):
            self.imported_show(f"csv{k}", fd.local(wk(k) + timedelta(days=4), 14))
        data = besttimes.heatmap(self.conn, fd.NOW)
        self.assertEqual((data["status"], data["top"], data["shows_used"]), ("no_data", [], 0))
        self.assertIn("imported files, which do not say how long a stream ran", data["message"])
        self.assertTrue(all(c["score"] is None for c in data["cells"]))


# =================================================================================================== M5
class M5_OneMultiplierPerWeek(Db):
    def test_a_week_with_two_kinds_of_event_is_not_counted_twice(self):
        # ten weekly shows of $600; the weeks 4 and 2 weeks ago had a holiday AND a shopping day and did $1,200.
        # Each kind learns x2.0 from the same two weeks. Next week has both.
        # Before: 600 x 2.0 x 2.0 = $2,400. Now: 600 x 2.0 = $1,200, what such weeks really did.
        for k in range(10, 0, -1):
            fd.add_show(self.conn, f"w{k}", fd.local(wk(k) + timedelta(days=1), 19), 120, 40,
                        120000 if k in (4, 2) else 60000, 30, 6000)
        for k in (4, 2, -1):                                         # -1 = the week of Dec 7
            day = wk(k) + timedelta(days=1)
            fd.add_event(self.conn, "holiday", "Holiday (fake)", day, game="all", source="rules")
            fd.add_event(self.conn, "shopping", "Shopping day (fake)", day, game="all", source="rules")
        data = forecast.forecast(self.conn, 2, fd.NOW)
        effects = {e["kind"]: (e["multiplier"], e["examples"]) for e in data["calendar_effects"]}
        self.assertEqual(effects, {"shopping": (2.0, 2), "holiday": (2.0, 2)})
        point = data["series"][0]["points"][0]
        self.assertEqual((point["events"], point["multiplier"], point["mid"]), (["holiday", "shopping"], 2.0, 120000))
        self.assertEqual(data["series"][0]["points"][1]["mid"], 60000)        # the plain week after
        self.assertIn("not all of them multiplied", data["method"])

    def test_the_multiplier_furthest_from_one_is_used(self):
        mult = {"holiday": (1.3, 2), "release": (0.5, 3), "promo": (None, 1), "ycs": (1.1, 2)}
        # |1.3 - 1| = 0.3, |0.5 - 1| = 0.5, |1.1 - 1| = 0.1 -> the release week's 0.5; never 1.3 x 0.5 x 1.1
        self.assertEqual(forecast.week_multiplier(["holiday", "promo", "release", "ycs"], mult),
                         (0.5, "release", ["promo"]))
        self.assertEqual(forecast.week_multiplier([], mult), (1.0, None, []))
        self.assertEqual(forecast.week_multiplier(["promo"], mult), (1.0, None, ["promo"]))


# =================================================================================================== M6
def my_shows(recent_sales, recent_peak):
    """Six usual shows of $600 and 40 peak viewers, then three recent ones."""
    conn, folder = fd.new_db()
    days = [fd.monday(4) + timedelta(days=1), fd.monday(4) + timedelta(days=3),
            fd.monday(3) + timedelta(days=1), fd.monday(3) + timedelta(days=3),
            fd.monday(2) + timedelta(days=1), fd.monday(2) + timedelta(days=3),
            fd.monday(1) + timedelta(days=1), fd.monday(1) + timedelta(days=3), fd.monday(0) + timedelta(days=1)]
    for i, day in enumerate(days):
        dollars, peak = (600, 40) if i < 6 else (recent_sales, recent_peak)
        fd.add_show(conn, f"s{i + 1}", fd.local(day, 19), 120, peak, dollars * 100, dollars // 20, 6000)
    return conn, folder


class M6_BelowWhenEitherIsDown(unittest.TestCase):
    def summary(self, recent_sales, recent_peak):
        conn, folder = my_shows(recent_sales, recent_peak)
        self.addCleanup(fd.close, conn, folder)
        return me.summary(conn, fd.NOW)

    def test_sales_down_forty_percent_is_not_at_your_usual(self):
        # viewers 48 against 40 = +20%, sales $360 against $600 = -40%.
        # Before: (+20 + -40) / 2 = -10% -> "AT your usual" and "nothing looks wrong on your side".
        r = self.summary(360, 48)
        self.assertEqual((r["verdict"], r["which"], r["change_pct"]), ("below", ["sales"], -40.0))
        self.assertEqual(r["sentence"], "Your last 3 streams were BELOW your usual on sales (viewers +20%, sales "
                                        "-40%: $360 against a usual $600).")
        cat = {"verdict": "normal", "status": "ok", "signals_short": "1 outside signal: 0 down, 1 up; middle of "
                                                                    "their changes +0.3%", "confidence": "low"}
        answer = verdict.who(r, cat)
        self.assertEqual(answer["answer"], "your_streams")
        self.assertIn("you are down on sales (-40%)", answer["sentence"])

    def test_right_at_the_fifteen_percent_band(self):
        # (recent sales $, recent peak) -> verdict, which.   Usual: $600 and 40 viewers.
        for sales, peak, want, which in [
            (510, 40, "below", ["sales"]),          # 510/600 = -15.0%: 15 or more down
            (512, 40, "usual", []),                 # -14.7%
            (690, 40, "above", ["sales"]),          # +15.0%
            (688, 40, "usual", []),                 # +14.7%
            (600, 34, "below", ["viewers"]),        # 34/40 = -15.0%
            (600, 35, "usual", []),                 # -12.5%
            (600, 46, "above", ["viewers"]),        # +15.0%
            (600, 45, "usual", []),                 # +12.5%
            (690, 34, "below", ["viewers"]),        # one up 15%, the other down 15%: BELOW, never ABOVE
            (480, 30, "below", ["viewers", "sales"]),
            (720, 48, "above", ["viewers", "sales"]),
        ]:
            r = self.summary(sales, peak)
            self.assertEqual((r["verdict"], r["which"]), (want, which), (sales, peak))

    def test_the_rule_itself(self):
        self.assertEqual(me.judge({"peak_viewers": 20.0, "sales_cents": -15.0}), ("below", ["sales_cents"]))
        self.assertEqual(me.judge({"peak_viewers": 15.0, "sales_cents": -14.9}), ("above", ["peak_viewers"]))
        self.assertEqual(me.judge({"peak_viewers": 14.9, "sales_cents": -14.9}), ("usual", []))
        self.assertEqual(me.judge({"sales_cents": -15.0}), ("below", ["sales_cents"]))   # viewers unknown


# =================================================================================================== M7
class M7_JudgeTheLastCompleteWeek(Db):
    def test_the_part_week_of_a_trends_file_is_left_out(self):
        # A weekly file downloaded on Thursday Dec 3: its last row, Sun Nov 29 to Sat Dec 5, was 5 days old.
        imp = self.add_trends(44, imported_at=fd.NOW)
        weeks = category.trends_by_import(self.conn, "yugioh")[imp]
        self.assertNotIn(W0, weeks)
        self.assertEqual(weeks[wk(1)], 52.0)                         # the full weeks before it are kept
        self.assertEqual(max(weeks), wk(1))
        # The same rows imported on Sunday Dec 6, when that week was over: kept.
        full = self.add_trends(44, imported_at=COMPLETE, file_name="later.csv")
        self.assertEqual(category.trends_by_import(self.conn, "yugioh")[full][W0], 44.0)

    def test_a_part_month_is_left_out_too(self):
        values = {date(2026, 10, 1): 50.0, date(2026, 11, 1): 52.0, date(2026, 12, 1): 20.0}
        imp = fd.add_trends(self.conn, {"yugioh": values}, period="month", imported_at=fd.NOW)   # Dec 3
        weeks = category.trends_by_import(self.conn, "yugioh")[imp]
        self.assertEqual(weeks[date(2026, 11, 23)], 52.0)
        self.assertNotIn(W0, weeks)                                  # Thursday Dec 3 is in December: unfinished
        self.assertEqual(max(weeks), date(2026, 11, 23))

    def test_one_day_of_prices_does_not_replace_last_weeks_verdict(self):
        # The "slow" fake database on Tuesday Dec 8: last week (Nov 30 to Dec 6) has prices, searches and notes.
        conn = self.also(fd.slow(trends_imported=COMPLETE))
        before = category.CategoryData(conn, LATER).heat()
        self.assertEqual((before["week_start"], before["week_end"], before["is_current_week"]),
                         ("2026-11-30", "2026-12-06", False))
        self.assertEqual((before["verdict"], before["confidence"], before["signals_used"]), ("slower", "high", 3))
        # Monday's collection brings one day of ordinary prices for the new week.
        # Before: the verdict jumped to "week of Dec 7: NORMAL, low confidence" on prices alone.
        for i, (_, _, base) in enumerate(fd.SEALED):
            fd.add_price(conn, 10000 + i, date(2026, 12, 7), base)
        after = category.CategoryData(conn, LATER).heat()
        self.assertEqual((after["week_start"], after["verdict"], after["confidence"], after["signals_used"]),
                         ("2026-11-30", "slower", "high", 3))
        self.assertEqual(after["this_week_signals"], 1)
        self.assertEqual(after["judged_note"], "Judged: last week (Nov 30 to Dec 6), the last complete week, on 3 "
                                               "outside signals. This week has 1 so far and is judged once it "
                                               "has 2.")
        o = verdict.overview(conn, LATER)
        self.assertEqual(o["headline"], "Yu-Gi-Oh on Whatnot looked SLOWER last week; your last 3 streams were "
                                        "below your usual.")
        self.assertEqual(o["who"]["answer"], "category")
        # Two notes on Monday evening (20 live shows, the usual): now the new week has 2 outside signals.
        fd.add_note(conn, fd.local(date(2026, 12, 7), 20), 20, 150)
        fd.add_note(conn, fd.local(date(2026, 12, 7), 21), 20, 150)
        now = category.CategoryData(conn, LATER).heat()
        self.assertEqual((now["week_start"], now["is_current_week"], now["signals_used"]), ("2026-12-07", True, 2))
        self.assertEqual(now["judged_note"], "Judged: this week so far (Dec 7 to Dec 13), on 2 outside signals.")

    def test_prices_alone_never_make_the_running_week_the_judged_one(self):
        # the commonest set-up: no Trends file, no notes. This week's prices are in (Wednesday), down 7%.
        conn = self.also(fd.build(category="slow", trends_weeks=None, notes_weeks=None))
        heat = category.CategoryData(conn, fd.NOW).heat()
        self.assertEqual((heat["week_start"], heat["is_current_week"], heat["signals_used"]),
                         ("2026-11-23", False, 1))
        self.assertEqual(heat["this_week_signals"], 1)
        # and once that week is over it is judged, as last week
        heat = category.CategoryData(conn, LATER).heat()
        self.assertEqual((heat["week_start"], heat["verdict"]), ("2026-11-30", "slower"))


# =================================================================================================== L1
class L1_RefundsComeOffTheBestSellers(Db):
    def test_refunded_sales_are_not_best_sellers(self):
        start = fd.local(wk(1) + timedelta(days=1), 19)
        fd.add_show(self.conn, "s", start, 120, 40, None, None, 4000)
        fd.add_ledger(self.conn, "L1", "A", "s", start, 50000, title="Refunded case")
        fd.add_ledger(self.conn, "L2", "A", "s", start + timedelta(days=2), 50000, title="Refunded case",
                      txn_type="order_refund")                              # all of it back: not a sale
        fd.add_ledger(self.conn, "L3", "B", "s", start, 3000, title="Kept pack")
        fd.add_ledger(self.conn, "L4", "C", "s", start, 3000, title="Half back box")
        fd.add_ledger(self.conn, "L5", "C", "s", start + timedelta(days=1), 1000, title="Half back box",
                      txn_type="refund")                                    # $10 of $30 back: $20 kept
        fd.add_order(self.conn, "o1", "s", start, 4000, title="Refunded tin")       # an order with its lines
        fd.add_ledger(self.conn, "L6", "o1", "s", start + timedelta(days=1), 4000, title="Refunded tin",
                      txn_type="order_refund")
        fd.add_order(self.conn, "o2", "s", start, 2500, title="Kept deck")
        data = products.summary(self.conn, fd.NOW)
        # Before: "Refunded case 1 x $500.00" led the list.
        self.assertEqual(data["my_best_sellers"], [
            {"title": "Kept pack", "count": 1, "sales_cents": 3000},
            {"title": "Kept deck", "count": 1, "sales_cents": 2500},
            {"title": "Half back box", "count": 1, "sales_cents": 2000}])


# =================================================================================================== L2
class L2_ForecastNeedsRecentStreams(Db):
    def weekly(self, backs, dollars=600):
        for k in backs:
            fd.add_show(self.conn, f"w{k}", fd.local(wk(k) + timedelta(days=1), 19), 120, 40, dollars * 100, 30,
                        6000)

    def test_year_old_shows_give_no_forecast(self):
        # six weekly shows a year ago, nothing since. Before: "ok", exactly $600 with a range of width 0.
        self.weekly(range(60, 54, -1))
        data = forecast.forecast(self.conn, 4, fd.NOW)
        self.assertEqual((data["status"], data["need_days"]), ("not_enough_data", None))
        self.assertTrue(data["message"].startswith("No recent streams: your last one was in the week of "
                                                   "Nov 10, 2025, more than 6 weeks ago."), data["message"])
        for s in data["series"][:2]:
            self.assertEqual((s["status"], s["points"]), ("not_enough_data", []))
        self.assertEqual(data["series"][0]["streamed_weeks"], 6)

    def test_right_at_six_weeks(self):
        self.weekly(range(11, 5, -1))                    # newest stream 6 weeks ago: still recent
        self.assertEqual(forecast.forecast(self.conn, 4, fd.NOW)["status"], "ok")
        self.conn.execute("DELETE FROM shows WHERE show_id = 'w6'")
        self.conn.commit()
        self.weekly([12])                                # now weeks 12..7: newest 7 weeks ago
        data = forecast.forecast(self.conn, 4, fd.NOW)
        self.assertEqual(data["status"], "not_enough_data")
        self.assertIn("No recent streams", data["message"])

    def test_a_stream_this_week_counts_as_recent(self):
        self.weekly(range(60, 54, -1))
        self.weekly([0])                                 # Tuesday of the running week
        self.assertEqual(forecast.forecast(self.conn, 4, fd.NOW)["status"], "ok")


# =================================================================================================== L3
class L3_NoBlendedPercent(Db):
    def test_counts_and_the_middle_change_replace_the_blend(self):
        # searches -12.0%, notes -45.0% (my impressions 0% are not counted).
        # Before: "change" was a weighted mean of unlike things, with the impressions in it.
        # Now: 2 outside signals, 2 down, 0 up, middle of their changes (-12.0 + -45.0) / 2 = -28.5%.
        self.add_trends(44)
        self.add_notes()
        self.add_shows(5100)
        heat = self.heat()
        self.assertEqual((heat["signals_used"], heat["signals_down"], heat["signals_up"]), (2, 2, 0))
        self.assertEqual((heat["median_change_pct"], heat["change_pct"]), (-28.5, -28.5))
        self.assertEqual(heat["signals_sentence"], "2 outside signals: 2 down, 0 up; middle of their changes "
                                                   "-28.5% (a rough guide, not a measurement of the category).")
        answer = verdict.who(ME_BELOW, heat)
        self.assertEqual(answer["answer"], "category")
        self.assertEqual(answer["sentence"], "Mostly the category: Yu-Gi-Oh as a whole looks slower (estimate; 2 "
                                             "outside signals: 2 down, 0 up; middle of their changes -28.5%) and "
                                             "your streams are down too, on sales (-40%).")

    def test_one_signal_up_one_down(self):
        # searches +12% (56), notes -45%: 1 down, 1 up; middle (12 + -45) / 2 = -16.5%
        self.add_trends(56)
        self.add_notes()
        heat = self.heat()
        self.assertEqual((heat["signals_down"], heat["signals_up"], heat["median_change_pct"]), (1, 1, -16.5))

    def test_a_low_confidence_category_reading_says_it_may_be_both(self):
        self.add_trends(44)                              # one outside signal only: low confidence
        heat = self.heat()
        self.assertEqual((heat["verdict"], heat["confidence"], heat["median_change_pct"]), ("slower", "low", -12.0))
        self.assertTrue(verdict.who(ME_BELOW, heat)["sentence"].endswith(
            "The category reading is low confidence, so it may be a bit of both."))


# =================================================================================================== L4
class L4_NeedDaysIsHonest(Db):
    def test_rebuilding_after_a_long_hole_is_counted(self):
        # 9 weeks of prices (11 to 19 weeks ago), a 10-week hole, then this week. Before: "7 more days".
        # A week can be compared once 4 of its 8 weeks before have a value: this week + 3 more, so the first
        # such week is 4 weeks away. The spread then comes from the old weeks (5 of them are in reach).
        vals = {wk(k): 100.0 for k in range(11, 20)}
        vals[W0] = 100.0
        p = category.series_part(vals, W0, 0.01)
        self.assertEqual((p["status"], p["need_days"]), ("not_enough_data", 28))
        # the same hole with the old weeks out of reach (30 to 38 weeks ago): 4 weeks for a base, then 4
        # weeks of changes to know the usual spread = 8 weeks
        vals = {wk(k): 100.0 for k in range(30, 39)}
        vals[W0] = 100.0
        self.assertEqual(category.series_part(vals, W0, 0.01)["need_days"], 56)
        # and it is true: feed a value every week and the first week that can be scored is that one
        for k in range(1, 8):
            vals[W0 + timedelta(weeks=k)] = 100.0
            self.assertEqual(category.series_part(vals, W0 + timedelta(weeks=k), 0.01)["status"], "not_enough_data")
        vals[W0 + timedelta(weeks=8)] = 100.0
        self.assertEqual(category.series_part(vals, W0 + timedelta(weeks=8), 0.01)["status"], "ok")

    def test_a_short_trends_file_asks_for_a_longer_one(self):
        # a file of 4 full weeks. Before: "about 35 more days needed" (waiting adds nothing to a file).
        values = {wk(k) - timedelta(days=1): 50.0 for k in range(0, 4)}
        fd.add_trends(self.conn, {"yugioh": values}, imported_at=COMPLETE)
        heat = self.heat()
        part = heat["parts"][1]
        self.assertEqual((part["key"], part["status"], part["need_days"], part["action"]),
                         ("trends_yugioh", "not_enough_data", None, "longer_trends_file"))
        self.assertIn("download a longer one (on Google Trends choose Past 12 months)", part["detail"])
        self.assertEqual((heat["status"], heat["need_days"]), ("not_enough_data", None))
        self.assertIn("Download a longer one (on Google Trends choose Past 12 months)", heat["sentence"])
        self.assertNotIn("more days", heat["sentence"])


# =================================================================================================== L5
class L5_LedgerTypesByAnExplicitList(Db):
    def test_only_listed_types_are_sales_or_refunds(self):
        for text, want in [("order_earnings", "sale"), ("Order Earnings", "sale"), ("order earnings", "sale"),
                           ("", "sale"), (None, "sale"), ("order_refund", "refund"), ("Refund", "refund"),
                           ("sales_tax", None), ("tip_earnings", None), ("shipping_refund", None),
                           ("tips", None), ("tip", None), ("shipping_charge", None), ("something_new", None)]:
            self.assertEqual(showmod.ledger_kind(text), want, text)

    def test_unknown_types_do_not_change_a_show(self):
        # one $10 sale. A sales-tax row and a shipping refund on the same order are not sales and not refunds.
        # Before: the tax row was added as a sale ($10.80) and the shipping refund taken off ($5.80).
        start = fd.local(wk(1) + timedelta(days=1), 19)
        fd.add_show(self.conn, "csv", start, None, None, None, None, None, status=None, source="whatnot_csv",
                    started_estimated=1)
        fd.add_ledger(self.conn, "L1", "A", "csv", start, 1000)
        fd.add_ledger(self.conn, "L2", "A", "csv", start, 80, txn_type="sales_tax")
        fd.add_ledger(self.conn, "L3", "A", "csv", start, 500, txn_type="shipping_refund")
        fd.add_ledger(self.conn, "L4", "B", "csv", start + timedelta(minutes=30), 300, txn_type="tip_earnings")
        s = me.streams(self.conn, 12, fd.NOW)["shows"][0]
        self.assertEqual((s["sales_count"], s["sales_cents"]), (1, 1000))


# =================================================================================================== L6, L7
class L6_L7_Wording(unittest.TestCase):
    def setUp(self):
        conn, folder = fd.normal()
        self.addCleanup(fd.close, conn, folder)
        self.o = verdict.overview(conn, fd.NOW)

    def test_best_time_so_far(self):
        text = " ".join(self.o["headline_details"])
        self.assertIn("Best time so far: ", text)
        self.assertNotIn("Best time this week", text)

    def test_one_sentence_explains_the_two_windows(self):
        # the recent-streams table = your last 3 streams; the category table = the judged week only
        self.assertEqual(self.o["tables_note"],
                         "This table covers your last 3 streams, whenever they were. The category table covers "
                         "one week only, the judged week (Nov 30 to Dec 6), so the same measure, such as your "
                         "tile impressions, can show a different change in each.")


# =================================================================================================== L8
class L8_RightAtTheThresholds(Db):
    def test_just_below_and_above_minus_one_and_plus_one(self):
        # one outside signal: searches against a usual of 50 with a spread of 0.059304.
        # z = -1 sits at 50 x (1 - 0.059304) = 47.03 and z = +1 at 52.97.
        for value, z, want in [(47.0, -1.01, "slower"),      # -6.0% / 5.9304% = -1.012
                               (47.1, -0.98, "normal"),      # -5.8% / 5.9304% = -0.978
                               (52.9, 0.98, "normal"),
                               (53.0, 1.01, "busier")]:
            conn, folder = fd.new_db()
            try:
                values = {wk(k) - timedelta(days=1): (48.0 if k % 2 == 0 else 52.0) for k in range(1, 35)}
                values[W0 - timedelta(days=1)] = value
                fd.add_trends(conn, {"yugioh": values}, imported_at=COMPLETE)
                heat = category.CategoryData(conn, LATER).heat()
                self.assertEqual((heat["score_z"], heat["verdict"]), (z, want), value)
            finally:
                fd.close(conn, folder)

    def test_exactly_one_spread_is_still_normal(self):
        # "below -1" and "above +1": a week exactly 1 spread away is NORMAL. 20 flat weeks, floor 1%, +-1%.
        for value, want in [(99.0, -1.0), (101.0, 1.0)]:
            vals = {wk(k): 100.0 for k in range(1, 21)}
            vals[W0] = value
            self.assertAlmostEqual(category.series_part(vals, W0, 0.01)["z"], want)

    def test_two_trends_files_cover_the_same_week_and_the_newest_wins(self):
        # the older file says +12% for the week (56), the newer one -12% (44). Both cover every week.
        self.add_trends(56, file_name="older.csv", imported_at=COMPLETE)
        newer = self.add_trends(44, file_name="newer.csv", imported_at=COMPLETE + timedelta(hours=1))
        by_import = category.trends_by_import(self.conn, "yugioh")
        self.assertEqual(category.trends_for_week(by_import, W0)[0], newer)
        part = self.heat()["parts"][1]
        self.assertEqual((part["value"], part["usual"], part["change_pct"]), (44, 50, -12.0))
        self.assertEqual(self.heat()["verdict"], "slower")


if __name__ == "__main__":
    unittest.main()
