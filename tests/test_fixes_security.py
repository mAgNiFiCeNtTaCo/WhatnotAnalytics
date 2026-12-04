"""Tests for the fixes of review R2 (security and privacy), 2026-12-03. Each test fails on the code as it was
before the fix. No network, temp data folders only, made-up names.

  HIGH 1    a Whatnot import file is never kept: the WHOLE data folder is searched for the buyer's name
  MEDIUM 2  imports are capped at 200,000 rows and a file is read once per request
  LOW 3     an archive's listed unpacked sizes are checked before anything is unpacked
  LOW 4     the PIN lock doubles (5, 10, 20 ... minutes, 24 hours at most); wrong tries are counted and shown
  LOW 5     tools/phone_firewall.py starts PowerShell by its full System32 path
"""
import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_server import PC_PORT, PHONE_PORT, ServerCase, call, get_json, send
from test_tcgcsv import FIX as TCG_FIX, make_archive, price
from test_whatnot_support import DataCase, NOW, fixture

from wna import db, importers, paths, phone, server
from wna.collect import tcgcsv
from wna.importers import trends_csv, whatnot_csv

BUYER = "Jane Realbuyer"
SHOW_REPORT = (
    "Order ID,Product Name,Product Quantity,Sold Price,Processed Date,Buyer Name,Buyer Username,"
    "Shipping Address,Postal Code,Order Status,Cancelled Or Failed\n"
    "ord-p1,Sample Box Break Spot 1,1,$20.00,2026-11-14 01:05:10,Jane Realbuyer,janer99,12 Elm St,78701,"
    "Completed,false\n"
    "ord-p2,Sample Box Break Spot 2,1,$35.00,2026-11-14 01:20:00,Jane Realbuyer,janer99,12 Elm St,78701,"
    "Completed,false\n").encode("utf-8")
PRIVATE_WORDS = ("Jane Realbuyer", "janer99", "12 Elm St", "78701")


def weekly_with_buyer():
    data = fixture("weekly_title_case.csv")
    assert b"Sample Buyer" in data, "the fixture must hold a buyer name for this test to mean anything"
    return data.replace(b"Sample Buyer", BUYER.encode("utf-8"))


def files_holding(folder, words):
    """Every file under `folder` (database, its side files, logs, raw copies, anything) that holds one of the
    words, as plain text or as UTF-16. -> [(relative path, word)]."""
    hits = []
    for root, _dirs, names in os.walk(folder):
        for name in names:
            p = Path(root) / name
            try:
                blob = p.read_bytes()
            except OSError:
                continue
            for w in words:
                if w.encode("utf-8") in blob or w.encode("utf-16-le") in blob:
                    hits.append((str(p.relative_to(folder)), w))
    return hits


# ---------------------------------------------------------------- HIGH 1
class NothingOfTheBuyerIsKept(DataCase):
    def test_weekly_report_whole_data_folder(self):
        data = weekly_with_buyer()
        res = importers.commit(self.conn, "weekly.csv", data)
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.count("ledger"), 8)
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.assertEqual(files_holding(self.tmp, [BUYER]), [])
        self.assertEqual(list(paths.raw_dir("imports").iterdir()), [], "no copy of a Whatnot file may be kept")
        row = self.conn.execute("SELECT sha256, raw_path FROM imports").fetchone()
        self.assertEqual((row["sha256"], row["raw_path"]), (hashlib.sha256(data).hexdigest(), None))

    def test_show_report_with_name_username_and_address(self):
        res = importers.commit(self.conn, "show.csv", SHOW_REPORT)
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.count("orders"), 2)
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.assertEqual(files_holding(self.tmp, PRIVATE_WORDS), [])

    def test_livestreams_report_is_not_kept_either(self):
        res = importers.commit(self.conn, "live.csv", fixture("livestreams_report.csv"))
        self.assertTrue(res["ok"], res)
        self.assertEqual(list(paths.raw_dir("imports").iterdir()), [])

    def test_the_sha_alone_still_spots_the_same_file(self):
        data = weekly_with_buyer()
        first = importers.commit(self.conn, "weekly.csv", data)
        again = importers.preview(self.conn, "another name.csv", data)
        self.assertEqual((again["rows_new"], again["rows_dup"]), (0, 8))
        self.assertIn("already imported", again["message"])
        self.assertEqual(importers.commit(self.conn, "another name.csv", data)["import_id"], first["import_id"])
        self.assertEqual(self.count("imports"), 1)

    def test_google_trends_files_may_still_be_kept(self):
        data = (Path(__file__).resolve().parent / "fixtures" / "trends").glob("*.csv")
        data = next(p.read_bytes() for p in sorted(data) if trends_csv.detect(p.name, p.read_bytes()))
        res = importers.commit(self.conn, "trends.csv", data)
        self.assertIsNotNone(res["import_id"], res)
        kept = paths.raw_dir("imports") / (hashlib.sha256(data).hexdigest() + ".csv")
        self.assertEqual(kept.read_bytes(), data)


class OldCopiesAreRemoved(unittest.TestCase):
    """A data folder written by the first version still holds whole copies: opening the database removes the
    Whatnot ones and leaves the Google Trends ones."""

    def setUp(self):
        self._old = os.environ.get("WNA_DATA")
        self.tmp = tempfile.mkdtemp(prefix="wna-test-f1-")
        os.environ["WNA_DATA"] = self.tmp

    def tearDown(self):
        if self._old is None:
            os.environ.pop("WNA_DATA", None)
        else:
            os.environ["WNA_DATA"] = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_version_1_folder(self):
        conn = db.connect()
        raw = paths.raw_dir("imports")
        whatnot_file, trends_file = raw / ("a" * 64 + ".csv"), raw / ("b" * 64 + ".csv")
        whatnot_file.write_bytes(weekly_with_buyer())
        trends_file.write_bytes(b"Week,yugioh\n2026-11-01,45\n")
        with conn:
            conn.execute("INSERT INTO imports(kind,file_name,sha256,imported_at,rows_new,rows_dup,rows_bad,raw_path) "
                         "VALUES('whatnot_weekly','w.csv',?, '2026-12-01T00:00:00Z',8,0,0,?)",
                         ("a" * 64, str(whatnot_file)))
            conn.execute("INSERT INTO imports(kind,file_name,sha256,imported_at,rows_new,rows_dup,rows_bad,raw_path) "
                         "VALUES('google_trends','t.csv',?, '2026-12-01T00:00:00Z',1,0,0,?)",
                         ("b" * 64, str(trends_file)))
        db.set_meta(conn, "schema_version", "1")
        conn.close()
        self.assertTrue(files_holding(self.tmp, [BUYER]))

        conn = db.connect()                         # the next start of the app
        try:
            self.assertEqual(files_holding(self.tmp, [BUYER]), [])
            self.assertFalse(whatnot_file.exists())
            self.assertTrue(trends_file.exists())
            rows = {r["kind"]: r["raw_path"] for r in conn.execute("SELECT kind, raw_path FROM imports")}
            self.assertEqual(rows, {"whatnot_weekly": None, "google_trends": str(trends_file)})
            self.assertEqual(db.get_meta(conn, "schema_version"), "2")
        finally:
            conn.close()


class ThroughTheRealServer(ServerCase):
    """The reviewer's own proof: upload and import through the web API, then search every file."""
    stub_all = False

    def upload(self, raw, name="report.csv"):
        return send(PC_PORT, "POST", "/api/import/preview", raw=raw,
                    headers={"X-File-Name": name, "Content-Type": "application/octet-stream"})

    def test_import_then_search_every_file(self):
        for raw, words in ((weekly_with_buyer(), [BUYER]), (SHOW_REPORT, PRIVATE_WORDS)):
            status, pre = self.upload(raw)
            self.assertEqual(status, 200, pre)
            status, done = send(PC_PORT, "POST", "/api/import/commit", {"preview_id": pre["preview_id"]})
            self.assertEqual(status, 200, done)
            self.assertIsNotNone(done["import_id"])
            c = self.conn()
            c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self.assertEqual(files_holding(self.tmp, words), [])
        self.assertEqual(list(paths.raw_dir("imports").iterdir()), [])

    def test_one_reading_of_the_file_per_request(self):
        real, seen = whatnot_csv.read_table, []

        def counted(data):
            seen.append(len(data))
            return real(data)

        with mock.patch.object(whatnot_csv, "read_table", counted):
            status, pre = self.upload(fixture("weekly_capitals.csv"))
            self.assertEqual((status, len(seen)), (200, 1), "the preview request must read the file once")
            del seen[:]
            status, done = send(PC_PORT, "POST", "/api/import/commit", {"preview_id": pre["preview_id"]})
            self.assertEqual((status, len(seen)), (200, 1), "the import request must read the file once")
            del seen[:]
            status, bad = self.upload(fixture("unknown.csv"))
            self.assertEqual((status, len(seen)), (400, 1))
            self.assertIn("not one the app knows", bad["error"])

    def test_too_many_rows_is_refused_in_plain_words(self):
        raw = fixture("weekly_title_case.csv").splitlines(keepends=True)[0] + b"x\n" * (whatnot_csv.MAX_ROWS + 1)
        before = self.conn().execute("SELECT COUNT(*) FROM imports").fetchone()[0]
        started = time.monotonic()
        status, data = self.upload(raw)
        self.assertEqual(status, 400, data)
        self.assertIn("more than 200,000 rows", data["error"])
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(self.conn().execute("SELECT COUNT(*) FROM imports").fetchone()[0], before)


# ---------------------------------------------------------------- MEDIUM 2
class RowCap(DataCase):
    HEADER = fixture("weekly_title_case.csv").splitlines(keepends=True)[0]

    def test_the_cap_is_200_000_rows(self):
        self.assertEqual((whatnot_csv.MAX_ROWS, trends_csv.MAX_ROWS), (200_000, 200_000))

    def test_the_reviewers_file_is_refused_without_building_it(self):
        # the weekly header followed by a million lines of "x" (the reviewer used ten million: 3 GB of memory)
        data = self.HEADER + b"x\n" * 1_000_000
        started = time.monotonic()
        table = whatnot_csv.parse(data)
        self.assertTrue(table.too_many)
        self.assertEqual((table.kind, table.body), ("whatnot_weekly", []))
        res = importers.preview(self.conn, "big.csv", data)
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual((res["ok"], res["kind"], res["rows_total"]), (False, None, 0))
        self.assertIn("more than 200,000 rows", res["message"])
        self.assertIn("shorter time range", res["message"])
        res = importers.commit(self.conn, "big.csv", data)
        self.assertIsNone(res["import_id"])
        self.assertEqual((self.count("imports"), self.count("ledger"), self.count("runs")), (0, 0, 0))

    def test_exactly_at_the_cap_is_read_and_one_more_is_not(self):
        rows = fixture("weekly_title_case.csv").splitlines(keepends=True)
        with mock.patch.object(whatnot_csv, "MAX_ROWS", 8):
            self.assertEqual(importers.preview(self.conn, "w.csv", b"".join(rows))["rows_total"], 8)
            res = importers.preview(self.conn, "w.csv", b"".join(rows) + rows[-1])
            self.assertEqual((res["kind"], res["rows_total"]), (None, 0))
            self.assertIn("more than 8 rows", res["message"])

    def test_blank_lines_do_not_count(self):
        rows = fixture("weekly_title_case.csv").splitlines(keepends=True)
        with mock.patch.object(whatnot_csv, "MAX_ROWS", 8):
            res = importers.preview(self.conn, "w.csv", rows[0] + b"\n,,,\n".join(rows[1:]) + b"\n\n\n")
            self.assertEqual(res["rows_total"], 8)

    def test_a_huge_file_that_is_not_ours_is_refused_too(self):
        res = importers.preview(self.conn, "x.csv", b"alpha,beta\n" + b"1,2\n" * (whatnot_csv.MAX_ROWS + 5))
        self.assertEqual(res["kind"], None)
        self.assertIn("more than 200,000 rows", res["message"])

    def test_google_trends_cap(self):
        data = b"Week,yugioh\n" + b"2026-11-01,45\n" * (trends_csv.MAX_ROWS + 20)
        self.assertEqual(importers.detect("t.csv", data), "google_trends")
        res = importers.preview(self.conn, "t.csv", data)
        self.assertEqual((res["rows_total"], res["rows_new"]), (0, 0))
        self.assertIn("more than 200,000 lines", res["message"])
        self.assertIsNone(importers.commit(self.conn, "t.csv", data)["import_id"])
        self.assertEqual(self.count("trends"), 0)


class OneReading(DataCase):
    def counting(self):
        real, seen = whatnot_csv.read_table, []

        def counted(data):
            seen.append(1)
            return real(data)
        return mock.patch.object(whatnot_csv, "read_table", counted), seen

    def test_preview_and_commit_read_the_file_once_each(self):
        patch, seen = self.counting()
        with patch:
            for name in ("weekly_title_case.csv", "show_report.csv", "livestreams_report.csv"):
                del seen[:]
                importers.preview(self.conn, name, fixture(name))
                self.assertEqual(len(seen), 1, "preview of " + name)
                del seen[:]
                self.assertTrue(importers.commit(self.conn, name, fixture(name))["ok"])
                self.assertEqual(len(seen), 1, "commit of " + name)

    def test_refusals_read_the_file_once_too(self):
        patch, seen = self.counting()
        with patch:
            for name in ("unknown.csv", "purchase_history.csv"):
                del seen[:]
                res = importers.preview(self.conn, name, fixture(name))
                self.assertEqual((res["kind"], len(seen)), (None, 1), name)

    def test_a_table_read_before_can_be_handed_in(self):
        data = fixture("weekly_title_case.csv")
        table = whatnot_csv.parse(data)
        patch, seen = self.counting()
        with patch:
            self.assertEqual(whatnot_csv.detect("w.csv", data, table=table), "whatnot_weekly")
            self.assertEqual(whatnot_csv.preview(self.conn, "w.csv", data, table=table)["rows_new"], 8)
            self.assertEqual(whatnot_csv.commit(self.conn, "w.csv", data, now=NOW, table=table)["rows_new"], 8)
        self.assertEqual(seen, [])


# ---------------------------------------------------------------- LOW 3
class ArchiveSizes(unittest.TestCase):
    DAY = "2026-11-25"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wna-test-f1-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def unpacked(self):
        work = self.tmp / "work"
        return [p for p in work.rglob("*") if p.is_file()] if work.exists() else []

    def test_the_caps(self):
        self.assertEqual(tcgcsv.ARCHIVE_ENTRY_MAX_BYTES, 20 * 1024 * 1024)
        self.assertEqual(tcgcsv.ARCHIVE_UNPACKED_MAX_BYTES, 200 * 1024 * 1024)

    def test_a_small_archive_that_unpacks_to_21_mb_is_refused_before_unpacking(self):
        import py7zr
        big = self.tmp / "big"
        big.write_bytes(b" " * (21 * 1024 * 1024))
        archive = self.tmp / "bomb.7z"
        with py7zr.SevenZipFile(archive, "w") as z:
            z.write(big, "%s/2/1/prices" % self.DAY)
        big.unlink()
        self.assertLess(archive.stat().st_size, 1024 * 1024, "the test archive itself must be small")
        with self.assertRaises(tcgcsv.ShapeError) as c:
            tcgcsv.read_archive(archive, self.DAY, self.tmp / "work")
        self.assertIn("21 MB", str(c.exception))
        self.assertEqual(self.unpacked(), [], "nothing may be written to disk")

    def test_entry_cap_and_total_cap(self):
        archive = TCG_FIX / ("prices-%s.ppmd.7z" % self.DAY)      # three wanted files: 981 + 2653 + 789 bytes
        self.assertEqual(len(tcgcsv.read_archive(archive, self.DAY, self.tmp / "ok")), 3)
        with mock.patch.object(tcgcsv, "ARCHIVE_ENTRY_MAX_BYTES", 2000):
            with self.assertRaises(tcgcsv.ShapeError):
                tcgcsv.read_archive(archive, self.DAY, self.tmp / "work")
        self.assertEqual(self.unpacked(), [])
        with mock.patch.object(tcgcsv, "ARCHIVE_UNPACKED_MAX_BYTES", 4000):
            with self.assertRaises(tcgcsv.ShapeError) as c:
                tcgcsv.read_archive(archive, self.DAY, self.tmp / "work")
        self.assertIn("would unpack to more than", str(c.exception))
        self.assertEqual(self.unpacked(), [])
        with mock.patch.object(tcgcsv, "ARCHIVE_UNPACKED_MAX_BYTES", 4423):       # exactly the listed total: fine
            self.assertEqual(len(tcgcsv.read_archive(archive, self.DAY, self.tmp / "ok2")), 3)

    def test_files_we_never_unpack_do_not_count(self):
        # other card games in the same archive are not unpacked, so their size is not held against it
        body = make_archive(self.tmp / "mixed.7z", self.DAY,
                            {(2, 24808): [price(715296, 30.0)], (1, 5): [price(n, 1.0) for n in range(200)]})
        self.assertGreater(len(body), 0)
        with mock.patch.object(tcgcsv, "ARCHIVE_ENTRY_MAX_BYTES", 2000), \
                mock.patch.object(tcgcsv, "ARCHIVE_UNPACKED_MAX_BYTES", 2000):
            out = tcgcsv.read_archive(self.tmp / "mixed.7z", self.DAY, self.tmp / "work")
        self.assertEqual(list(out), [(2, 24808)])


# ---------------------------------------------------------------- LOW 4
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class PinLock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wna-test-f1-")
        self.path = Path(self.tmp) / "phone.json"
        self.phone = self.make()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self):
        p = phone.Phone(self.path, 5593)
        p.clock = self.clock = Clock()
        return p

    def wrong(self, p=None):
        p = p or self.phone
        return "%06d" % ((int(p.pin) + 1) % 1000000)

    def lock_it(self, p=None):
        """Five wrong PINs. Returns how many seconds the lock lasts."""
        p = p or self.phone
        verdicts = [p.login(self.wrong(p))[0] for _ in range(phone.PIN_TRIES)]
        self.assertEqual(verdicts, ["wrong"] * 4 + ["locked"])
        return p.lock_left()

    def wait_out(self, p=None):
        p = p or self.phone
        self.clock.t += p.lock_left() + 1

    def test_each_lock_lasts_twice_as_long_up_to_24_hours(self):
        seen = []
        for _ in range(12):
            seen.append(self.lock_it())
            self.assertEqual(self.phone.login(self.phone.pin)[0], "locked", "locked means locked, even the right PIN")
            self.wait_out()
        minutes = [s // 60 for s in seen]
        self.assertEqual(minutes[:9], [5, 10, 20, 40, 80, 160, 320, 640, 1280])
        self.assertEqual(minutes[9:], [1440, 1440, 1440])                   # 24 hours at most

    def test_a_right_pin_starts_over_at_5_minutes(self):
        self.assertEqual(self.lock_it(), 300)
        self.wait_out()
        self.assertEqual(self.lock_it(), 600)
        self.wait_out()
        self.assertEqual(self.phone.login(self.phone.pin)[0], "ok")
        self.assertEqual(self.lock_it(), 300)

    def test_new_pin_starts_over_and_unlocks(self):
        self.lock_it()
        self.wait_out()
        self.assertEqual(self.lock_it(), 600)
        self.phone.new_pin()
        self.assertFalse(self.phone.status()["locked"])
        self.assertEqual(self.phone.status()["wrong_tries"], 0)
        self.assertEqual(self.lock_it(), 300)

    def test_wrong_tries_are_counted_until_a_good_login(self):
        st = self.phone.status()
        self.assertEqual((st["wrong_tries"], st["wrong_since"], st["locked_seconds_left"]), (0, None, 0))
        self.lock_it()                                          # 5 wrong
        for _ in range(3):
            self.phone.login(self.wrong())                      # 3 more while locked: counted, not let in
        self.phone.login(self.phone.pin)                        # the right PIN while locked is not a wrong try
        st = self.phone.status()
        self.assertEqual(st["wrong_tries"], 8)
        self.assertRegex(st["wrong_since"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertTrue(st["locked"])
        self.assertEqual(st["locked_seconds_left"], 300)
        self.assertNotIn("pin", st)
        self.wait_out()
        self.assertEqual(self.phone.login(self.phone.pin)[0], "ok")
        st = self.phone.status()
        self.assertEqual((st["wrong_tries"], st["wrong_since"], st["locked"]), (0, None, False))

    def test_restarting_the_app_does_not_hand_out_a_fresh_start(self):
        self.lock_it()
        self.wait_out()
        self.lock_it()                                          # second lock: 10 minutes
        pin = self.phone.pin
        again = self.make()                                     # the app starts again
        self.assertEqual(again.pin, pin)
        self.assertEqual(again.status()["wrong_tries"], 10)
        self.assertEqual(self.lock_it(again), 1200)             # the third lock: 20 minutes, not 5
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((saved["pin"], saved["locks"], saved["wrong_tries"]), (pin, 3, 15))

    def test_an_old_or_damaged_pin_file_still_loads(self):
        self.path.write_text(json.dumps({"pin": "123456"}), encoding="utf-8")       # the file as version 1 wrote it
        p = self.make()
        self.assertEqual((p.pin, p.locks, p.wrong_tries), ("123456", 0, 0))
        self.path.write_text(json.dumps({"pin": "123456", "locks": "many", "wrong_tries": -4, "wrong_since": 7}),
                             encoding="utf-8")
        p = self.make()
        self.assertEqual((p.pin, p.locks, p.wrong_tries, p.wrong_since), ("123456", 0, 0, None))

    def test_wait_words(self):
        self.assertEqual(phone.wait_words(300), "5 minutes")
        self.assertEqual(phone.wait_words(61), "2 minutes")
        self.assertEqual(phone.wait_words(1), "1 minute")
        self.assertEqual(phone.wait_words(4800), "1 hour 20 minutes")
        self.assertEqual(phone.wait_words(86400), "24 hours")


class PinLockOnThePage(ServerCase):
    def setUp(self):
        server.APP.phone.new_pin()
        server.APP.phone.clock = time.monotonic

    def login(self, pin):
        status, _headers, body = call(PHONE_PORT, "POST", "/api/login", body={"pin": pin})
        return status, json.loads(body)

    def test_settings_shows_the_wrong_tries_and_the_message_names_the_wait(self):
        ph = server.APP.phone
        wrong = "%06d" % ((int(ph.pin) + 1) % 1000000)
        clock = Clock()
        ph.clock = clock
        try:
            for _ in range(4):
                self.assertEqual(self.login(wrong)[0], 401)
            status, data = self.login(wrong)
            self.assertEqual(status, 429)
            self.assertIn("Wait 5 minutes", data["error"])
            clock.t += 301
            for _ in range(4):
                self.assertEqual(self.login(wrong)[0], 401)
            status, data = self.login(wrong)
            self.assertEqual(status, 429)
            self.assertIn("Wait 10 minutes", data["error"])        # the second lock is twice as long
            status, cfg = get_json(PC_PORT, "/api/settings", headers={"X-WNA": "1"})
            self.assertEqual(status, 200)
            self.assertEqual(cfg["phone"]["wrong_tries"], 10)
            self.assertTrue(cfg["phone"]["wrong_since"])
            self.assertTrue(cfg["phone"]["locked"])
            self.assertEqual(cfg["phone"]["locked_seconds_left"], 600)
            clock.t += 601
            self.assertEqual(self.login(ph.pin)[0], 200)
            status, cfg = get_json(PC_PORT, "/api/settings", headers={"X-WNA": "1"})
            self.assertEqual((cfg["phone"]["wrong_tries"], cfg["phone"]["locked"]), (0, False))
        finally:
            ph.clock = time.monotonic

    def test_the_page_script_shows_them(self):
        js = (paths.WEB_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn("wrong_tries", js)
        self.assertIn("wrong PIN tries", js)


# ---------------------------------------------------------------- LOW 5
class FirewallTool(unittest.TestCase):
    def tool(self):
        path = Path(__file__).resolve().parent.parent / "tools" / "phone_firewall.py"
        spec = importlib.util.spec_from_file_location("wna_phone_firewall_under_test", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_powershell_is_started_by_its_full_system32_path(self):
        tool = self.tool()
        seen = []

        def fake_run(cmd, **kw):
            seen.append(cmd)
            return mock.Mock(stdout="")

        with mock.patch.object(tool.subprocess, "run", fake_run):
            self.assertEqual(tool.rules(), [])
        exe = seen[0][0]
        want = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                            "powershell.exe")
        self.assertEqual(exe, want)
        self.assertTrue(os.path.isabs(exe), "a bare name would run a powershell.exe planted in the current folder")
        self.assertNotIn("powershell", [str(c).lower() for c in seen[0]])


if __name__ == "__main__":
    unittest.main()
