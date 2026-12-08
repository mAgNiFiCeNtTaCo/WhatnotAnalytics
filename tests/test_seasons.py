"""Months and seasons (with the Wikipedia collector) and the best times to sell. Made-up numbers only."""
import json
import unittest
from datetime import date, datetime, timedelta

import fakedata
from wna.analysis import export, plan, seasons
from wna.collect import interest, weftify
from wna.fetch import FetchError
from wna.timeutil import UTC, iso, local_to_utc

TZ = "America/Chicago"


class Fake:
    """Answers every Wikipedia request with the same months."""

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def get(self, url, headers=None, allow_hosts=None):
        self.asked.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        data = self.answer
        return type("R", (), {"json": lambda self: data})()


def items(*pairs):
    return {"items": [{"timestamp": t + "0100", "views": v} for t, v in pairs]}


class Base(unittest.TestCase):
    def setUp(self):
        self.conn, self.folder = fakedata.new_db()
        self.now = datetime.now(UTC).replace(microsecond=0)

    def tearDown(self):
        fakedata.close(self.conn, self.folder)


class Wikipedia(Base):
    def test_only_finished_months_are_kept_and_it_waits(self):
        this = self.now.strftime("%Y%m")
        f = Fake(items(("202601", 500), ("202602", 600), (this, 9)))
        got = interest.sync(self.conn, f, self.now)
        self.assertEqual((got["ok"], got["rows"], len(f.asked)), (True, 8, 4))
        self.assertEqual({r[0] for r in self.conn.execute("SELECT month FROM interest_months")}, {"2026-01", "2026-02"})
        interest.sync(self.conn, f, self.now + timedelta(days=1))
        self.assertEqual(len(f.asked), 4)
        again = interest.sync(self.conn, f, self.now + timedelta(days=3))
        self.assertEqual((again["ok"], again["rows"], len(f.asked)), (True, 0, 8))

    def test_addresses_are_the_official_api(self):
        for game in interest.ARTICLES:
            url = interest.url_of(game, self.now)
            self.assertTrue(url.startswith("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"))
            self.assertNotIn(" ", url)

    def test_a_bad_answer_keeps_what_is_saved(self):
        interest.sync(self.conn, Fake(items(("202601", 500))), self.now)
        for i, bad in enumerate((FetchError("wikimedia.org answered 503"), {"items": []}, {"x": 1}, [],
                                 items(("202601", -5)), items(("2026", 5)))):
            self.conn.execute("DELETE FROM runs")
            self.assertFalse(interest.sync(self.conn, Fake(bad), self.now)["ok"], i)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM interest_months").fetchone()[0], 4)


class Months(Base):
    def fill(self, value, first=(2018, 1), last=(2026, 11), game="yugioh"):
        for n in range(first[0] * 12 + first[1] - 1, last[0] * 12 + last[1]):
            self.conn.execute("INSERT INTO interest_months VALUES('wikipedia',?,?,?,?)",
                              (game, seasons.month_text(n), int(value(n // 12, n % 12 + 1)), iso(fakedata.NOW)))
        self.conn.commit()

    def get(self):
        got = seasons.seasons(self.conn, fakedata.NOW)
        json.dumps(got)
        return got

    def test_nothing_yet(self):
        got = self.get()
        self.assertEqual((got["status"], got["better"], got["latest"]), ("no_data", [], None))

    def test_a_real_pattern_is_found(self):
        self.fill(lambda y, m: 10000 * {7: 1.3, 6: 0.7}.get(m, 1.0))
        got = self.get()
        self.assertEqual((got["better"], got["slower"]), (["July"], ["June"]))
        self.assertEqual(got["status"], "ok")

    def test_a_steady_rise_over_the_years_is_not_a_season(self):
        self.fill(lambda y, m: 5000 + 100 * ((y - 2018) * 12 + m))
        got = self.get()
        self.assertEqual((got["better"], got["slower"]), ([], []))
        self.assertIn("No month is reliably", got["sentence"])

    def test_one_wild_year_does_not_make_a_good_month(self):
        self.fill(lambda y, m: 50000 if (y, m) == (2022, 7) else 10000)
        self.assertEqual(self.get()["better"], [])

    def test_too_few_years_gives_no_verdict(self):
        self.fill(lambda y, m: 10000 * (1.5 if m == 7 else 1), first=(2025, 1))
        self.assertEqual({m["verdict"] for m in self.get()["months"]}, {"no_data"})

    def test_year_against_year(self):
        self.fill(lambda y, m: 6000 if (y, m) == (2026, 11) else 10000)
        got = self.get()
        self.assertEqual((got["latest"]["label"], got["latest"]["yoy_pct"]), ("November 2026", -40))

    def test_seasons_need_all_three_months(self):
        self.fill(lambda y, m: 10000 * (1.2 if m in (6, 7, 8) else 1))
        by = {s["label"]: s["vs_average_pct"] for s in self.get()["seasons"]}
        self.assertGreater(by["Summer"], by["Winter"])
        self.assertEqual(sorted(by), ["Fall", "Spring", "Summer", "Winter"])

    def test_the_record_of_the_year(self):
        conn, folder = fakedata.build()
        try:
            got = seasons.seasons(conn, fakedata.NOW)
            json.dumps(got)
            months = got["years"][0]["months"]
            self.assertEqual((got["years"][0]["year"], months[-1]["month"], months[-1]["so_far"]), (2026, "2026-12", True))
            mine = conn.execute("SELECT SUM(sales_cents) FROM shows WHERE started_at IS NOT NULL AND status='ended'").fetchone()[0]
            self.assertEqual(sum(m["sales_cents"] or 0 for y in got["years"] for m in y["months"]), mine)
            headers, rows = export.table(conn, "months", fakedata.NOW)
            self.assertEqual(len(rows[0]), len(headers))
        finally:
            fakedata.close(conn, folder)

    def test_a_month_without_streams_is_no_data_not_zero(self):
        conn, folder = fakedata.build(weeks=12)
        try:
            conn.execute("UPDATE shows SET started_at=replace(started_at,'2026-10','2026-09')")
            got = [m for m in seasons.seasons(conn, fakedata.NOW)["years"][0]["months"] if m["month"] == "2026-10"]
            self.assertTrue(got)
            for m in got:
                if not m["streams"]:
                    self.assertIsNone(m["sales_cents"])
                    self.assertIsNone(m["per_hour_cents"])
                self.assertIsNone(m["market_per_day_cents"])
        finally:
            fakedata.close(conn, folder)


def save_snapshot(conn, start="2026-09-18", days=21, cents=None, units=None, live=10, sellers=12):
    """A category snapshot. cents / units: {(weekday, hour) in New York: value}, the rest 3000 cents and 3 items."""
    cells = [(d, h, 3, (units or {}).get((d, h), 3), (cents or {}).get((d, h), 3000), sellers, 3, live)
             for d in range(7) for h in range(24)]
    first = date.fromisoformat(start)
    weftify.save(conn, {"start_day": start, "end_day": (first + timedelta(days=days - 1)).isoformat(), "days": days,
                        "time_zone": "America/New_York", "generated_at": "2026-10-10T13:00:00Z",
                        "games": {"yugioh": {"paid_units": sum(c[3] for c in cells), "sellers": 40, "sale_days": days,
                                             "sales_cents": sum(c[4] for c in cells), "cells": cells}}}, "2026-10-11T00:00:00Z")


class CategoryRecord(Base):
    def test_a_snapshot_is_split_over_the_months_it_covers(self):
        save_snapshot(self.conn)
        got = seasons.market_months(self.conn)
        self.assertEqual({seasons.month_text(n): v["days"] for n, v in got.items()}, {"2026-09": 13, "2026-10": 8})
        self.assertEqual({v["per_day_cents"] for v in got.values()}, {24000})

    def test_overlapping_snapshots_count_a_day_once(self):
        save_snapshot(self.conn)
        save_snapshot(self.conn, start="2026-09-25")
        got = plan.snapshot_days(self.conn.execute("SELECT * FROM market_snapshots").fetchall())
        self.assertEqual([(s["start_day"], len(d)) for s, d in got], [("2026-09-25", 21), ("2026-09-18", 7)])

    def test_months_are_compared_on_sales_only_after_a_full_year(self):
        for i in range(11):
            first = date(2025 + (i + 9) // 12, (i + 9) % 12 + 1, 2)
            save_snapshot(self.conn, start=first.isoformat(), cents={(0, 0): 900000} if first.month == 3 else None)
        got = seasons.seasons(self.conn, fakedata.NOW)
        self.assertEqual((got["market_months"], got["best_sales_months"]), (11, []))
        save_snapshot(self.conn, start="2026-09-02")
        got = seasons.seasons(self.conn, fakedata.NOW)
        self.assertEqual((got["market_months"], got["best_sales_months"][0]), (12, "March"))


class Plan(Base):
    def stream(self, i, day, hour, hours, sales):
        """One stream; sales = [(minutes after the start, cents)]."""
        start = local_to_utc(datetime(day.year, day.month, day.day, hour), TZ)
        sid = "s%d" % i
        self.conn.execute("INSERT INTO shows(show_id,title,status,started_at,ended_at,stream_minutes,sales_cents,orders_count,"
                          "source,first_seen_at,updated_at) VALUES(?,?,'ended',?,?,?,?,?,'whatnot_api',?,?)",
                          (sid, sid, iso(start), iso(start + timedelta(hours=hours)), hours * 60, sum(c for _, c in sales),
                           len(sales), iso(start), iso(start)))
        for n, (minute, cents) in enumerate(sales):
            self.conn.execute("INSERT INTO orders(order_id,show_id,status,transaction_type,subtotal_cents,created_at,source,"
                              "fetched_at) VALUES(?,?,'completed','auction',?,?,'whatnot_api',?)",
                              ("%s-%d" % (sid, n), sid, cents, iso(start + timedelta(minutes=minute)), iso(start)))
        self.conn.commit()

    def get(self):
        got = plan.plan(self.conn, fakedata.NOW)
        json.dumps(got)
        return got

    PEAK = {(4, h): 30000 for h in (20, 21, 22)}             # Friday 8-11 PM New York = 7-10 PM Central
    PEAK_ITEMS = {(4, h): 30 for h in (20, 21, 22)}

    def test_without_category_numbers_there_is_no_best_time(self):
        for i in range(8):                                  # the owner's streams alone are never "the best time"
            self.stream(i, date(2026, 10, 1) + timedelta(days=i * 3), 21, 3, [(30, 5000)])
        got = self.get()
        self.assertEqual((got["status"], got["week"], got["sentence"]), ("no_data", [], ""))

    def test_the_category_decides(self):
        save_snapshot(self.conn, cents=self.PEAK, units=self.PEAK_ITEMS)
        got = self.get()
        self.assertEqual((got["status"], got["week"][0]["label"], len(got["cells"])), ("ok", "Friday 7-10 PM", 168))
        self.assertIn("Friday 7-10 PM", got["sentence"])

    def test_the_owner_counts_as_one_seller(self):
        save_snapshot(self.conn)
        before = self.get()
        self.stream(1, date(2026, 10, 6), 13, 1, [(10, 1000), (20, 1000)])     # a Tuesday, 1 PM: one hour, $20
        got = self.get()
        cell = plan.pool(self.conn, fakedata.NOW, TZ)[0][(1, 13)]
        self.assertEqual((cell["cents"], cell["live"], cell["units"]), (3000 + 2000, 10 + 1, 3 + 2))
        self.assertEqual((before["basis"]["my_streams"], got["basis"]["my_streams"]), (0, 1))
        self.assertLess(got["basis"]["my_share_pct"], 0.2)

    def test_the_owners_own_hours_cannot_outvote_the_category(self):
        save_snapshot(self.conn, cents=self.PEAK, units=self.PEAK_ITEMS)
        for i in range(6):                                  # six Mondays with strong sales after midnight
            self.stream(i, date(2026, 10, 5) + timedelta(weeks=i), 1, 3, [(m, 4000) for m in range(5, 180, 20)])
        self.assertEqual(self.get()["week"][0]["label"], "Friday 7-10 PM")

    def test_a_few_expensive_cards_do_not_make_a_best_time(self):
        save_snapshot(self.conn, cents={(1, 15): 60000, (1, 21): 20000, (1, 22): 20000, (1, 20): 20000},
                      units={(1, 21): 30, (1, 22): 30, (1, 20): 30})
        tuesday = [w for w in self.get()["week"] if w["weekday"] == 1][0]
        self.assertEqual(tuesday["hours_label"], "7-10 PM")

    def test_new_numbers_change_the_answer(self):
        save_snapshot(self.conn, cents=self.PEAK, units=self.PEAK_ITEMS)
        for start in ("2026-10-12", "2026-11-03"):
            save_snapshot(self.conn, start=start, cents={(2, h): 30000 for h in (20, 21, 22)},
                          units={(2, h): 30 for h in (20, 21, 22)})
        got = self.get()
        self.assertEqual((got["week"][0]["label"], got["week"][1]["label"]), ("Wednesday 7-10 PM", "Friday 7-10 PM"))
        self.assertEqual((got["basis"]["days"], got["basis"]["periods"], got["basis"]["sure"]), (63, 3, "medium"))

    def test_shaky_hours_are_not_ranked(self):
        save_snapshot(self.conn, sellers=4)
        got = self.get()
        self.assertEqual((got["week"], {c["status"] for c in got["cells"]}), ([], {"few"}))

    def test_next_days_are_in_order_and_still_ahead(self):
        save_snapshot(self.conn, cents=self.PEAK, units=self.PEAK_ITEMS)
        days = [d["date"] for d in self.get()["next_days"]]
        self.assertEqual(len(days), 7)
        self.assertEqual(days, sorted(days))
        for d in self.get()["next_days"]:
            start = local_to_utc(datetime.fromisoformat(d["date"]).replace(hour=d["hour"]), TZ)
            self.assertGreater(start, fakedata.NOW)

    def test_long_calendar_entries_are_named_once(self):
        save_snapshot(self.conn)
        today = fakedata.NOW.date()
        for title, length in (("Long run-up", 20), ("One day", 0)):
            self.conn.execute("INSERT INTO events(kind,title,start_date,end_date,game,source,updated_at) VALUES('shopping',?,?,?,'all','rules','x')",
                              (title, (today - timedelta(days=1 if length else -2)).isoformat(),
                               (today + timedelta(days=length or 2)).isoformat()))
        got = self.get()
        self.assertEqual(got["on_now"], ["Long run-up"])
        self.assertEqual([e for d in got["next_days"] for e in d["events"]], ["One day"])

    def test_one_huge_own_order_is_capped(self):
        for i in range(8):
            sales = [(m, 1000) for m in range(5, 360, 30)]
            self.stream(i, date(2026, 10, 1) + timedelta(days=i * 3), 18, 6, sales + ([(355, 500000)] if i == 0 else []))
        streams = plan.load_streams(self.conn, fakedata.NOW, TZ)
        self.assertEqual(max(v for s in streams for v in s["cents"].values()) < 10000, True)

    def test_streams_with_unknown_order_times_are_left_out_but_real_zeros_stay(self):
        self.stream(1, date(2026, 10, 1), 18, 3, [])
        self.stream(2, date(2026, 10, 2), 18, 3, [])
        self.conn.execute("UPDATE shows SET sales_cents=5000, orders_count=2 WHERE show_id='s2'")
        self.assertEqual([s["show"]["show_id"] for s in plan.load_streams(self.conn, fakedata.NOW, TZ)], ["s1"])


class FieldNames(unittest.TestCase):
    def test_the_token_filter_does_not_eat_a_field_name(self):
        """The server blanks anything shaped like a Whatnot token (wn_ and 10 letters): a field called
        own_per_hour_cents vanished from the page that way."""
        from wna import server
        from wna.analysis import market
        conn, folder = fakedata.build()
        try:
            for got in (plan.plan(conn, fakedata.NOW), seasons.seasons(conn, fakedata.NOW), market.market(conn, fakedata.NOW)):
                text = json.dumps(got)
                self.assertEqual(server.scrub(text), text)
        finally:
            fakedata.close(conn, folder)


if __name__ == "__main__":
    unittest.main()
