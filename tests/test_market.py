"""Category-wide sales from Weftify: reading the page, saving, and the All sellers page. Made-up numbers only
(Weftify's own data is for internal use and never goes into this repository)."""
import json
import unittest
from datetime import datetime, timedelta

import fakedata
from wna import run
from wna.analysis import export, market
from wna.collect import weftify
from wna.fetch import FetchError
from wna.timeutil import UTC

ROBOTS = "User-Agent: *\nAllow: /\nDisallow: /dashboard\n"


def category(name, per_cell=6, cents=6000, sellers=12, live=6):
    cells = [[d, h, 3, per_cell, cents, sellers, 3, live, 3] for d in range(7) for h in range(24)]
    return {"name": name, "paidUnits": per_cell * 168, "sellers": 40, "saleDays": 21, "cells": cells}


def snapshot(**over):
    snap = {"version": 1, "generatedAt": "2026-10-10T13:31:40.764Z", "timeZone": "America/New_York",
            "currency": "USD", "startDate": "2026-09-18", "endDate": "2026-10-08", "days": 21,
            "categories": [category("Yu-Gi-Oh! Cards"), category("Pokémon Cards", 60, 90000), category("Coins")]}
    snap.update(over)
    return snap


def page(snap):
    body = '12:["$","$L20",null,{"snapshot":' + json.dumps(snap, ensure_ascii=False) + "}]"
    parts = [body[:500], body[500:]]          # the real page cuts its data into pieces too
    return "<html>" + "".join("<script>self.__next_f.push([1,%s])</script>" % json.dumps(p) for p in parts) + "</html>"


class Fake:
    def __init__(self, text, robots=ROBOTS):
        self.pages = {weftify.ROBOTS_URL: robots, weftify.PAGE_URL: text}
        self.asked = []

    def get(self, url, headers=None, allow_hosts=None):
        self.asked.append(url)
        text = self.pages[url]
        if isinstance(text, Exception):
            raise text
        return type("R", (), {"text": lambda self: text})()


class Base(unittest.TestCase):
    def setUp(self):
        self.conn, self.folder = fakedata.new_db()

    def tearDown(self):
        fakedata.close(self.conn, self.folder)

    def count(self, table):
        return self.conn.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]


class Parsing(unittest.TestCase):
    def test_reads_the_snapshot(self):
        got = weftify.parse_page(page(snapshot()))
        self.assertEqual(sorted(got["games"]), ["pokemon", "yugioh"])
        y = got["games"]["yugioh"]
        self.assertEqual((y["paid_units"], y["sales_cents"], y["sellers"], len(y["cells"])),
                         (1008, 1008000, 40, 168))

    def test_refuses_what_it_does_not_know(self):
        wrong_total = category("Yu-Gi-Oh! Cards")
        wrong_total["paidUnits"] = 5
        short = category("Yu-Gi-Oh! Cards")
        short["cells"] = short["cells"][:-1]
        short["paidUnits"] -= 6
        negative = category("Yu-Gi-Oh! Cards")
        negative["cells"][0][4] = -1
        narrow = category("Yu-Gi-Oh! Cards")
        narrow["cells"][0] = narrow["cells"][0][:-1]
        for bad in (dict(version=2), dict(currency="EUR"), dict(days=20), dict(timeZone="UTC"),
                    dict(categories=[category("Coins")]), dict(categories=[wrong_total]), dict(categories=[short]),
                    dict(categories=[negative]), dict(categories=[narrow]), dict(startDate="soon"),
                    dict(generatedAt=None)):
            with self.subTest(list(bad)[0]), self.assertRaises(weftify.BadPage):
                weftify.parse_page(page(snapshot(**bad)))
        for text in ("", "<html>maintenance</html>"):
            with self.assertRaises(weftify.BadPage):
                weftify.parse_page(text)


class Sync(Base):
    def setUp(self):
        super().setUp()
        self.now = datetime.now(UTC).replace(microsecond=0)

    def test_saves_once_and_reads_once_a_day(self):
        f = Fake(page(snapshot()))
        first = weftify.sync(self.conn, f, self.now)
        self.assertTrue(first["ok"], first)
        self.assertEqual((self.count("market_snapshots"), self.count("market_cells")), (2, 336))
        weftify.sync(self.conn, f, self.now + timedelta(hours=6))
        self.assertEqual(len(f.asked), 2)                    # robots.txt and the page, once
        again = weftify.sync(self.conn, f, self.now + timedelta(days=1))
        self.assertEqual((again["ok"], again["rows"], len(f.asked)), (True, 0, 4))
        self.assertEqual(self.count("market_snapshots"), 2)

    def test_a_newer_snapshot_is_added_beside_the_old_one(self):
        weftify.sync(self.conn, Fake(page(snapshot())), self.now)
        newer = snapshot(startDate="2026-11-14", endDate="2026-12-04", generatedAt="2026-12-06T10:00:00Z")
        weftify.sync(self.conn, Fake(page(newer)), self.now + timedelta(days=1))
        self.assertEqual(self.count("market_snapshots"), 4)

    def test_robots_is_obeyed(self):
        f = Fake(page(snapshot()), robots="User-agent: *\nDisallow: /best-time-to-sell-on-whatnot\n")
        self.assertFalse(weftify.sync(self.conn, f, self.now)["ok"])
        self.assertEqual(f.asked, [weftify.ROBOTS_URL])

    def test_a_failure_keeps_the_data_and_backs_off(self):
        weftify.sync(self.conn, Fake(page(snapshot())), self.now)
        f = Fake(FetchError("weftify.com answered 403", status=403))
        self.conn.execute("UPDATE runs SET started_at='2026-01-01T00:00:00Z'")
        self.assertFalse(weftify.sync(self.conn, f, self.now)["ok"])
        self.assertEqual(self.count("market_cells"), 336)
        asked = len(f.asked)
        weftify.sync(self.conn, f, self.now + timedelta(days=1))
        self.assertEqual(len(f.asked), asked)

    def test_it_is_part_of_the_daily_run(self):
        self.assertIn("weftify", [s[0] for s in run.STEPS])
        self.assertEqual(run.parse_only("weftify"), ["weftify"])


class Page(Base):
    def test_no_data(self):
        got = market.market(self.conn, fakedata.NOW)
        self.assertEqual((got["status"], got["yugioh"]), ("no_data", None))

    def fill(self, snap=None):
        weftify.save(self.conn, weftify.parse_page(page(snap or snapshot())), "2026-12-01T00:00:00Z")

    def test_totals(self):
        self.fill()
        got = market.market(self.conn, fakedata.NOW)
        y = got["yugioh"]
        self.assertEqual(y["sales_per_day_cents"], 48000)        # $10,080 in 21 days
        self.assertEqual(y["avg_sale_cents"], 1000)
        self.assertEqual(y["per_live_seller_hour_cents"], 1000)  # $60 / 6 live sellers
        self.assertEqual([g["game"] for g in got["games"]], ["pokemon", "yugioh"])
        self.assertTrue(got["period"]["old"])

    def test_slots_are_moved_to_central_time(self):
        c = category("Yu-Gi-Oh! Cards")
        c["cells"][0][4] = 60000                                 # Monday 12 AM Eastern = Sunday 11 PM Central
        self.fill(snapshot(categories=[c]))
        got = market.market(self.conn, fakedata.NOW)
        self.assertEqual((got["top"][0]["label"], got["top"][0]["score"]), ("Sunday 11 PM", 10000))
        self.assertEqual(len({(x["weekday"], x["hour"]) for x in got["cells"]}), 168)

    def test_a_slot_with_few_sellers_is_not_ranked(self):
        c = category("Yu-Gi-Oh! Cards")
        c["cells"][0][4:6] = [900000, 3]
        self.fill(snapshot(categories=[c]))
        got = market.market(self.conn, fakedata.NOW)
        self.assertEqual([x["status"] for x in got["cells"] if x["label"] == "Sunday 11 PM"], ["few"])
        self.assertNotEqual(got["top"][0]["label"], "Sunday 11 PM")

    def test_my_stream_beside_an_average_live_seller(self):
        self.fill()
        start = datetime(2026, 11, 28, 21, 30, tzinfo=UTC)
        cells = market._cells(self.conn, self.conn.execute(
            "SELECT * FROM market_snapshots WHERE game='yugioh'").fetchone())
        self.assertAlmostEqual(market.average_seller_cents(start, 150, cells, "America/New_York"), 2500)

    def test_average_is_none_when_nobody_was_live(self):
        c = category("Yu-Gi-Oh! Cards", live=0)
        self.fill(snapshot(categories=[c]))
        cells = market._cells(self.conn, self.conn.execute("SELECT * FROM market_snapshots").fetchone())
        self.assertIsNone(market.average_seller_cents(fakedata.NOW, 60, cells, "America/New_York"))
        got = market.market(self.conn, fakedata.NOW)
        self.assertEqual({x["status"] for x in got["cells"]}, {"no_data"})

    def test_export(self):
        self.fill()
        headers, rows = export.table(self.conn, "market", fakedata.NOW)
        self.assertEqual(len(rows), 168)
        self.assertEqual(len(headers), len(rows[0]))


class WithShows(unittest.TestCase):
    def test_shows_are_compared_and_the_result_is_plain_json(self):
        conn, folder = fakedata.build(category="normal", me="below")
        try:
            weftify.save(conn, weftify.parse_page(page(snapshot())), "2026-12-01T00:00:00Z")
            got = market.market(conn, fakedata.NOW)
            json.dumps(got)
            self.assertTrue(got["my_shows"])
            for s in got["my_shows"]:
                self.assertEqual(s["average_seller_cents"], round(1000 * s["minutes"] / 60.0))
            self.assertGreaterEqual(got["recent"]["shows"], 1)
        finally:
            fakedata.close(conn, folder)


if __name__ == "__main__":
    unittest.main()
