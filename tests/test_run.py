"""Daily run tests: isolation of collectors, the lock file, the log, the command line. No network: the
collector steps are replaced by small fakes, except the calendar (which needs none)."""
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from wna import db, paths, run


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wna-test-")
        self._old = {k: os.environ.get(k) for k in ("WNA_DATA", "WNA_NEWSBOT_DB")}
        os.environ["WNA_DATA"] = os.path.join(self.tmp, "data")
        os.environ["WNA_NEWSBOT_DB"] = os.path.join(self.tmp, "no-such-newsbot.db")
        self._steps, self._backfill = run.STEPS, run.BACKFILL_STEP
        self.calls = []

    def tearDown(self):
        run.STEPS, run.BACKFILL_STEP = self._steps, self._backfill
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def good(self, name, rows=3):
        def step(conn, stop):
            self.calls.append(name)
            run_id = db.start_run(conn, run.SOURCE_OF[name])
            db.finish_run(conn, run_id, True, rows=rows)
            return {"ok": True, "rows": rows, "message": "%s fine" % name}
        return (name, step)

    def runs(self):
        conn = db.connect()
        try:
            return [tuple(r) for r in conn.execute("SELECT source, ok, error FROM runs ORDER BY id")]
        finally:
            conn.close()

    def log(self):
        return (paths.data_dir() / "collect.log").read_text(encoding="utf-8")


class CollectAll(Base):
    def test_one_collector_failing_never_stops_the_others(self):
        def crashes(conn, stop):
            self.calls.append("newsbot")
            db.start_run(conn, "newsbot")              # leaves its run open, like a real crash would
            conn.execute("INSERT INTO meta(key,value) VALUES('half','written')")   # an open change that must not stay
            raise RuntimeError("secret detail wn_abcdefghijklmnop1234 should not leak")

        def says_no(conn, stop):
            self.calls.append("tcgcsv")
            run_id = db.start_run(conn, "tcgcsv_daily")
            db.finish_run(conn, run_id, False, error="Could not get new card prices.")
            return {"ok": False, "rows": 0, "message": "Could not get new card prices."}

        def not_there(conn, stop):
            self.calls.append("whatnot")
            raise ImportError("No module named 'wna.collect.whatnot'")

        run.STEPS = [self.good("calendar"), ("newsbot", crashes), ("tcgcsv", says_no), ("whatnot", not_there)]
        out = run.collect_all()
        self.assertEqual(self.calls, ["calendar", "newsbot", "tcgcsv", "whatnot"])
        self.assertEqual([(r["source"], r["ok"]) for r in out],
                         [("calendar", True), ("newsbot", False), ("tcgcsv_daily", False), ("whatnot_api", False)])
        self.assertEqual(out[0]["rows"], 3)
        self.assertIn("unexpected error (RuntimeError)", out[1]["message"])
        self.assertIn("not installed yet", out[3]["message"])
        for r in out:
            self.assertEqual(set(r), {"source", "ok", "rows", "message", "seconds"})
        runs = self.runs()
        self.assertEqual([(s, ok) for s, ok, _ in runs],
                         [("calendar", 1), ("newsbot", 0), ("tcgcsv_daily", 0), ("whatnot_api", 0)])
        self.assertTrue(all(err for _, ok, err in runs if ok == 0))
        conn = db.connect()
        self.assertIsNone(db.get_meta(conn, "half"))
        conn.close()
        log = self.log()
        self.assertIn("calendar ok rows=3", log)
        self.assertIn("newsbot FAILED", log)
        self.assertIn("run finished: 1 ok, 3 failed", log)
        self.assertNotIn("wn_abcdefghijklmnop1234", log)
        self.assertFalse(paths.lock_path().exists())              # the lock is given back

    def test_order_and_backfill(self):
        run.STEPS = [self.good(n) for n in ("calendar", "newsbot", "tcgcsv", "whatnot")]
        run.BACKFILL_STEP = self.good("backfill")
        run.collect_all()
        self.assertEqual(self.calls, ["calendar", "newsbot", "tcgcsv", "whatnot"])
        self.calls.clear()
        out = run.collect_all(backfill=True)
        self.assertEqual(self.calls, ["calendar", "newsbot", "tcgcsv", "whatnot", "backfill"])
        self.assertEqual(out[-1]["source"], "tcgcsv_archive")
        self.calls.clear()
        run.collect_all(only=["whatnot", "calendar"])
        self.assertEqual(self.calls, ["calendar", "whatnot"])     # always in the fixed order
        self.calls.clear()
        run.collect_all(only=["backfill"])
        self.assertEqual(self.calls, ["backfill"])

    def test_the_real_step_table(self):
        self.assertEqual([s[0] for s in run.STEPS], ["calendar", "newsbot", "tcgcsv", "whatnot", "weftify", "wikipedia"])
        self.assertEqual(run.BACKFILL_STEP[0], "backfill")
        self.assertEqual(run.BACKFILL_SECONDS, 30 * 60)

    def test_stop_before_start_and_between_steps(self):
        stop = threading.Event()

        def stops(conn, stop_):
            self.calls.append("newsbot")
            stop.set()
            return {"ok": True, "rows": 0, "message": ""}

        run.STEPS = [self.good("calendar"), ("newsbot", stops), self.good("tcgcsv")]
        out = run.collect_all(stop=stop)
        self.assertEqual(self.calls, ["calendar", "newsbot"])
        self.assertEqual(len(out), 2)
        self.calls.clear()
        self.assertEqual(run.collect_all(stop=stop), [])
        self.assertEqual(self.calls, [])

    def test_collector_gets_the_stop_event_and_a_fresh_connection(self):
        stop = threading.Event()
        seen = []

        def step(conn, stop_):
            seen.append((conn, stop_))
            return {"ok": True, "rows": 1, "message": "x"}

        run.STEPS = [("calendar", step), ("newsbot", step)]
        made = []

        def factory():
            made.append(db.connect())
            return made[-1]

        run.collect_all(factory, stop=stop)
        self.assertEqual(len(made), 2)
        self.assertIs(seen[0][1], stop)
        self.assertIsNot(seen[0][0], seen[1][0])
        for c in made:                                   # every connection was closed again
            with self.assertRaises(Exception):
                c.execute("SELECT 1")

    def test_a_collector_returning_nonsense_is_a_failure(self):
        run.STEPS = [("calendar", lambda conn, stop: None), self.good("newsbot")]
        out = run.collect_all()
        self.assertEqual([r["ok"] for r in out], [False, True])
        self.assertEqual(self.runs()[0][:2], ("calendar", 0))


class LockAndLog(Base):
    def test_second_run_is_refused_while_one_is_going(self):
        run.STEPS = [self.good("calendar")]
        lock = run.Lock()
        self.assertTrue(lock.acquire())
        try:
            self.assertFalse(run.Lock().acquire())
            out = run.collect_all()
            self.assertEqual(len(out), 1)
            self.assertTrue(out[0]["locked"])
            self.assertFalse(out[0]["ok"])
            self.assertIn("already running", out[0]["message"])
            self.assertEqual(self.calls, [])
            self.assertEqual(run.main(["--quiet"]), 3)
            self.assertTrue(paths.lock_path().exists())        # the refused run did not take the lock away
        finally:
            lock.release()
        self.assertFalse(paths.lock_path().exists())
        self.assertTrue(run.collect_all()[0]["ok"])

    def test_stale_lock_is_taken_over(self):
        run.STEPS = [self.good("calendar")]
        p = paths.lock_path()
        p.write_text("99999 left over\n", encoding="utf-8")
        fresh = time.time() - (run.LOCK_STALE_SECONDS - 60)
        os.utime(p, (fresh, fresh))
        self.assertTrue(run.collect_all()[0].get("locked"))                # 1 h 59 min old: still respected
        old = time.time() - (run.LOCK_STALE_SECONDS + 60)
        os.utime(p, (old, old))
        out = run.collect_all()                                            # over 2 hours: left over
        self.assertTrue(out[0]["ok"])
        self.assertFalse(p.exists())

    def test_log_rotates_at_one_megabyte_and_hides_tokens(self):
        log = paths.data_dir() / "collect.log"
        log.write_text("x" * (run.LOG_MAX_BYTES + 10), encoding="utf-8")
        run.log_line("after rotation wn_ABCDEFGHIJKLMNOP_secret-1234 end\nsecond line")
        self.assertTrue(log.with_name("collect.log.1").exists())
        text = log.read_text(encoding="utf-8")
        self.assertLess(len(text), 200)
        self.assertEqual(text.count("\n"), 1)
        self.assertIn("after rotation [hidden] end second line", text)
        self.assertNotIn("wn_ABCDEFGHIJ", text)
        self.assertRegex(text, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z ")

    def test_lower_priority_does_not_raise(self):
        self.assertIn(run.lower_priority(), (True, False))
        if os.name == "nt":
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            k32.GetPriorityClass.argtypes = (ctypes.c_void_p,)
            before = k32.GetPriorityClass(k32.GetCurrentProcess())
            try:
                self.assertTrue(run.lower_priority())
                self.assertEqual(k32.GetPriorityClass(k32.GetCurrentProcess()), 0x4000)
            finally:
                k32.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
                k32.SetPriorityClass(k32.GetCurrentProcess(), before)


class CommandLine(Base):
    def test_parse_only(self):
        self.assertEqual(run.parse_only(""), [])
        self.assertEqual(run.parse_only("tcgcsv, calendar"), ["tcgcsv", "calendar"])
        self.assertEqual(run.parse_only("tcgcsv_daily,whatnot_api,tcgcsv_archive,TCGCSV"), ["tcgcsv", "whatnot", "backfill"])
        with self.assertRaises(ValueError):
            run.parse_only("calendar,ebay")

    def test_unknown_source_runs_nothing(self):
        run.STEPS = [self.good("calendar")]
        self.assertEqual(run.main(["--only", "ebay", "--quiet"]), 2)
        self.assertEqual(self.calls, [])
        self.assertEqual(run.main(["--no-such-flag"]), 2)

    def test_exit_codes_and_flags(self):
        run.STEPS = [self.good("calendar"), self.good("newsbot")]
        run.BACKFILL_STEP = self.good("backfill")
        self.assertEqual(run.main(["--quiet"]), 0)
        self.assertEqual(self.calls, ["calendar", "newsbot"])
        self.calls.clear()
        self.assertEqual(run.main(["--quiet", "--backfill"]), 0)
        self.assertEqual(self.calls, ["calendar", "newsbot", "backfill"])
        self.calls.clear()
        self.assertEqual(run.main(["--quiet", "--only", "newsbot", "--backfill"]), 0)
        self.assertEqual(self.calls, ["newsbot", "backfill"])
        run.STEPS = [self.good("calendar"), ("newsbot", lambda c, s: {"ok": False, "rows": 0, "message": "no"})]
        self.assertEqual(run.main(["--quiet"]), 1)

    def test_real_calendar_and_newsbot_through_the_command_line(self):
        # the real collectors, no fakes: calendar needs no internet; NewsBot's database is missing on purpose
        other = os.path.join(self.tmp, "other-data")
        code = run.main(["--quiet", "--only", "calendar,newsbot", "--data", other])
        self.assertEqual(code, 1)
        self.assertEqual(Path(os.environ["WNA_DATA"]), Path(other))
        conn = db.connect()
        try:
            self.assertGreater(conn.execute("SELECT COUNT(*) FROM events WHERE source='rules'").fetchone()[0], 500)
            runs = [tuple(r) for r in conn.execute("SELECT source, ok FROM runs ORDER BY id")]
        finally:
            conn.close()
        self.assertEqual(runs, [("calendar", 1), ("newsbot", 0)])
        self.assertIn("newsbot FAILED", (Path(other) / "collect.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
