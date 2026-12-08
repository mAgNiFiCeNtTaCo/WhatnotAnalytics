"""Category-wide Whatnot sales as published by Weftify (weftify.com), a company of its own.

One public page, https://weftify.com/best-time-to-sell-on-whatnot, holds a snapshot per Whatnot category: paid
sales, dollars and sellers for every weekday and hour over about three weeks. No account, no Whatnot page and
no Whatnot login is involved. Totals only: no seller or buyer names are in it.

Rules kept (checked 2026-12-08): robots.txt allows the page (asked again before every read); the terms allow
internal business use. So: one read a day, the data stays on this PC, and it is never published.
Weftify calls its numbers observations, not a full count, and does not say how it collects them.

Anything unexpected in the page = a failed run with a plain message, and the snapshots already saved are kept.
"""
import json
import re
import urllib.robotparser
from datetime import date, timedelta

from .. import db
from ..fetch import USER_AGENT, FetchError, Fetcher
from ..timeutil import iso, now_utc, parse_iso

SOURCE = "weftify"
HOST = "weftify.com"
PAGE_URL = "https://weftify.com/best-time-to-sell-on-whatnot"
ROBOTS_URL = "https://weftify.com/robots.txt"
EVERY = timedelta(hours=12)                  # once a day: the 15:30 run, also after a late catch-up run
AFTER_FAILURE = timedelta(hours=36)          # after a failure, the next day is skipped

CATEGORIES = {"Yu-Gi-Oh! Cards": "yugioh", "Pokémon Cards": "pokemon", "One Piece Cards": "onepiece",
              "Magic: The Gathering": "magic", "Dragon Ball Cards": "dragonball", "Lorcana": "lorcana"}

_CHUNK = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')


class BadPage(ValueError):
    """The page did not hold what this collector knows how to read."""


def default_fetcher():
    return Fetcher(min_interval=3, timeout=40, max_bytes=8 * 1024 * 1024, retries=1, max_wait=30)


# ---------------------------------------------------------------- reading the page
def parse_page(text):
    """The page's HTML -> {start_day, end_day, days, generated_at, time_zone, games: {game: {...}}}."""
    try:
        data = "".join(json.loads(m) for m in _CHUNK.findall(text))
    except ValueError:
        raise BadPage("its data could not be read") from None
    at = data.find('"snapshot":{')
    if at < 0:
        raise BadPage("there is no snapshot in it")
    try:
        snap, _ = json.JSONDecoder().raw_decode(data, at + len('"snapshot":'))
        start, end = date.fromisoformat(snap["startDate"]), date.fromisoformat(snap["endDate"])
        generated = iso(parse_iso(snap["generatedAt"]))
        head = (snap["version"], snap["timeZone"], snap["currency"], snap["days"])
        categories = list(snap["categories"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise BadPage("its snapshot has a new shape") from None
    if head != (1, "America/New_York", "USD", (end - start).days + 1) or head[3] < 7:
        raise BadPage("its snapshot has a new shape")
    games = {}
    for c in categories:
        game = CATEGORIES.get(c.get("name")) if isinstance(c, dict) else None
        if game:
            games[game] = _category(c)
    if "yugioh" not in games:
        raise BadPage("Yu-Gi-Oh is not in it")
    return {"start_day": start.isoformat(), "end_day": end.isoformat(), "days": head[3], "generated_at": generated,
            "time_zone": head[1], "games": games}


def _category(c):
    """One category, checked. A cell is [weekday (0 = Monday), hour, how many of that weekday, paid sales, cents,
    sellers with a sale, dates with a sale, live sellers added up over those dates, dates counted for that]."""
    cells, seen = [], set()
    try:
        numbers = (c["paidUnits"], c["sellers"], c["saleDays"])
        for row in c["cells"]:
            wd, hr, times, units, cents, sellers, dates, live, _live_dates = row
            if any(type(v) is not int or v < 0 for v in row) or wd > 6 or hr > 23 or not times or dates > times:
                raise BadPage("its hourly numbers have a new shape")
            seen.add((wd, hr))
            cells.append((wd, hr, times, units, cents, sellers, dates, live))
    except (KeyError, TypeError, ValueError) as e:
        if isinstance(e, BadPage):
            raise
        raise BadPage("its hourly numbers have a new shape") from None
    if len(cells) != 168 or len(seen) != 168 or any(type(v) is not int for v in numbers):
        raise BadPage("its hourly numbers have a new shape")
    if sum(x[3] for x in cells) != numbers[0]:
        raise BadPage("its hourly numbers do not add up to its total")
    return {"paid_units": numbers[0], "sellers": numbers[1], "sale_days": numbers[2],
            "sales_cents": sum(x[4] for x in cells), "cells": cells}


# ---------------------------------------------------------------- saving
def save(conn, snap, fetched_at):
    """Store a snapshot. Returns rows written; 0 when this exact snapshot is already here."""
    key = (SOURCE, snap["start_day"], snap["end_day"])
    have = conn.execute("SELECT 1 FROM market_snapshots WHERE source=? AND start_day=? AND end_day=? AND "
                        "generated_at=?", key + (snap["generated_at"],)).fetchone()
    if have:
        return 0
    rows = 0
    with conn:
        conn.execute("DELETE FROM market_cells WHERE source=? AND start_day=? AND end_day=?", key)
        conn.execute("DELETE FROM market_snapshots WHERE source=? AND start_day=? AND end_day=?", key)
        for game, g in snap["games"].items():
            conn.execute("INSERT INTO market_snapshots(source,start_day,end_day,game,days,time_zone,paid_units,"
                         "sales_cents,sellers,sale_days,generated_at,fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         key + (game, snap["days"], snap["time_zone"], g["paid_units"], g["sales_cents"],
                                g["sellers"], g["sale_days"], snap["generated_at"], fetched_at))
            conn.executemany("INSERT INTO market_cells(source,start_day,end_day,game,weekday,hour,occurrences,"
                             "paid_units,sales_cents,sellers,sale_dates,live_sellers_sum) "
                             "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", [key + (game,) + x for x in g["cells"]])
            rows += 1 + len(g["cells"])
    return rows


def _too_soon(conn, now):
    last = conn.execute("SELECT started_at, ok FROM runs WHERE source=? ORDER BY id DESC LIMIT 1", (SOURCE,)).fetchone()
    if last is None:
        return False
    return now - parse_iso(last["started_at"]) < (EVERY if last["ok"] == 1 else AFTER_FAILURE)


def sync(conn, fetcher=None, now=None) -> dict:
    now = now or now_utc()
    if _too_soon(conn, now):
        return {"ok": True, "rows": 0, "message": "Category sales (Weftify) are read once a day: not due yet."}
    run_id = db.start_run(conn, SOURCE)
    fetcher = fetcher or default_fetcher()
    try:
        robots = urllib.robotparser.RobotFileParser()
        robots.parse(fetcher.get(ROBOTS_URL, allow_hosts=(HOST,)).text().splitlines())
        if not robots.can_fetch(USER_AGENT, PAGE_URL):
            raise BadPage("the site now asks programs not to read it")
        snap = parse_page(fetcher.get(PAGE_URL, allow_hosts=(HOST,)).text())
    except (FetchError, BadPage) as e:
        message = "Could not read Weftify's category sales: %s. What is already saved is kept." % e
        db.finish_run(conn, run_id, False, error=message)
        return {"ok": False, "rows": 0, "message": message}
    rows = save(conn, snap, iso(now))
    db.finish_run(conn, run_id, True, rows=rows, detail={"start_day": snap["start_day"], "end_day": snap["end_day"]})
    period = "%s to %s" % (snap["start_day"], snap["end_day"])
    return {"ok": True, "rows": rows, "message": ("New category sales from Weftify for %s." if rows else
                                                  "Weftify has no newer category sales than %s.") % period}
