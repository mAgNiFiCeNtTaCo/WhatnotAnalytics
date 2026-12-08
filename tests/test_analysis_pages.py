"""Tests for the live view, the products page and the CSV exports: wna/analysis/live.py, products.py, export.py.
Run: python -m unittest discover -s tests -p "test_analysis_pages.py" -v
"""
import json
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fakedata as fd                                               # noqa: E402
from wna.analysis import (besttimes, category, export, forecast, future, live, me, products,   # noqa: E402
                          verdict)
from wna.timeutil import iso                                        # noqa: E402


class Live(unittest.TestCase):
    """Four earlier shows, each with sales at 10 minutes ($10), 30 minutes ($20) and 90 minutes ($30), plus a
    giveaway at 5 minutes and a cancelled order at 15 minutes (neither counts), and one show that sold nothing.

    45 minutes into a show the five had: 2 2 2 2 0 sales -> median 2; $30 $30 $30 $30 $0 -> median $30.
    100 minutes in: 3 3 3 3 0 -> median 3; $60 x 4 and $0 -> median $60.
    """

    def setUp(self):
        self.conn, self.folder = fd.new_db()
        for k in (4, 3, 2, 1):
            start = fd.local(fd.monday(k) + timedelta(days=1), 19)
            sid = f"s{k}"
            fd.add_show(self.conn, sid, start, 120, 40, 6000, 3, 4000)
            fd.add_order(self.conn, f"{sid}-g", sid, start + timedelta(minutes=5), 0, ttype="giveaway")
            fd.add_order(self.conn, f"{sid}-a", sid, start + timedelta(minutes=10), 1000)
            fd.add_order(self.conn, f"{sid}-c", sid, start + timedelta(minutes=15), 9900, status="cancelled")
            fd.add_order(self.conn, f"{sid}-b", sid, start + timedelta(minutes=30), 2000)
            fd.add_order(self.conn, f"{sid}-d", sid, start + timedelta(minutes=90), 3000)
        fd.add_show(self.conn, "zero", fd.local(fd.monday(1) + timedelta(days=3), 19), 120, 10, 0, 0, 4000)

    def tearDown(self):
        fd.close(self.conn, self.folder)

    def state(self, minutes_in, **extra):
        s = {"token": True, "live": True,
             "show": {"show_id": "live1", "title": "Tonight", "started_at": iso(fd.NOW - timedelta(minutes=minutes_in))},
             "orders": [{"order_id": "x1", "created_at": iso(fd.NOW), "status": "completed",
                         "transaction_type": "auction", "subtotal_cents": 1500}],
             "paid_count": 1, "paid_cents": 1500, "giveaways": 0, "checked_at": iso(fd.NOW), "error": None}
        s.update(extra)
        return s

    def test_usual_at_this_point(self):
        data = live.view(self.conn, self.state(45), fd.NOW)
        json.dumps(data, allow_nan=False)
        self.assertEqual(data["status"], "ok")
        self.assertIs(data["estimate"], False)
        self.assertEqual(data["minutes_in"], 45)
        self.assertEqual(data["usual_at_this_point"], {"sales_count_median": 2, "sales_cents_median": 3000,
                                                       "shows": 5})
        self.assertEqual(data["sentence"], "45 minutes in: 1 sales, $15.00. Your usual at this point: 2 sales, "
                                           "$30.00 (middle of 5 shows).")
        # the poller's own fields pass through untouched
        self.assertEqual((data["live"], data["paid_count"], data["paid_cents"], data["show"]["title"]),
                         (True, 1, 1500, "Tonight"))
        self.assertEqual(len(data["orders"]), 1)

    def test_later_in_the_show(self):
        data = live.view(self.conn, self.state(100), fd.NOW)
        self.assertEqual(data["usual_at_this_point"], {"sales_count_median": 3, "sales_cents_median": 6000,
                                                       "shows": 5})

    def test_at_the_very_start(self):
        # 2 minutes in nobody had sold anything yet: usual 0 (a real 0, from 5 shows)
        data = live.view(self.conn, self.state(2), fd.NOW)
        self.assertEqual(data["usual_at_this_point"], {"sales_count_median": 0, "sales_cents_median": 0,
                                                       "shows": 5})

    def test_shows_without_order_times_are_left_out(self):
        # a show whose numbers say 5 sales but whose orders were never stored: its timing is unknown
        fd.add_show(self.conn, "notimes", fd.local(fd.monday(2) + timedelta(days=3), 19), 120, 40, 9000, 5, 4000)
        data = live.view(self.conn, self.state(45), fd.NOW)
        self.assertEqual(data["usual_at_this_point"]["shows"], 5)

    def test_not_live(self):
        data = live.view(self.conn, self.state(45, live=False, show=None, orders=[], paid_count=0, paid_cents=0),
                         fd.NOW)
        self.assertEqual((data["status"], data["message"]), ("no_data", "You are not live right now."))
        self.assertIsNone(data["minutes_in"])
        self.assertIsNone(data["usual_at_this_point"])

    def test_no_token_and_no_poller(self):
        data = live.view(self.conn, {"token": False, "live": False, "show": None, "orders": [], "paid_count": 0,
                                     "paid_cents": 0, "giveaways": 0, "checked_at": None, "error": None}, fd.NOW)
        self.assertEqual((data["status"], data["message"]), ("no_data", "No Whatnot token yet: add one in Settings."))
        data = live.view(self.conn, None, fd.NOW)
        self.assertEqual(data["status"], "no_data")

    def test_too_few_earlier_shows(self):
        conn, folder = fd.empty()
        self.addCleanup(fd.close, conn, folder)
        data = live.view(conn, self.state(45), fd.NOW)
        self.assertEqual((data["status"], data["minutes_in"], data["usual_at_this_point"]), ("ok", 45, None))
        self.assertIn("Not enough earlier shows", data["sentence"])


class Products(unittest.TestCase):
    def setUp(self):
        self.conn, self.folder = fd.new_db()
        self.today = date(2026, 12, 2)                 # newest price day (a Wednesday)
        self.then = date(2026, 11, 4)                  # 28 days before
        fd.add_group(self.conn, 1, "yugioh", "Set A", date(2026, 5, 1))
        fd.add_group(self.conn, 2, "pokemon", "Set P", date(2026, 5, 1))

    def tearDown(self):
        fd.close(self.conn, self.folder)

    def product(self, pid, name, now_cents, old_cents, kind="box", sealed=True, game="yugioh", old_day=None):
        fd.add_product(self.conn, pid, game, 1 if game == "yugioh" else 2, name, kind, sealed)
        if now_cents is not None:
            fd.add_price(self.conn, pid, self.today, now_cents)
        if old_cents is not None:
            fd.add_price(self.conn, pid, old_day or self.then, old_cents)

    def test_rising_falling_and_chase(self):
        self.product(1, "Box up", 11000, 10000)                      # 110 / 100 -> +10.0%
        self.product(2, "Box down", 9000, 10000)                     # 90 / 100  -> -10.0%
        self.product(3, "Box up more", 6000, 4000)                   # 60 / 40   -> +50.0%
        self.product(4, "Box flat", 5000, 5000)                      # 0% -> in neither list
        self.product(5, "Cheap pack", 450, 300, kind="pack")         # under $5: ignored
        self.product(6, "Box no old price", 8000, None)              # nothing to compare with
        self.product(7, "Box old price too late", 8000, 4000, old_day=date(2026, 11, 10))   # 22 days: ignored
        self.product(8, "Box old price 5 days earlier", 8400, 8000, old_day=date(2026, 10, 30))   # +5.0%
        self.product(9, "Chase up", 3000, 2000, kind="single", sealed=False)                 # +50.0%
        self.product(10, "Chase down", 1500, 2000, kind="single", sealed=False)              # falling single
        self.product(11, "Poke box", 21000, 20000, game="pokemon")                           # +5.0%
        data = products.summary(self.conn, fd.NOW)
        json.dumps(data, allow_nan=False)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["prices_day"], "2026-12-02")
        self.assertEqual([(p["name"], p["change_pct_4w"]) for p in data["rising"]],
                         [("Box up more", 50.0), ("Box up", 10.0), ("Box old price 5 days earlier", 5.0),
                          ("Poke box", 5.0)])                        # Yu-Gi-Oh first, each game by size of rise
        self.assertEqual([(p["name"], p["change_pct_4w"]) for p in data["falling"]], [("Box down", -10.0)])
        self.assertEqual([(p["name"], p["change_pct_4w"]) for p in data["chase_rising"]], [("Chase up", 50.0)])
        first = data["rising"][0]
        self.assertEqual(first, {"product_id": 3, "name": "Box up more", "game": "yugioh", "kind": "box",
                                 "set_name": "Set A", "market_cents": 6000, "market_cents_4w_ago": 4000,
                                 "change_pct_4w": 50.0})

    def test_best_sellers_and_upcoming(self):
        start = fd.local(fd.monday(1) + timedelta(days=1), 19)
        fd.add_show(self.conn, "s", start, 120, 40, None, None, 4000)
        fd.add_order(self.conn, "o1", "s", start, 6000, title="Booster box")                 # $60
        fd.add_order(self.conn, "o2", "s", start, 6500, title="Booster box")                 # $65
        fd.add_order(self.conn, "o3", "s", start, 900, title="Booster pack", quantity=3)     # 3 x $3
        fd.add_order(self.conn, "o4", "s", start, 5000, title="Tin", status="cancelled")     # not a sale
        fd.add_order(self.conn, "o5", "s", start, 0, title="Free pack", ttype="giveaway")    # not a sale
        fd.add_order(self.conn, "o6", "s", fd.NOW - timedelta(weeks=9), 99900, title="Old case")   # too old
        fd.add_ledger(self.conn, "L1", "csv-1", "s", start, 2000, title="Tin")               # from a file: $20
        fd.add_ledger(self.conn, "L2", "o1", "s", start, 6000, title="Booster box")          # same order as o1
        fd.add_ledger(self.conn, "L3", "csv-2", "s", start, 2000, title="Tin", txn_type="refund")
        fd.add_event(self.conn, "release", "Next set", date(2026, 12, 11))
        fd.add_event(self.conn, "release", "Far set", date(2027, 6, 1))
        fd.add_event(self.conn, "release", "Past set", date(2026, 10, 1))
        fd.add_event(self.conn, "holiday", "Christmas Day", date(2026, 12, 25), game="all")
        data = products.summary(self.conn, fd.NOW)
        # Booster box 2 sold, $125; Tin 1, $20 (file row; the stored order was cancelled); Booster pack 3, $9
        self.assertEqual(data["my_best_sellers"], [
            {"title": "Booster box", "count": 2, "sales_cents": 12500},
            {"title": "Tin", "count": 1, "sales_cents": 2000},
            {"title": "Booster pack", "count": 3, "sales_cents": 900}])
        self.assertEqual([e["title"] for e in data["upcoming"]], ["Next set"])
        self.assertEqual((data["rising"], data["falling"], data["chase_rising"]), ([], [], []))

    def test_empty(self):
        data = products.summary(self.conn, fd.NOW)
        self.assertEqual(data["status"], "no_data")
        self.assertEqual(data["my_best_sellers"], [])


class Export(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn, cls.folder = fd.gappy(zero_sale=True)
        start = fd.local(fd.monday(1) + timedelta(days=6), 12)
        fd.add_show(cls.conn, "csv-show", start, None, None, None, None, None, status=None, source="whatnot_csv",
                    started_estimated=1)
        fd.add_ledger(cls.conn, "L1", "csv-o1", "csv-show", start, 2500, title="Booster box")
        fd.add_ledger(cls.conn, "L2", "csv-o2", "csv-show", start + timedelta(minutes=30), 1500)

    @classmethod
    def tearDownClass(cls):
        fd.close(cls.conn, cls.folder)

    def test_the_fake_database_does_hold_buyer_data(self):
        # otherwise the checks below would prove nothing
        keys = {r[0] for r in self.conn.execute("SELECT buyer_key FROM orders")}
        self.assertTrue(keys and keys <= set(fd.BUYER_KEYS))
        self.assertEqual(self.conn.execute("SELECT DISTINCT buyer_state FROM ledger").fetchone()[0], "TX")

    def test_every_export_is_a_clean_table(self):
        self.assertEqual(export.NAMES, ("shows", "orders", "category_weekly", "price_index", "trends", "notes",
                                        "besttimes", "forecast", "events", "market", "months"))
        for name in export.NAMES:
            headers, rows = export.table(self.conn, name, fd.NOW)
            self.assertTrue(rows or name == "market", name)   # market: filled in test_market.py
            self.assertEqual(len(set(headers)), len(headers), name)
            for row in rows:
                self.assertEqual(len(row), len(headers), name)
                for cell in row:
                    self.assertIsNotNone(cell, name)                 # no data is an empty cell
                    self.assertIsInstance(cell, (str, int, float), name)

    def test_no_export_contains_buyer_data(self):
        for name in export.NAMES:
            headers, rows = export.table(self.conn, name, fd.NOW)
            for h in headers:
                self.assertNotIn("buyer", h.lower(), name)
            for row in rows:
                for cell in row:
                    text = str(cell)
                    self.assertNotIn("bk_", text, name)
                    self.assertNotEqual(text, fd.BUYER_STATE, name)
                    for key in fd.BUYER_KEYS:
                        self.assertNotIn(key, text, name)

    def test_no_page_result_contains_buyer_data(self):
        results = [verdict.overview(self.conn, fd.NOW), category.trends(self.conn, 52, fd.NOW),
                   me.streams(self.conn, 12, fd.NOW), besttimes.heatmap(self.conn, fd.NOW),
                   products.summary(self.conn, fd.NOW), forecast.forecast(self.conn, 4, fd.NOW),
                   future.future(self.conn, 60, fd.NOW), live.view(self.conn, None, fd.NOW)]
        for r in results:
            text = json.dumps(r, allow_nan=False)
            self.assertNotIn("bk_", text)
            self.assertNotIn("buyer_key", text)
            self.assertNotIn("buyer_state", text)

    def test_orders_export(self):
        headers, rows = export.table(self.conn, "orders", fd.NOW)
        self.assertEqual(headers, ["Order id", "Show id", "Placed (UTC)", "Placed (your time)", "Status", "Type",
                                   "Subtotal ($)", "Shipping ($)", "Tax ($)", "Discount ($)", "Total ($)",
                                   "Cancelled (UTC)", "Source"])
        self.assertEqual(len(rows), self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
        give = next(r for r in rows if r[0] == "show-20261201-give")
        # the giveaway of the Dec 1 show: placed 7:30 PM Central = 01:30 UTC; $0.00 + $4.47 shipping
        self.assertEqual(give, ["show-20261201-give", "show-20261201", "2026-12-02T01:30:00Z",
                                "Tue Dec 1, 2026 7:30 PM", "completed", "giveaway", "0.00", "4.47", "0.00", "0.00",
                                "4.47", "", "whatnot_api"])

    def test_shows_export_keeps_zero_and_unknown_apart(self):
        headers, rows = export.table(self.conn, "shows", fd.NOW)
        col = {h: i for i, h in enumerate(headers)}
        by_id = {r[0]: r for r in rows}
        zero = by_id["show-20261114"]                               # the fake show that sold nothing
        self.assertEqual((zero[col["Sales count"]], zero[col["Sales ($)"]], zero[col["Zero sales"]]),
                         (0, "0.00", "yes"))
        self.assertEqual(zero[col["Average price ($)"]], "")        # no sale: no average, not 0
        csv_show = by_id["csv-show"]                                # known only from an imported file
        self.assertEqual((csv_show[col["Sales count"]], csv_show[col["Sales ($)"]]), (2, "40.00"))
        self.assertEqual(csv_show[col["Peak viewers"]], "")         # the file has no viewers: empty, not 0
        self.assertEqual(csv_show[col["Start is an estimate"]], "yes")
        self.assertEqual(csv_show[col["Sales numbers from"]], "ledger")
        self.assertEqual(csv_show[col["Started (your time)"]], "Sun Nov 29, 2026 12:00 PM")

    def test_gap_weeks_are_empty_cells(self):
        headers, rows = export.table(self.conn, "price_index", fd.NOW)
        gap = [r for r in rows if r[0] == fd.monday(5).isoformat() and r[1] == "Yu-Gi-Oh"][0]
        self.assertEqual(gap[2:], ["", "", "", 0])                  # no index, no heat, no breadth, 0 products
        ok = [r for r in rows if r[0] == fd.monday(4).isoformat() and r[1] == "Yu-Gi-Oh"][0]
        self.assertIsInstance(ok[2], float)
        headers, rows = export.table(self.conn, "category_weekly", fd.NOW)
        self.assertEqual(len(rows), 104)
        col = headers.index("Yu-Gi-Oh sealed price index (first week = 100)")
        week = {r[0]: r for r in rows}
        self.assertEqual(week[fd.monday(5).isoformat()][col], "")
        self.assertEqual(week[fd.monday(6).isoformat()][col], "")
        self.assertNotEqual(week[fd.monday(7).isoformat()][col], "")
        headers, rows = export.table(self.conn, "forecast", fd.NOW)
        hist = [r for r in rows if r[0] == "Your sales per week ($)" and r[2] == "history"]
        self.assertEqual({r[1]: r[3] for r in hist}[fd.monday(5).isoformat()], "")

    def test_besttimes_export(self):
        headers, rows = export.table(self.conn, "besttimes", fd.NOW)
        self.assertEqual(len(rows), 168)
        self.assertEqual(rows[0][:2], ["Monday", "12 AM"])
        self.assertEqual(rows[0][-1], "no data")
        self.assertEqual(rows[0][4], "")

    def test_unknown_name(self):
        with self.assertRaises(ValueError):
            export.table(self.conn, "buyers", fd.NOW)
        with self.assertRaises(ValueError):
            export.table(self.conn, "../orders", fd.NOW)

    def test_empty_database_exports_headers_only(self):
        conn, folder = fd.empty()
        self.addCleanup(fd.close, conn, folder)
        for name in export.NAMES:
            headers, rows = export.table(conn, name, fd.NOW)
            self.assertTrue(headers, name)
            if name in ("shows", "orders", "trends", "notes", "events"):
                self.assertEqual(rows, [], name)


if __name__ == "__main__":
    unittest.main()
