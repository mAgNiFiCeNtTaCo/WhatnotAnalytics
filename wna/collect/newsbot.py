"""Copies the Yu-Gi-Oh calendar out of Yugioh_NewsBot's database (source `newsbot`).

NewsBot's database is opened READ ONLY (db.connect_newsbot_ro) and only these columns are read:
  sets(set_name, set_prefix, tcg_date, kind)      -> events of kind 'release'
  meta(key, value) key konami_tcg_banlist_date    -> one event of kind 'banlist'
  events(id, name, date, kind, region)            -> events of kind 'ycs', 'regional', 'tournament'
Nothing is ever written there. A missing, busy or differently shaped database is a failed run with a plain
message; the events already copied stay.
"""
import sqlite3
from datetime import date

from .. import db
from ..timeutil import iso, local_date, now_utc
from .calendar import remove_stale, upsert_event

SOURCE = "newsbot"

NEEDED = {
    "sets": ("set_name", "tcg_date", "kind"),
    "meta": ("key", "value"),
    "events": ("name", "date", "kind", "region"),
}
RELEASE_WEIGHT = {"core": 1.0, "tin": 0.6, "deck": 0.6, "special": 0.6, "other": 0.3, "reprint": 0.3}
TOURNAMENT_KIND = {"ycs": "ycs", "wcq regional": "regional"}


def _valid_day(text):
    try:
        return date.fromisoformat(str(text).strip()[:10]).isoformat()
    except (TypeError, ValueError):
        return None


def _columns(nb, table):
    return {r[1] for r in nb.execute("PRAGMA table_info(%s)" % table)}


def read_newsbot(nb, first_day):
    """Read and check everything we want from an open NewsBot connection. Returns (events, counts).
    Raises ValueError with a plain message when the layout is not what we expect."""
    for table, cols in NEEDED.items():
        have = _columns(nb, table)
        if not have:
            raise ValueError("Yugioh_NewsBot's database has no '%s' table any more, so its calendar was not read."
                             % table)
        missing = [c for c in cols if c not in have]
        if missing:
            raise ValueError("Yugioh_NewsBot's '%s' table changed (no column %s), so its calendar was not read."
                             % (table, ", ".join(missing)))
    has_prefix = "set_prefix" in _columns(nb, "sets")
    has_id = "id" in _columns(nb, "events")
    events, counts = [], {"releases": 0, "banlist": 0, "tournaments": 0, "skipped": 0}

    rows = nb.execute("SELECT set_name, tcg_date, kind%s FROM sets" % (", set_prefix" if has_prefix else "")).fetchall()
    if not rows:
        raise ValueError("Yugioh_NewsBot's list of sets is empty, so its calendar was not read.")
    for r in rows:
        name, day = " ".join(str(r["set_name"] or "").split()), _valid_day(r["tcg_date"])
        if not name or not day:
            counts["skipped"] += 1
            continue
        if day < first_day:
            continue
        kind = str(r["kind"] or "").strip().lower()
        events.append({"kind": "release", "title": name[:200], "start_date": day, "end_date": None, "game": "yugioh",
                       "weight": RELEASE_WEIGHT.get(kind, 0.3), "source": "newsbot",
                       "source_ref": (str(r["set_prefix"]) if has_prefix and r["set_prefix"] else None)})
        counts["releases"] += 1

    row = nb.execute("SELECT value FROM meta WHERE key='konami_tcg_banlist_date'").fetchone()
    day = _valid_day(row["value"]) if row else None
    if day:
        events.append({"kind": "banlist", "title": "Yu-Gi-Oh TCG banlist (Forbidden and Limited list)",
                       "start_date": day, "end_date": None, "game": "yugioh", "weight": 1.0, "source": "newsbot",
                       "source_ref": "konami_tcg_banlist_date"})
        counts["banlist"] = 1

    rows = nb.execute("SELECT name, date, kind, region%s FROM events" % (", id" if has_id else "")).fetchall()
    for r in rows:
        name, day = " ".join(str(r["name"] or "").split()), _valid_day(r["date"])
        if not name or not day:
            counts["skipped"] += 1
            continue
        if day < first_day:
            continue
        kind = TOURNAMENT_KIND.get(str(r["kind"] or "").strip().lower(), "tournament")
        region = str(r["region"] or "").strip().upper()
        events.append({"kind": kind, "title": name[:200], "start_date": day, "end_date": None, "game": "yugioh",
                       "weight": 1.0 if region == "NA" else 0.3, "source": "newsbot",
                       "source_ref": (str(r["id"]) if has_id and r["id"] is not None else None)})
        counts["tournaments"] += 1
    return _one_per_key(events), counts


def _one_per_key(events):
    """`events` holds one row per (kind, title, day). NewsBot can list the same tournament name on the same day
    twice (two regions): keep one, the one with the higher weight (ties: the smaller reference), so the saved
    row is the same on every run instead of flipping to whichever came last."""
    best = {}
    for e in events:
        key = (e["kind"], e["title"], e["start_date"])
        old = best.get(key)
        if old is None or _rank(e) < _rank(old):
            best[key] = e
    return list(best.values())


def _rank(e):
    return (-(e.get("weight") or 0), str(e.get("source_ref") or ""))


def sync(conn, fetcher=None, now=None, years_back=3, **opts) -> dict:
    run_id = db.start_run(conn, SOURCE)
    now = now or now_utc()

    def fail(message):
        db.finish_run(conn, run_id, False, error=message)
        return {"ok": False, "rows": 0, "message": message}

    nb = db.connect_newsbot_ro()
    if nb is None:
        return fail("Yugioh_NewsBot's database was not found or is busy. Set releases, banlist and tournament "
                    "dates already saved are kept.")
    today = local_date(now, db.tz(conn))
    first_day = "%04d-01-01" % (today.year - int(years_back))
    try:
        events, counts = read_newsbot(nb, first_day)
    except ValueError as e:
        return fail(str(e))
    except sqlite3.Error:
        return fail("Yugioh_NewsBot's database could not be read (busy or changed). The dates already saved are kept.")
    finally:
        nb.close()

    stamp = iso(now)
    changed = 0
    with conn:
        for e in events:
            changed += upsert_event(conn, e, stamp)
        # an announced release whose date moved: drop the old, still-future entry
        fresh = {(e["kind"], e["title"], e["start_date"]) for e in events}
        changed += remove_stale(conn, "newsbot", fresh, "AND kind='release' AND start_date>=?", (today.isoformat(),))
    message = "Yugioh_NewsBot calendar read: %d set releases, %d tournaments%s." % (
        counts["releases"], counts["tournaments"],
        ", the current banlist date" if counts["banlist"] else ", no banlist date found")
    db.finish_run(conn, run_id, True, rows=changed, detail=counts)
    return {"ok": True, "rows": changed, "message": message, **counts}
