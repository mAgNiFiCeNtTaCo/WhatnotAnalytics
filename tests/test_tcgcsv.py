"""TCGCSV collector tests. No network: a fake fetcher answers from tests/fixtures/tcgcsv (cut from real answers)."""
import json
import os
import shutil
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path

from wna import db, paths
from wna.collect import tcgcsv
from wna.fetch import FetchError, Response

FIX = Path(__file__).resolve().parent / "fixtures" / "tcgcsv"
NOW = datetime(2026, 12, 3, 21, 0, 0, tzinfo=timezone.utc)
BASE = "https://tcgcsv.com"
GROUP_FILES = {(2, 24808), (3, 24831), (68, 24834)}


def fixture_routes():
    routes = {BASE + "/last-updated.txt": (FIX / "last-updated.txt").read_bytes()}
    for cat in (2, 3, 68):
        routes["%s/tcgplayer/%d/groups" % (BASE, cat)] = (FIX / ("groups-%d.json" % cat)).read_bytes()
    for cat, gid in GROUP_FILES:
        for what in ("products", "prices"):
            routes["%s/tcgplayer/%d/%d/%s" % (BASE, cat, gid, what)] = (FIX / ("%s-%d-%d.json" % (what, cat, gid))).read_bytes()
    return routes


class FakeFetcher:
    """Answers from a dict: url -> bytes, or an Exception to raise. Unknown addresses answer 404."""

    def __init__(self, routes):
        self.routes = dict(routes)
        self.calls = []
        self.requests_made = 0

    def get(self, url, headers=None, allow_hosts=None):
        assert allow_hosts == {"tcgcsv.com"}, "every request must be limited to tcgcsv.com"
        self.calls.append(url)
        self.requests_made += 1
        hit = self.routes.get(url)
        if hit is None:
            raise FetchError("tcgcsv.com answered 404", status=404, kind="http")
        if isinstance(hit, Exception):
            raise hit
        return Response(200, {}, hit, url)

    def count(self, part):
        return sum(1 for u in self.calls if part in u)


def make_archive(path, day, files):
    """A 7z archive in the TCGCSV layout: files = {(category, group): [price dicts]}."""
    import py7zr
    stage = Path(tempfile.mkdtemp(prefix="wna-arch-"))
    try:
        with py7zr.SevenZipFile(path, "w") as z:
            for (cat, gid), results in files.items():
                name = "%s/%d/%d/prices" % (day, cat, gid)
                p = stage / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps({"success": True, "errors": [], "results": results}), encoding="utf-8")
                z.write(p, name)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return Path(path).read_bytes()


def price(pid, market, sub="Normal"):
    return {"productId": pid, "lowPrice": market, "midPrice": market, "highPrice": market, "marketPrice": market,
            "directLowPrice": None, "subTypeName": sub}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wna-test-")
        self._old = os.environ.get("WNA_DATA")
        os.environ["WNA_DATA"] = self.tmp
        self.conn = db.connect()

    def tearDown(self):
        self.conn.close()
        if self._old is None:
            os.environ.pop("WNA_DATA", None)
        else:
            os.environ["WNA_DATA"] = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def one(self, sql, *args):
        return self.conn.execute(sql, args).fetchone()[0]

    def last_run(self, source):
        return self.conn.execute("SELECT * FROM runs WHERE source=? ORDER BY id DESC LIMIT 1", (source,)).fetchone()


class SmallHelpers(unittest.TestCase):
    def test_to_cents(self):
        self.assertEqual(tcgcsv.to_cents(19.97), 1997)
        self.assertEqual(tcgcsv.to_cents("172.89"), 17289)
        self.assertEqual(tcgcsv.to_cents(0.005), 1)            # half up
        self.assertEqual(tcgcsv.to_cents(2.675), 268)          # exact decimal maths, no float drift
        for nothing in (None, 0, -1, "abc", True, float("nan"), float("inf")):
            self.assertIsNone(tcgcsv.to_cents(nothing))

    def test_parse_stamp(self):
        self.assertEqual(tcgcsv.parse_stamp("2026-12-03T20:06:15+0000\n"),
                         datetime(2026, 12, 3, 20, 6, 15, tzinfo=timezone.utc))
        self.assertEqual(tcgcsv.parse_stamp("2026-03-08T01:30:00-0600"),
                         datetime(2026, 3, 8, 7, 30, 0, tzinfo=timezone.utc))
        for bad in ("", "<html>Not found</html>", "yesterday", "2026-13-40T00:00:00+0000", None):
            self.assertIsNone(tcgcsv.parse_stamp(bad))

    def test_classify(self):
        cases = {
            "Magnificent Maestros Display": ("case", 1),
            "Magnificent Maestros Box": ("box", 1),
            "Magnificent Maestros Booster Pack": ("pack", 1),
            "Delta Reign Booster Box": ("box", 1),
            "Delta Reign Half Booster Box": ("box", 1),
            "Delta Reign Booster Box Case": ("case", 1),
            "Delta Reign Booster Bundle": ("bundle", 1),
            "Delta Reign Booster Bundle Case": ("case", 1),
            "Delta Reign Elite Trainer Box": ("bundle", 1),
            "Delta Reign Elite Trainer Box Case": ("case", 1),
            "Delta Reign Build & Battle Box": ("bundle", 1),
            "Delta Reign 3 Pack Blister [Seel]": ("pack", 1),
            "Delta Reign Premium Checklane Blister [Ampharos Line]": ("pack", 1),
            "Delta Reign Sleeved Booster Pack": ("pack", 1),
            "Delta Reign Sleeved Booster Case": ("case", 1),
            "25th Anniversary Tin: Dueling Mirrors": ("tin", 1),
            "Structure Deck: HERO Force": ("deck", 1),
            "ST-31: Starter Deck 31 RED Monkey.D.Luffy": ("deck", 1),
            "Legendary Collection: 25th Anniversary Edition": ("collection", 1),
            "The Dominance of God - 4th Anniversary Tournament Pack": ("pack", 1),
            "Some Deck Box": ("other", 1),
            "Field Center Card": ("other", 1),
        }
        for name, want in cases.items():
            kind, sealed, rarity = tcgcsv.classify(name, {})
            self.assertEqual((kind, sealed), want, name)
            self.assertIn(kind, tcgcsv.KINDS)
        self.assertEqual(tcgcsv.classify("Nami", {"Number": "OP18-030", "Rarity": "UC"}), ("single", 0, "UC"))
        # a card whose NAME says box is still a single card
        self.assertEqual(tcgcsv.classify("Mystery Box Dragon", {"Number": "X-001", "Rarity": "Rare"})[0], "single")
        # a code card: has a rarity, no number: not sealed, not a single
        self.assertEqual(tcgcsv.classify("Code Card - Delta Reign digital booster pack", {"Rarity": "Code Card"})[:2],
                         ("other", 0))

    def test_archive_days(self):
        days = tcgcsv.archive_days(now=NOW)
        self.assertEqual(days[0], "2024-02-14")                  # first Wednesday on or after 2024-02-08
        self.assertEqual(days[-1], "2026-11-25")                 # 2026-12-02 is too fresh (under two days old)
        self.assertTrue(all(datetime.fromisoformat(d).weekday() == 2 for d in days))
        self.assertEqual(len(days), 146)
        self.assertEqual(tcgcsv.archive_days(start="2020-01-01", now=NOW)[0], "2024-02-14")   # nothing before the first archive
        self.assertEqual(tcgcsv.archive_days(weekday=3, start="2024-02-08", now=NOW)[0], "2024-02-08")
        self.assertEqual(tcgcsv.archive_days(start="2026-11-25", now=NOW), ["2026-11-25"])


class DailySync(Base):
    def test_good_run(self):
        f = FakeFetcher(fixture_routes())
        out = tcgcsv.sync(self.conn, fetcher=f, now=NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["day"], "2026-12-03")
        # groups: every listed group of the three games is saved, with its release day
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_groups"), 4 + 3 + 2)   # One Piece has no set before 2022
        self.assertEqual(self.one("SELECT published_on FROM tcg_groups WHERE group_id=24808"), "2026-11-13")
        self.assertEqual(self.one("SELECT category_id FROM tcg_groups WHERE group_id=24834"), 68)
        # products with their kind
        kinds = dict(self.conn.execute("SELECT product_id, kind FROM tcg_products").fetchall())
        self.assertEqual(kinds[711214], "case")
        self.assertEqual(kinds[715296], "box")
        self.assertEqual(kinds[715297], "pack")
        self.assertEqual(kinds[731532], "single")
        self.assertEqual(kinds[712094], "box")
        self.assertEqual(kinds[712096], "case")
        self.assertEqual(kinds[712097], "bundle")
        self.assertEqual(kinds[712102], "bundle")
        self.assertEqual(kinds[733372], "pack")
        self.assertEqual(self.one("SELECT rarity FROM tcg_products WHERE product_id=733359"), "UC")
        self.assertEqual(self.one("SELECT is_sealed FROM tcg_products WHERE product_id=715296"), 1)
        self.assertEqual(self.one("SELECT is_sealed FROM tcg_products WHERE product_id=731532"), 0)
        # prices: fixture says Box 19.97, Display 172.89, Booster Pack 8.82 (kept: sealed, even under $10)
        row = self.conn.execute("SELECT * FROM tcg_prices WHERE product_id=715296").fetchone()
        self.assertEqual((row["market_cents"], row["day"], row["source"], row["sub_type"]),
                         (1997, "2026-12-03", "tcgcsv_daily", "Normal"))
        self.assertEqual(self.one("SELECT market_cents FROM tcg_prices WHERE product_id=711214"), 17289)
        self.assertEqual(self.one("SELECT market_cents FROM tcg_prices WHERE product_id=715297"), 882)
        # single cards: only $10 and up. One Piece fixture: 14.59 and 23.50 kept, 0.19 and 0.36 not
        self.assertEqual(self.one("SELECT market_cents FROM tcg_prices WHERE product_id=733359"), 1459)
        self.assertEqual(self.one("SELECT market_cents FROM tcg_prices WHERE product_id=733364"), 2350)
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices WHERE product_id IN (733325, 733329)"), 0)
        # a single card with no market price is not stored (never as 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices WHERE product_id=731540"), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices WHERE market_cents=0"), 0)
        # Yu-Gi-Oh fixture: 3 sealed + 2 chase cards
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices p JOIN tcg_products t USING(product_id) "
                                  "WHERE t.category_id=2"), 5)
        self.assertEqual(out["prices"], self.one("SELECT COUNT(*) FROM tcg_prices"))
        # the old group (published before the 3-year window) was never asked for products or prices
        old = self.one("SELECT group_id FROM tcg_groups WHERE category_id=2 AND published_on<'2022-01-01'")
        self.assertEqual(f.count("/2/%d/" % old), 0)
        run = self.last_run("tcgcsv_daily")
        self.assertEqual((run["ok"], run["rows"]), (1, out["rows"]))
        self.assertEqual(db.get_meta(self.conn, "tcgcsv_daily.day"), "2026-12-03")

    def test_last_updated_unchanged_means_no_work(self):
        f = FakeFetcher(fixture_routes())
        tcgcsv.sync(self.conn, fetcher=f, now=NOW)
        rows = self.one("SELECT COUNT(*) FROM tcg_prices")
        f2 = FakeFetcher(fixture_routes())
        out = tcgcsv.sync(self.conn, fetcher=f2, now=NOW)
        self.assertTrue(out["ok"])
        self.assertTrue(out["skipped"])
        self.assertEqual(out["rows"], 0)
        self.assertEqual(f2.calls, [BASE + "/last-updated.txt"])
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices"), rows)

    def test_next_day_adds_a_day_and_keeps_weekly_lists(self):
        tcgcsv.sync(self.conn, fetcher=FakeFetcher(fixture_routes()), now=NOW)
        routes = fixture_routes()
        routes[BASE + "/last-updated.txt"] = b"2026-12-04T20:05:00+0000"
        f = FakeFetcher(routes)
        out = tcgcsv.sync(self.conn, fetcher=f, now=datetime(2026, 12, 4, 21, 0, tzinfo=timezone.utc))
        self.assertTrue(out["ok"], out)
        self.assertEqual(f.count("/groups"), 0)                   # group lists are weekly
        self.assertEqual(self.one("SELECT COUNT(DISTINCT day) FROM tcg_prices"), 2)
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices WHERE product_id=715296"), 2)
        # same day again by force: upsert, never doubled
        tcgcsv.sync(self.conn, fetcher=FakeFetcher(routes), now=datetime(2026, 12, 4, 22, 0, tzinfo=timezone.utc), force=True)
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices WHERE product_id=715296"), 2)

    def test_failures_keep_everything_and_record_a_failed_run(self):
        failures = {
            "500": FetchError("tcgcsv.com answered 500", status=500, kind="http"),
            "404": FetchError("tcgcsv.com answered 404", status=404, kind="http"),
            "timeout": FetchError("could not reach tcgcsv.com (TimeoutError)", kind="network"),
        }
        tcgcsv.sync(self.conn, fetcher=FakeFetcher(fixture_routes()), now=NOW)
        before = self.one("SELECT COUNT(*) FROM tcg_prices")
        for name, err in failures.items():
            routes = fixture_routes()
            routes[BASE + "/last-updated.txt"] = err
            f = FakeFetcher(routes)
            out = tcgcsv.sync(self.conn, fetcher=f, now=NOW)
            self.assertFalse(out["ok"], name)
            self.assertEqual(len(f.calls), 1, name)
            self.assertIn("kept", out["message"])
            run = self.last_run("tcgcsv_daily")
            self.assertEqual(run["ok"], 0)
            self.assertTrue(run["error"])
            self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices"), before)

    def test_unreadable_stamp(self):
        for body in (b"", b"<html>maintenance</html>", b"2031-01-01T00:00:00+0000"):
            routes = fixture_routes()
            routes[BASE + "/last-updated.txt"] = body
            f = FakeFetcher(routes)
            out = tcgcsv.sync(self.conn, fetcher=f, now=NOW)
            self.assertFalse(out["ok"])
            self.assertEqual(len(f.calls), 1)
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_groups"), 0)

    def test_changed_or_empty_group_lists_write_nothing(self):
        for body in (b'{"success": true, "errors": [], "results": []}',          # empty
                     b'{"items": [{"id": 1}]}',                                    # other layout
                     b'{"success": true, "results": [{"id": 1}, {"id": 2}, {"id": 3}]}',   # rows without groupId
                     b'{"success": false, "errors": ["x"], "results": []}',
                     b"not json at all"):
            routes = fixture_routes()
            for cat in (2, 3, 68):
                routes["%s/tcgplayer/%d/groups" % (BASE, cat)] = body
            out = tcgcsv.sync(self.conn, fetcher=FakeFetcher(routes), now=NOW)
            self.assertFalse(out["ok"], body)
            self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_groups"), 0)
            self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices"), 0)
            self.assertIsNone(db.get_meta(self.conn, "tcgcsv_daily.build"))

    def test_one_changed_price_list_fails_that_set_only_and_the_next_run_resumes(self):
        routes = fixture_routes()
        routes[BASE + "/tcgplayer/3/24831/prices"] = b'{"success": true, "errors": [], "results": [{"sku": 1}, {"sku": 2}]}'
        out = tcgcsv.sync(self.conn, fetcher=FakeFetcher(routes), now=NOW)
        self.assertFalse(out["ok"])
        self.assertIn("next run continues", out["message"])
        # Pokemon prices not written; the two other games are
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices p JOIN tcg_products t USING(product_id) "
                                  "WHERE t.category_id=3"), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices p JOIN tcg_products t USING(product_id) "
                                  "WHERE t.category_id=2"), 5)
        self.assertIsNone(db.get_meta(self.conn, "tcgcsv_daily.build"))        # the day is not marked complete
        # next run, the list is fine again: only what is missing is asked for
        f = FakeFetcher(fixture_routes())
        out = tcgcsv.sync(self.conn, fetcher=f, now=NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(f.count("/2/24808/"), 0)
        self.assertEqual(f.count("/68/24834/"), 0)
        self.assertEqual(f.count("/3/24831/prices"), 1)
        self.assertGreater(self.one("SELECT COUNT(*) FROM tcg_prices p JOIN tcg_products t USING(product_id) "
                                    "WHERE t.category_id=3"), 0)
        self.assertEqual(db.get_meta(self.conn, "tcgcsv_daily.build"), "2026-12-03T20:06:15Z")

    def test_changed_product_list_writes_no_products(self):
        routes = fixture_routes()
        routes[BASE + "/tcgplayer/2/24808/products"] = b'{"success": true, "results": [{"sku": 1}, {"sku": 2}, {"sku": 3}]}'
        out = tcgcsv.sync(self.conn, fetcher=FakeFetcher(routes), now=NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_products WHERE category_id=2"), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices p JOIN tcg_products t USING(product_id) "
                                  "WHERE t.category_id=2"), 0)

    def test_slow_down_answer_stops_the_run_early(self):
        routes = fixture_routes()
        routes[BASE + "/tcgplayer/2/24808/prices"] = FetchError("tcgcsv.com answered 429", status=429, kind="http")
        f = FakeFetcher(routes)
        out = tcgcsv.sync(self.conn, fetcher=f, now=NOW)
        self.assertFalse(out["ok"])
        self.assertIn("slow down", out["message"])
        self.assertEqual(f.count("/3/24831/"), 0)                  # nothing asked after the 429
        self.assertEqual(f.count("/68/24"), 0)

    def test_request_limit(self):
        old = tcgcsv.MAX_REQUESTS
        tcgcsv.MAX_REQUESTS = 5
        try:
            f = FakeFetcher(fixture_routes())
            out = tcgcsv.sync(self.conn, fetcher=f, now=NOW)
        finally:
            tcgcsv.MAX_REQUESTS = old
        self.assertFalse(out["ok"])
        self.assertLessEqual(len(f.calls), 5)

    def test_empty_price_list_is_fine(self):
        routes = fixture_routes()
        routes[BASE + "/tcgplayer/68/24834/prices"] = b'{"success": true, "errors": [], "results": []}'
        out = tcgcsv.sync(self.conn, fetcher=FakeFetcher(routes), now=NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices p JOIN tcg_products t USING(product_id) "
                                  "WHERE t.category_id=68"), 0)


class Backfill(Base):
    DAY = "2026-11-25"

    def setUp(self):
        super().setUp()
        tcgcsv.sync(self.conn, fetcher=FakeFetcher(fixture_routes()), now=NOW)     # products must be known
        self.daily_rows = self.one("SELECT COUNT(*) FROM tcg_prices")
        self.url = tcgcsv.ARCHIVE_URL % self.DAY
        self.archive = (FIX / ("prices-%s.ppmd.7z" % self.DAY)).read_bytes()
        self.raw = paths.raw_dir("tcgcsv")

    def run_backfill(self, fetcher, **kw):
        kw.setdefault("start", self.DAY)
        return tcgcsv.backfill(self.conn, fetcher=fetcher, now=NOW, sleep=lambda s: None, **kw)

    def test_real_layout_archive(self):
        f = FakeFetcher({self.url: self.archive})
        out = self.run_backfill(f)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["complete"])
        self.assertEqual(f.calls, [self.url])
        rows = self.conn.execute("SELECT product_id, market_cents, source FROM tcg_prices WHERE day=?", (self.DAY,)).fetchall()
        self.assertTrue(rows)
        self.assertTrue(all(r["source"] == "tcgcsv_archive" for r in rows))
        got = {r["product_id"]: r["market_cents"] for r in rows}
        # numbers as they stood in the real archive of 2026-11-25
        self.assertEqual(got[715296], 2227)        # Magnificent Maestros Box, $22.27
        self.assertEqual(got[711214], 18225)       # Display, $182.25
        self.assertEqual(got[715297], 1190)        # Booster Pack, $11.90
        self.assertNotIn(1, got)                    # Magic (category 1) is never read
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices WHERE day=? AND market_cents<1000 AND product_id IN "
                                  "(SELECT product_id FROM tcg_products WHERE is_sealed=0)", self.DAY), 0)
        self.assertEqual(json.loads(db.get_meta(self.conn, "tcgcsv_archive.done_days")), [self.DAY])
        self.assertEqual(list(self.raw.iterdir()), [])              # archive and work folder are gone
        self.assertEqual(self.last_run("tcgcsv_archive")["ok"], 1)
        # a second call downloads nothing
        f2 = FakeFetcher({self.url: self.archive})
        out = self.run_backfill(f2)
        self.assertTrue(out["ok"] and out["complete"])
        self.assertEqual(f2.calls, [])
        self.assertEqual(tcgcsv.backfill_status(self.conn, start=self.DAY, now=NOW),
                         {"total": 1, "done": 1, "missing": 0, "bad": 0, "remaining": 0, "complete": True,
                          "oldest_done": self.DAY, "newest_done": self.DAY})

    def three_weeks(self):
        days = ["2026-11-11", "2026-11-18", "2026-11-25"]
        routes = {tcgcsv.ARCHIVE_URL % days[2]: self.archive}
        for i, d in enumerate(days[:2]):
            routes[tcgcsv.ARCHIVE_URL % d] = make_archive(
                Path(self.tmp) / ("made-%s.7z" % d), d,
                {(2, 24808): [price(715296, 30.0 + i), price(731532, 5.0), price(999999, 50.0)],
                 (1, 5): [price(715296, 1.0)]})
        return days, routes

    def test_resumes_and_never_downloads_an_archive_twice(self):
        days, routes = self.three_weeks()
        f = FakeFetcher(routes)
        out = self.run_backfill(f, start=days[0], max_archives=1)
        self.assertTrue(out["ok"])
        self.assertEqual((out["archives"], out["remaining"], out["complete"]), (1, 2, False))
        self.assertEqual(f.calls, [routes and tcgcsv.ARCHIVE_URL % days[2]])    # newest first
        out = self.run_backfill(f, start=days[0], max_archives=1)
        self.assertEqual(out["remaining"], 1)
        out = self.run_backfill(f, start=days[0])
        self.assertTrue(out["complete"])
        out = self.run_backfill(f, start=days[0])
        self.assertEqual(sorted(f.calls), sorted(tcgcsv.ARCHIVE_URL % d for d in days))     # each exactly once
        self.assertEqual(self.one("SELECT market_cents FROM tcg_prices WHERE product_id=715296 AND day='2026-11-11'"), 3000)
        self.assertEqual(self.one("SELECT market_cents FROM tcg_prices WHERE product_id=715296 AND day='2026-11-18'"), 3100)
        # a single under $10 and a product we do not know are skipped
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices WHERE day='2026-11-11'"), 1)
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices WHERE product_id=999999"), 0)

    def test_interrupted_after_download_uses_the_saved_file(self):
        # the archive was downloaded, then the PC went off before it was read
        (self.raw / ("prices-%s.ppmd.7z" % self.DAY)).write_bytes(self.archive)
        f = FakeFetcher({})
        out = self.run_backfill(f)
        self.assertTrue(out["ok"] and out["complete"], out)
        self.assertEqual(f.calls, [])
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices WHERE day=? AND product_id=715296", self.DAY), 1)

    def test_interrupted_while_writing_does_not_double(self):
        f = FakeFetcher({self.url: self.archive})
        self.run_backfill(f)
        n = self.one("SELECT COUNT(*) FROM tcg_prices")
        # the "done" mark was lost (crash between the write and the mark): the day is read again, rows stay single
        db.set_meta(self.conn, "tcgcsv_archive.done_days", "[]")
        self.run_backfill(FakeFetcher({self.url: self.archive}))
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices"), n)

    def test_missing_archive_is_remembered(self):
        f = FakeFetcher({})                                      # everything answers 404
        out = self.run_backfill(f)
        self.assertTrue(out["ok"])
        self.assertEqual(json.loads(db.get_meta(self.conn, "tcgcsv_archive.missing_days")), [self.DAY])
        out = self.run_backfill(f)
        self.assertEqual(f.calls, [self.url])                   # asked once, never again

    def test_damaged_archive_is_set_aside_not_fetched_again(self):
        for body in (b"this is not a 7z file", self.archive[:200]):
            db.set_meta(self.conn, "tcgcsv_archive.bad_days", "[]")
            f = FakeFetcher({self.url: body})
            out = self.run_backfill(f)
            self.assertTrue(out["ok"])
            self.assertEqual(out["archives"], 0)
            self.assertEqual(json.loads(db.get_meta(self.conn, "tcgcsv_archive.bad_days")), [self.DAY])
            self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices"), self.daily_rows)
            self.run_backfill(f)
            self.assertEqual(f.calls, [self.url])
            self.assertEqual(list(self.raw.iterdir()), [])

    def test_archive_with_changed_layout_writes_nothing(self):
        body = make_archive(Path(self.tmp) / "odd.7z", self.DAY, {(2, 24808): [{"sku": 1}, {"sku": 2}]})
        out = self.run_backfill(FakeFetcher({self.url: body}))
        self.assertEqual(self.one("SELECT COUNT(*) FROM tcg_prices"), self.daily_rows)
        self.assertEqual(json.loads(db.get_meta(self.conn, "tcgcsv_archive.bad_days")), [self.DAY])
        self.assertEqual(out["problems"] and len(out["problems"]), 1)

    def test_server_error_stops_and_is_retried_next_time(self):
        for err in (FetchError("tcgcsv.com answered 500", status=500, kind="http"),
                    FetchError("tcgcsv.com answered 403", status=403, kind="http"),
                    FetchError("could not reach tcgcsv.com (TimeoutError)", kind="network")):
            out = self.run_backfill(FakeFetcher({self.url: err}))
            self.assertFalse(out["ok"])
            self.assertEqual(out["remaining"], 1)
            self.assertEqual(self.last_run("tcgcsv_archive")["ok"], 0)
        out = self.run_backfill(FakeFetcher({self.url: self.archive}))
        self.assertTrue(out["ok"] and out["complete"])

    def test_stop_and_time_budget(self):
        stop = threading.Event()
        stop.set()
        f = FakeFetcher({self.url: self.archive})
        out = tcgcsv.backfill(self.conn, fetcher=f, start=self.DAY, now=NOW, stop=stop)
        self.assertEqual((f.calls, out["archives"], out["remaining"]), ([], 0, 1))
        out = self.run_backfill(f, max_seconds=0)
        self.assertEqual((f.calls, out["archives"]), ([], 0))

    def test_archive_never_overwrites_a_daily_price(self):
        with self.conn:
            self.conn.execute("INSERT INTO tcg_prices(product_id,sub_type,day,market_cents,source) "
                              "VALUES(715296,'Normal',?,1234,'tcgcsv_daily')", (self.DAY,))
        self.run_backfill(FakeFetcher({self.url: self.archive}))
        row = self.conn.execute("SELECT market_cents, source FROM tcg_prices WHERE product_id=715296 AND day=?",
                                (self.DAY,)).fetchone()
        self.assertEqual((row[0], row[1]), (1234, "tcgcsv_daily"))

    def test_waits_for_the_first_daily_run(self):
        with self.conn:
            self.conn.execute("DELETE FROM tcg_products")
        f = FakeFetcher({self.url: self.archive})
        out = self.run_backfill(f)
        self.assertFalse(out["ok"])
        self.assertEqual(f.calls, [])


if __name__ == "__main__":
    unittest.main()
