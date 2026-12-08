"""The daily collection run.

    python -m wna.run [--only SOURCE[,SOURCE]] [--backfill] [--quiet]

One pass in this order: calendar, newsbot, tcgcsv (daily prices), whatnot (the owner's shows and orders),
weftify (category-wide sales, one page, read once a day), wikipedia (monthly interest, every three days).
With --backfill it then continues the TCGCSV price-history backfill for at most 30 minutes.

- A lock file (paths.lock_path(), stale after 2 hours) stops two runs at once.
- The process runs at below-normal priority on Windows, so it never slows a live stream.
- Every collector is isolated: one failing never stops the others.
- A short log goes to data/collect.log (rotated at 1 MB). The Whatnot token is never written there.

The server's "Collect now" button calls collect_all().
"""
import argparse
import os
import re
import secrets
import sys
import time
from datetime import datetime, timezone

from . import db, paths

LOCK_STALE_SECONDS = 2 * 3600
LOG_MAX_BYTES = 1024 * 1024
BACKFILL_SECONDS = 30 * 60
_TOKEN_LIKE = re.compile(r"wn_[A-Za-z0-9_-]{10,}")

# name on the command line -> source name in the runs table
SOURCE_OF = {"calendar": "calendar", "newsbot": "newsbot", "tcgcsv": "tcgcsv_daily", "whatnot": "whatnot_api",
             "weftify": "weftify", "wikipedia": "wikipedia", "backfill": "tcgcsv_archive"}
ALIASES = {"tcgcsv_daily": "tcgcsv", "whatnot_api": "whatnot", "tcgcsv_archive": "backfill"}


# Tests only: a stand-in fetcher per collector name ("tcgcsv", "whatnot", "backfill"), so a whole run can be
# proven with saved replies and no network. Empty in real use: each collector then makes its own polite fetcher.
FETCHERS = {}


# ---------------------------------------------------------------- the collectors (imported lazily)
def _calendar(conn, stop):
    from .collect import calendar
    return calendar.sync(conn)


def _newsbot(conn, stop):
    from .collect import newsbot
    return newsbot.sync(conn)


def _tcgcsv(conn, stop):
    from .collect import tcgcsv
    return tcgcsv.sync(conn, fetcher=FETCHERS.get("tcgcsv"))


def _whatnot(conn, stop):
    from .collect import whatnot           # written by another station; missing = a failed source
    return whatnot.sync(conn, fetcher=FETCHERS.get("whatnot"))


def _weftify(conn, stop):
    from .collect import weftify
    return weftify.sync(conn, fetcher=FETCHERS.get("weftify"))


def _wikipedia(conn, stop):
    from .collect import interest
    return interest.sync(conn, fetcher=FETCHERS.get("wikipedia"))


def _backfill(conn, stop):
    from .collect import tcgcsv
    return tcgcsv.backfill(conn, fetcher=FETCHERS.get("backfill"), stop=stop, max_seconds=BACKFILL_SECONDS)


STEPS = [("calendar", _calendar), ("newsbot", _newsbot), ("tcgcsv", _tcgcsv), ("whatnot", _whatnot),
         ("weftify", _weftify), ("wikipedia", _wikipedia)]
BACKFILL_STEP = ("backfill", _backfill)


# ---------------------------------------------------------------- log
def _clean(text):
    return _TOKEN_LIKE.sub("[hidden]", " ".join(str(text).split()))[:600]


def log_line(text):
    """Append one line to data/collect.log, rotating at 1 MB. Never raises."""
    try:
        path = paths.data_dir() / "collect.log"
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            os.replace(path, path.with_name("collect.log.1"))
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (stamp, _clean(text)))
    except OSError:
        pass


# ---------------------------------------------------------------- lock
class Lock:
    """A lock file so two collection runs never overlap. A lock older than 2 hours is taken as left over."""

    def __init__(self, path=None):
        self.path = path or paths.lock_path()
        self.held = False
        self.mark = None                 # a random word written into our lock file, to know it again

    def acquire(self) -> bool:
        for _ in range(2):
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except OSError:
                    continue                         # it vanished: try again
                if age < LOCK_STALE_SECONDS:
                    return False
                try:
                    self.path.unlink()
                except OSError:
                    return False
                continue
            except OSError:
                return False
            self.mark = secrets.token_hex(8)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("%d %s %s\n" % (os.getpid(), datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                        self.mark))
            self.held = True
            return True
        return False

    def release(self):
        """Remove the lock file, but only when it is still OURS: a run that outlived the 2 hours may have had
        its lock taken over by a newer run, and must not remove that one."""
        if self.held:
            self.held = False
            try:
                if self.path.read_text(encoding="utf-8").split()[-1:] != [self.mark]:
                    return
                self.path.unlink()
            except (OSError, UnicodeError):
                pass

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()


def lower_priority() -> bool:
    """Below-normal priority for this process on Windows. True when it was set."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        return bool(k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00004000))   # BELOW_NORMAL_PRIORITY_CLASS
    except Exception:
        return False


# ---------------------------------------------------------------- running
def parse_only(text):
    """'tcgcsv,calendar' -> ['tcgcsv', 'calendar']. Raises ValueError naming an unknown source."""
    names = []
    for part in str(text or "").split(","):
        name = part.strip().lower()
        if not name:
            continue
        name = ALIASES.get(name, name)
        if name not in SOURCE_OF:
            raise ValueError("Unknown source '%s'. Known: %s." % (part.strip(), ", ".join(SOURCE_OF)))
        if name not in names:
            names.append(name)
    return names


def _max_run_id(conn):
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM runs").fetchone()[0]


def _record_failure(conn, source, since_id, message):
    """Make sure the runs table shows this source as failed: close a run the collector left open, or add one."""
    try:
        conn.rollback()
        rows = conn.execute("SELECT id FROM runs WHERE source=? AND id>? AND ok IS NULL", (source, since_id)).fetchall()
        if rows:
            for r in rows:
                db.finish_run(conn, r[0], False, error=message)
        elif not conn.execute("SELECT 1 FROM runs WHERE source=? AND id>?", (source, since_id)).fetchone():
            db.finish_run(conn, db.start_run(conn, source), False, error=message)
    except Exception:
        pass


def _run_step(name, func, conn_factory, stop):
    source = SOURCE_OF.get(name, name)
    started = time.monotonic()
    conn = None
    since = 0
    try:
        conn = conn_factory()
        since = _max_run_id(conn)
        result = func(conn, stop)
        if not isinstance(result, dict):
            raise TypeError("collector returned no result")
        out = {"source": source, "ok": bool(result.get("ok")), "rows": int(result.get("rows") or 0),
               "message": _clean(result.get("message") or "")}
    except ImportError:
        message = "This collector is not installed yet." if name == "whatnot" else \
            "A part this collector needs is missing on this PC."
        if conn is not None:
            _record_failure(conn, source, since, message)
        out = {"source": source, "ok": False, "rows": 0, "message": message}
    except Exception as e:                           # a programming error in one collector: the others still run
        message = "Stopped by an unexpected error (%s). The data already saved is kept." % type(e).__name__
        if conn is not None:
            _record_failure(conn, source, since, message)
        out = {"source": source, "ok": False, "rows": 0, "message": message}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    out["seconds"] = round(time.monotonic() - started, 1)
    log_line("%s %s rows=%d %s" % (source, "ok" if out["ok"] else "FAILED", out["rows"], out["message"]))
    return out


def collect_all(conn_factory=None, backfill=False, stop=None, only=None) -> list:
    """Run every collector once (or only those named), each isolated. Returns one dict per source:
    {"source", "ok", "rows", "message", "seconds"}. When another run holds the lock, returns a single
    {"source": "run", "ok": False, "locked": True, ...} entry and does nothing."""
    conn_factory = conn_factory or db.connect
    lock = Lock()
    if not lock.acquire():
        message = "Another collection is already running. Try again when it has finished."
        log_line("run skipped: " + message)
        return [{"source": "run", "ok": False, "rows": 0, "message": message, "seconds": 0.0, "locked": True}]
    try:
        steps = list(STEPS) + ([BACKFILL_STEP] if backfill else [])
        if only:
            steps = [s for s in list(STEPS) + [BACKFILL_STEP] if s[0] in only]
        log_line("run started: " + ", ".join(s[0] for s in steps))
        results = []
        for name, func in steps:
            if stop is not None and stop.is_set():
                log_line("run stopped on request before " + name)
                break
            results.append(_run_step(name, func, conn_factory, stop))
        log_line("run finished: %d ok, %d failed" % (sum(1 for r in results if r["ok"]),
                                                     sum(1 for r in results if not r["ok"])))
        return results
    finally:
        lock.release()


def _say(quiet, text):
    if not quiet and sys.stdout is not None:
        try:
            print(text)
        except (OSError, UnicodeError):
            pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m wna.run", description="Collect new data once.")
    ap.add_argument("--only", default="", help="comma list of: calendar, newsbot, tcgcsv, whatnot, weftify, wikipedia, backfill")
    ap.add_argument("--backfill", action="store_true", help="also continue the price-history backfill (30 minutes at most)")
    ap.add_argument("--quiet", action="store_true", help="print nothing")
    ap.add_argument("--data", default="", help="data folder (default: the app's own)")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    if args.data:
        os.environ["WNA_DATA"] = args.data
    try:
        only = parse_only(args.only)
    except ValueError as e:
        _say(args.quiet, str(e))
        return 2
    if only and args.backfill and "backfill" not in only:
        only.append("backfill")
    lower_priority()
    results = collect_all(db.connect, backfill=args.backfill, only=only or None)
    for r in results:
        _say(args.quiet, "%-15s %-6s %s" % (r["source"], "ok" if r["ok"] else "FAILED", r["message"]))
    if results and results[0].get("locked"):
        return 3
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
