"""All Yu-Gi-Oh sellers on Whatnot together, from Weftify's published snapshots (see collect/weftify.py).

"An average seller who was live" in an hour = the category's sales in that weekday-hour / the sellers live in
it. It is a rough yardstick: an average, so a few big sellers pull it up; and a seller live for part of an hour
counts as a whole one, which pulls it down. The snapshot covers its own dates only, and the page says so.
"""
from datetime import date, datetime, time, timedelta

from .. import db
from ..timeutil import local_to_utc, to_local
from . import shows as showmod
from .common import envelope, fmt_date, get_now, local_text, rint, slot_label

GAME_NAMES = {"yugioh": "Yu-Gi-Oh", "pokemon": "Pokemon", "onepiece": "One Piece", "magic": "Magic",
              "dragonball": "Dragon Ball", "lorcana": "Lorcana"}
LOOKBACK_WEEKS = 26
MIN_SHOW_MINUTES = 15
MIN_SELLERS = 10            # a slot with sales from fewer sellers than this is shown but not ranked
OLD_AFTER_DAYS = 21
RECENT_DAYS = 28


def _cells(conn, snap):
    return {(r["weekday"], r["hour"]): r for r in conn.execute(
        "SELECT * FROM market_cells WHERE source=? AND start_day=? AND end_day=? AND game=?",
        (snap["source"], snap["start_day"], snap["end_day"], snap["game"]))}


def _summary(conn, snap):
    live = sum(c["live_sellers_sum"] for c in _cells(conn, snap).values())
    return {"game": snap["game"], "label": GAME_NAMES.get(snap["game"], snap["game"]),
            "start_day": snap["start_day"], "end_day": snap["end_day"], "days": snap["days"],
            "sales_cents": snap["sales_cents"], "paid_units": snap["paid_units"], "sellers": snap["sellers"],
            "sales_per_day_cents": rint(snap["sales_cents"] / snap["days"]),
            "avg_sale_cents": rint(snap["sales_cents"] / snap["paid_units"]) if snap["paid_units"] else None,
            "per_live_seller_hour_cents": rint(snap["sales_cents"] / live) if live else None}


def _local_slot(weekday, hour, snap, tz):
    """A weekday-hour of the snapshot's own time zone -> the owner's."""
    end = date.fromisoformat(snap["end_day"])
    day = end - timedelta(days=(end.weekday() - weekday) % 7)
    lt = to_local(local_to_utc(datetime.combine(day, time(hour)), snap["time_zone"]), tz)
    return lt.weekday(), lt.hour


def average_seller_cents(start, minutes, cells, zone):
    """What an average live seller sold over the same weekday-hours. None when an hour has no live seller."""
    end, t, total = start + timedelta(minutes=minutes), start, 0.0
    while t < end:
        step = min(end, t.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        lt = to_local(t, zone)
        c = cells.get((lt.weekday(), lt.hour))
        if c is None or not c["live_sellers_sum"]:
            return None
        total += c["sales_cents"] / c["live_sellers_sum"] * (step - t).total_seconds() / 3600.0
        t = step
    return total


def _my_shows(conn, now, tz, snap, cells):
    out = []
    for s in showmod.load_shows(conn, tz):
        if not now - timedelta(weeks=LOOKBACK_WEEKS) <= s["start"] <= now or s["minutes_estimated"]:
            continue
        if s["sales_cents"] is None or not s["minutes"] or s["minutes"] < MIN_SHOW_MINUTES:
            continue
        avg = average_seller_cents(s["start"], s["minutes"], cells, snap["time_zone"])
        day = to_local(s["start"], snap["time_zone"]).date().isoformat()
        out.append({"start": s["start"], "started_local": local_text(s["start"], tz), "title": s["title"],
                    "minutes": s["minutes"], "sales_cents": s["sales_cents"], "average_seller_cents": rint(avg),
                    "pct_of_average": rint(100.0 * s["sales_cents"] / avg) if avg else None,
                    "same_dates": snap["start_day"] <= day <= snap["end_day"]})
    return out[::-1]


def market(conn, now=None):
    now = get_now(now)
    tz = db.tz(conn)
    env = envelope(conn, now, ["weftify", "whatnot_api"])
    env.update(period=None, yugioh=None, games=[], history=[], cells=[], top=[], my_shows=[], recent=None)
    snaps = conn.execute("SELECT * FROM market_snapshots WHERE game='yugioh' ORDER BY end_day, start_day").fetchall()
    if not snaps:
        env["status"] = "no_data"
        env["message"] = "No category sales collected yet. They come with the next collection (Settings, Collect now)."
        return env
    snap = snaps[-1]
    cells = _cells(conn, snap)
    age = (to_local(now, tz).date() - date.fromisoformat(snap["end_day"])).days
    env["period"] = {"start_day": snap["start_day"], "end_day": snap["end_day"], "days": snap["days"],
                     "age_days": age, "old": age > OLD_AFTER_DAYS,
                     "label": "%s to %s" % (fmt_date(snap["start_day"]),
                                            fmt_date(snap["end_day"]) + ", " + snap["end_day"][:4])}
    env["yugioh"] = _summary(conn, snap)
    env["history"] = [_summary(conn, s) for s in snaps]
    env["games"] = sorted((_summary(conn, s) for s in conn.execute(
        "SELECT * FROM market_snapshots WHERE source=? AND start_day=? AND end_day=?",
        (snap["source"], snap["start_day"], snap["end_day"]))), key=lambda g: -g["sales_cents"])

    for (wd, hr), c in cells.items():
        lwd, lhr = _local_slot(wd, hr, snap, tz)
        live, times = c["live_sellers_sum"], c["occurrences"]
        ranked = bool(live) and c["sellers"] >= MIN_SELLERS and c["sale_dates"] == times
        env["cells"].append({"weekday": lwd, "hour": lhr, "label": slot_label(lwd, lhr),
                             "score": rint(c["sales_cents"] / live) if live else None,
                             "sales_per_hour_cents": rint(c["sales_cents"] / times),
                             "live_sellers": round(live / times, 1), "sellers_with_sales": c["sellers"],
                             "status": "ok" if ranked else ("few" if live else "no_data")})
    env["cells"].sort(key=lambda c: (c["weekday"], c["hour"]))
    for c in sorted((c for c in env["cells"] if c["status"] == "ok"), key=lambda c: -c["score"]):
        if any(t["weekday"] == c["weekday"] and abs(t["hour"] - c["hour"]) <= 2 for t in env["top"]):
            continue
        env["top"].append(c)
        if len(env["top"]) == 3:
            break

    mine = _my_shows(conn, now, tz, snap, cells)
    last = [s for s in mine if s["start"] >= now - timedelta(days=RECENT_DAYS) and s["average_seller_cents"]]
    if last:
        sales, avg = sum(s["sales_cents"] for s in last), sum(s["average_seller_cents"] for s in last)
        env["recent"] = {"shows": len(last), "days": RECENT_DAYS, "sales_cents": sales, "average_seller_cents": avg,
                         "pct_of_average": rint(100.0 * sales / avg)}
    for s in mine:
        del s["start"]
    env["my_shows"] = mine
    return env
