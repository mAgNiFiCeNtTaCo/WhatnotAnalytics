"""Google Trends importer tests. Fixture files are hand-made in the export layouts; the numbers are made up."""
import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from wna import db, paths
from wna.importers import trends_csv as tc

FIX = Path(__file__).resolve().parent / "fixtures" / "trends"
RESULT_KEYS = {"kind", "kind_label", "rows_total", "rows_new", "rows_dup", "rows_bad", "problems", "sample",
               "date_from", "date_to", "message"}


def data(name):
    return (FIX / name).read_bytes()


class Detect(unittest.TestCase):
    def test_trends_files(self):
        for name in ("old_weekly_5terms.csv", "old_monthly.csv", "new_time_daily_bom.csv",
                     "new_time_weekly_utf16.csv", "bad_rows.csv", "hourly.csv", "header_only.csv"):
            self.assertEqual(tc.detect(name, data(name)), "google_trends", name)

    def test_other_files(self):
        self.assertIsNone(tc.detect("orders.csv", data("not_trends_orders.csv")))
        self.assertIsNone(tc.detect("x.csv", data("not_trends_time_column.csv")))
        self.assertIsNone(tc.detect("x.csv", b""))
        self.assertIsNone(tc.detect("x.csv", b"\x00\x01\x02\xff\xfe\x00binary"))
        self.assertIsNone(tc.detect("x.csv", b"Week\n2026-01-04\n"))
        self.assertIsNone(tc.detect("x.csv", b"hello\nworld\n"))

    def test_term_to_game(self):
        cases = {
            "Yu-Gi-Oh! Trading Card Game": "yugioh", "yugioh": "yugioh", "Yu Gi Oh cards": "yugioh", "YuGiOh": "yugioh",
            "Pokémon Trading Card Game": "pokemon", "pokemon cards": "pokemon", "POKEMON": "pokemon",
            "One Piece Card Game": "onepiece", "onepiece tcg": "onepiece",
            "sports cards": "sports", "Sports Card": "sports", "baseball cards": "sports",
            "Whatnot": "whatnot", "whatnot app": "whatnot",
            "Magic: The Gathering": "other", "": "other",
        }
        for term, game in cases.items():
            self.assertEqual(tc.term_game(term), game, term)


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

    def one(self, sql, *a):
        return self.conn.execute(sql, a).fetchone()[0]


class Preview(Base):
    def test_monthly_file_with_a_squashed_yugioh_line_is_warned_about(self):
        # Shape of the owner's first real download (2026-12-04), values made up: "Past 5 years" now gives
        # monthly points, and Whatnot in the same chart pushes Yu-Gi-Oh to 0 every month.
        lines = ['"Time","Yu-Gi-Oh! Trading Card Game","Whatnot"']
        for i in range(24):
            lines.append('"%d-%02d-01",0,%d' % (2025 + i // 12, i % 12 + 1, 60 + i))
        out = tc.preview(self.conn, "time_series_US.csv", "\n".join(lines).encode())
        self.assertEqual(out["rows_new"], 24)                       # still importable
        self.assertIn("monthly points", out["message"])
        self.assertIn("Past 12 months", out["message"])
        self.assertIn("Yu-Gi-Oh! Trading Card Game is 0 or below 1 in 24 of 24 points", out["message"])

    def test_a_normal_weekly_file_has_no_warning(self):
        out = tc.preview(self.conn, "multiTimeline.csv", data("old_weekly_5terms.csv"))
        self.assertNotIn("Warning", out["message"])

    def test_old_weekly_layout(self):
        out = tc.preview(self.conn, "multiTimeline.csv", data("old_weekly_5terms.csv"))
        self.assertEqual(set(out), RESULT_KEYS)
        self.assertEqual((out["kind"], out["rows_total"], out["rows_new"], out["rows_dup"], out["rows_bad"]),
                         ("google_trends", 8, 8, 0, 0))
        self.assertEqual((out["date_from"], out["date_to"]), ("2026-10-04", "2026-11-22"))
        self.assertEqual(out["problems"], [])
        self.assertEqual(len(out["sample"]), 10)
        self.assertEqual(out["sample"][0], {"term": "Yu-Gi-Oh! Trading Card Game", "game": "yugioh",
                                            "period_start": "2026-10-04", "period": "week", "value": 12.0,
                                            "below_one": 0, "region": "United States"})
        self.assertEqual(out["sample"][1]["term"], "Pokémon Trading Card Game")
        self.assertEqual(out["sample"][1]["game"], "pokemon")
        self.assertIn("weekly", out["message"])
        # a preview writes nothing at all
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends"), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM imports"), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM runs"), 0)
        self.assertFalse((Path(self.tmp) / "raw").exists())

    def test_bad_rows_are_reported_not_stored(self):
        out = tc.preview(self.conn, "bad.csv", data("bad_rows.csv"))
        self.assertEqual((out["rows_total"], out["rows_new"], out["rows_dup"], out["rows_bad"]), (7, 4, 1, 2))
        self.assertEqual([p["row"] for p in out["problems"]], [5, 6, 7, 8, 9])
        self.assertIn("could not be read", out["problems"][0]["reason"])
        self.assertIn("abc", out["problems"][1]["reason"])
        self.assertIn("250", out["problems"][2]["reason"])
        self.assertIn("twice", out["problems"][4]["reason"])
        self.assertEqual(len(out["sample"]), 6)
        self.assertNotIn(250.0, [s["value"] for s in out["sample"]])
        self.assertNotIn(99.0, [s["value"] for s in out["sample"]])        # the repeated date keeps its first values

    def test_files_that_cannot_be_used(self):
        for name, word in (("hourly.csv", "hourly"), ("not_trends_orders.csv", "does not look like"),
                           ("not_trends_time_column.csv", "No usable rows")):
            out = tc.preview(self.conn, name, data(name))
            self.assertEqual(set(out), RESULT_KEYS)
            self.assertEqual(out["rows_new"], 0, name)
            self.assertIn(word, out["message"], name)
            done = tc.commit(self.conn, name, data(name))
            self.assertIsNone(done["import_id"])
        out = tc.preview(self.conn, "empty.csv", data("header_only.csv"))
        self.assertEqual((out["rows_total"], out["rows_new"], out["date_from"]), (0, 0, None))
        out = tc.preview(self.conn, "dup.csv", b"Week,yugioh: (United States),yugioh: (United States)\n2026-11-01,1,2\n")
        self.assertIn("two columns", out["message"])
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends") + self.one("SELECT COUNT(*) FROM imports"), 0)


class Commit(Base):
    def test_weekly_commit(self):
        raw = data("old_weekly_5terms.csv")
        out = tc.commit(self.conn, "multiTimeline.csv", raw)
        self.assertEqual(set(out), RESULT_KEYS | {"import_id"})
        iid = out["import_id"]
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends WHERE import_id=?", iid), 40)
        self.assertEqual(self.one("SELECT COUNT(DISTINCT term) FROM trends"), 5)
        games = dict(self.conn.execute("SELECT DISTINCT term, game FROM trends").fetchall())
        self.assertEqual(games, {"Yu-Gi-Oh! Trading Card Game": "yugioh", "Pokémon Trading Card Game": "pokemon",
                                 "One Piece Card Game": "onepiece", "sports cards": "sports", "Whatnot": "whatnot"})
        # '<1' is stored as 0.5 and flagged
        row = self.conn.execute("SELECT value, below_one FROM trends WHERE game='onepiece' AND period_start='2026-10-18'").fetchone()
        self.assertEqual((row[0], row[1]), (0.5, 1))
        row = self.conn.execute("SELECT value, below_one FROM trends WHERE game='sports' AND period_start='2026-11-01'").fetchone()
        self.assertEqual((row[0], row[1]), (0.5, 1))
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends WHERE below_one=1"), 2)
        self.assertEqual(self.one("SELECT value FROM trends WHERE game='whatnot' AND period_start='2026-11-22'"), 62.0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends WHERE period<>'week' OR region<>'United States'"), 0)
        imp = self.conn.execute("SELECT * FROM imports WHERE id=?", (iid,)).fetchone()
        sha = hashlib.sha256(raw).hexdigest()
        self.assertEqual((imp["kind"], imp["file_name"], imp["sha256"], imp["rows_new"], imp["rows_dup"], imp["rows_bad"]),
                         ("google_trends", "multiTimeline.csv", sha, 8, 0, 0))
        kept = paths.raw_dir("imports") / (sha + ".csv")
        self.assertEqual(kept.read_bytes(), raw)
        self.assertEqual(imp["raw_path"], str(kept))
        run = self.conn.execute("SELECT ok, rows FROM runs WHERE source='google_trends'").fetchone()
        self.assertEqual((run[0], run[1]), (1, 40))
        self.assertIsNotNone(db.last_updated(self.conn, "google_trends"))

    def test_same_file_twice_is_all_duplicates(self):
        raw = data("old_weekly_5terms.csv")
        tc.commit(self.conn, "multiTimeline.csv", raw)
        again = tc.preview(self.conn, "multiTimeline (1).csv", raw)          # the browser renames a second download
        self.assertEqual((again["rows_total"], again["rows_new"], again["rows_dup"]), (8, 0, 8))
        self.assertIn("already imported", again["message"])
        out = tc.commit(self.conn, "multiTimeline (1).csv", raw)
        self.assertIsNone(out["import_id"])
        self.assertEqual(self.one("SELECT COUNT(*) FROM imports"), 1)
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends"), 40)
        self.assertEqual(self.one("SELECT COUNT(*) FROM runs"), 1)

    def test_a_different_download_of_the_same_weeks_is_kept_apart(self):
        # each download is scaled to its own peak, so a second chart is a new import, not duplicates
        raw = data("old_weekly_5terms.csv")
        a = tc.commit(self.conn, "a.csv", raw)["import_id"]
        b = tc.commit(self.conn, "b.csv", raw.replace(b"2026-11-22,16,99,9,9,62", b"2026-11-22,20,100,9,9,70"))["import_id"]
        self.assertNotEqual(a, b)
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends"), 80)
        self.assertEqual(self.one("SELECT value FROM trends WHERE import_id=? AND game='whatnot' AND period_start='2026-11-22'", b), 70.0)

    def test_monthly_daily_and_other_encodings(self):
        out = tc.commit(self.conn, "m.csv", data("old_monthly.csv"))
        self.assertEqual((out["rows_new"], out["date_from"], out["date_to"]), (4, "2004-01-01", "2004-04-01"))
        rows = self.conn.execute("SELECT period, region, game, value, below_one FROM trends WHERE import_id=? ORDER BY period_start",
                                 (out["import_id"],)).fetchall()
        self.assertEqual([tuple(r) for r in rows], [("month", "Worldwide", "yugioh", 23.0, 0), ("month", "Worldwide", "yugioh", 25.0, 0),
                                                     ("month", "Worldwide", "yugioh", 0.5, 1), ("month", "Worldwide", "yugioh", 31.0, 0)])
        out = tc.commit(self.conn, "d.csv", data("new_time_daily_bom.csv"))
        self.assertEqual((out["rows_total"], out["rows_new"], out["rows_bad"]), (5, 5, 0))
        iid = out["import_id"]
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends WHERE import_id=?", iid), 9)      # one empty cell = no data, not 0
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends WHERE import_id=? AND period_start='2026-11-04' AND game='yugioh'", iid), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends WHERE import_id=? AND (period<>'day' OR region IS NOT NULL)", iid), 0)
        self.assertEqual(self.one("SELECT DISTINCT term FROM trends WHERE import_id=? AND game='yugioh'", iid), "Yu-Gi-Oh! Trading Card Game")
        out = tc.commit(self.conn, "w.csv", data("new_time_weekly_utf16.csv"))
        iid = out["import_id"]
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends WHERE import_id=? AND period='week'", iid), 6)
        self.assertEqual(self.one("SELECT below_one FROM trends WHERE import_id=? AND game='onepiece' AND period_start='2026-11-08'", iid), 1)

    def test_bad_rows_file_commits_only_the_good_cells(self):
        out = tc.commit(self.conn, "bad.csv", data("bad_rows.csv"))
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends"), 6)
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends WHERE value>100 OR value<0"), 0)
        imp = self.conn.execute("SELECT rows_new, rows_dup, rows_bad FROM imports WHERE id=?", (out["import_id"],)).fetchone()
        self.assertEqual(tuple(imp), (4, 1, 2))

    def test_commit_is_all_or_nothing(self):
        raw = data("old_weekly_5terms.csv")
        # make the trends insert fail half way: the imports row must not stay either
        self.conn.execute("CREATE TRIGGER boom BEFORE INSERT ON trends WHEN NEW.period_start='2026-11-15' "
                          "BEGIN SELECT RAISE(ABORT, 'boom'); END")
        with self.assertRaises(Exception):
            tc.commit(self.conn, "multiTimeline.csv", raw)
        self.assertEqual(self.one("SELECT COUNT(*) FROM trends"), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM imports"), 0)
        self.assertEqual(self.one("SELECT ok FROM runs WHERE source='google_trends'"), 0)
        self.conn.execute("DROP TRIGGER boom")
        self.assertIsNotNone(tc.commit(self.conn, "multiTimeline.csv", raw)["import_id"])

    def test_odd_file_names_are_stored_safely(self):
        out = tc.commit(self.conn, "..\\..\\evil<name>.csv", data("old_monthly.csv"))
        name = self.one("SELECT file_name FROM imports WHERE id=?", out["import_id"])
        self.assertNotIn("\\", name)
        self.assertNotIn("<", name)
        self.assertEqual([p.name for p in paths.raw_dir("imports").iterdir()],
                         [hashlib.sha256(data("old_monthly.csv")).hexdigest() + ".csv"])


if __name__ == "__main__":
    unittest.main()
