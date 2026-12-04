"""Tests for the owner's own numbers: wna/analysis/shows.py and me.py.
Run: python -m unittest discover -s tests -p "test_analysis_me.py" -v

The databases are written by hand below; the arithmetic of every expected number is in the comments.
Dollar amounts in the comments, whole cents in the code.
"""
import json
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fakedata as fd                                    # noqa: E402
from wna.analysis import me, shows as showmod           # noqa: E402

# Nine show days, oldest first. NOW is Thursday 2026-12-03, 3 PM Central.
# Six "usual" shows (Tue + Thu of the weeks of Nov 2, Nov 9, Nov 16), then the last three (Nov 24, Nov 26, Dec 1).
BASE_DAYS = [fd.monday(4) + timedelta(days=1), fd.monday(4) + timedelta(days=3),
             fd.monday(3) + timedelta(days=1), fd.monday(3) + timedelta(days=3),
             fd.monday(2) + timedelta(days=1), fd.monday(2) + timedelta(days=3)]
RECENT_DAYS = [fd.monday(1) + timedelta(days=1), fd.monday(1) + timedelta(days=3), fd.monday(0) + timedelta(days=1)]


def make(base_sales, base_peaks, recent_sales, recent_peaks):
    """A database with one 2-hour show at 7 PM on each day above. Sales in dollars (None = unknown)."""
    conn, folder = fd.new_db()
    days = BASE_DAYS[:len(base_sales)] + RECENT_DAYS[:len(recent_sales)]
    sales = list(base_sales) + list(recent_sales)
    peaks = list(base_peaks) + list(recent_peaks)
    for i, day in enumerate(days):
        cents = None if sales[i] is None else sales[i] * 100
        fd.add_show(conn, f"s{i + 1}", fd.local(day, 19), 120, peaks[i], cents,
                    None if cents is None else cents // 2000, 6000)
    return conn, folder


class Base(unittest.TestCase):
    def setUp(self):
        self.to_close = []

    def tearDown(self):
        for conn, folder in self.to_close:
            fd.close(conn, folder)

    def db(self, *args):
        pair = make(*args)
        self.to_close.append(pair)
        return pair[0]

    def scenario(self, pair):
        self.to_close.append(pair)
        return pair[0]


class YourUsual(Base):
    def test_below_your_usual(self):
        # usual sales 500 600 700 600 500 700 -> sorted 500 500 600 600 700 700 -> median 600, mean 3600/6 = 600
        # usual peaks 40 50 60 40 50 60       -> sorted 40 40 50 50 60 60       -> median 50,  mean 300/6 = 50
        # last 3: sales 300 330 360 -> median 330 -> 330/600 = 0.55 -> -45%
        #         peaks 30 35 40    -> median 35  -> 35/50  = 0.70 -> -30%
        # both are down 15% or more -> BELOW, on viewers and on sales (review R1, M6: the two are no longer
        # averaged; the change that decided it is the bigger drop, -45%)
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [300, 330, 360], [30, 35, 40])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["verdict"], "below")
        self.assertEqual(r["recent_show_ids"], ["s7", "s8", "s9"])
        self.assertEqual(r["usual_shows"], 6)
        m = r["metrics"]
        self.assertEqual(m["sales_cents"], {"recent": 33000, "usual_median": 60000, "usual_mean": 60000,
                                            "change_pct": -45.0})
        self.assertEqual(m["peak_viewers"], {"recent": 35, "usual_median": 50, "usual_mean": 50,
                                             "change_pct": -30.0})
        self.assertEqual(r["change_pct"], -45.0)
        self.assertEqual(r["which"], ["viewers", "sales"])
        self.assertEqual(r["sentence"], "Your last 3 streams were BELOW your usual on viewers and sales (viewers "
                                        "-30%, sales -45%: $330 against a usual $600).")

    def test_at_your_usual(self):
        # last 3: sales 580 600 650 -> median 600 -> 0%; peaks 45 50 55 -> median 50 -> 0% -> AT your usual
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [580, 600, 650], [45, 50, 55])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["verdict"], "usual")
        self.assertEqual(r["change_pct"], 0.0)

    def test_above_your_usual(self):
        # last 3: sales 900 840 780 -> median 840 -> 840/600 = 1.40 -> +40%
        #         peaks 55 60 65    -> median 60  -> 60/50   = 1.20 -> +20%  -> both up 15% or more -> ABOVE
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [900, 840, 780], [55, 60, 65])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["verdict"], "above")
        self.assertEqual(r["metrics"]["sales_cents"]["change_pct"], 40.0)
        self.assertEqual(r["metrics"]["peak_viewers"]["change_pct"], 20.0)
        self.assertEqual(r["change_pct"], 40.0)
        self.assertEqual(r["which"], ["viewers", "sales"])

    def test_just_inside_the_band_is_usual(self):
        # last 3: sales 516 -> 516/600 = 0.86 -> -14%; peaks 44 -> 44/50 = 0.88 -> -12%: neither is 15% down
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [516, 516, 516], [44, 44, 44])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["change_pct"], -14.0)
        self.assertEqual((r["verdict"], r["which"]), ("usual", []))

    def test_one_of_the_two_at_fifteen_percent_is_below(self):
        # last 3: sales 510 -> -15%; peaks 44 -> -12%. Before review R1 the average (-13.5%) made this "usual".
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [510, 510, 510], [44, 44, 44])
        r = me.summary(conn, fd.NOW)
        self.assertEqual((r["verdict"], r["which"], r["change_pct"]), ("below", ["sales"], -15.0))

    def test_zero_sale_stream_counts_as_zero(self):
        # usual sales 0 400 600 800 -> median (400 + 600) / 2 = 500, mean 1800 / 4 = 450.
        # (Dropping the 0 would give median 600 and mean 600: that would be wrong.)
        conn = self.db([0, 400, 600, 800], [10, 40, 50, 60], [500, 500, 500], [45, 45, 45])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["usual_shows"], 4)
        self.assertEqual(r["metrics"]["sales_cents"]["usual_median"], 50000)
        self.assertEqual(r["metrics"]["sales_cents"]["usual_mean"], 45000)
        # usual sales count: 0 20 30 40 orders -> median 25
        self.assertEqual(r["metrics"]["sales_count"]["usual_median"], 25)
        s = {x["show_id"]: x for x in me.streams(conn, 12, fd.NOW)["shows"]}
        self.assertEqual(s["s1"]["sales_cents"], 0)
        self.assertEqual(s["s1"]["sales_count"], 0)
        self.assertIs(s["s1"]["zero_sales"], True)
        self.assertIs(s["s1"]["outlier"], False)             # a bad night is not an outlier
        self.assertIsNone(s["s1"]["avg_price_cents"])        # no sale, so no average price (not 0)

    def test_zero_sales_in_the_last_streams(self):
        # last 3 sold 0, 0, 300 -> median 0 -> 0 / 600 = -100%; peaks 20 25 30 -> 25 / 50 = -50% -> BELOW
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [0, 0, 300], [20, 25, 30])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["metrics"]["sales_cents"]["recent"], 0)
        self.assertEqual(r["metrics"]["sales_cents"]["change_pct"], -100.0)
        self.assertEqual(r["change_pct"], -100.0)
        self.assertEqual(r["verdict"], "below")

    def test_unknown_sales_are_not_zero(self):
        # s2 has no sales numbers at all (None): usual sales come from 500 700 600 500 700 only
        # sorted 500 500 600 700 700 -> median 600, mean 3000 / 5 = 600. Counted as 0 the median would be 550.
        conn = self.db([500, None, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [600, 600, 600], [50, 50, 50])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["usual_shows"], 6)
        self.assertEqual(r["metrics"]["sales_cents"]["usual_median"], 60000)
        self.assertEqual(r["metrics"]["sales_cents"]["usual_mean"], 60000)
        s = {x["show_id"]: x for x in me.streams(conn, 12, fd.NOW)["shows"]}
        self.assertIsNone(s["s2"]["sales_cents"])
        self.assertIsNone(s["s2"]["zero_sales"])
        self.assertEqual(s["s2"]["peak_viewers"], 50)

    def test_weeks_without_a_stream_do_not_count(self):
        # Only 4 usual shows, the weeks between simply have none: usual is still their median.
        # sales 400 500 700 800 -> median 600. A missing week is not a $0 show.
        conn, folder = fd.new_db()
        self.to_close.append((conn, folder))
        for i, (weeks_ago, dollars) in enumerate([(7, 400), (6, 500), (5, 700), (4, 800)]):   # none 3, 2, 1 weeks ago
            fd.add_show(conn, f"b{i}", fd.local(fd.monday(weeks_ago) + timedelta(days=1), 19), 120, 50,
                        dollars * 100, dollars // 20, 6000)
        fd.add_show(conn, "r1", fd.local(fd.monday(0) + timedelta(days=1), 19), 120, 50, 60000, 30, 6000)
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["usual_shows"], 4)
        self.assertEqual(r["metrics"]["sales_cents"]["usual_median"], 60000)
        self.assertEqual(r["recent_shows"], 1)
        self.assertTrue(r["sentence"].startswith("Your last stream was AT your usual"))


class Outliers(Base):
    def test_one_huge_sale_is_flagged_and_left_out(self):
        # usual shows 500 500 600 700 700 and one at 6000 (s6).
        # all six: sorted 500 500 600 700 700 6000 -> median 650; distances 150 150 50 50 50 5350
        #   -> sorted 50 50 50 150 150 5350 -> MAD (50 + 150) / 2 = 100 (above the floor, 10% of 650 = 65)
        #   z(6000) = 0.6745 * 5350 / 100 = 36.1 -> over 3.5 -> outlier
        #   z(700)  = 0.6745 *   50 / 100 = 0.34 -> fine
        # usual without it: 500 500 600 700 700 -> median 600, mean 3000 / 5 = 600
        # (with it the mean would be 9000 / 6 = 1500)
        conn = self.db([500, 500, 600, 700, 700, 6000], [50, 50, 50, 50, 50, 50], [600, 600, 600], [50, 50, 50])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["outliers_left_out"], 1)
        self.assertEqual(r["usual_shows"], 5)
        self.assertEqual(r["metrics"]["sales_cents"]["usual_median"], 60000)
        self.assertEqual(r["metrics"]["sales_cents"]["usual_mean"], 60000)
        self.assertEqual(r["verdict"], "usual")
        data = me.streams(conn, 12, fd.NOW)
        flagged = [s for s in data["shows"] if s["outlier"]]
        self.assertEqual([s["show_id"] for s in flagged], ["s6"])
        self.assertIn("far above", flagged[0]["outlier_reason"])
        self.assertIn("$6,000", flagged[0]["outlier_reason"])
        self.assertEqual(data["usual"]["shows"], 5)
        self.assertEqual(data["usual"]["outliers_left_out"], 1)
        self.assertEqual(data["usual"]["sales_cents_mean"], 60000)

    def test_viral_viewers_are_flagged(self):
        # peaks 40 42 44 46 48 and one at 400: median 45; distances 5 3 1 1 3 355 -> sorted 1 1 3 3 5 355
        # -> MAD 3, raised to the floor of 10% of the median = 4.5; z(400) = 0.6745 * 355 / 4.5 = 53.2
        # -> outlier. Usual peaks without it: median 44.
        conn = self.db([600] * 6, [40, 42, 44, 46, 48, 400], [600, 600, 600], [44, 44, 44])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["outliers_left_out"], 1)
        self.assertEqual(r["metrics"]["peak_viewers"]["usual_median"], 44)

    def test_release_day_show_is_flagged_even_when_its_numbers_look_normal(self):
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [600, 600, 600], [50, 50, 50])
        fd.add_event(conn, "release", "Test Core Set", BASE_DAYS[2])               # the day of s3 ($700)
        fd.add_event(conn, "release", "Small reprint", BASE_DAYS[0], weight=0.3)   # too small to count
        fd.add_event(conn, "release", "Pokemon set", BASE_DAYS[1], game="pokemon")  # another game
        r = me.summary(conn, fd.NOW)
        # usual without s3: 500 600 600 500 700 -> sorted 500 500 600 600 700 -> median 600, mean 2900 / 5 = 580
        self.assertEqual(r["usual_shows"], 5)
        self.assertEqual(r["metrics"]["sales_cents"]["usual_mean"], 58000)
        flagged = [s for s in me.streams(conn, 12, fd.NOW)["shows"] if s["outlier"]]
        self.assertEqual([(s["show_id"], s["outlier_reason"]) for s in flagged],
                         [("s3", "Release day: Test Core Set")])

    def test_promo_day_is_flagged(self):
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [600, 600, 600], [50, 50, 50])
        fd.add_event(conn, "promo", "Whatnot promo days", BASE_DAYS[4], BASE_DAYS[5], game="all", source="rules")
        flagged = [s["show_id"] for s in me.streams(conn, 12, fd.NOW)["shows"] if s["outlier"]]
        self.assertEqual(flagged, ["s5", "s6"])

    def test_scenario_with_outliers(self):
        conn = self.scenario(fd.with_outliers())
        flagged = {s["show_id"]: s["outlier_reason"] for s in me.streams(conn, 12, fd.NOW)["shows"] if s["outlier"]}
        self.assertEqual(sorted(flagged), ["show-20261107", "show-20261110"])
        self.assertEqual(flagged["show-20261107"], "Release day: Test Core Set (fake)")
        self.assertIn("far above", flagged["show-20261110"])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["outliers_left_out"], 2)
        # the usual stays near the $600 the fake shows are built around (within the +-10% they vary by)
        self.assertTrue(54000 <= r["metrics"]["sales_cents"]["usual_median"] <= 66000)
        self.assertTrue(54000 <= r["metrics"]["sales_cents"]["usual_mean"] <= 66000)


    def test_nearly_equal_shows_do_not_flag_an_ordinary_one(self):
        # usual 500 600 700 600 500 700, then three shows at exactly 510. Around the early shows the middle
        # is 510 and the MAD only 10, so without a floor $600 would score 0.6745 * 90 / 10 = 6.1 and be thrown
        # out. With the MAD taken as at least 10% of the median (51): 0.6745 * 90 / 51 = 1.19 -> stays in.
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [510, 510, 510], [44, 44, 44])
        self.assertEqual([s["show_id"] for s in me.streams(conn, 12, fd.NOW)["shows"] if s["outlier"]], [])
        self.assertAlmostEqual(showmod.outlier_z(60000, [50000, 60000, 51000, 51000, 51000]), 1.19, places=2)
        # where the MAD is already wide (100 against a floor of 65) nothing changes: 0.6745 * -50 / 100 = -0.34
        self.assertAlmostEqual(showmod.outlier_z(60000, [50000, 50000, 60000, 70000, 70000, 600000]), -0.34,
                               places=2)


class NotEnough(Base):
    def test_no_shows(self):
        conn = self.scenario(fd.empty())
        r = me.summary(conn, fd.NOW)
        self.assertEqual((r["status"], r["verdict"], r["need_days"]), ("no_data", None, None))
        data = me.streams(conn, 12, fd.NOW)
        self.assertEqual(data["status"], "no_data")
        self.assertEqual(data["shows"], [])
        self.assertIsNone(data["usual"]["sales_cents_median"])

    def test_three_usual_shows_need_one_more(self):
        # 3 usual + 3 recent = 6 shows; 4 + 3 = 7 are needed -> 1 more show.
        # starts: Nov 3, 5, 10, 24, 26, Dec 1 -> days between: 2, 5, 14, 2, 5 -> sorted 2 2 5 5 14 -> median 5
        # need_days = 1 show x 5 days = 5
        conn = self.db([500, 600, 700], [40, 50, 60], [300, 330, 360], [30, 35, 40])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["status"], "not_enough_data")
        self.assertIsNone(r["verdict"])
        self.assertEqual(r["need_days"], 5)
        self.assertIn("about 5 more days", r["sentence"])

    def test_two_weekly_shows(self):
        # shows on Nov 24 and Dec 1 only: 7 needed, 2 there -> 5 more, 7 days apart -> 35 days
        conn = self.db([], [], [600, 600], [50, 50])
        conn.execute("DELETE FROM shows WHERE show_id = 's2'")          # drop Nov 26, keep Nov 24 and Dec 1
        conn.commit()
        conn2 = conn
        fd.add_show(conn2, "x", fd.local(RECENT_DAYS[2], 19), 120, 50, 60000, 30, 6000)
        r = me.summary(conn2, fd.NOW)
        self.assertEqual(r["status"], "not_enough_data")
        self.assertEqual(r["need_days"], 35)

    def test_one_show_assumes_weekly(self):
        # a single show: no pace known -> 6 more shows at one a week = 42 days, and the sentence says so
        conn = self.db([], [], [600], [50])
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["need_days"], 42)
        self.assertIn("if you stream once a week", r["sentence"])

    def test_too_little_scenario(self):
        # 4 shows (Tue Nov 24, Thu Nov 26, Sat Nov 28, Tue Dec 1): 3 are "the last 3", 1 is the usual.
        # 7 needed -> 3 more; days between 2, 2, 3 -> median 2 -> 6 days
        conn = self.scenario(fd.little())
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["status"], "not_enough_data")
        self.assertEqual(r["need_days"], 6)

    def test_no_stream_in_four_weeks(self):
        conn, folder = fd.new_db()
        self.to_close.append((conn, folder))
        for i in range(5):
            fd.add_show(conn, f"old{i}", fd.local(fd.monday(8 + i), 19), 120, 50, 60000, 30, 6000)
        r = me.summary(conn, fd.NOW)
        self.assertEqual(r["status"], "no_data")
        self.assertIn("not streamed in the last 4 weeks", r["sentence"])


class WhereSalesComeFrom(Base):
    def test_orders_when_the_show_has_no_numbers(self):
        # show without Whatnot's numbers; stored orders: $10 completed, $20 shipped, $50 cancelled, $5 failed,
        # a $0 giveaway -> 2 sales, $30. Average price 3000 / 2 = 1500 cents.
        conn, folder = fd.new_db()
        self.to_close.append((conn, folder))
        start = fd.local(RECENT_DAYS[2], 19)
        fd.add_show(conn, "s", start, 120, 20, None, None, 4000, distinct=100)
        fd.add_order(conn, "o1", "s", start + timedelta(minutes=10), 1000, "completed")
        fd.add_order(conn, "o2", "s", start + timedelta(minutes=20), 2000, "shipped")
        fd.add_order(conn, "o3", "s", start + timedelta(minutes=30), 5000, "cancelled")
        fd.add_order(conn, "o4", "s", start + timedelta(minutes=40), 500, "failed")
        fd.add_order(conn, "o5", "s", start + timedelta(minutes=50), 0, "completed", ttype="giveaway")
        s = me.streams(conn, 12, fd.NOW)["shows"][0]
        self.assertEqual((s["sales_count"], s["sales_cents"], s["sales_source"]), (2, 3000, "orders"))
        self.assertEqual(s["avg_price_cents"], 1500)
        self.assertEqual(s["orders_per_100_viewers"], 2.0)        # 2 sales / 100 distinct viewers
        self.assertIsNone(s["sell_through_pct"])                  # nothing says how many items were listed

    def test_only_cancelled_orders_is_a_real_zero(self):
        conn, folder = fd.new_db()
        self.to_close.append((conn, folder))
        start = fd.local(RECENT_DAYS[2], 19)
        fd.add_show(conn, "s", start, 120, 20, None, None, 4000)
        fd.add_order(conn, "o1", "s", start + timedelta(minutes=10), 1000, "cancelled")
        s = me.streams(conn, 12, fd.NOW)["shows"][0]
        self.assertEqual((s["sales_count"], s["sales_cents"], s["zero_sales"]), (0, 0, True))

    def test_whatnot_numbers_win_over_stored_orders(self):
        conn, folder = fd.new_db()
        self.to_close.append((conn, folder))
        start = fd.local(RECENT_DAYS[2], 19)
        fd.add_show(conn, "s", start, 120, 20, 9900, 3, 4000, items_listed=12)
        fd.add_order(conn, "o1", "s", start + timedelta(minutes=10), 1000, "completed", title="Pack", quantity=2)
        s = me.streams(conn, 12, fd.NOW)["shows"][0]
        self.assertEqual((s["sales_count"], s["sales_cents"], s["sales_source"]), (3, 9900, "api"))
        self.assertEqual(s["avg_price_cents"], 3300)              # 9900 / 3
        self.assertEqual(s["sell_through_pct"], 16.7)             # 2 items in stored orders / 12 listed

    def test_imported_file_rows_with_refunds(self):
        # A show known only from an imported file:
        #   order A: sale $10                      -> counts, $10
        #   order B: sale $20, refund $20          -> fully refunded, does not count
        #   order C: sale $30, refund $10          -> counts, $20
        #   a giveaway row and a tip row           -> not sales
        # -> 2 sales, $30. Length: first sale 7:05 PM, last 8:05 PM -> 60 minutes (an estimate).
        conn, folder = fd.new_db()
        self.to_close.append((conn, folder))
        start = fd.local(RECENT_DAYS[2], 19, 5)
        fd.add_show(conn, "csv1", start, None, None, None, None, None, status=None, source="whatnot_csv",
                    started_estimated=1)
        fd.add_ledger(conn, "L1", "A", "csv1", start, 1000)
        fd.add_ledger(conn, "L2", "B", "csv1", start + timedelta(minutes=20), 2000)
        fd.add_ledger(conn, "L3", "B", "csv1", start + timedelta(minutes=90), 2000, txn_type="refund")
        fd.add_ledger(conn, "L4", "C", "csv1", start + timedelta(minutes=60), 3000)
        fd.add_ledger(conn, "L5", "C", "csv1", start + timedelta(minutes=95), 1000, txn_type="Refund")
        fd.add_ledger(conn, "L6", "D", "csv1", start + timedelta(minutes=30), 0, buy_format="Giveaway")
        fd.add_ledger(conn, "L7", "E", "csv1", start + timedelta(minutes=35), 300, txn_type="tip")
        s = me.streams(conn, 12, fd.NOW)["shows"][0]
        self.assertEqual((s["sales_count"], s["sales_cents"], s["sales_source"]), (2, 3000, "ledger"))
        self.assertIs(s["started_estimated"], True)
        self.assertEqual((s["minutes"], s["minutes_estimated"]), (60, True))
        self.assertIsNone(s["peak_viewers"])                      # the file has no viewer numbers: no data, not 0

    def test_refund_takes_a_stored_order_out(self):
        # stored orders $10 and $20; the $20 one is fully refunded in an imported file -> 1 sale, $10
        conn, folder = fd.new_db()
        self.to_close.append((conn, folder))
        start = fd.local(RECENT_DAYS[2], 19)
        fd.add_show(conn, "s", start, 120, 20, None, None, 4000)
        fd.add_order(conn, "o1", "s", start + timedelta(minutes=10), 1000)
        fd.add_order(conn, "o2", "s", start + timedelta(minutes=20), 2000)
        fd.add_ledger(conn, "R1", "o2", "s", start + timedelta(days=1), 2000, txn_type="refund")
        s = me.streams(conn, 12, fd.NOW)["shows"][0]
        self.assertEqual((s["sales_count"], s["sales_cents"]), (1, 1000))

    def test_scheduled_live_and_cancelled_shows_are_not_shows(self):
        conn, folder = fd.new_db()
        self.to_close.append((conn, folder))
        day = RECENT_DAYS[2]
        fd.add_show(conn, "ended", fd.local(day, 12), 60, 20, 5000, 2, 1000, status="ended")
        fd.add_show(conn, "stopped", fd.local(day, 14), 60, 20, 5000, 2, 1000, status="stopped")
        fd.add_show(conn, "cancelled", fd.local(day, 16), 60, None, None, None, None, status="cancelled")
        fd.add_show(conn, "live", fd.local(day, 18), 60, None, None, None, None, status="live")
        fd.add_show(conn, "future", fd.local(day + timedelta(days=5), 19), 60, None, None, None, None,
                    status="scheduled")
        ids = [s["show_id"] for s in me.streams(conn, 12, fd.NOW)["shows"]]
        self.assertEqual(ids, ["ended", "stopped"])


class StreamsPage(Base):
    def test_each_show_against_what_was_usual_before_it(self):
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [300, 330, 360], [30, 35, 40])
        data = me.streams(conn, 12, fd.NOW)
        s = {x["show_id"]: x for x in data["shows"]}
        self.assertEqual(len(s), 9)
        # s7 ($300, 30 viewers): the 6 shows before it -> median $600 and 50 -> -50% and -40%
        self.assertEqual(s["s7"]["vs_usual"], {"peak_viewers_pct": -40.0, "sales_cents_pct": -50.0, "shows": 6})
        # s8 ($330, 35): before it 500 600 700 600 500 700 300 -> sorted 300 500 500 600 600 700 700 -> $600
        #   peaks 40 50 60 40 50 60 30 -> sorted 30 40 40 50 50 60 60 -> 50 -> -45% and -30%
        self.assertEqual(s["s8"]["vs_usual"], {"peak_viewers_pct": -30.0, "sales_cents_pct": -45.0, "shows": 7})
        # s4 has only 3 shows before it: nothing to compare with yet
        self.assertEqual(s["s4"]["vs_usual"], {"peak_viewers_pct": None, "sales_cents_pct": None, "shows": 3})
        # the usual block is the one the verdict uses (the 6 shows before the last 3)
        self.assertEqual(data["usual"]["shows"], 6)
        self.assertEqual(data["usual"]["sales_cents_median"], 60000)
        self.assertEqual(data["usual"]["peak_viewers_mean"], 50)
        self.assertEqual(data["summary"]["verdict"], "below")
        # no notes and no prices: competition and the category figure are "no data", not 0
        self.assertIsNone(s["s7"]["competition_live_shows"])
        self.assertIsNone(s["s7"]["category_change_pct"])
        json.dumps(data, allow_nan=False)

    def test_competition_from_notes_during_the_show(self):
        conn = self.db([500, 600, 700, 600, 500, 700], [40, 50, 60, 40, 50, 60], [300, 330, 360], [30, 35, 40])
        start = fd.local(RECENT_DAYS[2], 19)                       # s9, 7 PM to 9 PM
        fd.add_note(conn, start + timedelta(minutes=10), 18, 200)
        fd.add_note(conn, start + timedelta(minutes=70), 22, 210)
        fd.add_note(conn, start + timedelta(minutes=150), 99, 500)     # after the show ended: not counted
        s = {x["show_id"]: x for x in me.streams(conn, 12, fd.NOW)["shows"]}
        self.assertEqual(s["s9"]["competition_live_shows"], 20)    # median of 18 and 22
        self.assertIsNone(s["s8"]["competition_live_shows"])

    def test_local_time_across_the_clock_change(self):
        # The fake shows start at 7 PM Central on Tue / Thu / Sat, before and after 2026-11-01 (clocks back).
        conn = self.scenario(fd.normal())
        shows = me.streams(conn, 12, fd.NOW)["shows"]
        self.assertTrue(len(shows) > 30)
        self.assertEqual({s["hour"] for s in shows}, {19})
        self.assertEqual({s["weekday"] for s in shows}, {1, 3, 5})
        by_id = {s["show_id"]: s for s in shows}
        # Thu Oct 29 7 PM daylight time = 00:00 UTC next day; Tue Nov 3 7 PM standard time = 01:00 UTC next day
        self.assertEqual(by_id["show-20261029"]["started_at"], "2026-10-30T00:00:00Z")
        self.assertEqual(by_id["show-20261103"]["started_at"], "2026-11-04T01:00:00Z")
        self.assertEqual(by_id["show-20261029"]["started_local"], "Thu Oct 29, 2026 7:00 PM")
        self.assertEqual(by_id["show-20261103"]["started_local"], "Tue Nov 3, 2026 7:00 PM")

    def test_envelope(self):
        conn = self.scenario(fd.normal(stale=True))
        data = me.streams(conn, 12, fd.NOW)
        self.assertEqual(data["generated_at"], "2026-12-03T21:00:00Z")
        self.assertIs(data["estimate"], False)
        src = {s["source"]: s for s in data["sources"]}
        self.assertEqual(src["whatnot_api"]["last_updated"], "2026-12-03T20:01:00Z")
        self.assertIsNone(src["whatnot_api"]["stale_since"])
        # TCGCSV last worked 5 days ago and failed 1 day ago: stale since that failed try
        self.assertEqual(src["tcgcsv_daily"]["last_updated"], "2026-11-28T21:01:00Z")
        self.assertEqual(src["tcgcsv_daily"]["stale_since"], "2026-12-02T21:00:00Z")
        # notes have no collection run: their time is the newest note
        self.assertIsNotNone(src["notes"]["last_updated"])


if __name__ == "__main__":
    unittest.main()
