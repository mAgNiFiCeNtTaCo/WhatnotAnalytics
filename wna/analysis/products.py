"""Products: which sealed products and chase cards are rising or falling, what the owner sold best, and the
coming releases."""
from datetime import date, timedelta

from .. import db
from ..timeutil import iso, local_date
from .common import GAMES, envelope, get_now
from .shows import PAID_STATUSES, ledger_kind

TOP_PER_GAME = 10
MIN_SEALED_CENTS = 500         # ignore sealed products under $5 (single packs and leftovers move by cents)
BEST_SELLER_WEEKS = 8
UPCOMING_DAYS = 90


def _movers(conn, category_id, game, sealed, newest_day):
    """Products of one game with a price on the newest day and one about 4 weeks before (the newest price on
    the 7 days ending 28 days earlier). One printing per product: the first that has both prices."""
    target = (date.fromisoformat(newest_day) - timedelta(days=28))
    lo = (target - timedelta(days=6)).isoformat()
    kind_test = "p.is_sealed = 1" if sealed else "p.kind = 'single'"
    rows = conn.execute(
        "SELECT p.product_id, p.name, p.kind, g.name AS set_name, now.sub_type, now.market_cents AS now_cents, "
        "(SELECT old.market_cents FROM tcg_prices old WHERE old.product_id = now.product_id "
        "  AND old.sub_type = now.sub_type AND old.day BETWEEN ? AND ? AND old.market_cents IS NOT NULL "
        "  ORDER BY old.day DESC LIMIT 1) AS old_cents "
        "FROM tcg_prices now JOIN tcg_products p ON p.product_id = now.product_id "
        "LEFT JOIN tcg_groups g ON g.group_id = p.group_id "
        f"WHERE now.day = ? AND p.category_id = ? AND {kind_test} AND now.market_cents IS NOT NULL "
        "ORDER BY p.product_id, now.sub_type",
        (lo, target.isoformat(), newest_day, category_id)).fetchall()
    out, seen = [], set()
    for r in rows:
        if r["product_id"] in seen or not r["old_cents"]:
            continue
        if sealed and r["now_cents"] < MIN_SEALED_CENTS:
            continue
        seen.add(r["product_id"])
        out.append({"product_id": r["product_id"], "name": r["name"], "game": game, "kind": r["kind"],
                    "set_name": r["set_name"], "market_cents": r["now_cents"],
                    "market_cents_4w_ago": r["old_cents"],
                    "change_pct_4w": round((r["now_cents"] / r["old_cents"] - 1.0) * 100.0, 1)})
    return out


def _ledger_cents(r):
    return abs(next((r[k] for k in ("original_price_cents", "post_coupon_cents", "buyer_paid_cents", "net_cents")
                     if r[k] is not None), 0))


def _best_sellers(conn, since_text):
    """What sold best by item title: order lines of paid, non-giveaway orders; for orders that have no lines
    stored, the sale rows of imported files. Refund rows are taken off the order they belong to, the same
    way the show numbers do it: a fully refunded order is not a sale, a partly refunded one counts for what
    was kept (review R1, L1)."""
    refunds = {}                    # order id (or 'ledger:<id>' for a row without one) -> refunded cents
    ledger_rows = conn.execute(
        "SELECT ledger_id, order_id, title, txn_type, buy_format, COALESCE(quantity, 1) AS qty, "
        "order_placed_at, original_price_cents, post_coupon_cents, buyer_paid_cents, net_cents FROM ledger"
    ).fetchall()
    for r in ledger_rows:
        if ledger_kind(r["txn_type"]) == "refund":
            key = r["order_id"] or ("ledger:" + r["ledger_id"])
            refunds[key] = refunds.get(key, 0) + _ledger_cents(r)

    orders = {}                     # key -> [[title, qty, cents], ...] in stored order
    marks = ",".join("?" * len(PAID_STATUSES))
    with_lines = set()
    for r in conn.execute(
            "SELECT o.order_id, i.title, COALESCE(i.quantity, 1) AS qty, i.unit_price_cents FROM order_items i "
            f"JOIN orders o ON o.order_id = i.order_id WHERE o.status IN ({marks}) "
            "AND COALESCE(o.transaction_type, '') <> 'giveaway' AND o.created_at >= ? "
            "ORDER BY o.order_id, i.line_no", (*PAID_STATUSES, since_text)):
        with_lines.add(r["order_id"])
        orders.setdefault(r["order_id"], []).append(
            [(r["title"] or "").strip(), r["qty"], (r["unit_price_cents"] or 0) * r["qty"]])
    for r in ledger_rows:
        if (r["order_placed_at"] or "") < since_text:
            continue
        if r["order_id"] in with_lines or ledger_kind(r["txn_type"]) != "sale":
            continue
        if "giveaway" in (r["buy_format"] or "").lower():
            continue
        key = r["order_id"] or ("ledger:" + r["ledger_id"])
        orders.setdefault(key, []).append([(r["title"] or "").strip(), r["qty"], _ledger_cents(r)])

    totals = {}
    for key, lines in orders.items():
        refund = refunds.get(key, 0)
        if refund and refund >= sum(line[2] for line in lines):
            continue                                        # fully refunded: not a sale
        for title, qty, cents in lines:
            kept = cents - min(cents, refund)               # a part refund comes off line by line
            refund -= cents - kept
            if not title:
                continue
            t = totals.setdefault(title, {"title": title, "count": 0, "sales_cents": 0})
            t["count"] += qty
            t["sales_cents"] += kept
    return sorted(totals.values(), key=lambda t: (-t["sales_cents"], -t["count"], t["title"]))[:15]


def summary(conn, now=None):
    now = get_now(now)
    env = envelope(conn, now, ["tcgcsv_daily", "tcgcsv_archive", "whatnot_api", "whatnot_csv", "newsbot",
                               "calendar"], estimate=False)
    newest_day = conn.execute("SELECT MAX(day) FROM tcg_prices").fetchone()[0]
    rising, falling, chase = [], [], []
    if newest_day:
        for game, cat in GAMES.items():
            sealed = _movers(conn, cat, game, True, newest_day)
            rising += sorted([m for m in sealed if m["change_pct_4w"] > 0],
                             key=lambda m: -m["change_pct_4w"])[:TOP_PER_GAME]
            falling += sorted([m for m in sealed if m["change_pct_4w"] < 0],
                              key=lambda m: m["change_pct_4w"])[:TOP_PER_GAME]
            singles = _movers(conn, cat, game, False, newest_day)
            chase += sorted([m for m in singles if m["change_pct_4w"] > 0],
                            key=lambda m: -m["change_pct_4w"])[:TOP_PER_GAME]
    since = iso(now - timedelta(weeks=BEST_SELLER_WEEKS))
    sellers = _best_sellers(conn, since)
    today = local_date(now, db.tz(conn))
    upcoming = [dict(r) for r in conn.execute(
        "SELECT id, kind, title, start_date, end_date, game, weight, source, created_by FROM events "
        "WHERE kind = 'release' AND start_date >= ? AND start_date <= ? ORDER BY start_date, id",
        (today.isoformat(), (today + timedelta(days=UPCOMING_DAYS)).isoformat()))]
    env.update(rising=rising, falling=falling, chase_rising=chase, my_best_sellers=sellers, upcoming=upcoming,
               prices_day=newest_day, best_seller_weeks=BEST_SELLER_WEEKS)
    if not newest_day and not sellers and not upcoming:
        env["status"] = "no_data"
        env["message"] = "No prices, orders or release dates yet."
    return env
