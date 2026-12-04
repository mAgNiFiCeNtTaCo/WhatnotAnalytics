"""Tests for wna/notes.py: the owner's hand notes on the category."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wna import db, notes  # noqa: E402

NOW = datetime(2026, 12, 3, 21, 0, tzinfo=timezone.utc)


class NotesCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wna_notes_")
        self.old = os.environ.get("WNA_DATA")
        os.environ["WNA_DATA"] = self.tmp
        self.conn = db.connect()

    def tearDown(self):
        self.conn.close()
        if self.old is None:
            os.environ.pop("WNA_DATA", None)
        else:
            os.environ["WNA_DATA"] = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_and_list(self):
        a = notes.add_note(self.conn, "2026-12-03T01:15:00Z", "yugioh", 31, 420, "  Friday night  ", now=NOW)
        b = notes.add_note(self.conn, "2026-12-03T02:00:00+00:00", "pokemon", 250, None, None, now=NOW)
        got = notes.list_notes(self.conn, now=NOW)
        self.assertEqual([n["id"] for n in got], [b, a], "newest first")
        first = got[1]
        self.assertEqual(first["noted_at"], "2026-12-03T01:15:00Z")
        self.assertEqual(first["noted_local"], "Wed 2026-12-02 19:15")       # Central standard time
        self.assertEqual((first["live_shows"], first["top_viewers"], first["note"]), (31, 420, "Friday night"))
        self.assertEqual(first["game_label"], "Yu-Gi-Oh")
        self.assertIsNone(got[0]["top_viewers"])
        self.assertIsNone(got[0]["note"])

    def test_local_time_follows_the_setting_and_daylight_saving(self):
        notes.add_note(self.conn, "2026-07-04T01:15:00Z", "yugioh", 5, None, None, now=NOW)
        self.assertEqual(notes.list_notes(self.conn, days=400, now=NOW)[0]["noted_local"], "Fri 2026-07-03 20:15")
        db.set_setting(self.conn, "timezone", "America/Los_Angeles")
        self.assertEqual(notes.list_notes(self.conn, days=400, now=NOW)[0]["noted_local"], "Fri 2026-07-03 18:15")

    def test_time_defaults_to_now(self):
        i = notes.add_note(self.conn, None, "yugioh", 3, None, None, now=NOW)
        row = self.conn.execute("SELECT noted_at, created_at FROM category_notes WHERE id=?", (i,)).fetchone()
        self.assertEqual(tuple(row), ("2026-12-03T21:00:00Z", "2026-12-03T21:00:00Z"))
        j = notes.add_note(self.conn, "", None, 4, None, None, now=NOW)
        self.assertEqual(self.conn.execute("SELECT game FROM category_notes WHERE id=?", (j,)).fetchone()[0], "yugioh")

    def test_not_counted_is_stored_as_no_data_and_zero_as_zero(self):
        i = notes.add_note(self.conn, None, "yugioh", None, 300, None, now=NOW)
        j = notes.add_note(self.conn, None, "yugioh", 0, 0, None, now=NOW)
        rows = {r["id"]: r for r in self.conn.execute("SELECT * FROM category_notes")}
        self.assertIsNone(rows[i]["live_shows"])
        self.assertEqual((rows[j]["live_shows"], rows[j]["top_viewers"]), (0, 0))

    def test_edges_of_the_allowed_range(self):
        notes.add_note(self.conn, None, "yugioh", 100000, 100000, "x" * 500, now=NOW)
        notes.add_note(self.conn, NOW + timedelta(minutes=9), "sports", 1, None, None, now=NOW)
        self.assertEqual(len(notes.list_notes(self.conn, now=NOW + timedelta(minutes=10))), 2)

    def test_bad_values_are_refused_and_nothing_is_stored(self):
        bad = [
            dict(live_shows=-1), dict(live_shows=100001), dict(live_shows="12"), dict(live_shows=3.0),
            dict(live_shows=True), dict(top_viewers=-1), dict(top_viewers=100001), dict(top_viewers=[3]),
            dict(live_shows=1, game="magic"), dict(live_shows=1, game=5), dict(live_shows=1, note=5),
            dict(live_shows=1, note="x" * 501), dict(), dict(note="   "),
            dict(live_shows=1, noted_at="yesterday"), dict(live_shows=1, noted_at=12345),
            dict(live_shows=1, noted_at="2026-12-04T21:00:00Z"), dict(live_shows=1, noted_at="2019-12-31T23:59:59Z"),
            dict(live_shows=1, noted_at=datetime(2026, 12, 1, 1, 0)), dict(live_shows=1, noted_at="x" * 41),
        ]
        for kw in bad:
            with self.assertRaises(notes.NoteError, msg=kw) as ctx:
                notes.add_note(self.conn, now=NOW, **kw)
            self.assertTrue(str(ctx.exception))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM category_notes").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 0)

    def test_list_window(self):
        notes.add_note(self.conn, "2026-09-01T00:00:00Z", "yugioh", 9, None, None, now=NOW)
        notes.add_note(self.conn, "2026-11-30T00:00:00Z", "yugioh", 8, None, None, now=NOW)
        self.assertEqual([n["live_shows"] for n in notes.list_notes(self.conn, now=NOW)], [8])
        self.assertEqual(len(notes.list_notes(self.conn, days=365, now=NOW)), 2)
        self.assertEqual(notes.list_notes(self.conn, days=1, now=NOW), [])

    def test_delete(self):
        i = notes.add_note(self.conn, None, "yugioh", 3, None, None, now=NOW)
        self.assertTrue(notes.delete_note(self.conn, i))
        self.assertFalse(notes.delete_note(self.conn, i))
        self.assertFalse(notes.delete_note(self.conn, 9999))
        for bad in (0, -1, "1", None, True, 1.0):
            with self.assertRaises(notes.NoteError, msg=bad):
                notes.delete_note(self.conn, bad)

    def test_adding_a_note_marks_the_notes_source_as_updated(self):
        self.assertIsNone(db.last_updated(self.conn, "notes"))
        notes.add_note(self.conn, None, "yugioh", 3, None, None, now=NOW)
        self.assertIsNotNone(db.last_updated(self.conn, "notes"))
        st = [s for s in db.source_status(self.conn) if s["source"] == "notes"][0]
        self.assertFalse(st["never_run"])
        self.assertFalse(st["stale"], "notes have no schedule, so they are never called stale")

    def test_empty_database(self):
        self.assertEqual(notes.list_notes(self.conn, now=NOW), [])


if __name__ == "__main__":
    unittest.main()
