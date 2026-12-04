"""NewsBot reader tests. A small fixture database is built in a temp folder (WNA_NEWSBOT_DB points at it);
the live NewsBot database is never opened."""
import hashlib
import os
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from wna import db
from wna.collect import newsbot

FIX = Path(__file__).resolve().parent / "fixtures" / "newsbot" / "newsbot_fixture.sql"
NOW = datetime(2026, 12, 3, 21, 0, 0, tzinfo=timezone.utc)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wna-test-")
        self._old = {k: os.environ.get(k) for k in ("WNA_DATA", "WNA_NEWSBOT_DB")}
        os.environ["WNA_DATA"] = os.path.join(self.tmp, "data")
        self.nb_path = Path(self.tmp) / "newsbot.db"
        os.environ["WNA_NEWSBOT_DB"] = str(self.nb_path)
        self.conn = db.connect()

    def tearDown(self):
        self.conn.close()
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, extra_sql=""):
        if self.nb_path.exists():
            self.nb_path.unlink()
        nb = sqlite3.connect(str(self.nb_path))
        nb.executescript(FIX.read_text(encoding="utf-8") + extra_sql)
        nb.commit()
        nb.close()

    def events(self, where="1=1"):
        return self.conn.execute("SELECT * FROM events WHERE source='newsbot' AND %s ORDER BY start_date, title" % where).fetchall()

    def last_run(self):
        return self.conn.execute("SELECT * FROM runs WHERE source='newsbot' ORDER BY id DESC LIMIT 1").fetchone()


class GoodDatabase(Base):
    def test_copies_releases_banlist_and_tournaments(self):
        self.build()
        out = newsbot.sync(self.conn, now=NOW)
        self.assertTrue(out["ok"], out)
        rel = {e["title"]: e for e in self.events("kind='release'")}
        # 8 dated sets since 2023-01-01; the 2002 set, the undated one and the bad date are left out
        self.assertEqual(len(rel), 8)
        self.assertNotIn("Legend of Blue Eyes White Dragon", rel)
        self.assertNotIn("Sample Set Without A Date", rel)
        self.assertNotIn("Sample Set With A Bad Date", rel)
        self.assertEqual(rel["Glorious Victors"]["start_date"], "2026-12-04")
        self.assertEqual(rel["Glorious Victors"]["game"], "yugioh")
        self.assertEqual(rel["Glorious Victors"]["source_ref"], "GLVI")
        self.assertEqual(rel["Glorious Victors"]["created_by"], "auto")
        weights = {t: e["weight"] for t, e in rel.items()}
        self.assertEqual(weights["Glorious Victors"], 1.0)                                   # core
        self.assertEqual(weights["Structure Deck: HERO Force (All-Foil Edition)"], 0.6)      # deck
        self.assertEqual(weights["Magnificent Maestros"], 0.6)                               # special
        self.assertEqual(weights["Sample Mega Tin 2026"], 0.6)                               # tin
        self.assertEqual(weights["Ultimate Tournament Pack 2"], 0.3)                         # other
        self.assertEqual(weights["Sample Reprint Collection"], 0.3)                          # reprint
        self.assertEqual(weights["Sample Set With A New Kind"], 0.3)                         # a kind we do not know
        ban = self.events("kind='banlist'")
        self.assertEqual([(b["start_date"], b["weight"]) for b in ban], [("2026-10-19", 1.0)])
        t = {e["title"]: (e["kind"], e["weight"], e["start_date"]) for e in self.events("kind IN ('ycs','regional','tournament')")}
        self.assertEqual(t, {
            "Sample YCS Dallas": ("ycs", 1.0, "2026-11-07"),
            "Sample YCS Bogota": ("ycs", 0.3, "2026-11-28"),
            "Sample Regional Houston": ("regional", 1.0, "2026-11-14"),
            "Sample Regional Lyon": ("regional", 0.3, "2026-11-15"),
            "Sample Nationals": ("tournament", 1.0, "2026-10-17"),
            "Sample OCG Event": ("tournament", 0.3, "2026-10-25"),
        })
        self.assertEqual((out["releases"], out["banlist"], out["tournaments"], out["skipped"]), (8, 1, 6, 3))
        self.assertEqual(out["rows"], 15)
        run = self.last_run()
        self.assertEqual((run["ok"], run["rows"]), (1, 15))

    def test_second_run_changes_nothing(self):
        self.build()
        newsbot.sync(self.conn, now=NOW)
        n = len(self.events())
        out = newsbot.sync(self.conn, now=NOW)
        self.assertTrue(out["ok"])
        self.assertEqual(out["rows"], 0)
        self.assertEqual(len(self.events()), n)

    def test_newsbot_file_is_never_changed(self):
        self.build()
        before = hashlib.sha256(self.nb_path.read_bytes()).hexdigest()
        newsbot.sync(self.conn, now=NOW)
        self.assertEqual(hashlib.sha256(self.nb_path.read_bytes()).hexdigest(), before)
        nb = db.connect_newsbot_ro()
        with self.assertRaises(sqlite3.OperationalError):
            nb.execute("INSERT INTO meta VALUES ('x', 'y')")
        nb.close()

    def test_moved_release_date_and_new_banlist(self):
        self.build()
        newsbot.sync(self.conn, now=NOW)
        # NewsBot now says Immortal Phoenix moved a week, and a new banlist took effect
        self.build("UPDATE sets SET tcg_date='2027-02-05' WHERE set_prefix='IMPH';"
                   "UPDATE meta SET value='2027-01-11' WHERE key='konami_tcg_banlist_date';")
        out = newsbot.sync(self.conn, now=NOW)
        self.assertTrue(out["ok"])
        dates = [e["start_date"] for e in self.events("title='Immortal Phoenix'")]
        self.assertEqual(dates, ["2027-02-05"])                       # the old future date is gone
        self.assertEqual([b["start_date"] for b in self.events("kind='banlist'")], ["2026-10-19", "2027-01-11"])  # history kept
        # past releases are never removed, even if NewsBot drops them
        self.build("DELETE FROM sets WHERE set_prefix='MAMS';")
        newsbot.sync(self.conn, now=NOW)
        self.assertEqual(len(self.events("title='Magnificent Maestros'")), 1)

    def test_owner_events_are_left_alone(self):
        self.build()
        with self.conn:
            self.conn.execute("INSERT INTO events(kind,title,start_date,game,source,created_by,updated_at) "
                              "VALUES('release','My own note','2027-06-01','yugioh','owner','owner','2026-12-03T00:00:00Z')")
        newsbot.sync(self.conn, now=NOW)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events WHERE source='owner'").fetchone()[0], 1)

    def test_year_window_uses_the_local_date(self):
        self.build("INSERT INTO sets VALUES ('Sample Early 2023 Set', 'SE23', '2023-01-20', 10, 'core', NULL, '');"
                   "INSERT INTO sets VALUES ('Sample Early 2024 Set', 'SE24', '2024-01-20', 10, 'core', NULL, '');")
        # 2027-01-01 03:00 UTC is still 2026-12-31 in US Central time: the window starts at 2023
        newsbot.sync(self.conn, now=datetime(2027, 1, 1, 3, 0, tzinfo=timezone.utc))
        self.assertEqual(len(self.events("title='Sample Early 2023 Set'")), 1)
        with self.conn:
            self.conn.execute("DELETE FROM events")
        # 07:00 UTC is 01:00 on January 1 in US Central time: the window starts at 2024
        newsbot.sync(self.conn, now=datetime(2027, 1, 1, 7, 0, tzinfo=timezone.utc))
        self.assertEqual(len(self.events("title='Sample Early 2023 Set'")), 0)
        self.assertEqual(len(self.events("title='Sample Early 2024 Set'")), 1)


class BadDatabase(Base):
    def seed(self):
        self.build()
        newsbot.sync(self.conn, now=NOW)
        return len(self.events())

    def check_failed_and_kept(self, n, word):
        out = newsbot.sync(self.conn, now=NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(out["rows"], 0)
        self.assertIn(word, out["message"])
        self.assertEqual(len(self.events()), n)                 # nothing lost
        run = self.last_run()
        self.assertEqual(run["ok"], 0)
        self.assertEqual(run["error"], out["message"])

    def test_missing_database(self):
        n = self.seed()
        self.nb_path.unlink()
        self.check_failed_and_kept(n, "not found")

    def test_never_run_and_missing(self):
        out = newsbot.sync(self.conn, now=NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(len(self.events()), 0)

    def test_file_that_is_not_a_database(self):
        n = self.seed()
        self.nb_path.write_bytes(b"this is not a database at all" * 50)
        self.check_failed_and_kept(n, "not found or is busy")

    def test_sets_table_missing(self):
        n = self.seed()
        self.build("DROP TABLE sets;")
        self.check_failed_and_kept(n, "no 'sets' table")

    def test_column_renamed(self):
        n = self.seed()
        self.build("ALTER TABLE sets RENAME COLUMN tcg_date TO release_date;")
        self.check_failed_and_kept(n, "tcg_date")

    def test_events_table_changed(self):
        n = self.seed()
        self.build("ALTER TABLE events RENAME COLUMN region TO area;")
        self.check_failed_and_kept(n, "region")

    def test_empty_sets_table(self):
        n = self.seed()
        self.build("DELETE FROM sets;")
        self.check_failed_and_kept(n, "empty")

    def test_no_banlist_key_is_not_a_failure(self):
        self.build("DELETE FROM meta WHERE key='konami_tcg_banlist_date';")
        out = newsbot.sync(self.conn, now=NOW)
        self.assertTrue(out["ok"])
        self.assertEqual(out["banlist"], 0)
        self.assertEqual(len(self.events("kind='banlist'")), 0)
        self.assertIn("no banlist date", out["message"])

    def test_extra_columns_and_missing_optional_ones_are_fine(self):
        # additive change in NewsBot (a new column) and no set_prefix / id columns
        self.build("ALTER TABLE sets ADD COLUMN new_thing TEXT; ALTER TABLE sets DROP COLUMN set_prefix;")
        out = newsbot.sync(self.conn, now=NOW)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["releases"], 8)
        self.assertIsNone(self.events("title='Glorious Victors'")[0]["source_ref"])


if __name__ == "__main__":
    unittest.main()
