"""How many people read each card game's Wikipedia article per month, from Wikimedia's official page-view API.

Free, no account, made for programs, and it goes back to July 2015: the only allowed long record this app has of
interest in Yu-Gi-Oh, so it carries the months-and-seasons page. It counts readers, not buyers.

Four small requests, every three days. Only finished months are kept.
"""
import urllib.parse
from datetime import timedelta

from .. import db
from ..fetch import FetchError, Fetcher
from ..timeutil import iso, now_utc, parse_iso

SOURCE = "wikipedia"
HOST = "wikimedia.org"
BASE = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/"
FIRST = "2015070100"
EVERY = timedelta(days=2, hours=12)
AFTER_FAILURE = timedelta(hours=12)
ARTICLES = {"yugioh": "Yu-Gi-Oh!_Trading_Card_Game", "pokemon": "Pokémon_Trading_Card_Game",
            "onepiece": "One_Piece_Card_Game", "magic": "Magic:_The_Gathering"}


def default_fetcher():
    return Fetcher(min_interval=1, timeout=30, max_bytes=2 * 1024 * 1024, retries=2, max_wait=30)


def url_of(game, now):
    return "%s%s/monthly/%s/%s" % (BASE, urllib.parse.quote(ARTICLES[game], safe=""), FIRST, now.strftime("%Y%m0100"))


def parse(data, now):
    """The API's answer -> {'2026-11': views}, finished months only. ValueError when it looks different."""
    out = {}
    try:
        for item in data["items"]:
            stamp, views = item["timestamp"], item["views"]
            if len(stamp) != 10 or not stamp.isdigit() or type(views) is not int or views < 0:
                raise ValueError("unexpected row")
            month = stamp[:4] + "-" + stamp[4:6]
            if month < now.strftime("%Y-%m"):
                out[month] = views
    except (KeyError, TypeError):
        raise ValueError("unexpected answer") from None
    if not out:
        raise ValueError("no months in it")
    return out


def sync(conn, fetcher=None, now=None) -> dict:
    now = now or now_utc()
    last = conn.execute("SELECT started_at, ok FROM runs WHERE source=? ORDER BY id DESC LIMIT 1", (SOURCE,)).fetchone()
    if last is not None and now - parse_iso(last["started_at"]) < (EVERY if last["ok"] == 1 else AFTER_FAILURE):
        return {"ok": True, "rows": 0, "message": "Monthly interest (Wikipedia) is not due yet."}
    run_id = db.start_run(conn, SOURCE)
    fetcher = fetcher or default_fetcher()
    rows, months = 0, {}
    try:
        for game in ARTICLES:
            months[game] = parse(fetcher.get(url_of(game, now), allow_hosts=(HOST,)).json(), now)
    except (FetchError, ValueError) as e:
        message = "Could not read Wikipedia's monthly numbers: %s. What is already saved is kept." % e
        db.finish_run(conn, run_id, False, error=message)
        return {"ok": False, "rows": 0, "message": message}
    with conn:
        for game, values in months.items():
            for month, value in values.items():
                rows += conn.execute(
                    "INSERT INTO interest_months(source,game,month,value,fetched_at) VALUES(?,?,?,?,?) "
                    "ON CONFLICT(source,game,month) DO UPDATE SET value=excluded.value, fetched_at=excluded.fetched_at "
                    "WHERE value<>excluded.value", (SOURCE, game, month, value, iso(now))).rowcount
    db.finish_run(conn, run_id, True, rows=rows)
    return {"ok": True, "rows": rows, "message": "Monthly interest (Wikipedia): %d months new or changed." % rows}
