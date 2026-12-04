"""Calendar rule tests. Holiday dates are checked against the table on
https://www.opm.gov/policy-data-oversight/pay-leave/federal-holidays/ (read 2026-12-03)."""
import os
import shutil
import tempfile
import unittest
from datetime import date, datetime, timezone

from wna import db
from wna.collect import calendar as cal

NOW = datetime(2026, 12, 3, 21, 0, 0, tzinfo=timezone.utc)

# The day off OPM lists for each holiday (month, day), in this order:
ORDER = ["New Year's Day", "Birthday of Martin Luther King, Jr.", "Washington's Birthday", "Memorial Day",
         "Juneteenth National Independence Day", "Independence Day", "Labor Day", "Columbus Day", "Veterans Day",
         "Thanksgiving Day", "Christmas Day"]
OPM = {
    2024: [(1, 1), (1, 15), (2, 19), (5, 27), (6, 19), (7, 4), (9, 2), (10, 14), (11, 11), (11, 28), (12, 25)],
    2025: [(1, 1), (1, 20), (2, 17), (5, 26), (6, 19), (7, 4), (9, 1), (10, 13), (11, 11), (11, 27), (12, 25)],
    2026: [(1, 1), (1, 19), (2, 16), (5, 25), (6, 19), (7, 3), (9, 7), (10, 12), (11, 11), (11, 26), (12, 25)],
    2027: [(1, 1), (1, 18), (2, 15), (5, 31), (6, 18), (7, 5), (9, 6), (10, 11), (11, 11), (11, 25), (12, 24)],
}


class Rules(unittest.TestCase):
    def test_days_off_match_opm(self):
        for year, listed in OPM.items():
            real = dict((name, d) for d, name in cal.federal_holidays(year))
            self.assertEqual(len(real), 11)
            for name, (m, d) in zip(ORDER, listed):
                self.assertEqual(cal.observed(real[name]), date(year, m, d), "%s %d" % (name, year))
        # years with five Thursdays in November: Thanksgiving is the FOURTH, not the last (OPM: 2023-11-23, 2029-11-22)
        self.assertEqual(cal.thanksgiving(2023), date(2023, 11, 23))
        self.assertEqual(cal.thanksgiving(2029), date(2029, 11, 22))
        # OPM lists New Year's Day 2028 as Friday, December 31 (2027): January 1, 2028 is a Saturday
        self.assertEqual(cal.observed(date(2028, 1, 1)), date(2027, 12, 31))

    def test_real_dates_not_observed_days(self):
        real = dict((name, d) for d, name in cal.federal_holidays(2026))
        self.assertEqual(real["Independence Day"], date(2026, 7, 4))          # a Saturday; the day off is July 3
        real = dict((name, d) for d, name in cal.federal_holidays(2027))
        self.assertEqual(real["Juneteenth National Independence Day"], date(2027, 6, 19))
        self.assertEqual(real["Independence Day"], date(2027, 7, 4))
        self.assertEqual(real["Christmas Day"], date(2027, 12, 25))
        self.assertEqual(len(cal.federal_holidays(2020)), 10)                 # Juneteenth started in 2021

    def events(self, first, last):
        out = {}
        for e in cal.rule_events(first, last):
            out.setdefault((e["kind"], e["title"]), []).append(e)
        return out

    def test_shopping_days(self):
        ev = self.events(2024, 2027)
        self.assertEqual([e["start_date"] for e in ev[("shopping", "Black Friday")]],
                         ["2024-11-29", "2025-11-28", "2026-11-27", "2027-11-26"])
        self.assertEqual([e["start_date"] for e in ev[("shopping", "Cyber Monday")]],
                         ["2024-12-02", "2025-12-01", "2026-11-30", "2027-11-29"])
        run = ev[("shopping", "Christmas shopping run-up")][2]
        self.assertEqual((run["start_date"], run["end_date"]), ("2026-12-01", "2026-12-24"))
        after = ev[("shopping", "After-Christmas week (gift money)")][2]
        self.assertEqual((after["start_date"], after["end_date"]), ("2026-12-26", "2026-12-31"))
        tax = ev[("tax_season", "Tax refund season")][3]
        self.assertEqual((tax["start_date"], tax["end_date"]), ("2027-02-15", "2027-04-15"))

    def test_paydays_move_to_the_working_day_before(self):
        ev = self.events(2026, 2027)
        first = [e["start_date"] for e in ev[("payday", "Payday (1st of the month)")]]
        fifteenth = [e["start_date"] for e in ev[("payday", "Payday (15th of the month)")]]
        self.assertIn("2026-07-01", first)             # a Wednesday: stays
        self.assertIn("2026-01-30", first)             # February 1, 2026 is a Sunday -> Friday January 30
        self.assertIn("2026-10-30", first)             # November 1, 2026 is a Sunday -> Friday October 30
        self.assertNotIn("2026-11-01", first)
        self.assertIn("2026-12-31", first)             # January 1, 2027 is a holiday -> Thursday December 31
        self.assertNotIn("2027-01-01", first)
        self.assertIn("2027-12-30", first)             # January 1, 2028 is a Saturday, its day off is Friday Dec 31 -> Thursday
        self.assertIn("2026-08-14", fifteenth)         # August 15, 2026 is a Saturday
        self.assertIn("2027-01-15", fifteenth)
        self.assertEqual(len(fifteenth), 24)
        self.assertEqual(len(set(first)), len(first))
        for d in first + fifteenth:
            self.assertLess(date.fromisoformat(d).weekday(), 5, d)

    def test_january_first_2028_payday(self):
        # January 1, 2028 is a Saturday and its day off is Friday December 31, 2027: pay moves to Thursday the 30th
        self.assertEqual(cal.working_day_on_or_before(date(2028, 1, 1)), date(2027, 12, 30))
        self.assertEqual(cal.working_day_on_or_before(date(2026, 7, 4)), date(2026, 7, 2))    # Sat; Fri July 3 is the day off
        self.assertEqual(cal.working_day_on_or_before(date(2026, 12, 3)), date(2026, 12, 3))

    def test_fridays_and_social_security(self):
        ev = self.events(2026, 2026)
        fridays = ev[("payday", "Friday payday")]
        self.assertEqual(len(fridays), 52)
        self.assertTrue(all(date.fromisoformat(e["start_date"]).weekday() == 4 and e["weight"] == 0.3 for e in fridays))
        ss = [e["start_date"] for kind_title, lst in ev.items() if kind_title[0] == "social_security" for e in lst]
        self.assertEqual(len(ss), 36)
        self.assertEqual(sorted(d for d in ss if d.startswith("2026-12")), ["2026-12-09", "2026-12-16", "2026-12-23"])
        self.assertEqual(sorted(d for d in ss if d.startswith("2026-11")), ["2026-11-10", "2026-11-18", "2026-11-25"])  # Veterans Day is Wed the 11th
        self.assertTrue(all(e["weight"] == 0.2 for k, lst in ev.items() if k[0] == "social_security" for e in lst))
        # Christmas 2024 fell on the fourth Wednesday: paid the day before
        ev24 = self.events(2024, 2024)
        self.assertEqual(ev24[("social_security", "Social Security payment (fourth Wednesday)")][-1]["start_date"], "2024-12-24")

    def test_promo_days_and_clock_changes(self):
        ev = self.events(2026, 2026)
        promo = [e for k, lst in ev.items() if k[0] == "promo" for e in lst]
        self.assertEqual([(p["start_date"], p["end_date"]) for p in promo], [("2026-11-27", "2026-11-30")])
        self.assertEqual(self.events(2025, 2025).get(("promo", promo[0]["title"])), None)
        # the weeks where the clocks change (2026-03-08 and 2026-11-01) lose or gain no Friday, payday or holiday
        fr = [e["start_date"] for e in ev[("payday", "Friday payday")]]
        for d in ("2026-03-06", "2026-03-13", "2026-10-30", "2026-11-06"):
            self.assertIn(d, fr)
        self.assertEqual(len(fr), len(set(fr)))

    def test_no_duplicates(self):
        seen = set()
        for e in cal.rule_events(2023, 2027):
            key = (e["kind"], e["title"], e["start_date"])
            self.assertNotIn(key, seen)
            seen.add(key)
            self.assertIn(e["kind"], cal.EVENT_KINDS)
            self.assertEqual(e["source"], "rules")


class Sync(unittest.TestCase):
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

    def one(self, sql, *a):
        return self.conn.execute(sql, a).fetchone()[0]

    def add_group(self, gid, cat, name, pub):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO tcg_groups VALUES(?,?,?,?,?,?)", (gid, cat, name, "X", pub, "2026-12-03T00:00:00Z"))

    def test_sync_writes_events_once(self):
        out = cal.sync(self.conn, now=NOW)
        self.assertTrue(out["ok"])
        self.assertEqual((out["first_year"], out["last_year"]), (2023, 2027))
        n = self.one("SELECT COUNT(*) FROM events")
        self.assertEqual(n, out["rule_events"])
        self.assertEqual(out["rows"], n)
        self.assertEqual(self.one("SELECT start_date FROM events WHERE title='Independence Day' AND start_date LIKE '2026%'"), "2026-07-04")
        self.assertEqual(self.one("SELECT COUNT(*) FROM events WHERE kind='holiday'"), 55)
        self.assertEqual(self.one("SELECT COUNT(*) FROM events WHERE created_by<>'auto' OR source<>'rules' OR game<>'all'"), 0)
        self.assertIn("appear after the first price update", out["message"])
        out = cal.sync(self.conn, now=NOW)
        self.assertEqual(out["rows"], 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM events"), n)
        run = self.conn.execute("SELECT ok, rows FROM runs WHERE source='calendar' ORDER BY id DESC").fetchone()
        self.assertEqual((run[0], run[1]), (1, 0))

    def test_year_window_follows_the_owners_clock(self):
        # 2027-01-01 05:30 UTC: still December 31, 2026 in US Central time (UTC-6), already January 1 in New York (UTC-5)
        moment = datetime(2027, 1, 1, 5, 30, tzinfo=timezone.utc)
        self.assertEqual(cal.sync(self.conn, now=moment)["last_year"], 2027)
        db.set_setting(self.conn, "timezone", "America/New_York")
        self.assertEqual(cal.sync(self.conn, now=moment)["last_year"], 2028)
        # summer time: 2026-07-01 04:30 UTC is still June 30 in US Central time (UTC-5 then); the year is the same either way
        db.set_setting(self.conn, "timezone", "America/Chicago")
        self.assertEqual(cal.sync(self.conn, now=datetime(2026, 7, 1, 4, 30, tzinfo=timezone.utc))["first_year"], 2023)

    def test_card_game_releases(self):
        self.add_group(24831, 3, "ME06: Delta Reign", "2026-11-06")
        self.add_group(24938, 3, "McDonald's Promos 2026", "2026-11-06")
        self.add_group(24820, 68, "EB05: Extra Booster One Piece Heroines Edition Vol. 2", "2026-10-30")
        self.add_group(24708, 68, "SD01: Set Sail Deck Set", "2026-09-18")
        self.add_group(24808, 2, "Magnificent Maestros", "2026-11-13")          # Yu-Gi-Oh comes from NewsBot, not here
        self.add_group(604, 3, "Base Set", "1999-01-09")                        # outside the window
        self.add_group(99999, 3, "Sample Undated Set", None)
        out = cal.sync(self.conn, now=NOW)
        self.assertEqual(out["release_events"], 4)
        rows = {r["title"]: r for r in self.conn.execute("SELECT * FROM events WHERE source='tcgcsv'")}
        self.assertEqual(set(rows), {"Pokemon: ME06: Delta Reign", "Pokemon: McDonald's Promos 2026",
                                     "One Piece: EB05: Extra Booster One Piece Heroines Edition Vol. 2",
                                     "One Piece: SD01: Set Sail Deck Set"})
        r = rows["Pokemon: ME06: Delta Reign"]
        self.assertEqual((r["kind"], r["game"], r["start_date"], r["weight"], r["source_ref"]),
                         ("release", "pokemon", "2026-11-06", 1.0, "24831"))
        self.assertEqual(rows["Pokemon: McDonald's Promos 2026"]["weight"], 0.3)
        self.assertEqual(rows["One Piece: SD01: Set Sail Deck Set"]["weight"], 0.6)
        self.assertEqual(rows["One Piece: SD01: Set Sail Deck Set"]["game"], "onepiece")
        # the release date moves: one event, on the new day
        self.add_group(24831, 3, "ME06: Delta Reign", "2026-11-13")
        cal.sync(self.conn, now=NOW)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT start_date FROM events WHERE title='Pokemon: ME06: Delta Reign'")],
                         ["2026-11-13"])


class OwnerEvents(Sync):
    def test_add_and_delete(self):
        eid = cal.add_owner_event(self.conn, "banlist", "  January banlist ", "2027-01-11")
        row = self.conn.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
        self.assertEqual((row["kind"], row["title"], row["start_date"], row["end_date"], row["game"], row["source"], row["created_by"]),
                         ("banlist", "January banlist", "2027-01-11", None, "yugioh", "owner", "owner"))
        # typed twice: stored once
        self.assertEqual(cal.add_owner_event(self.conn, "banlist", "January banlist", "2027-01-11"), eid)
        self.assertEqual(self.one("SELECT COUNT(*) FROM events"), 1)
        eid2 = cal.add_owner_event(self.conn, "ycs", "YCS Sample City", "2027-03-06", "2027-03-07", game="yugioh")
        self.assertEqual(self.one("SELECT end_date FROM events WHERE id=?", eid2), "2027-03-07")
        self.assertTrue(cal.delete_owner_event(self.conn, eid))
        self.assertFalse(cal.delete_owner_event(self.conn, eid))
        self.assertFalse(cal.delete_owner_event(self.conn, "abc"))
        self.assertEqual(self.one("SELECT COUNT(*) FROM events"), 1)

    def test_validation(self):
        bad = [
            ("party", "X", "2027-01-11", None, "yugioh"),
            ("banlist", "   ", "2027-01-11", None, "yugioh"),
            ("banlist", "X" * 201, "2027-01-11", None, "yugioh"),
            ("banlist", "X", "11/01/2027", None, "yugioh"),
            ("banlist", "X", "2027-02-30", None, "yugioh"),
            ("banlist", "X", "2027-01-11", "2027-01-10", "yugioh"),
            ("banlist", "X", "2027-01-11", "soon", "yugioh"),
            ("banlist", "X", "2027-01-11", None, "magic"),
        ]
        for args in bad:
            with self.assertRaises(ValueError, msg=args):
                cal.add_owner_event(self.conn, *args)
        self.assertEqual(self.one("SELECT COUNT(*) FROM events"), 0)

    def test_automatic_events_cannot_be_deleted_and_sync_keeps_owner_events(self):
        cal.sync(self.conn, now=NOW)
        auto_id = self.one("SELECT id FROM events WHERE title='Black Friday' AND start_date='2026-11-27'")
        self.assertFalse(cal.delete_owner_event(self.conn, auto_id))
        self.assertEqual(self.one("SELECT COUNT(*) FROM events WHERE id=?", auto_id), 1)
        # the owner may add an event with the same name as a rule event; both stay through a sync
        eid = cal.add_owner_event(self.conn, "shopping", "Black Friday", "2026-11-27", game="all")
        cal.sync(self.conn, now=NOW)
        self.assertEqual(self.one("SELECT COUNT(*) FROM events WHERE id=?", eid), 1)
        self.assertEqual(self.one("SELECT COUNT(*) FROM events WHERE title='Black Friday' AND start_date='2026-11-27'"), 2)


if __name__ == "__main__":
    unittest.main()
