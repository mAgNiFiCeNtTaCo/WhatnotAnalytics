"""Tests for wna.collect.whatnot (the Seller API collector). Saved replies only, never the network."""
import time
import unittest
from datetime import timedelta

from test_whatnot_support import (DataCase, FakeOpener, NET_DOWN, NOW, S1, S2, S3, S9, TOKEN, http, ok)

from wna import db, paths
from wna.collect import whatnot

EMPTY = {"data": [], "next_cursor": None}


def full_opener():
    """An account with three ended shows, four orders, one order with an item."""
    o = FakeOpener()
    o.on("/shows", None, ok("shows_empty"))
    o.on("/shows", {"status": "ended"}, ok("shows_ended_p1"))
    o.on("/shows", {"status": "ended", "cursor": "show-cursor-2"}, ok("shows_ended_p2"))
    o.on("/analytics/shows/" + S1, None, ok("analytics_s1"))
    o.on("/analytics/shows/" + S2, None, ok("analytics_s2_zero_sales"))
    o.on("/analytics/shows/" + S3, None, ok("analytics_s3"))
    o.on("/orders", None, ok("orders_p1"))
    o.on("/orders", {"cursor": "order-cursor-2"}, ok("orders_p2"))
    o.on("/orders/*/items", None, ok("items_empty"))
    o.on("/orders/70001/items", None, ok("items_70001"))
    return o


class ApiCase(DataCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(whatnot.set_token(TOKEN)[0], True)

    def sync(self, opener, now=NOW, **kw):
        return whatnot.sync(self.conn, fetcher=self.fetcher(opener), now=now, **kw)

    def show(self, sid):
        return self.conn.execute("SELECT * FROM shows WHERE show_id=?", (sid,)).fetchone()

    def order(self, oid):
        return self.conn.execute("SELECT * FROM orders WHERE order_id=?", (oid,)).fetchone()


class TokenTests(DataCase):
    def test_no_token_at_first(self):
        self.assertEqual(whatnot.token_status(), {"set": False, "looks_valid": False})

    def test_set_strips_bearer_and_writes_only_the_token(self):
        okay, msg = whatnot.set_token("  Bearer " + TOKEN + "\n")
        self.assertTrue(okay)
        self.assertNotIn(TOKEN, msg)
        self.assertEqual(paths.token_path().read_bytes(), TOKEN.encode())
        self.assertEqual(whatnot.token_status(), {"set": True, "looks_valid": True})

    def test_refuses_things_that_are_not_tokens(self):
        for bad in ("", "hello", "wn_short", "wn_" + "a" * 500, "wn_has spaces in it!!", None, 12345,
                    "sk_live_" + "a" * 30):
            okay, msg = whatnot.set_token(bad)
            self.assertFalse(okay, bad)
            self.assertTrue(msg)
        self.assertFalse(paths.token_path().exists())

    def test_clear(self):
        whatnot.set_token(TOKEN)
        whatnot.clear_token()
        whatnot.clear_token()       # twice is fine
        self.assertEqual(whatnot.token_status(), {"set": False, "looks_valid": False})

    def test_a_damaged_token_file_is_set_but_not_valid(self):
        paths.token_path().write_bytes(b"this is not a token" * 200)
        self.assertEqual(whatnot.token_status(), {"set": True, "looks_valid": False})
        opener = FakeOpener()
        res = whatnot.sync(self.conn, fetcher=self.fetcher(opener), now=NOW)
        self.assertFalse(res["ok"])
        self.assertIn("paste it again", res["message"])
        self.assertEqual(opener.calls, [])

    def test_redirects_are_never_followed(self):
        self.assertIsNone(whatnot._NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.com/"))


class NoTokenTests(DataCase):
    def test_no_token_fails_plainly_and_records_one_run_a_day(self):
        opener = FakeOpener()
        f = self.fetcher(opener)
        for _ in range(3):
            res = whatnot.sync(self.conn, fetcher=f, now=NOW)
            self.assertEqual((res["ok"], res["rows"]), (False, 0))
            self.assertEqual(res["message"], "No Whatnot token yet: add one in Settings.")
        self.assertEqual(len(self.runs("whatnot_api")), 1)
        whatnot.sync(self.conn, fetcher=f, now=NOW + timedelta(hours=23))
        self.assertEqual(len(self.runs("whatnot_api")), 1)
        whatnot.sync(self.conn, fetcher=f, now=NOW + timedelta(hours=25))
        runs = self.runs("whatnot_api")
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[0]["ok"], 0)
        self.assertEqual(opener.calls, [])      # nothing was asked of Whatnot


class SyncGoodPath(ApiCase):
    def test_pages_shows_numbers_orders_and_items(self):
        opener = full_opener()
        res = self.sync(opener)
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(res["rows"], 3 + 3 + 4 + 1)

        self.assertEqual(self.count("shows"), 3)
        s1 = self.show(S1)
        self.assertEqual((s1["title"], s1["status"], s1["visibility"], s1["source"]),
                         ("Sample Box Break Monday", "ended", "public", "whatnot_api"))
        self.assertEqual(s1["scheduled_start_at"], "2026-12-01T01:00:00Z")
        self.assertEqual(s1["ended_at"], "2026-12-01T04:10:00Z")
        self.assertEqual((s1["started_at"], s1["started_estimated"]), ("2026-12-01T01:03:20Z", 0))
        self.assertEqual((s1["stream_minutes"], s1["peak_viewers"], s1["total_views"], s1["distinct_viewers"]),
                         (187, 48, 640, 310))
        self.assertEqual((s1["impressions"], s1["clickthrough_bps"]), (5200, 325))
        self.assertEqual((s1["sales_cents"], s1["orders_count"], s1["buyers_count"]), (43000, 20, 14))
        self.assertEqual((s1["first_time_buyers"], s1["returning_buyers"], s1["giveaway_orders"]), (4, 10, 2))
        self.assertEqual((s1["giveaway_spend_cents"], s1["avg_order_cents"]), (900, 2150))
        self.assertEqual(s1["analytics_status"], "GENERATED")

        s2 = self.show(S2)      # a show that sold nothing is data: 0, not "no data"
        self.assertEqual((s2["sales_cents"], s2["orders_count"], s2["peak_viewers"]), (0, 0, 9))
        self.assertIsNone(s2["clickthrough_bps"])
        self.assertIsNone(s2["avg_order_cents"])

        self.assertEqual(self.count("orders"), 4)
        o1 = self.order("70001")
        self.assertEqual((o1["subtotal_cents"], o1["shipping_cents"], o1["tax_cents"], o1["total_cents"],
                          o1["discount_cents"]), (4200, 599, 378, 4977, 200))
        self.assertEqual((o1["status"], o1["transaction_type"], o1["show_id"]), ("completed", "auction", S1))
        self.assertEqual(o1["created_at"], "2026-12-01T01:30:00Z")
        self.assertRegex(o1["buyer_key"], r"^[0-9a-f]{64}$")
        self.assertEqual(self.order("70003")["buyer_key"], o1["buyer_key"])     # same buyer, same key
        self.assertNotEqual(self.order("70002")["buyer_key"], o1["buyer_key"])
        o4 = self.order("70004")
        self.assertIsNone(o4["buyer_key"])
        self.assertIsNone(o4["show_id"])
        self.assertEqual(self.order("70003")["cancelled_at"], "2026-11-10T03:00:00Z")

        items = self.conn.execute("SELECT * FROM order_items").fetchall()
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["order_id"], items[0]["title"], items[0]["quantity"],
                          items[0]["unit_price_cents"], items[0]["product_id"]),
                         ("70001", "Sample Box Break Spot 3", 1, 4200, "555"))
        asked = [p for p in opener.paths() if p.endswith("/items")]
        self.assertEqual(sorted(asked), ["/orders/70001/items", "/orders/70002/items", "/orders/70004/items"])

        # no buyer name and no token anywhere in the database
        everything = self.dump()
        for secret in ("cardcollector", "Card Collector", "luckywinner", TOKEN):
            self.assertNotIn(secret, everything)

        # the first pass over orders goes oldest first and is marked finished
        first_orders = next(q for p, q in opener.calls if p == "/orders")
        self.assertEqual(first_orders.get("reverse"), "false")
        self.assertEqual(db.get_meta(self.conn, "whatnot_api.orders_backfill_done"), "1")
        self.assertIsNone(db.get_meta(self.conn, "whatnot_api.orders_cursor"))
        self.assertEqual(self.count("meta", "key LIKE 'whatnot_api.items_todo.%'"), 0)

        runs = self.runs("whatnot_api")
        self.assertEqual((len(runs), runs[0]["ok"], runs[0]["rows"]), (1, 1, 11))
        self.assertIsNotNone(db.last_updated(self.conn, "whatnot_api"))

    def test_running_again_adds_nothing_and_reads_newest_first(self):
        self.sync(full_opener())
        opener = full_opener()
        res = self.sync(opener, now=NOW + timedelta(hours=24))
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(res["rows"], 0)
        self.assertEqual(self.count("shows"), 3)
        self.assertEqual(self.count("orders"), 4)
        self.assertEqual(self.count("order_items"), 1)
        self.assertFalse([p for p in opener.paths() if p.startswith("/analytics/")])
        self.assertFalse([p for p in opener.paths() if p.endswith("/items")])
        for path, query in opener.calls:
            if path == "/orders":
                self.assertNotIn("reverse", query)

    def test_a_later_cancellation_is_picked_up(self):
        self.sync(full_opener())
        changed = {"data": [dict(ok("orders_p1")[1]["data"][0], status="cancelled",
                                 updated_at="2026-12-04T10:00:00.000Z",
                                 cancelled_at="2026-12-04T10:00:00.000Z")], "next_cursor": None}
        opener = full_opener().on("/orders", None, ok(changed))
        res = self.sync(opener, now=NOW + timedelta(hours=24))
        self.assertTrue(res["ok"], res["message"])
        o1 = self.order("70001")
        self.assertEqual((o1["status"], o1["cancelled_at"]), ("cancelled", "2026-12-04T10:00:00Z"))
        self.assertEqual(res["stats"]["orders_changed"], 1)
        self.assertEqual(self.count("orders"), 4)

    def test_full_reads_everything_again_without_doubling(self):
        self.sync(full_opener())
        opener = full_opener()
        res = self.sync(opener, full=True)
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(next(q for p, q in opener.calls if p == "/orders").get("reverse"), "false")
        self.assertEqual((self.count("shows"), self.count("orders"), self.count("order_items")), (3, 4, 1))

    def test_empty_account(self):
        opener = FakeOpener().on("/shows", None, ok(EMPTY)).on("/orders", None, ok(EMPTY))
        res = self.sync(opener)
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(res["rows"], 0)
        self.assertEqual((self.count("shows"), self.count("orders")), (0, 0))
        self.assertEqual(sorted(q["status"] for p, q in opener.calls if p == "/shows"),
                         ["cancelled", "ended", "live", "scheduled", "stopped"])
        self.assertEqual(self.runs("whatnot_api")[0]["ok"], 1)

    def test_only_whatnots_api_address_is_contacted_and_politely(self):
        opener = full_opener()      # the fake opener itself refuses any other host or a missing token header
        self.sync(opener)
        self.assertGreater(len(opener.calls), 5)
        for path, query in opener.calls:
            if path in ("/shows", "/orders"):
                self.assertEqual(query["limit"], "50")
        self.assertTrue(any(abs(s - 0.5) < 0.2 for s in self.sleeps))    # paced: 2 requests a second at most


class SyncChangedShape(ApiCase):
    def test_odd_items_are_left_out_and_good_ones_kept(self):
        opener = FakeOpener()
        opener.on("/shows", None, ok("shows_empty"))
        opener.on("/shows", {"status": "ended"}, ok("shows_odd"))
        opener.on("/analytics/shows/" + S1, None, ok("analytics_generated_but_renamed"))
        opener.on("/analytics/shows/12345", None, http(404, "error_404_show"))
        opener.on("/orders", None, ok("orders_odd"))
        opener.on("/orders/*/items", None, ok({"data": [17, {"quantity": "two"}], "next_cursor": None}))
        res = self.sync(opener)
        self.assertTrue(res["ok"], res["message"])
        self.assertIn("not in the expected form", res["message"])
        self.assertEqual(res["stats"]["shows_bad"], 2)
        self.assertEqual(self.count("shows"), 3)

        s2 = self.show(S2)          # an unknown status is kept as Whatnot wrote it; missing fields stay empty
        self.assertEqual(s2["status"], "archived")
        self.assertIsNone(s2["title"])
        self.assertIsNone(s2["ended_at"])
        odd = self.show("12345")
        self.assertEqual(odd["title"], "Sample Numeric Id Show")
        self.assertIsNone(odd["scheduled_start_at"])
        self.assertIsNone(odd["ended_at"])
        self.assertEqual(odd["analytics_status"], "NOT_FOUND")

        s1 = self.show(S1)          # "GENERATED" with none of the known numbers: rejected, nothing invented
        self.assertIsNone(s1["analytics_status"])
        self.assertIsNone(s1["peak_viewers"])
        self.assertIsNone(s1["sales_cents"])
        self.assertEqual(res["stats"]["analytics_odd"], 1)

        self.assertEqual(self.count("orders"), 2)
        self.assertEqual(res["stats"]["orders_bad"], 2)
        o = self.order("70010")
        self.assertEqual((o["status"], o["transaction_type"]), ("some_new_status", "mystery_box"))
        self.assertIsNone(o["subtotal_cents"])      # euros are not stored as dollars
        self.assertIsNone(o["total_cents"])
        self.assertEqual(self.order("70011")["subtotal_cents"], 750)
        item = self.conn.execute("SELECT * FROM order_items WHERE order_id='70011'").fetchall()
        self.assertEqual(len(item), 1)
        self.assertIsNone(item[0]["quantity"])
        self.assertIsNone(item[0]["title"])

    def test_an_answer_that_is_not_a_list_stores_nothing(self):
        opener = FakeOpener()
        opener.on("/shows", None, ok("shows_not_a_list"))
        opener.on("/orders", None, ok({"data": "nope", "next_cursor": None}))
        res = self.sync(opener)
        self.assertFalse(res["ok"])
        self.assertIn("not in the form this app expects", res["message"])
        self.assertEqual((self.count("shows"), self.count("orders")), (0, 0))
        run = self.runs("whatnot_api")[0]
        self.assertEqual(run["ok"], 0)
        self.assertIn("Your show list", run["error"])

    def test_a_page_that_is_not_json(self):
        opener = FakeOpener().on("/shows", None, ok(EMPTY)).on("/orders", None, ok(EMPTY))
        opener.open_real = opener.open

        def open_html(req, timeout=None):
            reply = opener.open_real(req, timeout)
            reply._body = b"<html>maintenance</html>"
            return reply
        opener.open = open_html
        res = self.sync(opener)
        self.assertFalse(res["ok"])
        self.assertIn("not in the form this app expects", res["message"])

    def test_a_cursor_that_never_ends_is_stopped(self):
        loop = {"data": [], "next_cursor": "again"}
        opener = FakeOpener().on("/shows", None, ok(loop)).on("/orders", None, ok(EMPTY))
        res = self.sync(opener)
        self.assertFalse(res["ok"])
        self.assertLess(len(opener.calls), 30)


class SyncFailures(ApiCase):
    def test_429_then_success(self):
        opener = full_opener()
        opener.on("/shows", {"status": "ended"}, http(429, "error_429", {"Retry-After": "1"}),
                  ok("shows_ended_p1"))
        res = self.sync(opener)
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(self.count("shows"), 3)
        self.assertIn(1.0, self.sleeps)         # waited what Retry-After asked for

    def test_429_that_never_stops(self):
        opener = FakeOpener().on("/*", None, http(429, "error_429", {"Retry-After": "2"}))
        res = self.sync(opener)
        self.assertFalse(res["ok"])
        self.assertIn("slow down", res["message"])
        self.assertEqual(len(opener.calls), 4)  # 1 try + 3 retries, then the run stops asking
        self.assertEqual(self.runs("whatnot_api")[0]["ok"], 0)

    def test_401_says_the_token_was_not_accepted(self):
        opener = FakeOpener().on("/*", None, http(401, "error_401"))
        res = self.sync(opener)
        self.assertFalse(res["ok"])
        self.assertIn("did not accept the token", res["message"])
        self.assertNotIn(TOKEN, res["message"])
        self.assertEqual(len(opener.calls), 1)  # no point asking again with a refused token
        run = self.runs("whatnot_api")[0]
        self.assertEqual(run["ok"], 0)
        self.assertNotIn(TOKEN, run["error"])

    def test_403_missing_scope_names_the_permission_and_the_rest_still_runs(self):
        opener = full_opener()
        opener.on("/analytics/shows/*", {}, http(403, "error_403_scope"))
        opener.routes = [r for r in opener.routes
                         if not (r[0].startswith("/analytics/shows/") and "*" not in r[0])]
        res = self.sync(opener)
        self.assertFalse(res["ok"])
        self.assertIn("read:reports", res["message"])
        self.assertIn("missing a permission", res["message"])
        self.assertEqual(res["missing_scopes"], ["read:reports"])
        self.assertEqual(len([p for p in opener.paths() if p.startswith("/analytics/")]), 1)
        self.assertEqual((self.count("shows"), self.count("orders")), (3, 4))   # shows and orders still came in
        self.assertIsNone(self.show(S1)["peak_viewers"])
        self.assertIn("read:reports", self.runs("whatnot_api")[0]["error"])

    def test_403_on_shows_still_collects_orders(self):
        scope = dict(ok("error_403_scope")[1], required_scopes=["read:shows"])
        opener = full_opener()
        opener.routes = [r for r in opener.routes if r[0] != "/shows"]
        opener.on("/shows", None, ("http", 403, scope, {}))
        res = self.sync(opener)
        self.assertFalse(res["ok"])
        self.assertIn("read:shows", res["message"])
        self.assertEqual((self.count("shows"), self.count("orders")), (0, 4))

    def test_network_failure_keeps_what_was_saved(self):
        self.sync(full_opener())
        opener = FakeOpener().on("/*", None, NET_DOWN)
        res = self.sync(opener, now=NOW + timedelta(hours=24))
        self.assertFalse(res["ok"])
        self.assertIn("Could not reach Whatnot", res["message"])
        self.assertEqual(len(opener.calls), 4)
        self.assertEqual((self.count("shows"), self.count("orders"), self.count("order_items")), (3, 4, 1))
        self.assertEqual(self.show(S1)["peak_viewers"], 48)
        runs = self.runs("whatnot_api")
        self.assertEqual([r["ok"] for r in runs], [1, 0])
        status = next(s for s in db.source_status(self.conn) if s["source"] == "whatnot_api")
        self.assertIn("Could not reach Whatnot", status["last_error"])

    def test_server_error(self):
        opener = FakeOpener().on("/*", None, ("http", 503, {}, {}))
        res = self.sync(opener)
        self.assertFalse(res["ok"])
        self.assertIn("error 503", res["message"])


class SyncAnalyticsNotReady(ApiCase):
    def opener(self, analytics):
        return (FakeOpener().on("/shows", None, ok("shows_empty"))
                .on("/shows", {"status": "ended"}, ok("shows_one_recent"))
                .on("/analytics/shows/" + S1, None, ok(analytics))
                .on("/orders", None, ok(EMPTY)))

    def test_pending_numbers_are_retried_for_a_week_then_left(self):
        o1 = self.opener("analytics_s1_pending")
        res = self.sync(o1)
        self.assertTrue(res["ok"], res["message"])
        self.assertIn("still being calculated", res["message"])
        s1 = self.show(S1)
        self.assertEqual(s1["analytics_status"], "PENDING")
        self.assertIsNone(s1["peak_viewers"])           # no numbers yet = no data, not 0
        self.assertIsNone(s1["sales_cents"])
        self.assertEqual(s1["started_at"], "2026-12-01T01:03:20Z")

        o2 = self.opener("analytics_s1_pending")        # next day: asked again
        self.sync(o2, now=NOW + timedelta(days=1))
        self.assertEqual(len([p for p in o2.paths() if p.startswith("/analytics/")]), 1)

        o3 = self.opener("analytics_s1_pending")        # 9 days later (show ended 2026-12-01): not asked
        self.sync(o3, now=NOW + timedelta(days=9))
        self.assertEqual(len([p for p in o3.paths() if p.startswith("/analytics/")]), 0)

        o4 = self.opener("analytics_s1")                # inside the week, once Whatnot is done: filled in
        res = self.sync(o4, now=NOW + timedelta(days=2))
        self.assertTrue(res["ok"], res["message"])
        s1 = self.show(S1)
        self.assertEqual((s1["analytics_status"], s1["peak_viewers"], s1["sales_cents"]),
                         ("GENERATED", 48, 43000))

        o5 = self.opener("analytics_s1")                # finished shows are never asked again
        self.sync(o5, now=NOW + timedelta(days=3))
        self.assertEqual(len([p for p in o5.paths() if p.startswith("/analytics/")]), 0)


class SyncResume(ApiCase):
    def test_a_run_that_dies_half_way_continues_from_the_saved_place(self):
        dying = (FakeOpener().on("/shows", None, ok(EMPTY))
                 .on("/orders", {"reverse": "false"}, ok("orders_p1"))
                 .on("/orders", {"reverse": "false", "cursor": "order-cursor-2"}, NET_DOWN))
        res = self.sync(dying)
        self.assertFalse(res["ok"])
        self.assertEqual(self.count("orders"), 2)           # page 1 is safe
        self.assertEqual(db.get_meta(self.conn, "whatnot_api.orders_cursor"), "order-cursor-2")
        self.assertIsNone(db.get_meta(self.conn, "whatnot_api.orders_backfill_done"))

        opener = full_opener()
        res = self.sync(opener, now=NOW + timedelta(hours=1))
        self.assertTrue(res["ok"], res["message"])
        first = next(q for p, q in opener.calls if p == "/orders")
        self.assertEqual((first.get("cursor"), first.get("reverse")), ("order-cursor-2", "false"))
        self.assertEqual(len([p for p in opener.paths() if p == "/orders"]), 1)     # page 1 not fetched again
        self.assertEqual(self.count("orders"), 4)
        self.assertEqual(db.get_meta(self.conn, "whatnot_api.orders_backfill_done"), "1")
        self.assertEqual(self.count("order_items"), 1)      # items of page 1's orders were still owed, now done

    def test_a_saved_place_whatnot_no_longer_accepts_starts_over(self):
        db.set_meta(self.conn, "whatnot_api.orders_cursor", "stale-cursor")
        opener = (FakeOpener().on("/shows", None, ok(EMPTY))
                  .on("/orders", {"cursor": "stale-cursor"}, ("http", 422, {"detail": []}, {})))
        res = self.sync(opener)
        self.assertFalse(res["ok"])
        self.assertIn("from the start", res["message"])
        self.assertIsNone(db.get_meta(self.conn, "whatnot_api.orders_cursor"))
        res = self.sync(full_opener())
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(self.count("orders"), 4)


class LivePollerTests(ApiCase):
    def poller(self, opener, **kw):
        return whatnot.LivePoller(db.connect, fetcher=self.fetcher(opener), **kw)

    def test_no_token(self):
        whatnot.clear_token()
        opener = FakeOpener()
        p = self.poller(opener)
        wait = p.poll_once(NOW)
        st = p.state()
        self.assertEqual((st["token"], st["live"], st["show"], st["orders"], st["error"]),
                         (False, False, None, [], None))
        self.assertEqual((st["paid_count"], st["paid_cents"], st["giveaways"]), (0, 0, 0))
        self.assertGreaterEqual(wait, 60)
        self.assertEqual(opener.calls, [])

    def test_not_live(self):
        opener = FakeOpener().on("/shows", {"status": "live"}, ok(EMPTY))
        p = self.poller(opener)
        self.assertEqual(p.poll_once(NOW), 60)
        st = p.state()
        self.assertEqual((st["token"], st["live"], st["show"]), (True, False, None))
        self.assertEqual(st["checked_at"], "2026-12-03T18:00:00Z")
        self.assertEqual(opener.paths(), ["/shows"])        # no order reading between shows

    def test_live_show_counts_only_paid_orders(self):
        opener = (FakeOpener()
                  .on("/shows", {"status": "live"}, ok("shows_live"), ok("shows_live"), ok(EMPTY))
                  .on("/analytics/shows/" + S9, None, http(404, "error_404_show"))
                  .on("/orders", None, ok("live_orders_1"), ok("live_orders_2")))
        p = self.poller(opener, poll_seconds=15)
        self.assertEqual(p.poll_once(NOW), 15)
        st = p.state()
        self.assertTrue(st["live"])
        self.assertEqual(st["show"]["show_id"], S9)
        self.assertEqual(st["show"]["title"], "Sample Live Break")
        self.assertEqual(st["show"]["started_at"], "2026-12-03T18:00:00Z")   # first seen live: an estimate
        self.assertTrue(st["show"]["started_estimated"])
        self.assertEqual([o["order_id"] for o in st["orders"]], ["71003", "71002", "71001"])
        self.assertEqual(set(st["orders"][0]), {"order_id", "created_at", "status", "transaction_type",
                                                "subtotal_cents"})
        self.assertEqual((st["paid_count"], st["paid_cents"], st["giveaways"]), (1, 1500, 1))
        self.assertIsNone(st["error"])
        self.assertEqual(self.count("orders"), 5)           # also saved for later
        self.assertEqual(self.show(S9)["status"], "live")
        self.assertNotIn("cardcollector", self.dump())

        # 15 s later: one order got paid, one was cancelled, one is new. The show is not looked up again yet.
        self.assertEqual(p.poll_once(NOW + timedelta(seconds=15)), 15)
        st = p.state()
        self.assertEqual([o["order_id"] for o in st["orders"]], ["71005", "71003", "71002"])
        self.assertEqual((st["paid_count"], st["paid_cents"], st["giveaways"]), (2, 5000, 1))
        self.assertEqual(len([c for c in opener.calls if c[0] == "/shows"]), 1)
        self.assertEqual(self.order("71001")["status"], "cancelled")

        p.poll_once(NOW + timedelta(seconds=61))            # still live
        self.assertTrue(p.state()["live"])
        p.poll_once(NOW + timedelta(seconds=122))           # missing once: not ended yet
        self.assertTrue(p.state()["live"])
        wait = p.poll_once(NOW + timedelta(seconds=183))    # missing twice: ended
        st = p.state()
        self.assertEqual((st["live"], st["show"], st["orders"], st["paid_count"]), (False, None, [], 0))
        self.assertEqual(wait, 60)

    def test_real_start_time_is_used_when_whatnot_gives_it(self):
        started = dict(ok("analytics_s1_pending")[1], show_id=S9, calculation_status="NOT_ENDED",
                       start_time="2026-12-03T17:02:00.000Z")
        opener = (FakeOpener().on("/shows", {"status": "live"}, ok("shows_live"))
                  .on("/analytics/shows/" + S9, None, ok(started))
                  .on("/orders", None, ok(EMPTY)))
        p = self.poller(opener)
        p.poll_once(NOW)
        show = p.state()["show"]
        self.assertEqual((show["started_at"], show["started_estimated"]), ("2026-12-03T17:02:00Z", False))

    def test_errors_are_plain_and_keep_the_last_numbers(self):
        opener = (FakeOpener().on("/shows", {"status": "live"}, ok("shows_live"))
                  .on("/analytics/shows/" + S9, None, http(404, "error_404_show"))
                  .on("/orders", None, ok("live_orders_1"), NET_DOWN))
        p = self.poller(opener)
        p.poll_once(NOW)
        wait = p.poll_once(NOW + timedelta(seconds=15))
        st = p.state()
        self.assertIn("Could not reach Whatnot", st["error"])
        self.assertEqual((st["live"], st["paid_count"], st["paid_cents"]), (True, 1, 1500))
        self.assertGreaterEqual(wait, 60)

    def test_missing_scope_message(self):
        scope = dict(ok("error_403_scope")[1], required_scopes=["read:shows"])
        opener = FakeOpener().on("/shows", None, ("http", 403, scope, {}))
        p = self.poller(opener)
        p.poll_once(NOW)
        st = p.state()
        self.assertEqual((st["token"], st["live"]), (True, False))
        self.assertIn("read:shows", st["error"])

    def test_thread_starts_and_stops(self):
        opener = FakeOpener().on("/shows", None, ok(EMPTY))
        p = self.poller(opener)
        p.start()
        p.start()       # a second start does nothing
        deadline = time.monotonic() + 5
        while p.state()["checked_at"] is None and time.monotonic() < deadline:
            time.sleep(0.02)
        p.stop()
        self.assertIsNotNone(p.state()["checked_at"])
        self.assertIsNone(p._thread)


if __name__ == "__main__":
    unittest.main()
