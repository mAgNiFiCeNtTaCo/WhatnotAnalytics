"""Tests for the fixes of review R3 (data collection), 2026-12-03. Each test fails on the code as it was before
the fix. No network, temp data folders only, made-up orders.

  H1  an unfinished newest-first order walk is remembered and finished (the reviewer's 35-day example),
      also after the live watcher saved the newest pages
  M1  a local hiccup (disk full, no memory) keeps the archive and fails the run; it is not a "bad" day
  M2  TCGCSV counts as stale when the newest saved price day is more than 2 days old
  M3  importing a show report again picks up orders that became cancelled or failed
  M5  daily prices older than 180 days are thinned to one day a week, in small batches
  L2  the daily price run saves its progress during the loop
  L3  reading show numbers again never blanks a saved value
  L4  two NewsBot tournaments with the same name and day become one stable row
  L5  "Collect now" runs its worker thread at below-normal priority
  L7  a run that outlived its lock does not remove the next run's lock
  L8  card cases and storage boxes are not filed as sealed card product
(M4 and L1 are in test_fetch.py.)
"""
import json
import os
import threading
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from test_newsbot import Base as NewsbotBase, NOW as NEWSBOT_NOW
from test_tcgcsv import BASE, FIX as TCG_FIX, Base as TcgBase, FakeFetcher, NOW as TCG_NOW, fixture_routes
from test_whatnot_support import DataCase, FakeOpener, NET_DOWN, NOW, REPLIES, S1, TOKEN, fixture, ok

from wna import db, importers, paths, run, server
from wna.collect import newsbot, tcgcsv, whatnot
from wna.timeutil import iso

EMPTY = {"data": [], "next_cursor": None}


# ---------------------------------------------------------------- H1
def order(n, created):
    stamp = iso(created)
    return {"id": str(n), "status": "completed", "transaction_type": "auction", "show_id": None, "buyer": None,
            "amounts": {"subtotal": {"amount": "5.00", "currency": "USD"}},
            "created_at": stamp, "updated_at": stamp, "cancelled_at": None}


T0 = NOW - timedelta(days=35)                       # the last day the app ran before the gap
OLD = [order(100 + i, NOW - timedelta(days=40 + i)) for i in range(5)]                  # saved before the gap
NEW = [order(1000 + k, NOW - timedelta(days=1 + k * 29 / 149)) for k in range(150)]     # 1 to 30 days old
PAGES = [NEW[0:50], NEW[50:100], NEW[100:150], OLD]                                      # newest first, 50 a page


def account(cursors=("c2", "c3", "c4"), **special):
    """Whatnot with 155 orders, newest first. special = {cursor: reply} replaces the answer for one page."""
    o = FakeOpener().on("/shows", None, ok(EMPTY)).on("/orders/*/items", None, ok("items_empty"))
    names = (None,) + tuple(cursors)
    for i, page in enumerate(PAGES):
        nxt = names[i + 1] if i + 1 < len(names) else None
        reply = special.get(names[i] or "first", ok({"data": page, "next_cursor": nxt}))
        o.on("/orders", {"cursor": names[i]} if names[i] else None, reply)
    return o


def pages_asked(opener):
    return [q.get("cursor", "first page") for p, q in opener.calls if p == "/orders"]


class OrderWalk(DataCase):
    def setUp(self):
        super().setUp()
        self.assertTrue(whatnot.set_token(TOKEN)[0])
        # 35 days ago: the first full read (oldest first) finished with the 5 orders that existed then
        first = (FakeOpener().on("/shows", None, ok(EMPTY)).on("/orders/*/items", None, ok("items_empty"))
                 .on("/orders", {"reverse": "false"}, ok({"data": list(reversed(OLD)), "next_cursor": None})))
        res = self.sync(first, now=T0)
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(self.count("orders"), 5)
        self.assertEqual(db.get_meta(self.conn, whatnot.K_CLEAN), iso(T0))

    def sync(self, opener, now=NOW, **kw):
        return whatnot.sync(self.conn, fetcher=self.fetcher(opener), now=now, **kw)

    def test_the_reviewers_35_day_example(self):
        # run 1: pages 1 and 2 are saved, the connection drops on page 3
        res = self.sync(account(c3=NET_DOWN))
        self.assertFalse(res["ok"])
        self.assertEqual(self.count("orders"), 105)
        saved = json.loads(db.get_meta(self.conn, whatnot.K_RECENT))
        self.assertEqual(saved, {"cursor": "c3", "started": iso(NOW)})
        self.assertEqual(db.get_meta(self.conn, whatnot.K_CLEAN), iso(T0), "nothing is proven newer than the gap yet")

        # run 2: the unfinished walk is finished first, from its saved place; then the usual look at the top
        opener = account()
        res = self.sync(opener, now=NOW + timedelta(hours=1))
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(pages_asked(opener), ["c3", "c4", "first page", "c2"])
        self.assertEqual(self.count("orders"), 155, "orders Whatnot has that the app never stored: %d"
                         % (155 - self.count("orders")))
        self.assertEqual(res["stats"]["orders_new"], 50)
        self.assertIsNone(db.get_meta(self.conn, whatnot.K_RECENT))
        self.assertEqual(db.get_meta(self.conn, whatnot.K_CLEAN), iso(NOW + timedelta(hours=1)))

        # run 3: everything is one block again, so the short walk is right and is all that is asked
        opener = account()
        res = self.sync(opener, now=NOW + timedelta(hours=2))
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(pages_asked(opener), ["first page", "c2"])
        self.assertEqual((self.count("orders"), res["stats"]["orders_new"]), (155, 0))

    def test_cut_off_twice_still_ends_complete(self):
        self.assertFalse(self.sync(account(c2=NET_DOWN))["ok"])                     # page 1 only
        self.assertEqual(self.count("orders"), 55)
        self.assertFalse(self.sync(account(c3=NET_DOWN), now=NOW + timedelta(hours=1))["ok"])
        self.assertEqual(self.count("orders"), 105)
        self.assertEqual(json.loads(db.get_meta(self.conn, whatnot.K_RECENT)),
                         {"cursor": "c3", "started": iso(NOW)})                     # still the first cut-off walk
        res = self.sync(account(), now=NOW + timedelta(hours=2))
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(self.count("orders"), 155)

    def test_after_the_live_watcher_saved_the_newest_pages(self):
        # During a stream the live watcher stores the newest order pages itself. No walk was cut off, so there
        # is no saved place; the daily run must still go on past those known pages down to the gap.
        with self.conn:
            for raw in NEW[:100]:
                whatnot._store_order(self.conn, raw, NOW)
        self.assertEqual(self.count("orders"), 105)
        opener = account()
        res = self.sync(opener)
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(pages_asked(opener), ["first page", "c2", "c3", "c4"])
        self.assertEqual(self.count("orders"), 155)

    def test_a_saved_place_whatnot_no_longer_accepts(self):
        self.assertFalse(self.sync(account(c3=NET_DOWN))["ok"])
        # next day the old place is refused; a new walk gets new place names from Whatnot
        opener = account(cursors=("d2", "d3", "d4"))
        opener.on("/orders", {"cursor": "c3"}, ("http", 422, {"detail": []}, {}))
        res = self.sync(opener, now=NOW + timedelta(days=1))
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(pages_asked(opener), ["c3", "first page", "d2", "d3", "d4"])
        self.assertEqual(self.count("orders"), 155)
        self.assertIsNone(db.get_meta(self.conn, whatnot.K_RECENT))

    def test_a_database_from_before_this_fix_is_read_through_once(self):
        with self.conn:
            for raw in NEW[:100]:
                whatnot._store_order(self.conn, raw, NOW)
            self.conn.execute("DELETE FROM meta WHERE key=?", (whatnot.K_CLEAN,))
        opener = account()
        self.assertTrue(self.sync(opener)["ok"])
        self.assertEqual(pages_asked(opener), ["first page", "c2", "c3", "c4"])     # no stop rule to trust yet
        self.assertEqual(self.count("orders"), 155)
        self.assertEqual(db.get_meta(self.conn, whatnot.K_CLEAN), iso(NOW))

    def test_full_forgets_the_saved_places(self):
        self.assertFalse(self.sync(account(c3=NET_DOWN))["ok"])
        everything = [o for page in reversed(PAGES) for o in reversed(page)]
        first = (FakeOpener().on("/shows", None, ok(EMPTY)).on("/orders/*/items", None, ok("items_empty"))
                 .on("/orders", {"reverse": "false"}, ok({"data": everything, "next_cursor": None})))
        res = self.sync(first, now=NOW + timedelta(hours=1), full=True)
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(self.count("orders"), 155)
        self.assertIsNone(db.get_meta(self.conn, whatnot.K_RECENT))
        self.assertEqual(db.get_meta(self.conn, whatnot.K_CLEAN), iso(NOW + timedelta(hours=1)))


# ---------------------------------------------------------------- L3
class ShowNumbersAreNeverBlanked(DataCase):
    def setUp(self):
        super().setUp()
        self.assertTrue(whatnot.set_token(TOKEN)[0])

    def numbers(self):
        r = self.conn.execute("SELECT peak_viewers, sales_cents, impressions, analytics_status FROM shows "
                              "WHERE show_id=?", (S1,)).fetchone()
        return tuple(r)

    def opener(self, analytics):
        return (FakeOpener().on("/shows", None, ok("shows_empty"))
                .on("/shows", {"status": "ended"}, ok("shows_one_recent"))
                .on("/analytics/shows/" + S1, None, ok(analytics)).on("/orders", None, ok(EMPTY)))

    def test_an_answer_that_lacks_a_field_keeps_the_saved_value(self):
        whatnot.sync(self.conn, fetcher=self.fetcher(self.opener("analytics_s1_pending")), now=NOW)
        with self.conn:         # numbers the show already has (from a livestreams report, or an earlier answer)
            self.conn.execute("UPDATE shows SET peak_viewers=42, sales_cents=9000, impressions=30000 WHERE show_id=?",
                              (S1,))
        partial = {"show_id": S1, "calculation_status": "GENERATED", "show_impression_count": 31000,
                   "max_concurrent_viewers": None}
        res = whatnot.sync(self.conn, fetcher=self.fetcher(self.opener(partial)), now=NOW + timedelta(hours=1))
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(self.numbers(), (42, 9000, 31000, "GENERATED"))

    def test_a_value_that_is_there_still_replaces_the_old_one(self):
        whatnot.sync(self.conn, fetcher=self.fetcher(self.opener("analytics_s1_pending")), now=NOW)
        with self.conn:
            self.conn.execute("UPDATE shows SET peak_viewers=42, sales_cents=9000 WHERE show_id=?", (S1,))
        whatnot._apply_analytics(self.conn, S1, dict(REPLIES["analytics_s1"]), NOW)
        self.assertEqual(self.numbers(), (48, 43000, 5200, "GENERATED"))
        zero = dict(REPLIES["analytics_s1"], max_concurrent_viewers=0, sales={"amount": "0", "currency": "USD"})
        whatnot._apply_analytics(self.conn, S1, zero, NOW)
        self.assertEqual(self.numbers()[:2], (0, 0), "a real 0 is data and is saved")


# ---------------------------------------------------------------- M3
class CancelledOnReimport(DataCase):
    def later_download(self, line_start, new_tail):
        """The fixture show report with one order's last cells changed."""
        out = []
        for line in fixture("show_report.csv").decode("utf-8").splitlines():
            if line.startswith(line_start):
                cells = line.split(",")
                line = ",".join(cells[:8] + new_tail + cells[10:])
            out.append(line)
        return ("\n".join(out) + "\n").encode("utf-8")

    def paid(self):
        return tuple(self.conn.execute("SELECT COUNT(*), SUM(subtotal_cents) FROM orders WHERE status NOT IN "
                                       "('cancelled','failed')").fetchone())

    def status(self, oid):
        return tuple(self.conn.execute("SELECT status, subtotal_cents, source FROM orders WHERE order_id=?",
                                       (oid,)).fetchone())

    def test_an_order_cancelled_since_the_first_import(self):
        importers.commit(self.conn, "show.csv", fixture("show_report.csv"))
        self.assertEqual(self.status("ord-a1"), ("completed", 2000, "whatnot_csv"))
        self.assertEqual(self.paid(), (3, 5800))
        later = self.later_download("ord-a1,", ["Canceled", "true"])

        pre = importers.preview(self.conn, "show-later.csv", later)
        self.assertEqual((pre["rows_new"], pre["rows_dup"], pre["orders_now_cancelled"]), (0, 5, 1))
        self.assertIn("1 order already saved is now cancelled or failed", pre["message"])
        self.assertEqual(self.status("ord-a1")[0], "completed", "a preview writes nothing")

        res = importers.commit(self.conn, "show-later.csv", later)
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.status("ord-a1"), ("cancelled", 2000, "whatnot_csv"))
        self.assertEqual(self.paid(), (2, 3800), "the $20 sale no longer counts")
        self.assertEqual((self.count("orders"), self.count("order_items")), (4, 5))    # nothing doubled

        again = importers.preview(self.conn, "show-later-2.csv", later.replace(b"\n", b"\r\n"))
        self.assertEqual(again["orders_now_cancelled"], 0)

    def test_failed_counts_too_and_one_cancelled_line_is_enough(self):
        importers.commit(self.conn, "show.csv", fixture("show_report.csv"))
        later = self.later_download("ord-a5,", ["Failed", "false"])
        later = later.replace(b"Sample Bonus Pack,Made-up item,2,$3.00,2026-11-14 01:21:00,samplebuyer2,Completed,false",
                              b"Sample Bonus Pack,Made-up item,2,$3.00,2026-11-14 01:21:00,samplebuyer2,Canceled,true")
        res = importers.commit(self.conn, "show-later.csv", later)
        self.assertEqual(res["orders_now_cancelled"], 2)
        self.assertEqual(self.status("ord-a5")[0], "failed")
        self.assertEqual(self.status("ord-a2")[0], "cancelled")
        self.assertEqual(self.paid(), (1, 2000))

    def test_an_order_from_the_api_is_marked_cancelled_but_stays_the_apis(self):
        self.conn.execute("INSERT INTO orders(order_id, status, subtotal_cents, source, fetched_at) "
                          "VALUES('ord-a1','completed',2000,'whatnot_api','2026-11-14T02:00:00Z')")
        self.conn.commit()
        importers.commit(self.conn, "show.csv", self.later_download("ord-a1,", ["Canceled", "true"]))
        self.assertEqual(self.status("ord-a1"), ("cancelled", 2000, "whatnot_api"))

    def test_a_cancelled_order_is_never_brought_back_by_an_older_file(self):
        importers.commit(self.conn, "show.csv", fixture("show_report.csv"))
        self.assertEqual(self.status("ord-a3")[0], "cancelled")
        older = self.later_download("ord-a3,", ["Completed", "false"])
        res = importers.commit(self.conn, "show-older.csv", older)
        self.assertEqual(res["orders_now_cancelled"], 0)
        self.assertEqual(self.status("ord-a3")[0], "cancelled")


# ---------------------------------------------------------------- M1
class LocalTroubleIsNotABadArchive(TcgBase):
    DAY = "2026-11-25"

    def setUp(self):
        super().setUp()
        tcgcsv.sync(self.conn, fetcher=FakeFetcher(fixture_routes()), now=TCG_NOW)
        self.url = tcgcsv.ARCHIVE_URL % self.DAY
        self.archive = (TCG_FIX / ("prices-%s.ppmd.7z" % self.DAY)).read_bytes()
        self.file = paths.raw_dir("tcgcsv") / ("prices-%s.ppmd.7z" % self.DAY)

    def backfill(self, fetcher):
        return tcgcsv.backfill(self.conn, fetcher=fetcher, now=TCG_NOW, sleep=lambda s: None, start=self.DAY)

    def check_kept(self, error):
        f = FakeFetcher({self.url: self.archive})
        with mock.patch("py7zr.SevenZipFile.extract", side_effect=error):
            out = self.backfill(f)
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["archives"], 0)
        self.assertIn("kept", out["message"])
        self.assertEqual(json.loads(db.get_meta(self.conn, "tcgcsv_archive.bad_days") or "[]"), [])
        self.assertTrue(self.file.exists(), "the downloaded archive must still be on disk")
        self.assertEqual(self.last_run("tcgcsv_archive")["ok"], 0)
        self.assertFalse(tcgcsv.backfill_status(self.conn, start=self.DAY, now=TCG_NOW)["complete"])
        # the next run, the trouble gone: the same file is read, nothing is downloaded again
        f2 = FakeFetcher({})
        out = self.backfill(f2)
        self.assertTrue(out["ok"] and out["complete"], out)
        self.assertEqual(f.calls + f2.calls, [self.url])
        self.assertGreater(self.one("SELECT COUNT(*) FROM tcg_prices WHERE day=? AND source='tcgcsv_archive'",
                                    self.DAY), 0)
        self.assertFalse(self.file.exists())

    def test_disk_full(self):
        self.check_kept(OSError(28, "No space left on device"))

    def test_file_locked_by_another_program(self):
        self.check_kept(PermissionError(13, "Permission denied"))

    def test_out_of_memory(self):
        self.check_kept(MemoryError())

    def test_the_download_cannot_be_saved(self):
        f = FakeFetcher({self.url: self.archive})
        with mock.patch.object(Path, "write_bytes", side_effect=OSError(28, "No space left on device")):
            out = self.backfill(f)
        self.assertFalse(out["ok"])
        self.assertIn("could not be saved", out["message"])
        self.assertEqual(json.loads(db.get_meta(self.conn, "tcgcsv_archive.bad_days") or "[]"), [])
        self.assertEqual(list(paths.raw_dir("tcgcsv").iterdir()), [])

    def test_a_really_damaged_archive_is_still_set_aside(self):
        for body in (b"this is not a 7z file", self.archive[:200]):
            db.set_meta(self.conn, "tcgcsv_archive.bad_days", "[]")
            out = self.backfill(FakeFetcher({self.url: body}))
            self.assertTrue(out["ok"], out)
            self.assertEqual(json.loads(db.get_meta(self.conn, "tcgcsv_archive.bad_days")), [self.DAY])
            self.assertFalse(self.file.exists())

    def test_one_damaged_byte_looks_like_no_memory_and_is_set_aside_after_three_runs(self):
        # Found while writing these tests: with this one byte changed the unpacker raises MemoryError, every
        # time. Without a limit the price history would stop at this week for ever.
        body = self.archive[:300] + b"\xff" + self.archive[301:]
        f = FakeFetcher({self.url: body})
        for n in (1, 2):
            out = self.backfill(f)
            self.assertFalse(out["ok"], "run %d" % n)
            self.assertTrue(self.file.exists())
            self.assertEqual(json.loads(db.get_meta(self.conn, "tcgcsv_archive.bad_days") or "[]"), [])
        out = self.backfill(f)
        self.assertTrue(out["ok"], out)
        self.assertIn("1 could not be used", out["message"])
        self.assertEqual(json.loads(db.get_meta(self.conn, "tcgcsv_archive.bad_days")), [self.DAY])
        self.assertFalse(self.file.exists())
        self.backfill(f)
        self.assertEqual(f.calls, [self.url], "downloaded once, never again")

    def test_a_full_disk_is_never_given_up_on(self):
        f = FakeFetcher({self.url: self.archive})
        with mock.patch("py7zr.SevenZipFile.extract", side_effect=OSError(28, "No space left on device")):
            for _ in range(6):
                self.assertFalse(self.backfill(f)["ok"])
        self.assertEqual(json.loads(db.get_meta(self.conn, "tcgcsv_archive.bad_days") or "[]"), [])
        self.assertTrue(self.file.exists())
        self.assertTrue(self.backfill(f)["complete"])
        self.assertEqual(f.calls, [self.url])


# ---------------------------------------------------------------- M2
class StalePrices(TcgBase):
    def restamp(self, when):
        """The runs table is stamped with the real clock; move the newest run to the test's own time."""
        with self.conn:
            self.conn.execute("UPDATE runs SET started_at=?, finished_at=? WHERE id=(SELECT MAX(id) FROM runs "
                              "WHERE source='tcgcsv_daily')", (iso(when), iso(when)))

    def status(self, when):
        return {s["source"]: s for s in db.source_status(self.conn, now=when)}["tcgcsv_daily"]

    def test_ten_runs_against_a_frozen_site(self):
        tcgcsv.sync(self.conn, fetcher=FakeFetcher(fixture_routes()), now=TCG_NOW)      # prices of 2026-12-03
        self.restamp(TCG_NOW)
        st = self.status(TCG_NOW + timedelta(hours=1))
        self.assertEqual((st["stale"], st["stale_since"], st["data_day"]), (False, None, "2026-12-03"))
        out = None
        for n in range(1, 11):
            when = TCG_NOW + timedelta(days=n)
            out = tcgcsv.sync(self.conn, fetcher=FakeFetcher(fixture_routes()), now=when)   # nothing newer
            self.assertTrue(out["ok"] and out["skipped"])
            self.restamp(when)
            st = self.status(when + timedelta(hours=1))
            self.assertEqual(st["stale"], n > 2, "day %d" % n)
        self.assertEqual((st["stale"], st["stale_since"], st["data_day"]), (True, "2026-12-04T12:00:00Z", "2026-12-03"))
        self.assertTrue(st["last_ok"], "the runs themselves were fine")
        self.assertIn("has not put out new card prices since 2026-12-03 (10 days ago)", out["message"])

    def test_a_failing_source_keeps_its_own_stale_date(self):
        tcgcsv.sync(self.conn, fetcher=FakeFetcher(fixture_routes()), now=TCG_NOW)
        self.restamp(TCG_NOW)
        st = self.status(TCG_NOW + timedelta(days=9))            # no run for 9 days: the run rule speaks first
        self.assertTrue(st["stale"])
        self.assertEqual(st["stale_since"], iso(TCG_NOW + timedelta(hours=24)))

    def test_no_prices_at_all_is_not_judged(self):
        st = self.status(TCG_NOW)
        self.assertEqual((st["stale"], st["data_day"], st["never_run"]), (False, None, True))
        others = [s for s in db.source_status(self.conn, now=TCG_NOW) if s["source"] != "tcgcsv_daily"]
        self.assertTrue(all(s["data_day"] is None for s in others))


# ---------------------------------------------------------------- M5
class Thinning(TcgBase):
    NOW_DAY = date(2026, 12, 3)

    def add(self, day, source="tcgcsv_daily", products=(1, 2, 3)):
        with self.conn:
            for pid in products:
                self.conn.execute("INSERT INTO tcg_prices(product_id,sub_type,day,market_cents,low_cents,mid_cents,"
                                  "source) VALUES(?,?,?,?,?,?,?)", (pid, "Normal", day, 1000, 900, 950, source))

    def days(self, where="1=1"):
        return [r[0] for r in self.conn.execute("SELECT DISTINCT day FROM tcg_prices WHERE %s ORDER BY day" % where)]

    def fill(self):
        d = date(2026, 1, 5)                                    # a Monday; three full weeks, every day
        while d <= date(2026, 1, 25):
            self.add(d.isoformat())
            d += timedelta(days=1)
        for day in ("2026-01-26", "2026-01-27", "2026-01-29", "2026-02-01"):    # a week with no Wednesday
            self.add(day)
        self.add("2026-01-09", source="tcgcsv_archive", products=(7,))           # an archive row on a Friday
        self.recent = []
        d = date(2026, 5, 25)                                   # around the 180-day line (2026-06-06) and after
        while d <= date(2026, 6, 20):
            self.add(d.isoformat())
            self.recent.append(d.isoformat())
            d += timedelta(days=1)

    def test_old_daily_rows_become_one_day_a_week_in_small_batches(self):
        self.fill()
        before = self.one("SELECT COUNT(*) FROM tcg_prices")
        out = tcgcsv.thin_old_prices(self.conn, now=TCG_NOW, max_days=5)
        self.assertEqual(out, {"thinned_days": 5, "thinned_rows": 15}, "one call removes a small batch only")
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices"), before - 15)
        total = 5
        for _ in range(20):
            out = tcgcsv.thin_old_prices(self.conn, now=TCG_NOW, max_days=5)
            self.assertLessEqual(out["thinned_days"], 5)
            total += out["thinned_days"]
            if not out["thinned_days"]:
                break
        old = self.days("day < '2026-05-01' AND source='tcgcsv_daily'")
        # Wednesdays stay (the weekday the backfill keeps); the week without one keeps the day nearest to it
        self.assertEqual(old, ["2026-01-07", "2026-01-14", "2026-01-21", "2026-01-27"])
        self.assertEqual(self.days("source='tcgcsv_archive'"), ["2026-01-09"], "archive rows are never removed")
        # 180 days before 2026-12-03 is 2026-06-06: the weeks wholly before it are thinned, the rest untouched
        kept = self.days("day >= '2026-05-01'")
        self.assertEqual([d for d in kept if d < "2026-06-01"], ["2026-05-27"])
        self.assertEqual([d for d in kept if d >= "2026-06-01"], [d for d in self.recent if d >= "2026-06-01"],
                         "the week that holds the 180-day line and everything after it is left alone")
        self.assertEqual(total, 18 + 3 + 6)
        self.assertEqual(tcgcsv.thin_old_prices(self.conn, now=TCG_NOW), {"thinned_days": 0, "thinned_rows": 0})
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices WHERE day='2026-01-14'"), 3, "kept days are whole")

    def test_later_days_are_picked_up_as_they_grow_old(self):
        self.fill()
        while tcgcsv.thin_old_prices(self.conn, now=TCG_NOW)["thinned_days"]:
            pass
        out = tcgcsv.thin_old_prices(self.conn, now=TCG_NOW + timedelta(days=14))      # the line is 2026-06-20
        self.assertEqual(out["thinned_days"], 12)
        self.assertEqual(self.days("day BETWEEN '2026-06-01' AND '2026-06-14'"), ["2026-06-03", "2026-06-10"])

    def test_the_daily_run_does_it(self):
        self.fill()
        out = tcgcsv.sync(self.conn, fetcher=FakeFetcher(fixture_routes()), now=TCG_NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["thinned_days"], tcgcsv.THIN_DAYS_PER_RUN)
        self.assertEqual((tcgcsv.THIN_AFTER_DAYS, tcgcsv.THIN_DAYS_PER_RUN, tcgcsv.ARCHIVE_WEEKDAY), (180, 14, 2))
        out = tcgcsv.sync(self.conn, fetcher=FakeFetcher(fixture_routes()), now=TCG_NOW)   # "nothing newer" run
        self.assertTrue(out["skipped"])
        self.assertEqual(out["thinned_days"], 27 - tcgcsv.THIN_DAYS_PER_RUN)
        self.assertEqual(self.days("day < '2026-05-01' AND source='tcgcsv_daily'"),
                         ["2026-01-07", "2026-01-14", "2026-01-21", "2026-01-27"])
        self.assertEqual(json.loads(self.last_run("tcgcsv_daily")["detail"])["thinned_days"], 13)


# ---------------------------------------------------------------- L2
class DailyProgressIsSavedInTheLoop(TcgBase):
    def test_a_killed_run_remembers_the_sets_it_finished(self):
        routes = fixture_routes()
        routes[BASE + "/tcgplayer/3/24831/prices"] = RuntimeError("the run was killed here")
        with self.assertRaises(RuntimeError):
            tcgcsv.sync(self.conn, fetcher=FakeFetcher(routes), now=TCG_NOW)
        note = db.get_meta(self.conn, "tcgcsv_daily.progress")
        self.assertIsNotNone(note, "the progress note must be written during the loop")
        self.assertEqual(json.loads(note)["done"], [24808])
        self.assertIn("24808", json.loads(db.get_meta(self.conn, "tcgcsv_daily.products_at")))
        rows = self.one("SELECT COUNT(*) FROM tcg_prices")
        # the next run asks only for what is missing
        f = FakeFetcher(fixture_routes())
        out = tcgcsv.sync(self.conn, fetcher=f, now=TCG_NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(f.count("/2/24808/"), 0)
        self.assertEqual(f.count("/3/24831/prices"), 1)
        self.assertGreater(self.one("SELECT COUNT(*) FROM tcg_prices"), rows)
        self.assertEqual(self.one("SELECT COUNT(*) FROM (SELECT 1 FROM tcg_prices GROUP BY product_id, sub_type, "
                                  "day HAVING COUNT(*) > 1)"), 0)


# ---------------------------------------------------------------- L4
class TwinTournaments(NewsbotBase):
    TWINS = ("INSERT INTO events VALUES (%d, 'Sample Twin Open', '2026-11-21', 'Other', '%s', 100, NULL, 't%d');"
             "INSERT INTO events VALUES (%d, 'Sample Twin Open', '2026-11-21', 'Other', '%s', 100, NULL, 't%d');")

    def twins(self):
        return self.events("title='Sample Twin Open'")

    def check(self, first_region, second_region):
        self.build(self.TWINS % (20, first_region, 20, 21, second_region, 21))
        out = newsbot.sync(self.conn, now=NEWSBOT_NOW)
        self.assertTrue(out["ok"], out)
        rows = self.twins()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["weight"], 1.0, "the North American one (weight 1) wins, whichever comes last")
        ref = rows[0]["source_ref"]
        for _ in range(3):
            out = newsbot.sync(self.conn, now=NEWSBOT_NOW)
            self.assertEqual(out["rows"], 0, "a second run must change nothing")
        rows = self.twins()
        self.assertEqual((len(rows), rows[0]["weight"], rows[0]["source_ref"]), (1, 1.0, ref))

    def test_na_listed_first(self):
        self.check("NA", "EU")

    def test_na_listed_last(self):
        self.check("EU", "NA")

    def test_two_of_the_same_weight_stay_put(self):
        self.build(self.TWINS % (20, "EU", 20, 21, "JP", 21))
        newsbot.sync(self.conn, now=NEWSBOT_NOW)
        first = tuple(self.twins()[0])
        self.assertEqual(newsbot.sync(self.conn, now=NEWSBOT_NOW)["rows"], 0)
        self.assertEqual(tuple(self.twins()[0]), first)


# ---------------------------------------------------------------- L5
class CollectNowPriority(unittest.TestCase):
    def test_collect_now_lowers_its_worker_thread(self):
        seen = []
        c = server.Collector()
        with mock.patch.object(server, "_low_priority_thread", lambda: seen.append(threading.current_thread().name)), \
                mock.patch.object(server, "ask", lambda *a, **k: []):
            self.assertTrue(c.start(backfill=False, by="owner"))
            for _ in range(200):
                if not c.status()["running"]:
                    break
                time.sleep(0.02)
        self.assertFalse(c.status()["running"])
        self.assertEqual(seen, ["wna-collect"], "the Collect now thread must ask for below-normal priority")

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_the_call_really_lowers_the_thread(self):
        out = {}

        def body():
            import ctypes
            out["accepted"] = server._low_priority_thread()
            k32 = ctypes.windll.kernel32
            k32.GetCurrentThread.restype = ctypes.c_void_p
            k32.GetThreadPriority.argtypes = (ctypes.c_void_p,)
            k32.GetThreadPriority.restype = ctypes.c_int
            out["priority"] = k32.GetThreadPriority(k32.GetCurrentThread())

        t = threading.Thread(target=body)
        t.start()
        t.join(10)
        self.assertEqual(out, {"accepted": True, "priority": -1})       # THREAD_PRIORITY_BELOW_NORMAL


# ---------------------------------------------------------------- L7
class LockBelongsToItsRun(DataCase):
    def test_a_run_that_outlived_its_lock_leaves_the_next_runs_lock_alone(self):
        path = paths.lock_path()
        a = run.Lock()
        self.assertTrue(a.acquire())
        old = time.time() - (run.LOCK_STALE_SECONDS + 60)
        os.utime(path, (old, old))                      # run A has been going for over 2 hours
        b = run.Lock()
        self.assertTrue(b.acquire(), "run B takes the left-over lock")
        a.release()                                     # run A ends at last
        self.assertTrue(path.exists(), "A must not remove B's lock")
        self.assertFalse(run.Lock().acquire(), "a third run must still be refused while B runs")
        b.release()
        self.assertFalse(path.exists())
        c = run.Lock()
        self.assertTrue(c.acquire())
        c.release()
        self.assertFalse(path.exists())


# ---------------------------------------------------------------- L8
class Accessories(unittest.TestCase):
    def test_card_cases_and_storage_boxes_are_not_sealed_card_product(self):
        for name in ("Dark Magician Girl Card Case", "Duelist Card Case", "Deck Case", "Storage Box",
                     "Yu-Gi-Oh! Card Storage Box", "Blue-Eyes Carrying Case"):
            self.assertEqual(tcgcsv.classify(name)[0], "other", name)

    def test_real_boxes_and_cases_are_unchanged(self):
        for name, kind in (("Legacy of Destruction Booster Box", "box"), ("Phantom Nightmare Booster Case", "case"),
                           ("Booster Display", "case"), ("25th Anniversary Tin: Dueling Mirrors", "tin"),
                           ("Structure Deck: Fire Kings", "deck"), ("Scarlet & Violet Elite Trainer Box", "bundle"),
                           ("Booster Pack", "pack")):
            self.assertEqual(tcgcsv.classify(name)[0], kind, name)

    def test_sealed_products_that_share_an_accessory_word(self):
        # Real TCGplayer names seen in the live data on 2026-12-04: a case of battle decks and Yu-Gi-Oh's
        # retail Field Center Card Box are sealed product, not a card case or a storage box.
        for name, kind in (("League Battle Deck Case [Mega Lucario ex]", "case"),
                           ("30th Celebration Battle Deck Case", "case"),
                           ("Justice Hunters Field Center Card Box (Retail Exclusive)", "box")):
            self.assertEqual(tcgcsv.classify(name)[:2], (kind, 1), name)


if __name__ == "__main__":
    unittest.main()
