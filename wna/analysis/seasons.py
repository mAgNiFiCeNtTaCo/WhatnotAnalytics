"""Best months and seasons, and a month-by-month record of every year.

Months are judged on Yu-Gi-Oh interest (Wikipedia readers per month): each month divided by the average of the 12
months around it, so a game growing or shrinking over the years does not count as a season. Per calendar month: the
middle value over the last 10 years, the range, and in how many years it was above average. A month is "better" or
"slower" only when it is 2% or more off AND at least 8 in 10 years agree. Interest is readers, not buyers.

The record of every year is about the whole category: what all sellers sold a day (Weftify's snapshots, each month by
the days of it they cover), interest, and sealed prices. The owner's own sales stand beside it and
never decide which month is good (owner's choice, 2026-12-08).
"""
from datetime import date, timedelta

from .. import db
from ..timeutil import to_local
from . import shows as showmod
from . import category, plan, stats
from .common import MONTHS, envelope, get_now, r1, rint, week_list, week_start

YEARS = 10
MIN_YEARS = 3
EDGE = 0.02
AGREE = 0.8                 # at 7 in 10 the answer changed with the years chosen (tried 2026-12-08)
MONTHS_NEEDED = 12
MIN_MONTH_DAYS = 7          # a month counts as recorded from this many days of category sales
SEASONS = (("Winter", (12, 1, 2)), ("Spring", (3, 4, 5)), ("Summer", (6, 7, 8)), ("Fall", (9, 10, 11)))
GAME_NAMES = (("yugioh", "Yu-Gi-Oh"), ("pokemon", "Pokemon"), ("onepiece", "One Piece"), ("magic", "Magic"))
LONG_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December")


def month_no(text):
    """'2026-11' -> a running number, so months can be counted."""
    return int(text[:4]) * 12 + int(text[5:7]) - 1


def month_text(n):
    return "%04d-%02d" % (n // 12, n % 12 + 1)


def ratios(values):
    """{month number: value / the average of the 12 months around it}. Months at the ends (or beside a gap) that do
    not have 6 months on both sides are left out."""
    out = {}
    for n, v in values.items():
        around = [values.get(n + i) for i in range(-6, 7)]
        if any(x is None for x in around):
            continue
        base = (sum(around[1:-1]) + (around[0] + around[-1]) / 2.0) / 12.0
        if base > 0:
            out[n] = v / base
    return out


def month_row(month, by_year):
    """One calendar month (1-12) from {year: ratio}."""
    v = sorted(by_year.values())
    row = {"month": month, "label": LONG_MONTHS[month - 1], "years": len(v), "vs_average_pct": None, "low_pct": None,
           "high_pct": None, "years_above": sum(1 for x in v if x > 1), "verdict": "no_data"}
    if len(v) < MIN_YEARS:
        return row
    mid, up = stats.median(v), row["years_above"] / len(v)
    row.update(vs_average_pct=r1(100 * (mid - 1)), low_pct=r1(100 * (v[0] - 1)), high_pct=r1(100 * (v[-1] - 1)),
               verdict="mixed")
    if mid >= 1 + EDGE and up >= AGREE:
        row["verdict"] = "better"
    elif mid <= 1 - EDGE and up <= 1 - AGREE + 1e-9:
        row["verdict"] = "slower"
    return row


def own_months(conn, now, tz):
    """{month number: the owner's streams of that local month}. Sales per hour only counts streams with both."""
    out = {}
    for s in showmod.load_shows(conn, tz):
        if s["start"] > now or s["sales_cents"] is None:
            continue
        d = s["local_date"]
        m = out.setdefault(d.year * 12 + d.month - 1, {"streams": 0, "hours": 0.0, "sales_cents": 0, "orders": 0,
                                                      "timed_cents": 0})
        m["streams"] += 1
        m["sales_cents"] += s["sales_cents"]
        m["orders"] += s["sales_count"] or 0
        if s["hours"] and not s["minutes_estimated"]:
            m["hours"] += s["hours"]
            m["timed_cents"] += s["sales_cents"]
    for m in out.values():
        m["per_hour_cents"] = rint(m.pop("timed_cents") / m["hours"]) if m["hours"] else None
        m["hours"] = round(m["hours"], 1)
    return out


def market_months(conn):
    """{month number: {per_day_cents, days}}: what all sellers sold a day, over the days of that month we have."""
    out = {}
    for snap, days in plan.snapshot_days(conn.execute("SELECT * FROM market_snapshots WHERE game='yugioh'").fetchall()):
        for d in days:
            m = out.setdefault(d.year * 12 + d.month - 1, {"cents": 0.0, "days": 0})
            m["cents"] += snap["sales_cents"] / snap["days"]
            m["days"] += 1
    return {n: {"per_day_cents": rint(m["cents"] / m["days"]), "days": m["days"]} for n, m in out.items()}


def price_months(conn, first, today):
    """{month number: Yu-Gi-Oh sealed price index at the end of the month}, from month `first` on."""
    this_week = week_start(today)
    start = week_start(date(first // 12, first % 12 + 1, 1))
    weeks = week_list(this_week, (this_week - start).days // 7 + 1)
    out = {}
    for w, v in category.price_series(conn, "yugioh", weeks).items():
        end = w + timedelta(days=6)
        if v["index"] is not None and end < today:
            out[end.year * 12 + end.month - 1] = v["index"]          # weeks come oldest first: the last one stays
    return out


def _pct(now, then):
    return rint(100.0 * (now / then - 1)) if now is not None and then else None


def _names(rows):
    names = [r["label"] for r in rows]
    return " and ".join([", ".join(names[:-1])] * bool(names[:-1]) + names[-1:])


def seasons(conn, now=None):
    now = get_now(now)
    tz = db.tz(conn)
    env = envelope(conn, now, ["wikipedia", "weftify", "tcgcsv_archive", "tcgcsv_daily", "whatnot_api"])
    today = to_local(now, tz).date()
    this = today.year * 12 + today.month - 1
    interest = {}
    for r in conn.execute("SELECT game, month, value FROM interest_months"):
        interest.setdefault(r["game"], {})[month_no(r["month"])] = r["value"]
    ygo = {n: v for n, v in interest.get("yugioh", {}).items() if n < this}
    own = own_months(conn, now, tz)
    market = market_months(conn)

    # --- the twelve months and four seasons
    ratio = {n: v for n, v in ratios(ygo).items() if n >= this - YEARS * 12}
    months = []
    for m in range(1, 13):
        row = month_row(m, {n // 12: v for n, v in ratio.items() if n % 12 + 1 == m})
        sold = [market[n]["per_day_cents"] for n in market if n % 12 + 1 == m]
        row["market_per_day_cents"] = rint(stats.median(sold))
        months.append(row)
    four = []
    for name, ms in SEASONS:
        got = [months[m - 1]["vs_average_pct"] for m in ms if months[m - 1]["vs_average_pct"] is not None]
        seen = [market[n] for n in market if n % 12 + 1 in ms]
        days = sum(x["days"] for x in seen)
        four.append({"label": name, "months": ", ".join(MONTHS[m - 1] for m in ms),
                     "vs_average_pct": r1(stats.mean(got)) if len(got) == 3 else None,
                     "market_per_day_cents": rint(sum(x["per_day_cents"] * x["days"] for x in seen) / days) if days else None,
                     "market_days": days})

    # --- the record of every year
    known = set(own) | set(market)
    first = min(known | {this})
    prices = price_months(conn, first - 12, today)
    years, none = [], {"per_day_cents": None, "days": 0}
    for y in range(today.year, first // 12 - 1, -1):
        rows = []
        for n in range(max(first, y * 12), min(this, y * 12 + 11) + 1):
            o = own.get(n)
            sold = market.get(n, none)
            rows.append({"month": month_text(n), "label": MONTHS[n % 12], "so_far": n == this,
                         "market_per_day_cents": sold["per_day_cents"], "market_days": sold["days"],
                         "market_yoy_pct": _pct(sold["per_day_cents"], market.get(n - 12, none)["per_day_cents"]),
                         "interest": ygo.get(n), "interest_yoy_pct": _pct(ygo.get(n), ygo.get(n - 12)),
                         "price_index": r1(prices.get(n)), "price_yoy_pct": _pct(prices.get(n), prices.get(n - 12)),
                         "streams": o["streams"] if o else 0, "hours": o["hours"] if o else None,
                         "sales_cents": o["sales_cents"] if o else None, "orders": o["orders"] if o else None,
                         "per_hour_cents": o["per_hour_cents"] if o else None})
        mine = [own[n] for n in own if n // 12 == y]
        years.append({"year": y, "months": rows, "streams": sum(x["streams"] for x in mine),
                      "sales_cents": sum(x["sales_cents"] for x in mine) if mine else None})

    latest = max(ygo) if ygo else None
    games = []
    if latest is not None:
        for key, label in GAME_NAMES:
            v = interest.get(key, {})
            games.append({"game": key, "label": label, "latest": v.get(latest),
                          "yoy_pct": _pct(v.get(latest), v.get(latest - 12))})
    chart = [{"year": y, "values": [ygo.get(y * 12 + m) for m in range(12)]}
             for y in range(today.year, today.year - 3, -1) if any(y * 12 + m in ygo for m in range(12))]
    better = [m for m in months if m["verdict"] == "better"]
    slower = [m for m in months if m["verdict"] == "slower"]
    env.update(months=months, seasons=four, years=years, games=games, interest_chart=chart,
               latest=None if latest is None else {"month": month_text(latest), "label": "%s %d" % (
                   LONG_MONTHS[latest % 12], latest // 12), "value": ygo[latest],
                   "yoy_pct": _pct(ygo[latest], ygo.get(latest - 12))},
               better=[m["label"] for m in better], slower=[m["label"] for m in slower],
               months_needed=MONTHS_NEEDED,
               coming=[dict(months[(this + i) % 12]) for i in range(1, 4)], sentence="")
    # category sales by month: only once every month of the year has been recorded
    full = {m: [market[n]["per_day_cents"] for n in market if n % 12 + 1 == m and market[n]["days"] >= MIN_MONTH_DAYS]
            for m in range(1, 13)}
    env["market_months"] = sum(1 for v in full.values() if v)
    env["best_sales_months"] = []
    if env["market_months"] == MONTHS_NEEDED:
        ranked = sorted(range(1, 13), key=lambda m: -stats.median(full[m]))
        env["best_sales_months"] = [LONG_MONTHS[m - 1] for m in ranked[:3]]
    if not any(m["verdict"] != "no_data" for m in months):
        env["status"] = "no_data" if not known else "not_enough_data"
        env["message"] = ("No monthly interest numbers yet. They come with the next collection (Settings, Collect "
                          "now).")
        return env
    bits = []
    if better:
        bits.append("Yu-Gi-Oh interest is usually above average in %s." % _names(better))
    if slower:
        bits.append("Usually below average in %s." % _names(slower))
    if not bits:
        bits.append("No month is reliably better or slower than the others.")
    span = [f["vs_average_pct"] for f in four if f["vs_average_pct"] is not None]
    if len(span) == 4 and max(span) - min(span) < 5:
        bits.append("Whole seasons hardly differ.")
    if env["best_sales_months"]:
        bits.insert(0, "Most category sales so far: %s." % ", ".join(env["best_sales_months"]))
    env["sentence"] = " ".join(bits)
    return env
