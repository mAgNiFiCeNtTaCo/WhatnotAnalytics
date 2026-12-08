"""The best times to sell, from everyone's sales together (owner's choice, 2026-12-08).

The pool: every category snapshot ever collected (market_cells: what all Yu-Gi-Oh sellers sold in each hour of the
week, and how many were live), plus the owner's own streams as one more seller among them. Both are added up as
dollars and hours live, so the owner weighs exactly as much as the hours they streamed. One seller's hours say little about
the category: they are never shown alone as "best times".

Each new snapshot joins the pool. When two cover the same days, the older one only counts for the days the newer
one does not have. The owner's streams count from the last 52 weeks, and one of their orders counts for at most the
95th percentile of their order values.

Times are ranked on two things per live seller, half and half (geometric mean): dollars against the usual hour, and
items sold against the usual hour. Dollars alone let a few expensive cards crown a quiet afternoon (seen 2026-12-08).
On the map an hour is averaged with the hour before and after it (weights 1, 2, 1). These are averages over sellers, so
a few big ones can still pull an hour up. The snapshots hold no separate days, so no range can be worked out: how sure
it is, is given as the weeks of sales behind it.
"""
from datetime import date, datetime, time, timedelta

from .. import db
from ..timeutil import local_to_utc, to_local
from . import market
from . import shows as showmod
from .common import MONTHS, WEEKDAYS, envelope, get_now, hour_label, rint, slot_label

LOOKBACK_WEEKS = 52
MIN_MINUTES = 60
WINDOW = 3                  # hours in a suggested time
MEDIUM_WEEKS, HIGH_WEEKS = 8, 26
BLOCKS = (("late", "Late night (12-5 AM)", range(0, 5)), ("morning", "Morning (5 AM-noon)", range(5, 12)),
          ("afternoon", "Afternoon (noon-5 PM)", range(12, 17)), ("evening", "Evening (5-9 PM)", range(17, 21)),
          ("night", "Night (9 PM-midnight)", range(21, 24)))
EVENT_KINDS = ("release", "banlist", "holiday", "shopping", "payday", "tax_season", "social_security", "promo", "other")


# ---------------------------------------------------------------- the pool
def load_streams(conn, now, tz):
    """[{show, hours: {(weekday, hour): h}, cents: {...}, orders: {...}}] of streams whose order times are known."""
    orders = showmod.paid_orders_by_show(conn)
    since = now - timedelta(weeks=LOOKBACK_WEEKS)
    picked = []
    for s in showmod.load_shows(conn, tz):
        if not since <= s["start"] <= now or s["minutes_estimated"] or s["sales_cents"] is None:
            continue
        if not s["minutes"] or s["minutes"] < MIN_MINUTES:
            continue
        if not orders.get(s["show_id"]) and s["sales_cents"]:
            continue                                     # sales without known times: cannot be placed
        picked.append(s)
    values = sorted(c for s in picked for _, c in orders.get(s["show_id"], []))
    cap = values[int(len(values) * 0.95)] if values else 0
    out = []
    for s in picked:
        row = {"show": s, "hours": {}, "cents": {}, "orders": {}}
        t, end = s["start"], s["start"] + timedelta(minutes=s["minutes"])
        while t < end:
            step = min(end, t.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
            cell = _cell(t, tz)
            row["hours"][cell] = row["hours"].get(cell, 0.0) + (step - t).total_seconds() / 3600.0
            t = step
        for at, cents in orders.get(s["show_id"], []):
            if at is None:
                continue
            cell = _cell(min(max(at, s["start"]), end - timedelta(seconds=1)), tz)      # a late-booked order: its end
            row["cents"][cell] = row["cents"].get(cell, 0) + min(cents, cap)
            row["orders"][cell] = row["orders"].get(cell, 0) + 1
        out.append(row)
    return out


def _cell(dt, tz):
    lt = to_local(dt, tz)
    return lt.weekday(), lt.hour


def snapshot_days(snaps):
    """[(snapshot, the days only it counts for)], newest first: a day is never counted twice."""
    taken, out = set(), []
    for s in sorted(snaps, key=lambda s: (s["end_day"], s["start_day"]), reverse=True):
        first = date.fromisoformat(s["start_day"])
        days = {first + timedelta(days=i) for i in range(s["days"])} - taken
        taken |= days
        if days:
            out.append((s, days))
    return out


def pool(conn, now, tz):
    """-> (slots {(weekday, hour): totals}, snapshots with their days, own streams). Empty slots without snapshots."""
    snaps = snapshot_days(conn.execute("SELECT * FROM market_snapshots WHERE game='yugioh'").fetchall())
    streams = load_streams(conn, now, tz)
    slots = {}
    for snap, days in snaps:
        share = len(days) / snap["days"]
        for (wd, hr), c in market._cells(conn, snap).items():
            x = slots.setdefault(market._local_slot(wd, hr, snap, tz), {
                "cents": 0.0, "units": 0.0, "live": 0.0, "times": 0.0, "sold": 0.0, "sellers": 0, "my_hours": 0.0})
            x["cents"] += c["sales_cents"] * share
            x["units"] += c["paid_units"] * share
            x["live"] += c["live_sellers_sum"] * share
            x["times"] += c["occurrences"] * share
            x["sold"] += c["sale_dates"] * share
            x["sellers"] = max(x["sellers"], c["sellers"])
    for s in streams if slots else []:
        for cell, h in s["hours"].items():
            if cell in slots:
                slots[cell]["cents"] += s["cents"].get(cell, 0)
                slots[cell]["units"] += s["orders"].get(cell, 0)
                slots[cell]["live"] += h
                slots[cell]["my_hours"] += h
    for x in slots.values():
        # a slot is ranked when enough different sellers sold in it, and on (nearly) every one of its days
        x["ok"] = x["live"] > 0 and x["sellers"] >= market.MIN_SELLERS and x["sold"] >= 0.9 * x["times"]
    return slots, snaps, streams


def _next(cell, hours):
    n = (cell[0] * 24 + cell[1] + hours) % 168
    return n // 24, n % 24


def _rate(slots, cells, what="cents", weights=None):
    cells = list(cells)
    weights = weights or [1] * len(cells)
    top = sum(w * slots[c][what] for c, w in zip(cells, weights) if c in slots)
    live = sum(w * slots[c]["live"] for c, w in zip(cells, weights) if c in slots)
    return top / live if live else None


def _strength(slots, cells, weights=None):
    """1.0 = the usual hour. Dollars and items per live seller against the whole week, half and half."""
    out = 1.0
    for what in ("cents", "units"):
        usual, here = _rate(slots, slots, what), _rate(slots, cells, what, weights)
        if not usual or here is None:
            return None
        out *= here / usual
    return out ** 0.5


def _vs(strength):
    return rint(100.0 * (strength - 1)) if strength is not None else None


def _live(slots, cells):
    times = sum(slots[c]["times"] for c in cells if c in slots)
    return sum(slots[c]["live"] - slots[c]["my_hours"] for c in cells if c in slots) / times if times else None


def windows(slots):
    """The best 3 hours in a row of each weekday, best weekday first."""
    best = {}
    for cell in slots:
        cells = [_next(cell, i) for i in range(WINDOW)]
        if any(not slots.get(c, {}).get("ok") for c in cells):
            continue
        strength = _strength(slots, cells)
        if strength and (cell[0] not in best or strength > best[cell[0]]["strength"]):
            best[cell[0]] = {"weekday": cell[0], "hour": cell[1], "strength": strength, "cells": cells}
    return sorted(best.values(), key=lambda w: -w["strength"])


def _hours_text(hour):
    a, b = hour_label(hour), hour_label((hour + WINDOW) % 24)
    return "%s-%s" % (a[:-3] if a[-2:] == b[-2:] else a, b)


# ---------------------------------------------------------------- the coming days
def _events(conn, day, long_ones=False):
    """What is on the calendar that day, the weightiest two. Things that last over 3 days are asked for apart."""
    text, out = day.isoformat(), []
    for r in conn.execute("SELECT kind, title, weight, start_date, end_date FROM events WHERE start_date <= ? AND COALESCE(end_date, start_date) >= ? "
                          "AND game IN ('yugioh', 'all') ORDER BY COALESCE(weight, 1) DESC, id", (text, text)):
        if r["kind"] not in EVENT_KINDS:
            continue
        if r["kind"] == "release" and r["weight"] is not None and r["weight"] < showmod.EVENT_MIN_WEIGHT:
            continue
        lasts = (date.fromisoformat(r["end_date"] or r["start_date"]) - date.fromisoformat(r["start_date"])).days + 1
        if (lasts > 3) == long_ones and r["title"] not in out:
            out.append(r["title"])
    return out[:2]


def coming_days(conn, now, tz, rows):
    """The next 7 days that still have their best time ahead."""
    by, today, out = {r["weekday"]: r for r in rows}, to_local(now, tz).date(), []
    for i in range(8):
        day = today + timedelta(days=i)
        r = by.get(day.weekday())
        if r is None or local_to_utc(datetime.combine(day, time(r["hour"])), tz) <= now:
            continue
        out.append(dict(r, date=day.isoformat(), date_label="%s, %s %d" % (WEEKDAYS[day.weekday()][:3],
                                                                          MONTHS[day.month - 1], day.day),
                        events=_events(conn, day)))
    return out[:7]


# ---------------------------------------------------------------- the page
def plan(conn, now=None):
    now = get_now(now)
    tz = db.tz(conn)
    env = envelope(conn, now, ["weftify", "whatnot_api", "calendar", "newsbot"])
    slots, snaps, streams = pool(conn, now, tz)
    env.update(cells=[], week=[], next_days=[], on_now=[], blocks=[], basis=None, per_hour_cents=None, sentence="")
    if not slots:
        env["status"] = "no_data"
        env["message"] = "No category sales collected yet. They come with the next collection (Settings, Collect now)."
        return env

    usual = _rate(slots, slots)
    days = set().union(*(d for _, d in snaps))
    live, mine = sum(x["live"] for x in slots.values()), sum(x["my_hours"] for x in slots.values())
    weeks = len(days) / 7.0
    age = (to_local(now, tz).date() - max(days)).days
    env["per_hour_cents"] = rint(usual)
    env["basis"] = {"first_day": min(days).isoformat(), "last_day": max(days).isoformat(), "days": len(days),
                    "age_days": age, "periods": len(snaps), "my_streams": len(streams),
                    "my_share_pct": round(100.0 * mine / live, 1) if live else 0.0,
                    "sure": "high" if weeks >= HIGH_WEEKS else "medium" if weeks >= MEDIUM_WEEKS else "low"}

    for cell in sorted(slots):
        x = slots[cell]
        near = [_next(cell, -1), cell, _next(cell, 1)]
        strength = _strength(slots, near, (1, 2, 1)) if x["live"] else None
        env["cells"].append({"weekday": cell[0], "hour": cell[1], "label": slot_label(*cell), "score": _vs(strength),
                             "per_hour_cents": rint(_rate(slots, near, weights=(1, 2, 1))) if x["live"] else None,
                             "live_sellers": round(_live(slots, [cell]) or 0, 1),
                             "status": "no_data" if strength is None else "ok" if x["ok"] else "few"})
    for rank, w in enumerate(windows(slots), 1):
        units = _rate(slots, w["cells"], "units")
        env["week"].append({"weekday": w["weekday"], "hour": w["hour"], "rank": rank, "hours_label": _hours_text(w["hour"]),
                            "label": "%s %s" % (WEEKDAYS[w["weekday"]], _hours_text(w["hour"])),
                            "per_hour_cents": rint(_rate(slots, w["cells"])), "items_per_hour": round(units, 1),
                            "vs_usual_pct": _vs(w["strength"]),
                            "live_sellers": round(_live(slots, w["cells"]) or 0, 1)})
    env["next_days"] = coming_days(conn, now, tz, env["week"])
    env["on_now"] = _events(conn, to_local(now, tz).date(), long_ones=True)
    for key, label, hours in BLOCKS:
        cells = [c for c in slots if c[1] in hours]
        units, seen = _rate(slots, cells, "units"), _live(slots, cells)
        env["blocks"].append({"key": key, "label": label, "per_hour_cents": rint(_rate(slots, cells)),
                              "items_per_hour": round(units, 1) if units is not None else None,
                              "vs_usual_pct": _vs(_strength(slots, cells)),
                              "live_sellers": round(seen, 1) if seen is not None else None})
    top = [w["label"] for w in env["week"] if w["vs_usual_pct"] > 0][:3]
    if top:
        env["sentence"] = "Best times to sell, across all Yu-Gi-Oh sellers: %s." % (
            top[0] if len(top) == 1 else ", ".join(top[:-1]) + " and " + top[-1])
    else:
        env["sentence"] = "No time is clearly better than the rest yet."
    return env
