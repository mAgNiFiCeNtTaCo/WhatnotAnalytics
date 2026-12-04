"""Tests for wna/server.py and wna/phone.py: every endpoint, the security checks, the phone rules.

The server is started in-process on test ports 5592 (PC) and 5593 (phone, on 127.0.0.1 instead of Tailscale) with
a temp data folder. The other parts of the app (analysis, collectors, importers) are replaced by small stand-ins
that answer with the sample files in tests/fixtures/app/, so these tests check the server itself and do not
depend on the other stations' code. One class at the end runs the real parts against an empty database and only
checks that nothing crashes. No network: nothing here calls Whatnot or any other site.

Also a demo for screenshots (not a test):
    python tests/test_server.py --demo 5594 [--phone-port 5595] [--empty]
"""
import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from wna import db, notes, paths, server  # noqa: E402
from wna.timeutil import iso, now_utc  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "app"
PC_PORT, PHONE_PORT = 5592, 5593
TOKEN = "wn_" + "Ab3dEf9hJk" * 4          # shaped like a token; made up for the tests
STUBBED = ("wna.analysis.verdict", "wna.analysis.category", "wna.analysis.me", "wna.analysis.besttimes",
           "wna.analysis.products", "wna.analysis.future", "wna.analysis.live", "wna.analysis.export",
           "wna.collect.whatnot", "wna.collect.calendar", "wna.importers", "wna.run")
_MISSING = object()


def fixture(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------
# Stand-ins for the other parts of the app
# ---------------------------------------------------------------------------------------------
class Stubs:
    """Puts stand-in modules into sys.modules and takes them out again."""

    def __init__(self, empty=False):
        self.saved = {}
        self.calls = []
        self.token = None
        self.collect_gate = threading.Event()
        self.collect_gate.set()
        self.empty = empty

    def module(self, name, **attrs):
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        if name not in self.saved:
            self.saved[name] = sys.modules.get(name, _MISSING)
        sys.modules[name] = mod
        return mod

    def set_raw(self, name, value):
        if name not in self.saved:
            self.saved[name] = sys.modules.get(name, _MISSING)
        sys.modules[name] = value

    def restore(self):
        for name, old in self.saved.items():
            if old is _MISSING:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old
        self.saved = {}

    def install(self):
        calls = self.calls

        def answer(file, call):
            def fn(conn, now=None, **kw):
                calls.append((call, kw))
                return fixture(file)
            return fn

        over = "overview_empty.json" if self.empty else "overview.json"
        self.module("wna.analysis.verdict", overview=answer(over, "overview"))
        self.module("wna.analysis.category", trends=answer("category.json", "trends"))
        self.module("wna.analysis.me", streams=answer("me.json", "streams"))
        self.module("wna.analysis.besttimes", heatmap=answer("besttimes.json", "heatmap"))
        self.module("wna.analysis.products", summary=answer("products.json", "summary"))
        self.module("wna.analysis.future", future=answer("future.json", "future"))

        def view(conn, poller_state, now=None):
            calls.append(("live", poller_state))
            out = fixture("live.json")
            if self.empty:
                out.update(live=False, show=None, orders=[], minutes_in=None, usual_at_this_point=None)
            return out
        self.module("wna.analysis.live", view=view)

        def table(conn, name, now=None):
            calls.append(("export", name))
            return ["title", "sales_cents", "note"], [["Show 1", 1200, "=HYPERLINK(1)"], ["Show, 2", None, "-5"],
                                                     ["Show 3", 0, "+bad"]]
        self.module("wna.analysis.export", table=table)

        def token_status():
            return {"set": self.token is not None, "looks_valid": self.token is not None}

        def set_token(text):
            text = text.strip()
            if text.startswith("Bearer "):
                text = text[7:]
            if text == "wn_raise_please_0000":
                raise RuntimeError("could not write %s" % TOKEN)
            if not server.TOKEN_SHAPE.fullmatch(text):
                return False, "That doesn't look like a Whatnot token (it should start with wn_)."
            self.token = text
            return True, "Token saved."

        def clear_token():
            self.token = None
        self.module("wna.collect.whatnot", token_status=token_status, set_token=set_token, clear_token=clear_token)

        def add_owner_event(conn, kind, title, start_date, end_date=None, game="yugioh"):
            with conn:
                cur = conn.execute("INSERT INTO events(kind,title,start_date,end_date,game,source,created_by,updated_at) "
                                   "VALUES(?,?,?,?,?,'owner','owner',?)", (kind, title, start_date, end_date, game, iso(now_utc())))
            return cur.lastrowid

        def delete_owner_event(conn, event_id):
            with conn:
                return conn.execute("DELETE FROM events WHERE id=? AND created_by='owner'", (event_id,)).rowcount > 0
        self.module("wna.collect.calendar", add_owner_event=add_owner_event, delete_owner_event=delete_owner_event)

        def detect(file_name, data):
            calls.append(("import_detect", file_name))
            return "whatnot_weekly" if data.startswith(b"id,amount") else None

        def _read(conn, data):
            rows = [r for r in data.decode("utf-8").splitlines()[1:] if r.strip()]
            have = {r[0] for r in conn.execute("SELECT value FROM meta WHERE key LIKE 'stubimport.%'")}
            new = [r for r in rows if r.split(",")[0].isdigit() and r not in have]
            bad = [r for r in rows if not r.split(",")[0].isdigit()]
            return rows, new, bad, [r for r in rows if r in have]

        def preview(conn, file_name, data):
            calls.append(("import_preview", file_name))
            if not data.startswith(b"id,amount"):       # the importer itself says what the file is (one reading)
                return {"ok": False, "kind": None, "kind_label": "Unknown file", "rows_total": 0, "rows_new": 0,
                        "rows_dup": 0, "rows_bad": 0, "problems": [], "sample": [], "date_from": None,
                        "date_to": None, "message": "This doesn't look like a file the app reads."}
            rows, new, bad, dup = _read(conn, data)
            return {"kind": "whatnot_weekly", "kind_label": "Seller Weekly Orders Report", "rows_total": len(rows),
                    "rows_new": len(new), "rows_dup": len(dup), "rows_bad": len(bad),
                    "problems": [{"row": rows.index(b) + 2, "reason": "The order id is not a number."} for b in bad],
                    "sample": [{"order_id": r.split(",")[0], "amount_cents": r.split(",")[1]} for r in new[:10]],
                    "date_from": "2026-11-23", "date_to": "2026-11-29", "message": "Ready to import."}

        def commit(conn, file_name, data):
            out = preview(conn, file_name, data)
            rows, new, bad, dup = _read(conn, data)
            with conn:
                for r in new:
                    conn.execute("INSERT INTO meta(key,value) VALUES(?,?)", ("stubimport." + r, r))
                cur = conn.execute("INSERT INTO imports(kind,file_name,sha256,imported_at,rows_new,rows_dup,rows_bad) "
                                   "VALUES('whatnot_weekly',?,?,?,?,?,?)",
                                   (file_name, "0" * 64, iso(now_utc()), len(new), len(dup), len(bad)))
            out["import_id"] = cur.lastrowid
            return out
        self.module("wna.importers", detect=detect, preview=preview, commit=commit)

        def collect_all(conn_factory, backfill=False, stop=None):
            calls.append(("collect_all", backfill))
            self.collect_gate.wait(10)
            return [{"source": "calendar", "ok": True, "rows": 3, "message": "3 dates added."},
                    {"source": "whatnot_api", "ok": False, "rows": 0, "message": "No Whatnot token yet: add one in Settings."}]
        self.module("wna.run", collect_all=collect_all)
        return self


# ---------------------------------------------------------------------------------------------
# Talking to the test server
# ---------------------------------------------------------------------------------------------
def call(port, method, path, body=None, headers=None, host=None, origin="same", wna=True, raw=None, cookie=None):
    """One request. Returns (status, headers dict, body bytes). Changing requests get our own Origin and X-WNA
    unless told otherwise."""
    hdrs = {"Host": host or "127.0.0.1:%d" % port}
    data = raw
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if method != "GET":
        if wna:
            hdrs["X-WNA"] = "1"
        if origin == "same":
            hdrs["Origin"] = "http://127.0.0.1:%d" % port
        elif origin:
            hdrs["Origin"] = origin
    if cookie:
        hdrs["Cookie"] = cookie
    hdrs.update(headers or {})
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        c.request(method, path, data, hdrs)
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        c.close()


def get_json(port, path, **kw):
    status, headers, body = call(port, "GET", path, **kw)
    return status, json.loads(body.decode("utf-8"))


def send(port, method, path, body=None, **kw):
    status, headers, raw = call(port, method, path, body=body, **kw)
    try:
        return status, json.loads(raw.decode("utf-8"))
    except ValueError:
        return status, {"_text": raw.decode("utf-8", "replace")}


def wait_port_free(port, tries=40):
    for _ in range(tries):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            return
        except OSError:
            time.sleep(0.1)
        finally:
            s.close()


class ServerCase(unittest.TestCase):
    """Starts the PC and phone listeners once for the class, with stand-in parts and a temp data folder."""
    stub_all = True
    logs = []

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="wna_test_")
        cls.old_env = os.environ.get("WNA_DATA")
        os.environ["WNA_DATA"] = cls.tmp
        cls.stubs = Stubs()
        if cls.stub_all:
            cls.stubs.install()
        cls.logs = []
        wait_port_free(PC_PORT)
        wait_port_free(PHONE_PORT)
        cls.httpd = server.start(cls.tmp, port=PC_PORT, phone_port=PHONE_PORT, phone_host="127.0.0.1",
                                 background=False, log_fn=cls.logs.append)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        for _ in range(100):                       # the phone listener starts in its own thread
            if server.APP.phone.status()["up"]:
                break
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.stubs.collect_gate.set()
        cls.httpd.shutdown()
        cls.thread.join(5)
        server.stop(cls.httpd)
        cls.stubs.restore()
        if cls.old_env is None:
            os.environ.pop("WNA_DATA", None)
        else:
            os.environ["WNA_DATA"] = cls.old_env
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def conn(self):
        c = db.connect()
        self.addCleanup(c.close)
        return c


# ---------------------------------------------------------------------------------------------
class TestPages(ServerCase):
    def test_page_and_files(self):
        status, headers, body = call(PC_PORT, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        self.assertIn("Whatnot Analytics", body.decode("utf-8"))
        csp = headers["content-security-policy"]
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertTrue(headers["server"].startswith("WhatnotAnalytics"))
        for name, kind in (("style.css", "text/css"), ("app.js", "text/javascript"), ("charts.js", "text/javascript"),
                           ("login.html", "text/html"), ("login.js", "text/javascript")):
            status, headers, body = call(PC_PORT, "GET", "/" + name)
            self.assertEqual(status, 200, name)
            self.assertIn(kind, headers["content-type"])
            self.assertGreater(len(body), 100)

    def test_page_loads_nothing_from_outside(self):
        for name in ("index.html", "login.html", "app.js", "charts.js", "style.css", "login.js"):
            text = (paths.WEB_DIR / name).read_text(encoding="utf-8")
            for bad in ("https://", "http://", "//cdn", "@import", "innerHTML", "eval("):
                if bad in ("https://", "http://"):
                    hits = [ln for ln in text.splitlines() if bad in ln and "www.w3.org" not in ln
                            and "api.whatnot.com" not in ln and "http://%s" not in ln and '"http://' not in ln]
                    hits = [ln for ln in hits if "src=" in ln or "href=" in ln or "url(" in ln or "fetch(" in ln]
                    self.assertEqual(hits, [], "%s loads something from outside" % name)
                else:
                    self.assertNotIn(bad, text, "%s uses %s" % (name, bad))

    def test_unknown_and_sneaky_paths(self):
        for path in ("/nope.html", "/../wna/server.py", "/..%2f..%2fCLAUDE.md", "/web/app.js", "/app.js.bak",
                     "/api/nope", "/api/export/secrets.csv", "/api/export/../status"):
            status, headers, body = call(PC_PORT, "GET", path)
            self.assertEqual(status, 404, path)

    def test_head(self):
        status, headers, body = call(PC_PORT, "HEAD", "/", wna=False, origin=None)
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")


class TestAnalysisEndpoints(ServerCase):
    def test_each_endpoint_gives_the_analysis_answer(self):
        for path, file, key in (("/api/overview", "overview.json", "headline"), ("/api/category", "category.json", "series"),
                                ("/api/me", "me.json", "shows"), ("/api/besttimes", "besttimes.json", "cells"),
                                ("/api/products", "products.json", "rising"), ("/api/future", "future.json", "events"),
                                ("/api/live", "live.json", "orders")):
            status, data = get_json(PC_PORT, path)
            self.assertEqual(status, 200, path)
            self.assertEqual(data[key], fixture(file)[key], path)
            for k in ("status", "need_days", "message", "estimate", "sources", "generated_at"):
                self.assertIn(k, data, "%s envelope" % path)

    def test_besttimes_is_7_by_24_and_keeps_no_data(self):
        status, data = get_json(PC_PORT, "/api/besttimes")
        self.assertEqual(len(data["cells"]), 7 * 24)
        empty = [c for c in data["cells"] if c["status"] == "no_data"]
        self.assertTrue(empty)
        self.assertTrue(all(c["score"] is None for c in empty), "no data must stay null, never 0")

    def test_query_numbers_are_passed_and_clamped(self):
        self.stubs.calls.clear()
        get_json(PC_PORT, "/api/category?weeks=26")
        get_json(PC_PORT, "/api/category?weeks=99999")
        get_json(PC_PORT, "/api/me")
        get_json(PC_PORT, "/api/future?days=1")
        self.assertEqual(self.stubs.calls, [("trends", {"weeks": 26}), ("trends", {"weeks": 156}),
                                            ("streams", {"weeks": 12}), ("future", {"days": 7})])
        for bad in ("/api/category?weeks=abc", "/api/category?weeks=-3", "/api/me?weeks=1.5"):
            status, data = get_json(PC_PORT, bad)
            self.assertEqual(status, 400, bad)
            self.assertIn("whole number", data["error"])

    def test_live_gets_the_watcher_state(self):
        self.stubs.calls.clear()
        get_json(PC_PORT, "/api/live")
        name, state = self.stubs.calls[-1]
        self.assertEqual(name, "live")
        for k in ("token", "live", "show", "orders", "paid_count", "paid_cents", "giveaways", "checked_at", "error"):
            self.assertIn(k, state)
        self.assertFalse(state["live"])
        self.assertIsNone(state["paid_cents"], "no watcher = no data, not 0")

    def test_status(self):
        status, data = get_json(PC_PORT, "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(data["client"], "pc")
        self.assertEqual(data["timezone"], "America/Chicago")
        self.assertEqual({s["source"] for s in data["sources"]}, set(db.SOURCES))
        self.assertIn("set", data["token"])
        self.assertIn("weeks_total", data["backfill"])
        self.assertIn("version", data)
        self.assertNotIn("pin", json.dumps(data))

    def test_export_csv(self):
        status, headers, body = call(PC_PORT, "GET", "/api/export/shows.csv")
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers["content-type"])
        self.assertIn("attachment", headers["content-disposition"])
        self.assertIn("whatnot-analytics-shows-", headers["content-disposition"])
        text = body.decode("utf-8-sig")
        lines = text.split("\r\n")
        self.assertEqual(lines[0], "title,sales_cents,note")
        self.assertEqual(lines[1], "Show 1,1200,'=HYPERLINK(1)")     # a formula can't run in a spreadsheet
        self.assertEqual(lines[2], '"Show, 2",,-5')                  # no data = empty cell, a plain negative number stays
        self.assertEqual(lines[3], "Show 3,0,'+bad")                 # a real 0 stays 0
        for name in server.EXPORTS:
            self.assertEqual(call(PC_PORT, "GET", "/api/export/%s.csv" % name)[0], 200, name)


class TestBrokenParts(ServerCase):
    """A part that is missing, half written or failing gives a plain-words answer; the server keeps going."""

    def setUp(self):
        self.stubs.install()

    def tearDown(self):
        self.stubs.install()

    def test_missing_part(self):
        self.stubs.set_raw("wna.analysis.verdict", None)            # import fails: "not installed"
        status, data = get_json(PC_PORT, "/api/overview")
        self.assertEqual(status, 503)
        self.assertIn("not installed yet", data["error"])
        self.assertEqual(get_json(PC_PORT, "/api/status")[0], 200)

    def test_part_without_the_function(self):
        self.stubs.module("wna.analysis.me")
        status, data = get_json(PC_PORT, "/api/me")
        self.assertEqual(status, 503)
        self.assertIn("not finished yet", data["error"])

    def test_part_that_raises(self):
        def boom(conn, now=None, **kw):
            raise ZeroDivisionError("division by zero while reading %s" % TOKEN)
        self.stubs.module("wna.analysis.category", trends=boom)
        status, headers, body = call(PC_PORT, "GET", "/api/category")
        self.assertEqual(status, 503)
        text = body.decode("utf-8")
        self.assertIn("hit a problem", text)
        self.assertIn("ZeroDivisionError", text)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("Traceback", text)
        self.assertFalse(any(TOKEN in str(line) for line in self.logs), "the log must not hold a token either")
        self.assertEqual(get_json(PC_PORT, "/api/besttimes")[0], 200, "the server is still up")

    def test_part_with_a_wrong_answer(self):
        self.stubs.module("wna.analysis.products", summary=lambda conn, now=None: ["not", "a", "dict"])
        status, data = get_json(PC_PORT, "/api/products")
        self.assertEqual(status, 503)
        self.assertIn("can't read", data["error"])
        self.stubs.module("wna.analysis.export", table=lambda conn, name, now=None: 5)
        self.assertEqual(call(PC_PORT, "GET", "/api/export/shows.csv")[0], 503)

    def test_not_a_number_becomes_no_data(self):
        self.stubs.module("wna.analysis.besttimes",
                          heatmap=lambda conn, now=None: {"status": "ok", "cells": [{"score": float("nan")}], "x": float("inf")})
        status, headers, body = call(PC_PORT, "GET", "/api/besttimes")
        self.assertEqual(status, 200)
        self.assertNotIn(b"NaN", body)
        data = json.loads(body)
        self.assertIsNone(data["cells"][0]["score"])
        self.assertIsNone(data["x"])

    def test_token_status_survives_a_missing_collector(self):
        self.stubs.set_raw("wna.collect.whatnot", None)
        status, data = get_json(PC_PORT, "/api/status")
        self.assertEqual(status, 200)
        self.assertIsNone(data["token"]["set"])
        self.assertIn("not installed", data["token"]["error"])
        status, data = send(PC_PORT, "POST", "/api/settings/token", {"token": TOKEN})
        self.assertEqual(status, 503)


class TestSecurity(ServerCase):
    def test_bad_host(self):
        for host in ("evil.example", "127.0.0.1:9999", "localhost", "127.0.0.1.evil.example:%d" % PC_PORT):
            self.assertEqual(call(PC_PORT, "GET", "/", host=host)[0], 403, host)
            self.assertEqual(call(PC_PORT, "GET", "/api/status", host=host)[0], 403, host)
            self.assertEqual(call(PC_PORT, "POST", "/api/notes", body={"live_shows": 3}, host=host)[0], 403, host)
        self.assertEqual(call(PC_PORT, "GET", "/api/status", host="localhost:%d" % PC_PORT)[0], 200)

    def test_changing_requests_need_header_and_origin(self):
        note = {"live_shows": 3}
        self.assertEqual(send(PC_PORT, "POST", "/api/notes", note, wna=False)[0], 403)
        self.assertEqual(send(PC_PORT, "POST", "/api/notes", note, origin="http://evil.example")[0], 403)
        self.assertEqual(send(PC_PORT, "POST", "/api/notes", note, origin="http://127.0.0.1:9999")[0], 403)
        self.assertEqual(send(PC_PORT, "POST", "/api/notes", note, origin="null")[0], 403)
        self.assertEqual(send(PC_PORT, "POST", "/api/notes", note, origin=None)[0], 403)
        self.assertEqual(send(PC_PORT, "DELETE", "/api/notes/1", wna=False)[0], 403)
        self.assertEqual(send(PC_PORT, "DELETE", "/api/settings/token", origin="http://evil.example")[0], 403)
        self.assertEqual(send(PC_PORT, "POST", "/api/quit", {}, wna=False)[0], 403)
        self.assertEqual(self.conn().execute("SELECT COUNT(*) FROM category_notes").fetchone()[0], 0)
        status, data = send(PC_PORT, "POST", "/api/notes", note)
        self.assertEqual(status, 200)

    def test_settings_get_needs_our_header(self):
        self.assertEqual(call(PC_PORT, "GET", "/api/settings")[0], 403)
        status, data = get_json(PC_PORT, "/api/settings", headers={"X-WNA": "1"})
        self.assertEqual(status, 200)
        self.assertRegex(data["phone"]["pin"], r"^\d{6}$")

    def test_other_methods_refused(self):
        for method in ("PUT", "PATCH", "OPTIONS"):
            self.assertEqual(call(PC_PORT, method, "/api/notes", body={})[0], 405, method)

    def test_oversized_json(self):
        big = {"note": "x" * (server.JSON_MAX + 10)}
        status, data = send(PC_PORT, "POST", "/api/notes", big)
        self.assertEqual(status, 413)
        self.assertIn("too big", data["error"])

    def test_oversized_file_is_refused_before_reading(self):
        s = socket.create_connection(("127.0.0.1", PC_PORT), timeout=10)
        try:
            s.sendall(("POST /api/import/preview HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nOrigin: http://127.0.0.1:%d\r\n"
                       "X-WNA: 1\r\nX-File-Name: big.csv\r\nContent-Length: %d\r\n\r\n"
                       % (PC_PORT, PC_PORT, server.IMPORT_MAX + 1)).encode("ascii"))
            answer = b""
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                answer += chunk
            answer = answer.decode("utf-8", "replace")
        finally:
            s.close()
        self.assertIn("413", answer.split("\r\n")[0])
        self.assertIn("20 MB", answer)

    def test_bad_json(self):
        for raw in (b"{not json", b"[1,2]", b'"text"', b'{"live_shows": NaN}', b"\xff\xfe"):
            status, headers, body = call(PC_PORT, "POST", "/api/notes", raw=raw, headers={"Content-Type": "application/json"})
            self.assertEqual(status, 400, raw)
        status, headers, body = call(PC_PORT, "POST", "/api/notes", raw=b"{}", headers={"Transfer-Encoding": "chunked"})
        self.assertEqual(status, 400)


class TestToken(ServerCase):
    def setUp(self):
        self.stubs.token = None

    def all_answers(self):
        out = []
        for path in ("/", "/api/status", "/api/overview", "/api/category", "/api/me", "/api/besttimes", "/api/products",
                     "/api/future", "/api/live", "/api/notes", "/api/collect", "/api/export/shows.csv"):
            out.append((path, call(PC_PORT, "GET", path)))
        out.append(("/api/settings", call(PC_PORT, "GET", "/api/settings", headers={"X-WNA": "1"})))
        return out

    def test_token_is_never_echoed(self):
        status, headers, body = call(PC_PORT, "POST", "/api/settings/token", body={"token": "Bearer " + TOKEN})
        self.assertEqual(status, 200)
        self.assertNotIn(TOKEN.encode(), body)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["token"], {"set": True, "looks_valid": True})
        self.assertEqual(self.stubs.token, TOKEN)
        for path, (status, headers, body) in self.all_answers():
            self.assertNotIn(TOKEN.encode(), body, path)
            self.assertNotIn(TOKEN, json.dumps(headers), path)
        self.assertFalse(any(TOKEN in str(line) for line in self.logs))
        self.assertFalse(paths.token_path().exists(), "the server itself never writes the token file")
        status, data = send(PC_PORT, "DELETE", "/api/settings/token")
        self.assertEqual((status, data["token"]["set"]), (200, False))
        self.assertIsNone(self.stubs.token)

    def test_bad_token_gets_a_plain_message(self):
        status, data = send(PC_PORT, "POST", "/api/settings/token", {"token": "hello"})
        self.assertEqual(status, 400)
        self.assertIn("doesn't look like", data["error"])
        self.assertIsNone(self.stubs.token)
        for bad in ({}, {"token": ""}, {"token": 5}, {"token": None}, {"token": TOKEN, "x": 1}, {"token": "x" * 3000}):
            self.assertEqual(send(PC_PORT, "POST", "/api/settings/token", bad)[0], 400, bad)

    def test_failed_save_does_not_leak_the_token(self):
        status, headers, body = call(PC_PORT, "POST", "/api/settings/token", body={"token": "wn_raise_please_0000"})
        self.assertEqual(status, 503)
        self.assertNotIn(TOKEN.encode(), body)
        self.assertNotIn(b"wn_raise_please_0000", body)
        self.assertIn(b"could not be saved", body)
        self.assertFalse(any(TOKEN in str(line) for line in self.logs))

    def test_anything_shaped_like_a_token_is_blanked(self):
        self.stubs.module("wna.analysis.verdict", overview=lambda conn, now=None: {"status": "ok", "headline": "oops " + TOKEN})
        try:
            status, headers, body = call(PC_PORT, "GET", "/api/overview")
        finally:
            self.stubs.install()
        self.assertNotIn(TOKEN.encode(), body)
        self.assertIn(b"wn_[hidden]", body)


class TestNotesApi(ServerCase):
    def test_add_list_delete(self):
        status, data = send(PC_PORT, "POST", "/api/notes", {"live_shows": 31, "top_viewers": 420, "note": "Friday night"})
        self.assertEqual(status, 200)
        first = data["id"]
        status, data = send(PC_PORT, "POST", "/api/notes", {"game": "pokemon", "live_shows": 250, "top_viewers": None,
                                                           "noted_at": "2026-11-20T01:30:00Z"})
        self.assertEqual(status, 200)
        status, data = get_json(PC_PORT, "/api/notes?days=3650")
        self.assertEqual(status, 200)
        self.assertTrue(data["can_delete"])
        by_id = {n["id"]: n for n in data["notes"]}
        self.assertEqual(by_id[first]["live_shows"], 31)
        self.assertEqual(by_id[first]["game_label"], "Yu-Gi-Oh")
        poke = [n for n in data["notes"] if n["game"] == "pokemon"][0]
        self.assertIsNone(poke["top_viewers"], "not counted stays no data")
        self.assertEqual(poke["noted_at"], "2026-11-20T01:30:00Z")
        self.assertEqual(poke["noted_local"], "Thu 2026-11-19 19:30")        # Central time on screen
        status, data = send(PC_PORT, "DELETE", "/api/notes/%d" % first)
        self.assertEqual((status, data["ok"]), (200, True))
        status, data = send(PC_PORT, "DELETE", "/api/notes/%d" % first)
        self.assertEqual((status, data["ok"]), (200, False))
        self.assertNotIn(first, {n["id"] for n in get_json(PC_PORT, "/api/notes?days=3650")[1]["notes"]})
        self.assertEqual(send(PC_PORT, "DELETE", "/api/notes/abc")[0], 404)

    def test_bad_values(self):
        before = self.conn().execute("SELECT COUNT(*) FROM category_notes").fetchone()[0]
        for bad in ({"live_shows": -1}, {"live_shows": 100001}, {"live_shows": "12"}, {"live_shows": 3.5},
                    {"live_shows": True}, {"top_viewers": -5}, {"top_viewers": [1]}, {"game": "magic", "live_shows": 1},
                    {"live_shows": 1, "noted_at": "next tuesday"}, {"live_shows": 1, "noted_at": "2099-01-01T00:00:00Z"},
                    {"live_shows": 1, "noted_at": "1999-01-01T00:00:00Z"}, {"live_shows": 1, "note": "x" * 501},
                    {"live_shows": 1, "note": 7}, {"live_shows": 1, "buyer": "someone"}, {}, {"note": "   "}):
            status, data = send(PC_PORT, "POST", "/api/notes", bad)
            self.assertEqual(status, 400, bad)
            self.assertTrue(data["error"])
        self.assertEqual(self.conn().execute("SELECT COUNT(*) FROM category_notes").fetchone()[0], before)

    def test_zero_is_a_real_value(self):
        status, data = send(PC_PORT, "POST", "/api/notes", {"live_shows": 0, "top_viewers": 0})
        self.assertEqual(status, 200)
        row = self.conn().execute("SELECT live_shows, top_viewers FROM category_notes WHERE id=?", (data["id"],)).fetchone()
        self.assertEqual((row[0], row[1]), (0, 0))


class TestImport(ServerCase):
    FILE = b"id,amount\n1,500\n2,750\nabc,100\n"

    def preview(self, raw=None, name="weekly%20report.csv"):
        return send(PC_PORT, "POST", "/api/import/preview", raw=self.FILE if raw is None else raw,
                    headers={"X-File-Name": name, "Content-Type": "application/octet-stream"})

    def test_preview_then_commit(self):
        self.before = self.conn().execute("SELECT COUNT(*) FROM imports").fetchone()[0]
        status, p = self.preview()
        self.assertEqual(status, 200)
        self.assertEqual((p["rows_new"], p["rows_dup"], p["rows_bad"]), (2, 0, 1))
        self.assertEqual(p["file_name"], "weekly report.csv")
        self.assertEqual(p["problems"][0]["row"], 4)
        self.assertRegex(p["preview_id"], r"^[0-9a-f]{24}$")
        c = self.conn()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM imports").fetchone()[0], self.before, "a preview writes nothing")
        status, done = send(PC_PORT, "POST", "/api/import/commit", {"preview_id": p["preview_id"]})
        self.assertEqual(status, 200)
        self.assertEqual(done["rows_new"], 2)
        self.assertIsNotNone(done["import_id"])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM imports").fetchone()[0], self.before + 1)
        status, again = send(PC_PORT, "POST", "/api/import/commit", {"preview_id": p["preview_id"]})
        self.assertEqual(status, 400, "a preview can be imported once")
        status, p2 = self.preview()
        self.assertEqual((p2["rows_new"], p2["rows_dup"]), (0, 2), "the same file again is all duplicates")

    def test_one_importer_call_per_preview(self):
        # the server no longer asks "what is this file?" and then "preview it": that read the file twice
        del self.stubs.calls[:]
        self.assertEqual(self.preview(raw=b"id,amount\n31,100\n")[0], 200)
        self.assertEqual([c[0] for c in self.stubs.calls if c[0].startswith("import_")], ["import_preview"])

    def test_bad_previews(self):
        status, data = self.preview(raw=b"hello,world\n1,2\n")
        self.assertEqual(status, 400)
        self.assertIn("doesn't look like", data["error"])
        self.assertEqual(self.preview(raw=b"")[0], 400)
        for bad in ({}, {"preview_id": "nope"}, {"preview_id": "0" * 24}, {"preview_id": 5}, {"preview_id": "0" * 24, "x": 1}):
            status, data = send(PC_PORT, "POST", "/api/import/commit", bad)
            self.assertEqual(status, 400, bad)

    def test_file_name_is_cleaned(self):
        status, p = self.preview(name="..%2F..%2Fsecret%5Cevil%0A.csv")
        self.assertEqual(status, 200)
        self.assertEqual(p["file_name"], "evil.csv")

    def test_preview_expires(self):
        status, p = self.preview(raw=b"id,amount\n77,100\n")
        with server.APP.previews_lock:
            exp, name, data = server.APP.previews[p["preview_id"]]
            server.APP.previews[p["preview_id"]] = (time.monotonic() - 1, name, data)
        status, data = send(PC_PORT, "POST", "/api/import/commit", {"preview_id": p["preview_id"]})
        self.assertEqual(status, 400)
        self.assertIn("expired", data["error"])

    def test_only_a_few_previews_are_kept(self):
        ids = [self.preview(raw=b"id,amount\n%d,100\n" % (900 + i))[1]["preview_id"] for i in range(server.PREVIEW_SLOTS + 2)]
        self.assertLessEqual(len(server.APP.previews), server.PREVIEW_SLOTS)
        self.assertEqual(send(PC_PORT, "POST", "/api/import/commit", {"preview_id": ids[0]})[0], 400)
        self.assertEqual(send(PC_PORT, "POST", "/api/import/commit", {"preview_id": ids[-1]})[0], 200)


class TestSettingsEventsCollect(ServerCase):
    def test_settings(self):
        status, data = send(PC_PORT, "POST", "/api/settings", {"timezone": "America/Denver", "baseline_weeks": 6})
        self.assertEqual(status, 200)
        self.assertEqual((data["timezone"], data["baseline_weeks"]), ("America/Denver", 6))
        self.assertEqual(get_json(PC_PORT, "/api/status")[1]["timezone"], "America/Denver")
        for bad in ({"timezone": "Europe/Paris"}, {"timezone": 5}, {"baseline_weeks": 3}, {"baseline_weeks": 27},
                    {"baseline_weeks": "8"}, {"baseline_weeks": True}, {"baseline_weeks": 8.5}, {"new_pin": "yes"},
                    {"token": TOKEN}, {"timezone": "America/Chicago", "baseline_weeks": 99}):
            status, data = send(PC_PORT, "POST", "/api/settings", bad)
            self.assertEqual(status, 400, bad)
        self.assertEqual(get_json(PC_PORT, "/api/status")[1]["timezone"], "America/Denver", "a refused change changes nothing")
        send(PC_PORT, "POST", "/api/settings", {"timezone": "America/Chicago", "baseline_weeks": 8})

    def test_new_pin(self):
        old = server.APP.phone.pin
        status, data = send(PC_PORT, "POST", "/api/settings", {"new_pin": True})
        self.assertEqual(status, 200)
        self.assertRegex(data["phone"]["pin"], r"^\d{6}$")
        self.assertEqual(data["phone"]["pin"], server.APP.phone.pin)
        self.assertEqual(json.loads(paths.phone_path().read_text(encoding="utf-8"))["pin"], server.APP.phone.pin)
        self.assertTrue(old)

    def test_events(self):
        status, data = send(PC_PORT, "POST", "/api/events", {"kind": "banlist", "title": "Banlist (typed in)",
                                                            "start_date": "2027-01-05", "game": "yugioh"})
        self.assertEqual(status, 200)
        eid = data["id"]
        row = self.conn().execute("SELECT kind, title, created_by FROM events WHERE id=?", (eid,)).fetchone()
        self.assertEqual(tuple(row), ("banlist", "Banlist (typed in)", "owner"))
        for bad in ({"kind": "party", "title": "x", "start_date": "2027-01-05"}, {"kind": "ycs", "title": "", "start_date": "2027-01-05"},
                    {"kind": "ycs", "title": "x", "start_date": "01/05/2027"}, {"kind": "ycs", "title": "x", "start_date": "2027-02-30"},
                    {"kind": "ycs", "title": "x", "start_date": "2027-01-05", "end_date": "2027-01-01"},
                    {"kind": "ycs", "title": "x", "start_date": "2027-01-05", "game": "chess"},
                    {"kind": "ycs", "title": "x" * 201, "start_date": "2027-01-05"},
                    {"kind": "ycs", "title": "x", "start_date": "2027-01-05", "weight": 5}):
            self.assertEqual(send(PC_PORT, "POST", "/api/events", bad)[0], 400, bad)
        self.assertEqual(send(PC_PORT, "DELETE", "/api/events/%d" % eid), (200, {"ok": True}))
        self.assertEqual(send(PC_PORT, "DELETE", "/api/events/%d" % eid), (200, {"ok": False}))

    def test_collect(self):
        self.stubs.collect_gate.clear()
        status, data = send(PC_PORT, "POST", "/api/collect", {"backfill": True})
        self.assertEqual(status, 202)
        self.assertTrue(data["collect"]["running"])
        status, data = send(PC_PORT, "POST", "/api/collect", {"backfill": False})
        self.assertEqual(status, 409, "one collection at a time")
        self.assertIn("already running", data["error"])
        self.stubs.collect_gate.set()
        for _ in range(100):
            status, data = get_json(PC_PORT, "/api/collect")
            if not data["collect"]["running"]:
                break
            time.sleep(0.05)
        c = data["collect"]
        self.assertFalse(c["running"])
        self.assertIs(c["ok"], False)
        self.assertIn("1 of 2 sources had a problem", c["message"])
        self.assertEqual([r["source"] for r in c["results"]], ["calendar", "whatnot_api"])
        self.assertIn(("collect_all", True), self.stubs.calls)
        for bad in ({"backfill": "yes"}, {"other": True}):
            self.assertEqual(send(PC_PORT, "POST", "/api/collect", bad)[0], 400, bad)

    def test_backfill_progress_reads_the_collectors_note(self):
        c = self.conn()
        self.stubs.set_raw("wna.collect.tcgcsv", None)             # the collector is not there: read its note
        self.addCleanup(self.stubs.install)
        self.addCleanup(lambda: sys.modules.pop("wna.collect.tcgcsv", None))
        self.assertIsNone(server.backfill_status(c)["weeks_done"], "nothing recorded = no data, not 0")
        db.set_meta(c, "tcgcsv_archive.done_days", json.dumps(["2024-02-14", "2024-02-21", "2024-02-28"]))
        st = server.backfill_status(c)
        self.assertEqual(st["weeks_done"], 3)
        self.assertGreater(st["weeks_total"], 100)
        self.assertFalse(st["finished"])
        db.set_meta(c, "tcgcsv_archive.done_days", "2024-02-14,2024-02-21")
        self.assertEqual(server.backfill_status(c)["weeks_done"], 2)
        db.set_meta(c, "tcgcsv_archive.done_days", None)

    def test_backfill_progress_asks_the_collector(self):
        self.stubs.module("wna.collect.tcgcsv", backfill_status=lambda conn: {
            "total": 148, "done": 58, "missing": 2, "bad": 1, "remaining": 87, "complete": False})
        self.addCleanup(lambda: sys.modules.pop("wna.collect.tcgcsv", None))
        st = get_json(PC_PORT, "/api/status")[1]["backfill"]
        self.assertEqual((st["weeks_total"], st["weeks_done"], st["finished"]), (148, 61, False))
        self.assertEqual((st["weeks_not_published"], st["weeks_unreadable"]), (2, 1))
        self.stubs.module("wna.collect.tcgcsv", backfill_status=lambda conn: {
            "total": 148, "done": 0, "missing": 0, "bad": 0, "remaining": 148, "complete": False})
        st = get_json(PC_PORT, "/api/status")[1]["backfill"]
        self.assertIsNone(st["weeks_done"])
        self.assertFalse(st["started"])


class TestPhone(ServerCase):
    def login(self, pin=None):
        status, headers, body = call(PHONE_PORT, "POST", "/api/login", body={"pin": pin or server.APP.phone.pin})
        return status, headers, json.loads(body)

    def cookie(self):
        status, headers, data = self.login()
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", headers["set-cookie"])
        self.assertIn("SameSite=Strict", headers["set-cookie"])
        return headers["set-cookie"].split(";")[0]

    def setUp(self):
        server.APP.phone.new_pin()          # clears any lock and every session

    def test_needs_the_pin(self):
        status, headers, body = call(PHONE_PORT, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"PIN", body)
        self.assertNotIn(b"app.js", body)
        self.assertIn("content-security-policy", headers)
        for path in ("/api/overview", "/api/status", "/api/notes", "/api/settings", "/api/export/shows.csv"):
            status, data = get_json(PHONE_PORT, path)
            self.assertEqual(status, 401, path)
            self.assertTrue(data["login"])
        self.assertEqual(call(PHONE_PORT, "GET", "/app.js")[0], 404)
        self.assertEqual(call(PHONE_PORT, "GET", "/style.css")[0], 200)
        self.assertEqual(send(PHONE_PORT, "POST", "/api/notes", {"live_shows": 3})[0], 401)

    def test_wrong_pin_then_lockout(self):
        right = server.APP.phone.pin
        wrong = "%06d" % ((int(right) + 1) % 1000000)
        for _ in range(4):
            status, headers, data = self.login(wrong)
            self.assertEqual(status, 401)
            self.assertEqual(data["error"], "Wrong PIN.")
        status, headers, data = self.login(wrong)
        self.assertEqual(status, 429, "the 5th wrong PIN locks the login")
        self.assertIn("5 minutes", data["error"])
        status, headers, data = self.login(right)
        self.assertEqual(status, 429, "even the right PIN is refused while locked")
        self.assertNotIn("set-cookie", headers)
        self.assertTrue(server.APP.phone.status()["locked"])
        send(PC_PORT, "POST", "/api/settings", {"new_pin": True})       # New PIN on the PC unlocks
        self.assertEqual(self.login()[0], 200)

    def test_bad_login_bodies(self):
        for bad in ({}, {"pin": 123456}, {"pin": "1" * 30}, {"pin": server.APP.phone.pin, "x": 1}):
            self.assertEqual(send(PHONE_PORT, "POST", "/api/login", bad)[0], 400, bad)
        self.assertEqual(send(PHONE_PORT, "POST", "/api/login", {"pin": server.APP.phone.pin}, wna=False)[0], 403)
        self.assertEqual(send(PHONE_PORT, "POST", "/api/login", {"pin": server.APP.phone.pin}, origin="http://evil.example")[0], 403)

    def test_logged_in_phone_reads_everything(self):
        ck = self.cookie()
        status, headers, body = call(PHONE_PORT, "GET", "/", cookie=ck)
        self.assertIn(b"app.js", body)
        for path in ("/api/overview", "/api/category", "/api/me", "/api/besttimes", "/api/products", "/api/future",
                     "/api/live", "/api/notes", "/api/collect"):
            self.assertEqual(get_json(PHONE_PORT, path, cookie=ck)[0], 200, path)
        self.assertEqual(call(PHONE_PORT, "GET", "/api/export/shows.csv", cookie=ck)[0], 200)
        status, data = get_json(PHONE_PORT, "/api/status", cookie=ck)
        self.assertEqual(data["client"], "phone")
        self.assertEqual(data["phone"], {"enabled": True})
        self.assertNotIn(server.APP.phone.pin, json.dumps(data))
        self.assertFalse(get_json(PHONE_PORT, "/api/notes", cookie=ck)[1]["can_delete"])
        self.assertEqual(call(PHONE_PORT, "GET", "/api/settings", cookie=ck, headers={"X-WNA": "1"})[0], 404)

    def test_phone_can_add_notes_and_nothing_else(self):
        ck = self.cookie()
        status, data = send(PHONE_PORT, "POST", "/api/notes", {"live_shows": 28, "top_viewers": 300}, cookie=ck)
        self.assertEqual(status, 200)
        note_id = data["id"]
        self.assertEqual(send(PHONE_PORT, "POST", "/api/notes", {"live_shows": -4}, cookie=ck)[0], 400)
        before = (self.stubs.token, db.tz(self.conn()), server.APP.phone.pin)
        refused = [("POST", "/api/settings", {"timezone": "America/Denver"}), ("POST", "/api/settings", {"new_pin": True}),
                   ("POST", "/api/settings/token", {"token": TOKEN}), ("DELETE", "/api/settings/token", None),
                   ("POST", "/api/collect", {"backfill": False}), ("POST", "/api/import/commit", {"preview_id": "0" * 24}),
                   ("POST", "/api/events", {"kind": "ycs", "title": "x", "start_date": "2027-01-05"}),
                   ("DELETE", "/api/events/1", None), ("DELETE", "/api/notes/%d" % note_id, None), ("POST", "/api/quit", {})]
        for method, path, body in refused:
            status, data = send(PHONE_PORT, method, path, body, cookie=ck)
            self.assertEqual(status, 403, "%s %s" % (method, path))
            self.assertIn("phone", data["error"])
        status, data = send(PHONE_PORT, "POST", "/api/import/preview", raw=b"id,amount\n1,1\n", cookie=ck,
                            headers={"X-File-Name": "a.csv"})
        self.assertEqual(status, 403)
        self.assertEqual((self.stubs.token, db.tz(self.conn()), server.APP.phone.pin), before)
        self.assertEqual(self.conn().execute("SELECT COUNT(*) FROM category_notes WHERE id=?", (note_id,)).fetchone()[0], 1)
        self.assertEqual(get_json(PC_PORT, "/api/status")[0], 200, "the PC page is still up (no quit)")

    def test_phone_host_and_origin_checks(self):
        ck = self.cookie()
        self.assertEqual(call(PHONE_PORT, "GET", "/", host="evil.example:%d" % PHONE_PORT, cookie=ck)[0], 403)
        self.assertEqual(call(PHONE_PORT, "GET", "/api/status", host="pc.evil.ts.net:%d" % PHONE_PORT, cookie=ck)[0], 403)
        self.assertEqual(send(PHONE_PORT, "POST", "/api/notes", {"live_shows": 3}, cookie=ck, origin="http://evil.example")[0], 403)
        self.assertEqual(send(PHONE_PORT, "POST", "/api/notes", {"live_shows": 3}, cookie=ck, wna=False)[0], 403)

    def test_logout_and_bad_cookies(self):
        ck = self.cookie()
        self.assertEqual(get_json(PHONE_PORT, "/api/status", cookie=ck)[0], 200)
        self.assertEqual(get_json(PHONE_PORT, "/api/status", cookie="wna_phone=guess")[0], 401)
        status, data = send(PHONE_PORT, "POST", "/api/logout", {}, cookie=ck)
        self.assertEqual(status, 200)
        self.assertEqual(get_json(PHONE_PORT, "/api/status", cookie=ck)[0], 401)

    def test_new_pin_logs_every_phone_out(self):
        ck = self.cookie()
        server.APP.phone.new_pin()
        self.assertEqual(get_json(PHONE_PORT, "/api/status", cookie=ck)[0], 401)

    def test_tailscale_range(self):
        from wna import phone
        self.assertTrue(phone.is_tailscale("100.64.0.1"))
        self.assertTrue(phone.is_tailscale("100.127.255.254"))
        for ip in ("100.63.255.255", "100.128.0.1", "192.168.1.5", "127.0.0.1", "", None, "abc"):
            self.assertFalse(phone.is_tailscale(ip), ip)


class TestRealParts(ServerCase):
    """The real analysis / collector / importer code (whatever exists right now) against an empty database:
    every page answers with JSON, 200 or a plain-words 503, and the server stays up. Nothing here collects."""
    stub_all = False

    def test_every_get_answers(self):
        for path in ("/api/status", "/api/overview", "/api/category", "/api/me", "/api/besttimes", "/api/products",
                     "/api/future", "/api/live", "/api/notes", "/api/collect"):
            status, headers, body = call(PC_PORT, "GET", path)
            self.assertIn(status, (200, 503), "%s -> %s %s" % (path, status, body[:300]))
            data = json.loads(body)
            self.assertIsInstance(data, dict)
            if status == 503:
                self.assertTrue(data["error"])
        for name in server.EXPORTS:
            status, headers, body = call(PC_PORT, "GET", "/api/export/%s.csv" % name)
            self.assertIn(status, (200, 503), name)
        self.assertEqual(call(PC_PORT, "GET", "/")[0], 200)

    def test_real_token_status_shape(self):
        status, data = get_json(PC_PORT, "/api/status")
        self.assertIn(data["token"].get("set"), (True, False, None))
        self.assertFalse(data["token"].get("set"), "a fresh temp folder has no token")


# ---------------------------------------------------------------------------------------------
# Demo server for screenshots (sample data from tests/fixtures/app; not the real app's numbers)
# ---------------------------------------------------------------------------------------------
def demo(argv):
    port = int(argv[argv.index("--demo") + 1])
    phone_port = int(argv[argv.index("--phone-port") + 1]) if "--phone-port" in argv else 0
    empty = "--empty" in argv
    tmp = tempfile.mkdtemp(prefix="wna_demo_")
    os.environ["WNA_DATA"] = tmp
    stubs = Stubs(empty=empty).install()
    httpd = server.start(tmp, port=port, phone_port=phone_port, phone_host="127.0.0.1" if phone_port else None,
                         background=False)
    if not empty:
        conn = db.connect()
        stubs.token = TOKEN
        for src in ("whatnot_api", "tcgcsv_daily", "newsbot", "calendar"):
            db.finish_run(conn, db.start_run(conn, src), ok=True, rows=12)
        with conn:
            conn.execute("INSERT INTO runs(source, started_at, finished_at, ok, rows) VALUES('google_trends', "
                         "'2026-07-01T15:00:00Z', '2026-07-01T15:00:05Z', 1, 200)")
        db.set_meta(conn, "tcgcsv_archive.done_days", json.dumps(["2024-02-14", "2024-02-21", "2024-02-28"] * 20))
        notes.add_note(conn, None, "yugioh", 31, 420, "Friday night, two big breakers live")
        notes.add_note(conn, None, "pokemon", 260, None, None)
        notes.add_note(conn, None, "yugioh", None, 380, None)
        conn.close()
    print("demo on http://127.0.0.1:%d/ (data: %s)%s" % (
        port, tmp, " phone on %d, PIN %s" % (phone_port, server.APP.phone.pin) if phone_port else ""), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop(httpd)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    if "--demo" in sys.argv:
        demo(sys.argv)
    else:
        unittest.main()
