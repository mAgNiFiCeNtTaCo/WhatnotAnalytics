"""The owner's shows with their numbers, outlier flags and 'your usual'. Read only.

Where a show's sales come from, in this order (CONTRACT.md section 3):
1. the Seller API's own numbers on the show (sales_cents and orders_count both present);
2. the orders stored for that show (paid, not a giveaway, refunds from the ledger taken off);
3. the ledger rows of imported files (sale rows minus refund rows).
If none of the three exists the sales are None (no data), never 0. A show whose numbers say 0 sales is a real 0.
"""
from datetime import timedelta

from .. import db
from ..timeutil import parse_iso, to_local, week_start
from . import stats
from .common import fmt_money, local_text

PAID_STATUSES = ("pending_fulfillment", "completed", "shipped", "delivered", "fulfilled", "partially_fulfilled")
NOT_A_SHOW = ("scheduled", "live", "cancelled")
OUTLIER_Z = 3.5
MAD_FLOOR = 0.10            # the typical spread is taken as at least 10% of the median (see outlier_z)
MIN_BASELINE_SHOWS = 4
RECENT_SHOWS = 3
RECENT_DAYS = 28
EVENT_MIN_WEIGHT = 0.6      # a release counts as a "release day" from this weight up (tins, decks, core sets)


# Ledger transaction types, by an explicit list (review R1, L5). The importer stores order_earnings,
# order_refund, tips, shipping_charge. Anything not listed here (sales_tax, tip_earnings, shipping_refund, a
# type Whatnot adds later) is neither a sale nor a refund, as the import preview tells the owner.
SALE_TYPES = ("", "order_earnings", "order_earning", "earnings", "sale", "order_sale")
REFUND_TYPES = ("order_refund", "refund")


def ledger_kind(txn_type):
    """'sale', 'refund' or None. Spelling is evened out first ('Order Earnings' = 'order_earnings').
    A row with no type at all is taken as a sale."""
    t = "_".join((txn_type or "").strip().lower().replace("-", " ").replace("_", " ").split())
    if t in REFUND_TYPES:
        return "refund"
    if t in SALE_TYPES:
        return "sale"
    return None


def _ledger_amount(row):
    for key in ("original_price_cents", "post_coupon_cents", "buyer_paid_cents", "net_cents"):
        v = row[key]
        if v is not None:
            return abs(v)
    return None


def _read_ledger(conn):
    """(refund cents per order id, per-show dict of orders built from sale rows)."""
    refunds = {}
    by_show = {}
    for row in conn.execute(
            "SELECT ledger_id, order_id, show_id, order_placed_at, txn_type, buy_format, quantity, "
            "original_price_cents, post_coupon_cents, buyer_paid_cents, net_cents FROM ledger"):
        kind = ledger_kind(row["txn_type"])
        if kind is None:
            continue
        amount = _ledger_amount(row)
        key = row["order_id"] or ("ledger:" + row["ledger_id"])
        if kind == "refund":
            refunds[key] = refunds.get(key, 0) + (amount or 0)
            continue
        if row["show_id"] is None:
            continue
        if "giveaway" in (row["buy_format"] or "").lower():
            continue
        o = by_show.setdefault(row["show_id"], {}).setdefault(key, {"cents": 0, "qty": 0, "at": None})
        o["cents"] += amount or 0
        o["qty"] += row["quantity"] if row["quantity"] is not None else 1
        if row["order_placed_at"] and (o["at"] is None or row["order_placed_at"] < o["at"]):
            o["at"] = row["order_placed_at"]
    return refunds, by_show


def _read_orders(conn):
    """Per-show list of stored orders that count as sales (paid, not a giveaway)."""
    qty = {r[0]: r[1] for r in conn.execute(
        "SELECT order_id, SUM(COALESCE(quantity, 1)) FROM order_items GROUP BY order_id")}
    by_show, seen = {}, set()
    for row in conn.execute("SELECT order_id, show_id, status, transaction_type, subtotal_cents, created_at "
                            "FROM orders WHERE show_id IS NOT NULL"):
        seen.add(row["show_id"])
        if row["status"] not in PAID_STATUSES or (row["transaction_type"] or "").lower() == "giveaway":
            continue
        by_show.setdefault(row["show_id"], []).append(
            {"order_id": row["order_id"], "cents": row["subtotal_cents"] or 0, "at": row["created_at"],
             "qty": qty.get(row["order_id"], 1)})
    return by_show, seen


def paid_orders_by_show(conn):
    """{show_id: [(created_at datetime, cents)]} of the sales we know the time of (orders, else ledger rows),
    refunds taken off. Used by the live view ('your usual at this point of a show')."""
    refunds, ledger_shows = _read_ledger(conn)
    order_shows, seen = _read_orders(conn)
    out = {}
    for show_id in seen:
        rows = []
        for o in order_shows.get(show_id, []):
            net = o["cents"] - refunds.get(o["order_id"], 0)
            if refunds.get(o["order_id"]) and net <= 0:
                continue
            rows.append((parse_iso(o["at"]), max(net, 0)))
        out[show_id] = rows
    for show_id, orders in ledger_shows.items():
        if show_id in out:
            continue
        rows = []
        for key, o in orders.items():
            net = o["cents"] - refunds.get(key, 0)
            if refunds.get(key) and net <= 0:
                continue
            rows.append((parse_iso(o["at"]), max(net, 0)))
        out[show_id] = rows
    return out


def load_shows(conn, tz=None):
    """Every show that really ran (not scheduled, live or cancelled), oldest first, as plain dicts."""
    tz = tz or db.tz(conn)
    refunds, ledger_shows = _read_ledger(conn)
    order_shows, shows_with_orders = _read_orders(conn)
    out = []
    for row in conn.execute("SELECT * FROM shows WHERE started_at IS NOT NULL ORDER BY started_at, show_id"):
        if row["status"] in NOT_A_SHOW:
            continue
        start = parse_iso(row["started_at"])
        if start is None:
            continue
        sid = row["show_id"]
        sales_cents = sales_count = items_sold = None
        source = None
        times = []
        if row["sales_cents"] is not None and row["orders_count"] is not None:
            sales_cents, sales_count, source = row["sales_cents"], row["orders_count"], "api"
            if sid in order_shows:
                items_sold = sum(o["qty"] for o in order_shows[sid])
        elif sid in shows_with_orders:
            sales_cents = sales_count = items_sold = 0
            source = "orders"
            for o in order_shows.get(sid, []):
                refund = refunds.get(o["order_id"], 0)
                net = o["cents"] - refund
                if refund and net <= 0:
                    continue                       # fully refunded: not a sale
                sales_cents += max(net, 0)
                sales_count += 1
                items_sold += o["qty"]
                times.append(o["at"])
        elif sid in ledger_shows:
            sales_cents = sales_count = items_sold = 0
            source = "ledger"
            for key, o in ledger_shows[sid].items():
                refund = refunds.get(key, 0)
                net = o["cents"] - refund
                if refund and net <= 0:
                    continue
                sales_cents += max(net, 0)
                sales_count += 1
                items_sold += o["qty"]
                times.append(o["at"])

        minutes = row["stream_minutes"]
        minutes_estimated = False
        if minutes is None and row["ended_at"]:
            end = parse_iso(row["ended_at"])
            if end and end > start:
                minutes = int((end - start).total_seconds() // 60)
        if minutes is None and times:
            stamps = [parse_iso(t) for t in times if t]
            if stamps:
                # No length reported (imported file): first sale to last sale, at least 15 minutes. An estimate.
                minutes = max(15, int((max(stamps) - min(stamps)).total_seconds() // 60))
                minutes_estimated = True
        if minutes is not None and minutes <= 0:
            minutes = None

        lt = to_local(start, tz)
        hours = minutes / 60.0 if minutes else None
        impressions = row["impressions"]
        listed = row["items_listed"]
        sold_for_through = items_sold if items_sold is not None else sales_count
        out.append({
            "show_id": sid, "title": row["title"], "status": row["status"],
            "start": start, "started_at": row["started_at"], "started_local": local_text(start, tz),
            "started_estimated": bool(row["started_estimated"]),
            "local_date": lt.date(), "week": week_start(lt.date()), "weekday": lt.weekday(), "hour": lt.hour,
            "minutes": minutes, "minutes_estimated": minutes_estimated, "hours": hours,
            "peak_viewers": row["peak_viewers"], "distinct_viewers": row["distinct_viewers"],
            "impressions": impressions,
            "impressions_per_hour": (impressions / hours) if (impressions is not None and hours) else None,
            "sales_count": sales_count, "sales_cents": sales_cents, "sales_source": source,
            "avg_price_cents": (int(round(sales_cents / sales_count)) if sales_count else None),
            "sell_through_pct": (round(100.0 * sold_for_through / listed, 1)
                                 if (listed and sold_for_through is not None) else None),
            "orders_per_100_viewers": (round(100.0 * sales_count / row["distinct_viewers"], 1)
                                       if (sales_count is not None and row["distinct_viewers"]) else None),
            "zero_sales": (sales_count == 0) if sales_count is not None else None,
            "sales_per_hour_cents": (sales_cents / hours) if (sales_cents is not None and hours) else None,
            "outlier": False, "outlier_reason": None,
        })
    return out


def has_numbers(show):
    return show["sales_cents"] is not None or show["peak_viewers"] is not None


# ---------------------------------------------------------------- outliers
def special_days(conn):
    """Release and promo days: [(first day, last day, kind, title)] as date texts."""
    out = []
    for row in conn.execute("SELECT kind, title, start_date, end_date, game, weight FROM events "
                            "WHERE kind IN ('release', 'promo')"):
        if row["kind"] == "release":
            if row["game"] not in ("yugioh", "all"):
                continue
            if row["weight"] is not None and row["weight"] < EVENT_MIN_WEIGHT:
                continue
        out.append((row["start_date"], row["end_date"] or row["start_date"], row["kind"], row["title"]))
    return out


def outlier_z(x, group):
    """Modified z-score 0.6745 * (x - median) / MAD, with the MAD taken as at least 10% of the median.
    Without that floor a run of nearly equal shows (MAD close to 0) would flag a perfectly ordinary show."""
    med = stats.median(group)
    m = stats.mad(group)
    if med is None or x is None:
        return None
    spread = max(m, MAD_FLOOR * abs(med))
    if spread > 0:
        return 0.6745 * (x - med) / spread
    return stats.modified_z(x, group)


def flag_outliers(shows, conn, baseline_weeks=None):
    """Mark shows that should not shape 'your usual':
    - a show on a release day or a promo day;
    - a show whose sales or peak viewers sit more than 3.5 'typical spreads' above the middle of the shows
      around it (modified z-score 0.6745 * (x - median) / MAD > 3.5, with the MAD taken as at least 10% of
      the median). The shows around it are the ones of the
      baseline_weeks before it plus itself; with fewer than 5 of those, the ones within baseline_weeks either
      side. Fewer than 5 either way: no score, so no flag.
    Only the high side is flagged: a 0-sale show is a real result and stays in."""
    weeks = baseline_weeks or db.get_setting(conn, "baseline_weeks") or 8
    span = timedelta(weeks=weeks)
    days = special_days(conn)
    for s in shows:
        s["outlier"], s["outlier_reason"] = False, None
        day = s["local_date"].isoformat()
        for first, last, kind, title in days:
            if first <= day <= last:
                s["outlier"] = True
                s["outlier_reason"] = ("Release day: " if kind == "release" else "Promo day: ") + title
                break
    for s in shows:
        if s["outlier"]:
            continue
        before = [o for o in shows if s["start"] - span <= o["start"] <= s["start"]]
        around = [o for o in shows if abs(o["start"] - s["start"]) <= span]
        for key, name in (("sales_cents", "Sales"), ("peak_viewers", "Viewers")):
            if s[key] is None:
                continue
            group = [o[key] for o in before if o[key] is not None]
            if len(group) < MIN_BASELINE_SHOWS + 1:
                group = [o[key] for o in around if o[key] is not None]
            if len(group) < MIN_BASELINE_SHOWS + 1:
                continue
            z = outlier_z(s[key], group)
            if z is not None and z > OUTLIER_Z:
                med = stats.median(group)
                if key == "sales_cents":
                    detail = f"{fmt_money(s[key])} against a middle of {fmt_money(med)}"
                else:
                    detail = f"{s[key]} against a middle of {med:g}"
                s["outlier"] = True
                s["outlier_reason"] = f"{name} far above the shows around it ({detail})"
                break
    return shows


# ---------------------------------------------------------------- your usual
def split_recent(shows, now, baseline_weeks, n_recent=RECENT_SHOWS):
    """(recent, baseline, left_out): the last n_recent shows of the last 28 days, the shows of the
    baseline_weeks before the first of them that are not outliers, and the outliers left out."""
    done = [s for s in shows if s["start"] <= now and has_numbers(s)]
    recent = [s for s in done if s["start"] >= now - timedelta(days=RECENT_DAYS)][-n_recent:]
    anchor = recent[0]["start"] if recent else now
    window = [s for s in done if anchor - timedelta(weeks=baseline_weeks) <= s["start"] < anchor]
    return recent, [s for s in window if not s["outlier"]], [s for s in window if s["outlier"]]


def usual_of(baseline, left_out=()):
    """Median and mean of the baseline shows. Missing numbers are skipped, zeros are counted."""
    def both(key, rounder):
        vals = [s[key] for s in baseline]
        return rounder(stats.median(vals)), rounder(stats.mean(vals))

    money = lambda x: None if x is None else int(round(x))
    one = lambda x: None if x is None else round(x, 1)
    pv_med, pv_mean = both("peak_viewers", one)
    sc_med, sc_mean = both("sales_cents", money)
    sn_med, sn_mean = both("sales_count", one)
    ih_med, ih_mean = both("impressions_per_hour", one)
    return {"shows": len(baseline), "outliers_left_out": len(left_out),
            "peak_viewers_median": pv_med, "peak_viewers_mean": pv_mean,
            "sales_cents_median": sc_med, "sales_cents_mean": sc_mean,
            "sales_count_median": sn_med, "sales_count_mean": sn_mean,
            "impressions_per_hour_median": ih_med, "impressions_per_hour_mean": ih_mean}


def days_between_shows(shows):
    """Median number of days between the starts of consecutive shows, or None with fewer than 2 shows."""
    starts = [s["start"] for s in shows]
    gaps = [(b - a).total_seconds() / 86400.0 for a, b in zip(starts, starts[1:])]
    return stats.median(gaps)
