"""Tables for the 'Export CSV' links. table(conn, name) -> (headers, rows).

No buyer data, ever: no buyer key, no buyer state, no buyer counts. Money is written in dollars ('12.34'),
times in UTC and in the owner's local time, and 'no data' is an empty cell (never 0).
"""
from .. import db
from ..timeutil import parse_iso
from . import besttimes, category, forecast, market, me, seasons
from .common import WEEKDAYS, get_now, hour_label, local_text, usd

NAMES = ("shows", "orders", "category_weekly", "price_index", "trends", "notes", "besttimes", "forecast", "events",
         "market", "months")


def _blank(v):
    return "" if v is None else v


def _yes(v):
    return "" if v is None else ("yes" if v else "no")


def _shows(conn, now):
    data = me.streams(conn, weeks=260, now=now)
    headers = ["Show id", "Title", "Started (UTC)", "Started (your time)", "Start is an estimate", "Weekday",
               "Hour", "Minutes live", "Peak viewers", "Distinct viewers", "Tile impressions", "Sales count",
               "Sales ($)", "Average price ($)", "Sell-through (%)", "Orders per 100 viewers", "Zero sales",
               "Live Yu-Gi-Oh shows in your notes", "Category change that week (%)",
               "Viewers against your usual (%)", "Sales against your usual (%)", "Outlier", "Outlier reason",
               "Sales numbers from"]
    rows = []
    for s in data["shows"]:
        rows.append([s["show_id"], _blank(s["title"]), s["started_at"], s["started_local"],
                     _yes(s["started_estimated"]), WEEKDAYS[s["weekday"]], hour_label(s["hour"]),
                     _blank(s["minutes"]), _blank(s["peak_viewers"]), _blank(s["distinct_viewers"]),
                     _blank(s["impressions"]), _blank(s["sales_count"]), usd(s["sales_cents"]),
                     usd(s["avg_price_cents"]), _blank(s["sell_through_pct"]),
                     _blank(s["orders_per_100_viewers"]), _yes(s["zero_sales"]),
                     _blank(s["competition_live_shows"]), _blank(s["category_change_pct"]),
                     _blank(s["vs_usual"]["peak_viewers_pct"]), _blank(s["vs_usual"]["sales_cents_pct"]),
                     _yes(s["outlier"]), _blank(s["outlier_reason"]), _blank(s["sales_source"])])
    return headers, rows


def _orders(conn, now):
    tz = db.tz(conn)
    headers = ["Order id", "Show id", "Placed (UTC)", "Placed (your time)", "Status", "Type", "Subtotal ($)",
               "Shipping ($)", "Tax ($)", "Discount ($)", "Total ($)", "Cancelled (UTC)", "Source"]
    rows = []
    # The columns are named one by one on purpose: buyer_key must never be selected here.
    for r in conn.execute("SELECT order_id, show_id, created_at, status, transaction_type, subtotal_cents, "
                          "shipping_cents, tax_cents, discount_cents, total_cents, cancelled_at, source "
                          "FROM orders ORDER BY created_at, order_id"):
        at = parse_iso(r["created_at"])
        rows.append([r["order_id"], _blank(r["show_id"]), _blank(r["created_at"]),
                     local_text(at, tz) if at else "", _blank(r["status"]), _blank(r["transaction_type"]),
                     usd(r["subtotal_cents"]), usd(r["shipping_cents"]), usd(r["tax_cents"]),
                     usd(r["discount_cents"]), usd(r["total_cents"]), _blank(r["cancelled_at"]), r["source"]])
    return headers, rows


def _category_weekly(conn, now):
    data = category.trends(conn, weeks=104, now=now)
    headers = ["Week starting (Monday)"] + [s["label"] for s in data["series"]]
    rows = []
    for i, week in enumerate(data["weeks"]):
        rows.append([week] + [_blank(s["points"][i]["value"]) for s in data["series"]])
    return headers, rows


def _price_index(conn, now):
    data = category.CategoryData(conn, now, back_weeks=104 + category.BASE_WEEKS)
    headers = ["Week starting (Monday)", "Game", "Sealed price index (first week = 100)",
               "Price heat (% against the 8 weeks before)", "Share of products that rose (%)", "Products counted"]
    rows = []
    for w in data.weeks[category.BASE_WEEKS:]:
        for g in category.GAMES:
            c = data.prices[g][w]
            heat = data.price_heat_pct(g, w)
            rows.append([w.isoformat(), category.GAME_LABELS[g],
                         "" if c["index"] is None else round(c["index"], 2),
                         "" if heat is None else round(heat, 2),
                         "" if c["breadth_pct"] is None else round(c["breadth_pct"], 1), c["products"]])
    return headers, rows


def _trends(conn, now):
    headers = ["File number", "Search term", "Game", "Period start", "Period", "Interest (0-100)", "Below 1",
               "Region"]
    rows = [[r["import_id"], r["term"], _blank(r["game"]), r["period_start"], r["period"], _blank(r["value"]),
             "yes" if r["below_one"] else "no", _blank(r["region"])]
            for r in conn.execute("SELECT import_id, term, game, period_start, period, value, below_one, region "
                                  "FROM trends ORDER BY import_id, term, period_start")]
    return headers, rows


def _notes(conn, now):
    tz = db.tz(conn)
    headers = ["Note id", "Noted (UTC)", "Noted (your time)", "Game", "Live shows", "Top viewer count", "Note"]
    rows = []
    for r in conn.execute("SELECT id, noted_at, game, live_shows, top_viewers, note FROM category_notes "
                          "ORDER BY noted_at, id"):
        at = parse_iso(r["noted_at"])
        rows.append([r["id"], r["noted_at"], local_text(at, tz) if at else "", r["game"],
                     _blank(r["live_shows"]), _blank(r["top_viewers"]), _blank(r["note"])])
    return headers, rows


def _besttimes(conn, now):
    data = besttimes.heatmap(conn, now)
    headers = ["Weekday", "Hour", "Your shows", "Your notes", "Score", "Sales per hour, middle show ($)",
               "Peak viewers, middle show", "Live Yu-Gi-Oh shows in your notes (middle)", "Status"]
    words = {"ok": "ok", "few": "few shows", "no_data": "no data"}
    rows = [[WEEKDAYS[c["weekday"]], hour_label(c["hour"]), c["shows"], c["notes"], _blank(c["score"]),
             usd(c["sales_per_hour_cents"]), _blank(c["peak_viewers_median"]), _blank(c["competition_median"]),
             words[c["status"]]] for c in data["cells"]]
    return headers, rows


def _forecast(conn, now):
    data = forecast.forecast(conn, 4, now)
    headers = ["Series", "Week starting (Monday)", "Kind", "Value", "Low", "Middle", "High", "Calendar events"]
    rows = []
    for s in data["series"]:
        money = s["key"].endswith("_cents")
        fmt = usd if money else _blank
        name = s["label"] + (" ($)" if money else "")
        for p in s["history"]:
            rows.append([name, p["week_start"], "history", fmt(p["value"]), "", "", "", ""])
        for p in s["points"]:
            rows.append([name, p["week_start"], "forecast (estimate)", "", fmt(p["low"]), fmt(p["mid"]),
                         fmt(p["high"]), ", ".join(p.get("events", []))])
    return headers, rows


def _events(conn, now):
    headers = ["Event id", "Kind", "Title", "First day", "Last day", "Game", "Weight", "Source", "Added by"]
    rows = [[r["id"], r["kind"], r["title"], r["start_date"], _blank(r["end_date"]), r["game"],
             _blank(r["weight"]), r["source"], r["created_by"]]
            for r in conn.execute("SELECT id, kind, title, start_date, end_date, game, weight, source, created_by "
                                  "FROM events ORDER BY start_date, kind, title, id")]
    return headers, rows


def _market(conn, now):
    data = market.market(conn, now)
    headers = ["Snapshot (Weftify)", "Weekday", "Hour", "All sellers: sales per hour ($)", "Live sellers (estimate)",
               "Sales per live seller per hour ($, estimate)", "Sellers with a sale", "Status"]
    words = {"ok": "ok", "few": "few sellers", "no_data": "no data"}
    period = data["period"]["label"] if data["period"] else ""
    rows = [[period, WEEKDAYS[c["weekday"]], hour_label(c["hour"]), usd(c["sales_per_hour_cents"]), c["live_sellers"],
             usd(c["score"]), c["sellers_with_sales"], words[c["status"]]] for c in data["cells"]]
    return headers, rows


def _months(conn, now):
    data = seasons.seasons(conn, now)
    headers = ["Month", "All sellers: sales a day ($, Weftify)", "Days of it seen", "Yu-Gi-Oh readers (Wikipedia)",
               "Readers against a year before (%)", "Sealed price index", "Prices against a year before (%)",
               "Your streams", "Hours live", "Your sales ($)", "Orders", "Sales per hour live ($)"]
    rows = [[m["month"], usd(m["market_per_day_cents"]), m["market_days"], _blank(m["interest"]),
             _blank(m["interest_yoy_pct"]), _blank(m["price_index"]), _blank(m["price_yoy_pct"]), m["streams"],
             _blank(m["hours"]), usd(m["sales_cents"]), _blank(m["orders"]), usd(m["per_hour_cents"])]
            for y in data["years"][::-1] for m in y["months"]]
    return headers, rows


_TABLES = {"shows": _shows, "orders": _orders, "category_weekly": _category_weekly, "price_index": _price_index,
           "trends": _trends, "notes": _notes, "besttimes": _besttimes, "forecast": _forecast, "events": _events,
           "market": _market, "months": _months}


def table(conn, name, now=None):
    """(headers, rows) of one export. Unknown name: ValueError (the server answers 'not found')."""
    if name not in _TABLES:
        raise ValueError(f"No export called {name!r}. Known: {', '.join(NAMES)}.")
    return _TABLES[name](conn, get_now(now))
