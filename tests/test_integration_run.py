"""Integration: the real collectors run once through wna.run, fed with saved replies (no network).

Proves that run.py, the lock file, the log, the runs table and the four collectors of stations S1 and S2 work
together, and that the analysis and the server can read what they stored. The fake fetchers are the ones the
collectors' own tests use (tests/test_tcgcsv.py, tests/test_whatnot_support.py); the NewsBot database is a temp
copy built from tests/fixtures/newsbot/newsbot_fixture.sql.
"""
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from test_tcgcsv import FakeFetcher, fixture_routes
from test_whatnot_api import full_opener
from test_whatnot_support import S1, TOKEN

from wna import db, paths, run
from wna.analysis import category, export, future, me, verdict
from wna.collect import whatnot
from wna.fetch import Fetcher

NEWSBOT_SQL = Path(__file__).resolve().parent / "fixtures" / "newsbot" / "newsbot_fixture.sql"
SOURCES = ["calendar", "newsbot", "tcgcsv_daily", "whatnot_api"]
BUYER_NAMES = ("cardcollector", "Card Collector")            # the buyers in the saved Whatnot replies


class WholeRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wna-test-s5-")
        self._old = {k: os.environ.get(k) for k in ("WNA_DATA", "WNA_NEWSBOT_DB", "WNA_NOW")}
        os.environ["WNA_DATA"] = os.path.join(self.tmp, "data")
        os.environ.pop("WNA_NOW", None)
        nb_path = Path(self.tmp) / "newsbot.db"
        nb = sqlite3.connect(str(nb_path))
        nb.executescript(NEWSBOT_SQL.read_text(encoding="utf-8"))
        nb.commit()
        nb.close()
        os.environ["WNA_NEWSBOT_DB"] = str(nb_path)
        self.assertTrue(whatnot.set_token(TOKEN)[0])
        self._fetchers, self._steps = run.FETCHERS, run.STEPS
        # these two have their own tests (test_market.py, test_seasons.py); left in they would ask the real sites
        run.STEPS = [s for s in run.STEPS if s[0] not in ("weftify", "wikipedia")]
        self.tcg = FakeFetcher(fixture_routes())
        self.opener = full_opener()
        run.FETCHERS = {"tcgcsv": self.tcg,
                        "whatnot": Fetcher(min_interval=0, opener=self.opener, sleep=lambda s: None)}

    def tearDown(self):
        run.FETCHERS, run.STEPS = self._fetchers, self._steps
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def query(self, sql, *args):
        conn = db.connect()
        try:
            return [tuple(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    def counts(self):
        tables = ("shows", "orders", "order_items", "tcg_groups", "tcg_products", "tcg_prices", "events")
        return {t: self.query("SELECT COUNT(*) FROM %s" % t)[0][0] for t in tables}

    def test_one_run_collects_everything_and_a_second_run_doubles_nothing(self):
        self.assertEqual(run.main(["--quiet"]), 0)

        # the runs table: each source once, in the contract's order, all finished and ok
        runs = self.query("SELECT source, ok, error, finished_at IS NOT NULL FROM runs ORDER BY id")
        self.assertEqual([r[0] for r in runs], SOURCES)
        self.assertTrue(all(r[1] == 1 and r[2] is None and r[3] == 1 for r in runs), runs)
        # the lock is released, the log names every source and never the token
        self.assertFalse(paths.lock_path().exists())
        log = (paths.data_dir() / "collect.log").read_text(encoding="utf-8")
        for source in SOURCES:
            self.assertIn(source + " ok", log)
        self.assertIn("run finished: 4 ok, 0 failed", log)
        self.assertNotIn(TOKEN, log)

        # every collector stored its rows
        first = self.counts()
        self.assertEqual((first["shows"], first["orders"], first["order_items"]), (3, 4, 1))
        self.assertEqual(first["tcg_groups"] > 0 and first["tcg_products"] > 0 and first["tcg_prices"] > 0, True, first)
        kinds = dict(self.query("SELECT source, COUNT(*) FROM events GROUP BY source"))
        self.assertGreater(kinds.get("rules", 0), 100)          # holidays, paydays, ... from the calendar rules
        self.assertGreater(kinds.get("newsbot", 0), 5)          # releases, banlist, tournaments
        # only the two sites were asked, and only as their collectors allow
        self.assertTrue(all(u.startswith("https://tcgcsv.com/") for u in self.tcg.calls))
        self.assertIn("/shows", self.opener.paths())
        self.assertIn("/orders", self.opener.paths())

        # no buyer name and no token anywhere in the database
        conn = db.connect()
        try:
            cells = []
            for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                for row in conn.execute("SELECT * FROM %s" % name):
                    cells.append(" ".join(str(v) for v in row))
            text = "\n".join(cells)
            self.assertNotIn(TOKEN, text)
            for name in BUYER_NAMES:
                self.assertNotIn(name, text)

            # the analysis reads what the collectors stored (S1 + S2 -> S3)
            shows = me.streams(conn, weeks=12)
            self.assertIn(S1, [s["show_id"] for s in shows["shows"]])
            for result in (verdict.overview(conn), category.trends(conn, 12), future.future(conn, 60)):
                for key in ("status", "need_days", "message", "estimate", "sources", "generated_at"):
                    self.assertIn(key, result)
                json.dumps(result)                                # JSON-ready
            sources = {s["source"]: s for s in verdict.overview(conn)["sources"]}
            for source in SOURCES:
                self.assertIsNotNone(sources[source]["last_updated"], source)
            headers, rows = export.table(conn, "shows")
            self.assertEqual(len(rows), 3)
        finally:
            conn.close()

        # a second run: TCGCSV has no newer build (one request), nothing is doubled
        asked_before = len(self.tcg.calls)
        self.assertEqual(run.main(["--quiet"]), 0)
        self.assertEqual(len(self.tcg.calls), asked_before + 1)
        self.assertEqual(self.tcg.calls[-1], "https://tcgcsv.com/last-updated.txt")
        second = self.counts()
        # The only new rows: Pokemon and One Piece release dates. The calendar runs before TCGCSV (the
        # contract's order), so it sees the group list one run late (REPORT-S2, contract question 1).
        late = self.query("SELECT COUNT(*) FROM events WHERE source='tcgcsv' AND kind='release'")[0][0]
        self.assertGreater(late, 0)
        self.assertEqual(second, dict(first, events=first["events"] + late))
        # a third run adds nothing at all
        self.assertEqual(run.main(["--quiet"]), 0)
        self.assertEqual(self.counts(), second)
        runs = self.query("SELECT source, ok FROM runs ORDER BY id")
        self.assertEqual(runs, [(s, 1) for s in SOURCES] * 3)

    def test_a_held_lock_stops_the_run_and_collects_nothing(self):
        paths.lock_path().write_text("0 another run\n", encoding="utf-8")
        self.assertEqual(run.main(["--quiet"]), 3)
        self.assertEqual(self.query("SELECT COUNT(*) FROM runs")[0][0], 0)
        self.assertEqual(self.tcg.calls, [])
        self.assertEqual(self.opener.calls, [])
        self.assertTrue(paths.lock_path().exists())              # the other run's lock is left alone
        paths.lock_path().unlink()
        self.assertEqual(run.main(["--quiet", "--only", "calendar,whatnot"]), 0)
        self.assertEqual([r[0] for r in self.query("SELECT source FROM runs ORDER BY id")],
                         ["calendar", "whatnot_api"])

    def test_one_site_down_fails_only_its_own_source(self):
        from wna.fetch import FetchError
        self.tcg.routes["https://tcgcsv.com/last-updated.txt"] = FetchError("could not reach tcgcsv.com", kind="network")
        self.assertEqual(run.main(["--quiet"]), 1)
        runs = dict(self.query("SELECT source, ok FROM runs ORDER BY id"))
        self.assertEqual(runs, {"calendar": 1, "newsbot": 1, "tcgcsv_daily": 0, "whatnot_api": 1})
        error = self.query("SELECT error FROM runs WHERE source='tcgcsv_daily'")[0][0]
        self.assertTrue(error)
        self.assertFalse(paths.lock_path().exists())
        self.assertEqual(self.counts()["shows"], 3)              # Whatnot still came in


if __name__ == "__main__":
    unittest.main()
