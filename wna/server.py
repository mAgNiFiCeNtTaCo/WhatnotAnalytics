"""WhatnotAnalytics web server (Python standard library only).

    python -m wna.server [--port 5590] [--data DIR] [--no-phone] [--open]

What it does:
  1. Serves the page (web/) and its JSON on http://127.0.0.1:5590 (this PC only).
  2. The phone page: the same page on this PC's Tailscale address only (port 5591) behind a 6-digit PIN
     (wna/phone.py). The phone can read everything and add notes; nothing else.
  3. Runs the live-show watcher (wna.collect.whatnot.LivePoller) while it runs, and a once-a-day safety net:
     when no collection has run for 30 hours it runs one itself, in the background, at low priority.

Every answer comes from another part of the app (analysis, collectors, importers), loaded when asked for. A part
that is missing or fails gives a plain-words error for that one request; the server keeps running.

Safety (pattern from Yugioh_NewsBot newsbot/server.py and YGOMath ygomath/server.py):
  - only requests for our own Host are answered; changing requests (POST, DELETE) also need the header
    `X-WNA: 1` and our own Origin, so no other web page can drive the app;
  - a strict Content-Security-Policy, no outside scripts or fonts, request size caps;
  - the Whatnot token is never read here (only wna.collect.whatnot touches it), never returned, and anything
    shaped like a token is blanked out of every answer and log line.
"""
import argparse
import csv
import importlib
import io
import json
import math
import os
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
import traceback
import urllib.parse
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, db, notes, paths, timeutil
from . import phone as phone_mod
from .timeutil import iso, now_utc, parse_iso

SERVER_NAME = "WhatnotAnalytics"
HEADER = "X-WNA"
JSON_MAX = 16 * 1024                 # largest JSON body we read
IMPORT_MAX = 20 * 1024 * 1024        # largest file for the Import tab
PREVIEW_KEEP = 15 * 60               # seconds a dry-run preview stays ready to import
PREVIEW_SLOTS = 3
SAFETY_HOURS = 30                    # no collection for this long -> the server runs one itself
SAFETY_CHECK = 15 * 60               # seconds between looks
BACKFILL_START = date(2024, 2, 8)

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")
TOKEN_SHAPE = re.compile(r"wn_[A-Za-z0-9_-]{10,400}")

# URL -> (module, function, what to call it in a message, {query name: (default, lowest, highest)})
ANALYSIS = {
    "/api/overview":  ("wna.analysis.verdict", "overview", "verdict", {}),
    "/api/category":  ("wna.analysis.category", "trends", "category trends", {"weeks": (52, 4, 156)}),
    "/api/market":    ("wna.analysis.market", "market", "all-sellers page", {}),
    "/api/me":        ("wna.analysis.me", "streams", "streams comparison", {"weeks": (12, 1, 104)}),
    "/api/besttimes": ("wna.analysis.besttimes", "heatmap", "best times", {}),
    "/api/plan":      ("wna.analysis.plan", "plan", "best times plan", {}),
    "/api/seasons":   ("wna.analysis.seasons", "seasons", "months and seasons", {}),
    "/api/products":  ("wna.analysis.products", "summary", "products", {}),
    "/api/future":    ("wna.analysis.future", "future", "calendar and forecast", {"days": (60, 7, 365)}),
}
EXPORTS = ("shows", "orders", "category_weekly", "price_index", "trends", "notes", "besttimes", "forecast", "events",
           "market", "months")
EVENT_KINDS = ("release", "banlist", "ycs", "regional", "tournament", "holiday", "shopping", "payday", "tax_season",
               "social_security", "promo", "other")
EVENT_GAMES = ("yugioh", "pokemon", "onepiece", "sports", "all")
COLLECTED = ("whatnot_api", "tcgcsv_daily", "newsbot", "calendar")     # what the daily run collects

LOG = print


def scrub(text):
    """Blank out anything shaped like a Whatnot token."""
    return TOKEN_SHAPE.sub("wn_[hidden]", text)


def log(msg):
    try:
        LOG(scrub(str(msg)))
    except Exception:
        pass


class BadInput(ValueError):
    """A request we refuse with 400 and a plain-words message."""


class Unavailable(Exception):
    """A part of the app that is missing or failed: answered with 503 and a plain-words message."""


class TooBig(Exception):
    """A request body over the cap: answered with 413."""


# ---------------------------------------------------------------------------------------------
# Other parts of the app, loaded only when asked for
# ---------------------------------------------------------------------------------------------
def part(module, attr, label):
    """The function `attr` of `module`, or Unavailable with a message the owner can read."""
    try:
        mod = importlib.import_module(module)
    except ModuleNotFoundError as e:
        if e.name and module.startswith(e.name):
            raise Unavailable("The %s part of the app is not installed yet." % label)
        log("could not load %s:\n%s" % (module, traceback.format_exc(limit=4)))
        raise Unavailable("The %s part of the app could not be loaded (a piece it needs is missing: %s)."
                          % (label, e.name))
    except Exception as e:
        log("could not load %s:\n%s" % (module, traceback.format_exc(limit=4)))
        raise Unavailable("The %s part of the app could not be loaded (%s)." % (label, type(e).__name__))
    fn = getattr(mod, attr, None)
    if fn is None:
        raise Unavailable("The %s part of the app is not finished yet (%s is missing)." % (label, attr))
    return fn


def ask(module, attr, label, *args, **kwargs):
    """Call another part of the app. Its own failure becomes Unavailable; the server never crashes."""
    fn = part(module, attr, label)
    try:
        return fn(*args, **kwargs)
    except (BadInput, Unavailable):
        raise
    except Exception as e:
        log("%s.%s failed:\n%s" % (module, attr, traceback.format_exc(limit=6)))
        detail = scrub(str(e))[:200]
        raise Unavailable("The %s part of the app hit a problem and could not answer (%s%s)."
                          % (label, type(e).__name__, ": " + detail if detail else ""))


def clean(obj):
    """JSON-ready copy: NaN / infinity become None (no data), unknown types become text."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [clean(v) for v in obj]
    if obj is None or isinstance(obj, (str, int, bool)):
        return obj
    return str(obj)


def strict_json(raw):
    def no_const(name):
        raise BadInput("Numbers like %s are not allowed." % name)
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=no_const)
    except BadInput:
        raise
    except (UnicodeDecodeError, ValueError):
        raise BadInput("That was not valid JSON.")


def number_arg(q, name, default, lo, hi):
    v = q.get(name, [None])[0]
    if v in (None, ""):
        return default
    if not re.fullmatch(r"\d{1,6}", v):
        raise BadInput("%s must be a whole number." % name)
    return max(lo, min(hi, int(v)))


def csv_cell(v):
    """One CSV cell. Text that a spreadsheet would run as a formula gets a leading apostrophe."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return v if not isinstance(v, float) or math.isfinite(v) else ""
    s = str(v)
    if s[:1] in ("=", "+", "@", "\t", "\r") or (s[:1] == "-" and not re.fullmatch(r"-\d+(\.\d+)?", s)):
        s = "'" + s
    return s


# ---------------------------------------------------------------------------------------------
# The running app: phone, live watcher, "Collect now", import previews
# ---------------------------------------------------------------------------------------------
class Collector:
    """"Collect now" and the safety net: one collection at a time, in a background thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.state = {"running": False, "backfill": False, "started_at": None, "finished_at": None, "ok": None,
                      "message": "", "results": [], "by": None}

    def status(self):
        with self.lock:
            return json.loads(json.dumps(self.state))

    def start(self, backfill=False, by="owner"):
        with self.lock:
            if self.state["running"]:
                return False
            self.stop.clear()
            self.state = {"running": True, "backfill": bool(backfill), "started_at": iso(now_utc()),
                          "finished_at": None, "ok": None, "results": [], "by": by,
                          "message": "Collecting..." + (" then continuing the price history download." if backfill else "")}
        threading.Thread(target=self._run, args=(bool(backfill), by), daemon=True, name="wna-collect").start()
        return True

    def ask_stop(self):
        with self.lock:
            if not self.state["running"]:
                return False
            self.state["message"] = "Stopping after the current step..."
        self.stop.set()
        return True

    def _run(self, backfill, by):
        # Always below normal, like the scheduled run: "Collect now" may be pressed in the middle of a stream.
        _low_priority_thread()
        ok, msg, results = False, "", []
        try:
            res = ask("wna.run", "collect_all", "collector", db.connect, backfill=backfill, stop=self.stop)
            for r in res if isinstance(res, list) else []:
                if isinstance(r, dict):
                    results.append({"source": str(r.get("source") or r.get("name") or ""), "ok": bool(r.get("ok")),
                                    "rows": r.get("rows") if isinstance(r.get("rows"), int) else None,
                                    "message": scrub(str(r.get("message") or ""))[:300]})
            bad = [r for r in results if not r["ok"]]
            ok = not bad
            msg = "Done." if ok else "Done, but %d of %d sources had a problem (see the list below)." % (
                len(bad), len(results))
            if self.stop.is_set():
                msg = "Stopped. " + msg
        except Unavailable as e:
            msg = str(e)
        except Exception as e:
            log("collect failed:\n" + traceback.format_exc(limit=6))
            msg = "Collecting stopped with an error (%s)." % type(e).__name__
        with self.lock:
            self.state.update(running=False, finished_at=iso(now_utc()), ok=ok, message=msg, results=results)


def _low_priority_thread() -> bool:
    """Below-normal priority for the calling thread on Windows. True when Windows accepted it."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        # Typed on purpose: the thread handle is pointer sized. Passed as a plain int it is cut to 32 bits on
        # 64-bit Windows and the call fails without a word.
        k32.GetCurrentThread.restype = ctypes.c_void_p
        k32.SetThreadPriority.argtypes = (ctypes.c_void_p, ctypes.c_int)
        k32.SetThreadPriority.restype = ctypes.c_int
        return bool(k32.SetThreadPriority(k32.GetCurrentThread(), -1))      # THREAD_PRIORITY_BELOW_NORMAL
    except Exception:
        return False


class App:
    def __init__(self):
        self.phone = None
        self.phone_thread = None
        self.poller = None
        self.poller_note = "The live watcher is off."
        self.collector = Collector()
        self.previews = {}                 # preview_id -> (expires monotonic, file name, bytes)
        self.previews_lock = threading.Lock()
        self.stop = threading.Event()
        self.pc_server = None

    def keep_preview(self, name, data):
        with self.previews_lock:
            now = time.monotonic()
            for k in [k for k, v in self.previews.items() if v[0] < now]:
                del self.previews[k]
            while len(self.previews) >= PREVIEW_SLOTS:
                del self.previews[min(self.previews, key=lambda k: self.previews[k][0])]
            pid = secrets.token_hex(12)
            self.previews[pid] = (now + PREVIEW_KEEP, name, data)
            return pid

    def take_preview(self, pid, remove=False):
        with self.previews_lock:
            hit = self.previews.get(pid)
            if not hit or hit[0] < time.monotonic():
                self.previews.pop(pid, None)
                return None
            if remove:
                del self.previews[pid]
            return hit[1], hit[2]

    def live_state(self):
        if self.poller is not None:
            try:
                st = self.poller.state()
                if isinstance(st, dict):
                    return st
            except Exception:
                log("live watcher state failed:\n" + traceback.format_exc(limit=4))
                return _no_live("The live watcher hit a problem.")
        return _no_live(self.poller_note)


def _no_live(note):
    return {"token": None, "live": False, "show": None, "orders": [], "paid_count": None, "paid_cents": None,
            "giveaways": None, "checked_at": None, "error": note}


APP = App()


def token_status():
    try:
        st = ask("wna.collect.whatnot", "token_status", "Whatnot collector")
        return {"set": bool(st.get("set")), "looks_valid": bool(st.get("looks_valid"))}
    except Unavailable as e:
        return {"set": None, "looks_valid": None, "error": str(e)}
    except Exception:
        return {"set": None, "looks_valid": None, "error": "The Whatnot collector gave an answer the app can't read."}


def backfill_status(conn, now=None):
    """Progress of the one-time TCGplayer price history download: weeks done out of the weeks since 2024-02-08.
    Asked from the collector (wna.collect.tcgcsv.backfill_status); when that is not there, read from its
    progress note in `meta` (tcgcsv_archive.done_days)."""
    now = now or now_utc()
    try:
        st = ask("wna.collect.tcgcsv", "backfill_status", "price collector", conn)
        total, left = int(st["total"]), int(st["remaining"])
        started = total - left > 0
        return {"weeks_total": total, "weeks_done": total - left if started else None, "started": started,
                "finished": bool(st.get("complete")) and total > 0, "weeks_not_published": int(st.get("missing") or 0),
                "weeks_unreadable": int(st.get("bad") or 0), "last_updated": db.last_updated(conn, "tcgcsv_archive")}
    except (Unavailable, KeyError, TypeError, ValueError):
        pass
    total = max(0, (now.date() - BACKFILL_START).days // 7 + 1)
    raw = db.get_meta(conn, "tcgcsv_archive.done_days")
    done = None
    if raw:
        try:
            v = json.loads(raw)
            days = list(v) if isinstance(v, (list, dict)) else None
        except ValueError:
            days = [d for d in re.split(r"[,\s]+", raw) if d]
        if days is not None:
            done = len([d for d in days if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(d))])
    last = db.last_updated(conn, "tcgcsv_archive")
    return {"weeks_total": total, "weeks_done": done, "started": done is not None,
            "finished": bool(db.get_meta(conn, "tcgcsv_archive.finished")) or (done is not None and done >= total),
            "last_updated": last}


def last_collection(conn):
    marks = ",".join("?" * len(COLLECTED))
    return conn.execute("SELECT MAX(started_at) FROM runs WHERE source IN (%s)" % marks, COLLECTED).fetchone()[0]


def status(conn, is_phone):
    out = {"version": __version__, "client": "phone" if is_phone else "pc", "now": iso(now_utc()),
           "timezone": db.tz(conn), "baseline_weeks": db.get_setting(conn, "baseline_weeks"),
           "sources": db.source_status(conn), "token": token_status(), "backfill": backfill_status(conn),
           "collect": APP.collector.status(), "last_collection": last_collection(conn),
           "phone": APP.phone.status() if APP.phone else {"enabled": False}}
    if is_phone:
        out["phone"] = {"enabled": True}
    return out


def safety_net(app):
    """Once a day at most: when nothing has been collected for 30 hours, collect in the background."""
    tried_at = None
    if app.stop.wait(60):
        return
    while not app.stop.is_set():
        try:
            conn = db.connect()
            try:
                last = last_collection(conn)
            finally:
                conn.close()
            now = now_utc()
            old = last is None or now - parse_iso(last) > timedelta(hours=SAFETY_HOURS)
            if old and (tried_at is None or now - tried_at > timedelta(hours=6)):
                tried_at = now
                if app.collector.start(backfill=False, by="safety net"):
                    log("No collection for %d hours: collecting now (safety net)." % SAFETY_HOURS)
        except Exception:
            log("safety net check failed:\n" + traceback.format_exc(limit=4))
        app.stop.wait(SAFETY_CHECK)


# ---------------------------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------------------------
class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False   # a second copy must fail loudly, never share the port
    request_queue_size = 64

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return                 # the browser went away: not worth a log line
        log("request failed:\n" + traceback.format_exc(limit=6))


class Handler(BaseHTTPRequestHandler):
    server_version = SERVER_NAME
    sys_version = ""
    protocol_version = "HTTP/1.1"
    phone = False
    timeout = 30          # a half-sent request can't hold a server thread forever
    HEADER = HEADER
    BadInput = BadInput

    def log_message(self, fmt, *args):
        pass   # quiet: the log is for errors and starts

    # -- answers ---------------------------------------------------------------------------
    def _send(self, code, body, ctype, extra=None, cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", CSP)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if code >= 400 and "Connection" not in (extra or {}):
            # a refused request may leave its body unread: never read it as the next request
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, code, obj, extra=None):
        text = scrub(json.dumps(clean(obj), allow_nan=False))
        self._send(code, text.encode("utf-8"), "application/json; charset=utf-8", extra)

    def send_text(self, code, text):
        self.close_connection = True
        self._send(code, text.encode("utf-8"), "text/plain; charset=utf-8", {"Connection": "close"})

    # -- who is asking ---------------------------------------------------------------------
    def own_hosts(self):
        port = self.server.server_address[1]
        return {"127.0.0.1:%d" % port, "localhost:%d" % port}

    def host_ok(self):
        return (self.headers.get("Host") or "").lower() in self.own_hosts()

    def change_ok(self):
        """A changing request must come from our own page: our Host, our Origin and the X-WNA header (which a
        page on another site cannot add without asking us first, and we never say yes)."""
        origin = self.headers.get("Origin")
        return (self.host_ok() and self.headers.get(HEADER) == "1" and origin is not None
                and origin.lower() in {"http://" + h for h in self.own_hosts()})

    # -- files -----------------------------------------------------------------------------
    def serve_web(self, rel):
        if rel == "favicon.ico":
            rel = "wna.ico"
        if not re.fullmatch(r"[a-z0-9_-]+\.[a-z]+", rel):
            return self.send_text(404, "Not found")
        full = paths.WEB_DIR / rel
        ext = full.suffix.lower()
        if ext not in TYPES or not full.is_file():
            return self.send_text(404, "Not found")
        self._send(200, full.read_bytes(), TYPES[ext], cache="no-cache")

    # -- GET -------------------------------------------------------------------------------
    def do_GET(self):
        self.route()

    def do_HEAD(self):
        self.route()

    def route(self):
        if not self.host_ok():
            return self.send_text(403, "Forbidden")
        self.get_routes()

    def get_routes(self):
        parsed = urllib.parse.urlsplit(self.path)
        path, q = parsed.path, urllib.parse.parse_qs(parsed.query)
        if path in ("/", "/index.html"):
            return self.serve_web("index.html")
        if not path.startswith("/api/"):
            return self.serve_web(path.lstrip("/"))
        if path == "/api/settings" and self.headers.get(HEADER) != "1":     # holds the PIN: our own page only
            return self.send_text(403, "Forbidden")
        self.answer(lambda conn: self.api_get(conn, path, q))

    def answer(self, fn):
        """Open the database, run fn(conn), and turn every kind of failure into a plain-words JSON answer."""
        conn = None
        try:
            conn = db.connect()
            out = fn(conn)
        except BadInput as e:
            return self.send_json(400, {"error": str(e)})
        except notes.NoteError as e:
            return self.send_json(400, {"error": str(e)})
        except TooBig as e:
            return self.send_json(413, {"error": str(e)})
        except Unavailable as e:
            return self.send_json(503, {"error": str(e)})
        except sqlite3.Error as e:
            log("database error on %s: %s" % (self.path, e))
            return self.send_json(503, {"error": "The database is busy or could not be opened. Try again in a moment."})
        except (ConnectionError, TimeoutError):
            raise
        except Exception as e:
            log("unexpected error on %s:\n%s" % (self.path, traceback.format_exc(limit=6)))
            return self.send_json(500, {"error": "Something went wrong inside the app (%s). The details are in the "
                                                 "server log." % type(e).__name__})
        finally:
            if conn is not None:
                conn.close()
        if out is None:
            return self.send_json(404, {"error": "Not found."})
        if isinstance(out, tuple):          # (status, json[, headers]) or ("raw", bytes, type, headers)
            if out[0] == "raw":
                return self._send(200, out[1], out[2], out[3])
            return self.send_json(out[0], out[1], out[2] if len(out) > 2 else None)
        return self.send_json(200, out)

    def api_get(self, conn, path, q):
        if path in ANALYSIS:
            module, attr, label, args = ANALYSIS[path]
            kwargs = {name: number_arg(q, name, *spec) for name, spec in args.items()}
            return self.envelope(ask(module, attr, label, conn, **kwargs), label)
        if path == "/api/live":
            return self.envelope(ask("wna.analysis.live", "view", "live view", conn, APP.live_state()), "live view")
        m = re.fullmatch(r"/api/export/([a-z_]{1,30})\.csv", path)
        if m:
            return self.export(conn, m.group(1))
        if path == "/api/status":
            return status(conn, self.phone)
        if path == "/api/notes":
            return {"notes": notes.list_notes(conn, days=number_arg(q, "days", 60, 1, 3650)),
                    "games": [{"key": g, "label": notes.GAME_LABELS[g]} for g in notes.GAMES],
                    "can_delete": not self.phone}
        if path == "/api/collect":
            return {"collect": APP.collector.status(), "backfill": backfill_status(conn)}
        if path == "/api/settings":
            return self.settings_answer(conn)
        return None

    def envelope(self, out, label):
        if not isinstance(out, dict):
            raise Unavailable("The %s part of the app gave an answer the page can't read." % label)
        return out

    def export(self, conn, name):
        if name not in EXPORTS:
            return None
        out = ask("wna.analysis.export", "table", "CSV export", conn, name)
        try:
            headers, rows = out
            buf = io.StringIO(newline="")
            w = csv.writer(buf, lineterminator="\r\n")
            w.writerow([csv_cell(hd) for hd in headers])
            for r in rows:
                w.writerow([csv_cell(v) for v in r])
        except (TypeError, ValueError):
            raise Unavailable("The CSV export part of the app gave an answer the page can't read.")
        body = ("\ufeff" + scrub(buf.getvalue())).encode("utf-8")     # the mark makes Excel read it as UTF-8
        stamp = timeutil.to_local(now_utc(), db.tz(conn)).strftime("%Y-%m-%d")
        return ("raw", body, "text/csv; charset=utf-8",
                {"Content-Disposition": 'attachment; filename="whatnot-analytics-%s-%s.csv"' % (name, stamp)})

    def settings_answer(self, conn):
        return {"timezone": db.tz(conn), "zones": sorted(timeutil.US_ZONES),
                "baseline_weeks": db.get_setting(conn, "baseline_weeks"),
                "phone": APP.phone.status(with_pin=True) if APP.phone else {"enabled": False},
                "token": token_status(), "data_folder": str(paths.data_dir())}

    # -- POST / DELETE ---------------------------------------------------------------------
    def do_POST(self):
        self.change("POST")

    def do_DELETE(self):
        self.change("DELETE")

    def do_PUT(self):
        self.send_text(405, "Not allowed")

    do_PATCH = do_OPTIONS = do_PUT

    def change(self, method):
        if not self.change_ok():
            return self.send_json(403, {"error": "Refused: this request did not come from the app's own page."})
        self.change_route(method, urllib.parse.urlsplit(self.path).path)

    def body(self, cap, what="Request"):
        if self.headers.get("Transfer-Encoding"):
            raise BadInput("Send a plain body with a length.")
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise BadInput("Bad length.")
        if n < 0:
            raise BadInput("Bad length.")
        if n > cap:
            raise TooBig("%s too big: the limit is %s." % (what, "%d MB" % (cap // (1024 * 1024)) if cap >= 1024 * 1024
                                                           else "%d KB" % (cap // 1024)))
        data = self.rfile.read(n) if n else b""
        if len(data) != n:
            raise BadInput("The request was cut short.")
        return data

    def with_json(self, fn):
        """Read a small JSON object and answer with fn(data, conn)."""
        def run(conn):
            raw = self.body(JSON_MAX)
            data = strict_json(raw) if raw else {}
            if not isinstance(data, dict):
                raise BadInput("Send a JSON object.")
            return fn(data, conn)
        self.answer(run)

    def change_route(self, method, path):
        if method == "POST":
            fn = {"/api/notes": self.post_note, "/api/events": self.post_event,
                  "/api/import/commit": self.post_import_commit, "/api/settings/token": self.post_token,
                  "/api/settings": self.post_settings, "/api/collect": self.post_collect,
                  "/api/quit": self.post_quit}.get(path)
            if path == "/api/import/preview":
                return self.answer(self.post_import_preview)
            if fn:
                return self.with_json(fn)
        elif method == "DELETE":
            if path == "/api/settings/token":
                return self.answer(self.delete_token)
            m = re.fullmatch(r"/api/(notes|events)/(\d{1,12})", path)
            if m:
                kind, row = m.group(1), int(m.group(2))
                return self.answer(lambda conn: self.delete_row(conn, kind, row))
        return self.send_json(404, {"error": "Not found."})

    # notes: PC and phone
    def post_note(self, data, conn):
        allowed = {"noted_at", "game", "live_shows", "top_viewers", "note"}
        if set(data) - allowed:
            raise BadInput("Unknown field: %s." % ", ".join(sorted(set(data) - allowed)))
        note_id = notes.add_note(conn, data.get("noted_at"), data.get("game"), data.get("live_shows"),
                                 data.get("top_viewers"), data.get("note"))
        return {"ok": True, "id": note_id}

    def delete_row(self, conn, kind, row):
        if kind == "notes":
            return {"ok": notes.delete_note(conn, row)}
        gone = ask("wna.collect.calendar", "delete_owner_event", "calendar", conn, row)
        return {"ok": gone is not False}

    def post_event(self, data, conn):
        allowed = {"kind", "title", "start_date", "end_date", "game"}
        if set(data) - allowed:
            raise BadInput("Unknown field: %s." % ", ".join(sorted(set(data) - allowed)))
        kind, title = data.get("kind"), data.get("title")
        if kind not in EVENT_KINDS:
            raise BadInput("Pick what kind of date it is.")
        if not isinstance(title, str) or not title.strip() or len(title) > 200:
            raise BadInput("Give the date a short name (200 letters at most).")
        start = _day(data.get("start_date"), "The date")
        end = _day(data.get("end_date"), "The end date") if data.get("end_date") not in (None, "") else None
        if end and end < start:
            raise BadInput("The end date is before the start date.")
        game = data.get("game") or "yugioh"
        if game not in EVENT_GAMES:
            raise BadInput("The card game must be one of: %s." % ", ".join(EVENT_GAMES))
        try:
            new_id = ask("wna.collect.calendar", "add_owner_event", "calendar", conn, kind, title.strip(), start,
                         end_date=end, game=game)
        except Unavailable:
            raise
        return {"ok": True, "id": new_id}

    # import
    def post_import_preview(self, conn):
        data = self.body(IMPORT_MAX, "File")
        if not data:
            raise BadInput("The file is empty.")
        name = urllib.parse.unquote(self.headers.get("X-File-Name") or "")
        name = re.sub(r"[\x00-\x1f]", "", name.replace("\\", "/").rsplit("/", 1)[-1]).strip()[:200] or "file.csv"
        # One call: the importer works out what the file is and previews it from a single reading of the file.
        out = ask("wna.importers", "preview", "importer", conn, name, data)
        if not isinstance(out, dict):
            raise Unavailable("The importer gave an answer the page can't read.")
        if out.get("kind") is None:         # not a file the app reads, or too many rows: the importer says why
            why = out.get("message")
            raise BadInput(str(why)[:600] if why else
                           "This doesn't look like a Whatnot report or a Google Trends file, so nothing was read. "
                           "The app reads: the Seller Weekly Orders Report, a Show Report CSV, the livestreams "
                           "report, and Google Trends CSV downloads.")
        out = dict(out)
        out["preview_id"] = APP.keep_preview(name, data)
        out["file_name"] = name
        out["keep_minutes"] = PREVIEW_KEEP // 60
        return out

    def post_import_commit(self, data, conn):
        pid = data.get("preview_id")
        if set(data) != {"preview_id"} or not isinstance(pid, str) or not re.fullmatch(r"[0-9a-f]{24}", pid):
            raise BadInput("Preview the file first, then press Import.")
        hit = APP.take_preview(pid)
        if hit is None:
            raise BadInput("That preview has expired (they are kept 15 minutes). Pick the file again.")
        name, raw = hit
        out = ask("wna.importers", "commit", "importer", conn, name, raw)
        if not isinstance(out, dict):
            raise Unavailable("The importer gave an answer the page can't read.")
        APP.take_preview(pid, remove=True)
        out = dict(out)
        out["file_name"] = name
        return out

    # settings (PC only)
    def post_token(self, data, conn):
        tok = data.get("token")
        if set(data) != {"token"} or not isinstance(tok, str) or not tok.strip() or len(tok) > 2000:
            raise BadInput("Paste the token as text.")
        try:
            ok, message = part("wna.collect.whatnot", "set_token", "Whatnot collector")(tok)
        except Unavailable:
            raise
        except Exception as e:          # never str(e): it could hold the token
            log("set_token failed (%s)" % type(e).__name__)
            raise Unavailable("The token could not be saved (%s)." % type(e).__name__)
        return (200 if ok else 400), {"ok": bool(ok), "message": str(message), "error": None if ok else str(message),
                                      "token": token_status()}

    def delete_token(self, conn):
        try:
            part("wna.collect.whatnot", "clear_token", "Whatnot collector")()
        except Unavailable:
            raise
        except Exception as e:
            log("clear_token failed (%s)" % type(e).__name__)
            raise Unavailable("The token could not be removed (%s)." % type(e).__name__)
        return {"ok": True, "token": token_status()}

    def post_settings(self, data, conn):
        allowed = {"timezone", "baseline_weeks", "new_pin"}
        if set(data) - allowed:
            raise BadInput("Unknown setting: %s." % ", ".join(sorted(set(data) - allowed)))
        if "timezone" in data and data["timezone"] not in timeutil.US_ZONES:
            raise BadInput("Pick one of the listed time zones.")
        if "baseline_weeks" in data:
            bw = data["baseline_weeks"]
            if isinstance(bw, bool) or not isinstance(bw, int) or not 4 <= bw <= 26:
                raise BadInput("The number of weeks for your usual must be a whole number from 4 to 26.")
        if "new_pin" in data:
            if data["new_pin"] is not True:
                raise BadInput("Send new_pin: true.")
            if not APP.phone:
                raise BadInput("The phone page is off.")
        if "timezone" in data:
            db.set_setting(conn, "timezone", data["timezone"])
        if "baseline_weeks" in data:
            db.set_setting(conn, "baseline_weeks", data["baseline_weeks"])
        if "new_pin" in data:
            APP.phone.new_pin()
        return dict(self.settings_answer(conn), ok=True)

    def post_collect(self, data, conn):
        if set(data) - {"backfill", "stop"} or any(not isinstance(v, bool) for v in data.values()):
            raise BadInput("Send backfill: true or false.")
        if data.get("stop"):
            APP.collector.ask_stop()
            return {"ok": True, "collect": APP.collector.status()}
        if APP.collector.start(backfill=bool(data.get("backfill"))):
            return 202, {"ok": True, "collect": APP.collector.status()}
        return 409, {"ok": False, "error": "A collection is already running.", "collect": APP.collector.status()}

    def post_quit(self, data, conn):
        if data:
            raise BadInput("Send {}.")
        log("Stopping (asked by launch.pyw --stop).")
        threading.Timer(0.3, self.server.shutdown).start()
        return {"ok": True}


def _day(value, what):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise BadInput("%s must look like 2026-12-31." % what)
    try:
        d = date.fromisoformat(value)
    except ValueError:
        raise BadInput("%s is not a real date." % what)
    if not 2015 <= d.year <= 2100:
        raise BadInput("%s is too far away." % what)
    return value


PhoneHandler = phone_mod.make_handler(Handler, lambda: APP.phone)


# ---------------------------------------------------------------------------------------------
# Start / stop
# ---------------------------------------------------------------------------------------------
def start(data_dir=None, port=paths.PC_PORT, phone_port=paths.PHONE_PORT, phone_host=None, background=True, log_fn=None):
    """Open the database, bind the PC listener, start the phone watcher and (background=True) the live watcher
    and the safety net. Returns the PC server (call serve_forever on it). Tests call this in-process with
    background=False."""
    global APP, LOG
    if log_fn:
        LOG = log_fn
    if data_dir:
        os.environ["WNA_DATA"] = str(data_dir)      # every part of the app reads the folder from here
    db.connect().close()                            # makes the tables on a new data folder
    httpd = Server(("127.0.0.1", port), Handler)    # take the port first, then anything else
    APP = App()
    APP.pc_server = httpd
    if phone_port:
        APP.phone = phone_mod.Phone(paths.phone_path(), phone_port)
        APP.phone_thread = threading.Thread(
            target=phone_mod.run_phone, name="wna-phone", daemon=True,
            args=(APP.phone, lambda ip, p: Server((ip, p), PhoneHandler), log, phone_host, APP.stop))
        APP.phone_thread.start()
    else:
        log("Phone page: off (--no-phone).")
    if background:
        try:
            poll = db.DEFAULT_SETTINGS.get("live_poll_seconds", 15)
            poller_cls = part("wna.collect.whatnot", "LivePoller", "Whatnot collector")
            APP.poller = poller_cls(db.connect, poll_seconds=poll)
            APP.poller.start()
        except Unavailable as e:
            APP.poller, APP.poller_note = None, str(e)
            log("Live watcher: off. " + str(e))
        except Exception as e:
            APP.poller, APP.poller_note = None, "The live watcher could not start (%s)." % type(e).__name__
            log("Live watcher could not start:\n" + traceback.format_exc(limit=4))
        threading.Thread(target=safety_net, args=(APP,), daemon=True, name="wna-safety-net").start()
    return httpd


def stop(httpd=None):
    """Stop what start() started (tests, and the end of main)."""
    app = APP
    app.stop.set()
    app.collector.stop.set()
    if app.poller is not None:
        try:
            app.poller.stop()
        except Exception:
            pass
    if app.phone_thread is not None:
        app.phone_thread.join(timeout=10)
    httpd = httpd or app.pc_server
    if httpd is not None:
        try:
            httpd.server_close()
        except OSError:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(description="WhatnotAnalytics: the page on this PC and the phone page")
    ap.add_argument("--port", type=int, default=paths.PC_PORT)
    ap.add_argument("--data", default=None, help="data folder (default: the live one, or WNA_DATA)")
    ap.add_argument("--phone-port", type=int, default=paths.PHONE_PORT)
    ap.add_argument("--no-phone", action="store_true", help="no phone listener")
    ap.add_argument("--no-background", action="store_true", help="no live watcher and no safety-net collection")
    ap.add_argument("--open", action="store_true", help="open the page in the browser")
    ap.add_argument("--phone-host", default=None, help=argparse.SUPPRESS)   # tests only
    args = ap.parse_args(argv)
    if args.phone_host and args.phone_host != "127.0.0.1" and not phone_mod.is_tailscale(args.phone_host):
        ap.error("--phone-host must be a Tailscale address (or 127.0.0.1 for tests)")

    def say(msg):
        print("%s  %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg), flush=True)

    try:
        httpd = start(args.data, args.port, 0 if args.no_phone else args.phone_port, args.phone_host,
                      background=not args.no_background, log_fn=say)
    except OSError as e:
        say("Could not start on port %d: %s. Is the app already running?" % (args.port, e))
        sys.exit(1)
    url = "http://127.0.0.1:%d/" % args.port
    log("WhatnotAnalytics %s: %s  (data: %s)" % (__version__, url, paths.data_dir()))
    if args.open:
        import webbrowser
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop(httpd)
        log("Stopped.")


if __name__ == "__main__":
    main()
