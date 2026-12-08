"""Database access shared by every part of the app."""
import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from . import paths
from .timeutil import iso, now_utc, parse_iso

SCHEMA = Path(__file__).with_name("schema.sql")

# Every source the app tracks, with how often it is expected to update (hours). A source is "stale" when its
# last good run is older than twice this. Labels are what the pages show.
SOURCES = {
    "whatnot_api":    {"label": "Whatnot Seller API (your shows and orders)", "every_h": 24},
    "whatnot_csv":    {"label": "Whatnot files you imported", "every_h": None},
    "tcgcsv_daily":   {"label": "TCGplayer prices (TCGCSV)", "every_h": 24},
    "tcgcsv_archive": {"label": "TCGplayer price history (TCGCSV archive)", "every_h": None},
    "newsbot":        {"label": "Yugioh_NewsBot calendar (sets, banlist, tournaments)", "every_h": 24},
    "calendar":       {"label": "Holidays, paydays and other calendar rules", "every_h": 24 * 7},
    "google_trends":  {"label": "Google Trends files you imported", "every_h": 24 * 35},
    "weftify":        {"label": "Weftify (sales it saw across Whatnot sellers)", "every_h": 24},
    "wikipedia":      {"label": "Wikipedia readers per month (interest, not sales)", "every_h": 24 * 4},
    "notes":          {"label": "Your category notes", "every_h": None},
}


def connect(path=None) -> sqlite3.Connection:
    p = Path(path) if path else paths.db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    _migrate(conn)
    return conn


def _migrate(conn):
    """Additive migrations go here (ALTER TABLE ... ADD COLUMN), guarded by schema_version in meta."""
    if get_meta(conn, "schema_version") is None:
        set_meta(conn, "schema_version", "1")
    if get_meta(conn, "schema_version") == "1":
        _drop_whatnot_raw_copies(conn)
        set_meta(conn, "schema_version", "2")


def _drop_whatnot_raw_copies(conn):
    """Version 1 kept a whole copy of every imported Whatnot report under raw/imports. Those files hold buyer
    names and addresses, which this app must never store. Remove the copies (only files this app wrote there:
    <sha256>.csv inside raw/imports) and blank their path. Google Trends copies stay. If a file cannot be
    removed now, its path stays in `imports` and nothing else is touched."""
    try:
        rows = conn.execute("SELECT id, sha256, raw_path FROM imports WHERE kind LIKE 'whatnot%' AND "
                            "raw_path IS NOT NULL").fetchall()
    except sqlite3.Error:
        return
    if not rows:
        return
    folder = paths.raw_dir("imports")
    for r in rows:
        target = folder / (str(r["sha256"]) + ".csv")
        if not str(r["sha256"]).isalnum():
            continue
        try:
            target.unlink(missing_ok=True)
        except OSError:
            continue
        with conn:
            conn.execute("UPDATE imports SET raw_path=NULL WHERE id=?", (r["id"],))


# ---------------------------------------------------------------- meta and settings
def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(conn, key, value):
    with conn:
        conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, None if value is None else str(value)))


DEFAULT_SETTINGS = {
    "timezone": "America/Chicago",
    "baseline_weeks": 8,          # "your usual" = median of the last N weeks
    "verdict_band_pct": 10,       # +-10% = normal
    "live_poll_seconds": 15,
    "category_games": ["yugioh", "pokemon", "onepiece"],
}


def get_setting(conn, key):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if row is None:
        return DEFAULT_SETTINGS.get(key)
    return json.loads(row[0])


def set_setting(conn, key, value):
    with conn:
        conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, json.dumps(value)))


def tz(conn) -> str:
    return get_setting(conn, "timezone") or "America/Chicago"


# ---------------------------------------------------------------- runs and freshness
def start_run(conn, source: str) -> int:
    with conn:
        cur = conn.execute("INSERT INTO runs(source, started_at) VALUES(?,?)", (source, iso(now_utc())))
    return cur.lastrowid


def finish_run(conn, run_id: int, ok: bool, rows: int = 0, error: str = None, detail=None):
    with conn:
        conn.execute("UPDATE runs SET finished_at=?, ok=?, rows=?, error=?, detail=? WHERE id=?",
                     (iso(now_utc()), 1 if ok else 0, rows, (error or None) and str(error)[:500],
                      None if detail is None else json.dumps(detail), run_id))


TCG_PRICE_MAX_AGE_DAYS = 2      # newest saved TCGCSV price day older than this = stale, whatever the runs say


def _tcgcsv_price_freshness(conn, now):
    """(newest saved daily price day or None, stale_since or None). TCGCSV can stop updating while every run of
    ours still ends ok ("nothing newer"); the prices are then old and the pages must say so."""
    row = conn.execute("SELECT day FROM tcg_prices WHERE source='tcgcsv_daily' ORDER BY day DESC LIMIT 1").fetchone()
    day = row[0] if row else None
    if not day:
        return None, None
    newest = date.fromisoformat(day)
    if (now.date() - newest).days <= TCG_PRICE_MAX_AGE_DAYS:
        return day, None
    # stale since the first day without new prices (noon UTC, so it is the same date in every US time zone)
    return day, "%sT12:00:00Z" % (newest + timedelta(days=1)).isoformat()


# source -> check(conn, now) -> (data_day, stale_since or None). Optional, on top of the run-based rule.
FRESHNESS = {"tcgcsv_daily": _tcgcsv_price_freshness}


def source_status(conn, now=None):
    """One dict per source: label, last_ok_at, last_try_at, last_error, stale (bool), stale_since (UTC text or
    None), never_run (bool), data_day (the newest day of data held, for sources with a FRESHNESS check, else
    None). Pages show 'source stale since <date>' from this."""
    now = now or now_utc()
    out = []
    for src, info in SOURCES.items():
        last_ok = conn.execute("SELECT MAX(finished_at) FROM runs WHERE source=? AND ok=1", (src,)).fetchone()[0]
        last = conn.execute("SELECT started_at, ok, error FROM runs WHERE source=? ORDER BY id DESC LIMIT 1",
                            (src,)).fetchone()
        stale, stale_since = False, None
        every = info["every_h"]
        if every and last_ok:
            due = parse_iso(last_ok) + timedelta(hours=every * 2)
            if now > due:
                stale = True
                first_fail = conn.execute(
                    "SELECT MIN(started_at) FROM runs WHERE source=? AND ok=0 AND started_at>?",
                    (src, last_ok)).fetchone()[0]
                stale_since = first_fail or iso(parse_iso(last_ok) + timedelta(hours=every))
        elif every and last is not None and not last_ok:
            stale, stale_since = True, last["started_at"]
        # Optional per-source check of the DATA itself: runs can say ok while the site hands out old numbers.
        data_day = None
        check = FRESHNESS.get(src)
        if check is not None and last is not None:
            try:
                data_day, data_stale_since = check(conn, now)
            except (sqlite3.Error, ValueError, TypeError):
                data_day, data_stale_since = None, None
            if data_stale_since and not stale:
                stale, stale_since = True, data_stale_since
        out.append({
            "data_day": data_day,
            "source": src, "label": info["label"],
            "last_ok_at": last_ok,
            "last_try_at": last["started_at"] if last else None,
            "last_ok": None if last is None else (None if last["ok"] is None else bool(last["ok"])),
            "last_error": last["error"] if last and last["ok"] == 0 else None,
            "stale": stale, "stale_since": stale_since,
            "never_run": last is None,
        })
    return out


def last_updated(conn, source: str):
    """UTC text of the last successful run of a source, or None."""
    return conn.execute("SELECT MAX(finished_at) FROM runs WHERE source=? AND ok=1", (source,)).fetchone()[0]


def connect_newsbot_ro():
    """Yugioh_NewsBot's database, READ ONLY, or None if missing/busy. Never write to it."""
    p = paths.newsbot_db_path()
    if not p.exists():
        return None
    conn = None
    try:
        conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1")
        return conn
    except sqlite3.Error:
        if conn is not None:
            conn.close()
        return None
