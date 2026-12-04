"""Hand-made WhatnotAnalytics databases for tests (shared by every station). Nothing here is real data.

Quick use:
    import fakedata
    conn, folder = fakedata.build(category="slow", me="below")     # or fakedata.slow(), normal(), busy(), ...
    ... verdict.overview(conn, now=fakedata.NOW) ...
    fakedata.close(conn, folder)

The database file is <folder>/analytics.db, so a test server can point WNA_DATA at `folder`.
Everything is placed relative to NOW (Thursday 2026-12-03, 3:00 PM Central), and the history crosses the
2026-11-01 clock change. A fixed random seed makes every build identical.

Low-level adders (add_show, add_order, add_price, add_note, ...) let a test write its own exact numbers.
"""
import hashlib
import json
import random
import shutil
import tempfile
import zlib
from datetime import date, datetime, time, timedelta
from pathlib import Path

from wna import db
from wna.timeutil import UTC, iso, local_to_utc, week_start

NOW = datetime(2026, 12, 3, 21, 0, tzinfo=UTC)        # Thursday 3:00 PM Central (standard time)
TZ = "America/Chicago"
THIS_WEEK = date(2026, 11, 30)                         # Monday of NOW's week
SEED = 20261203
GAMES = {"yugioh": 2, "pokemon": 3, "onepiece": 68}
BUYER_KEYS = ["bk_" + format(i * 7919 + 104729, "x") * 3 for i in range(9)]   # look like salted hashes
BUYER_STATE = "TX"


# ---------------------------------------------------------------- open / close
def new_db(folder=None):
    """An empty database (schema only) in a new temp folder. Returns (conn, folder)."""
    folder = Path(folder) if folder else Path(tempfile.mkdtemp(prefix="wna_fake_"))
    folder.mkdir(parents=True, exist_ok=True)
    conn = db.connect(folder / "analytics.db")
    return conn, folder


def close(conn, folder):
    """Close the connection and delete the temp folder."""
    try:
        conn.close()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def monday(weeks_ago=0):
    """Monday of the week `weeks_ago` weeks before NOW's week (0 = this week)."""
    return THIS_WEEK - timedelta(weeks=weeks_ago)


def local(day, hour=19, minute=0):
    """A Central wall-clock time on a date -> aware UTC datetime."""
    return local_to_utc(datetime.combine(day, time(hour, minute)), TZ)


# ---------------------------------------------------------------- adders
def add_show(conn, show_id, start, minutes=180, peak=40, sales_cents=60000, orders=30, impressions=9000,
             distinct=None, status="ended", source="whatnot_api", title=None, items_listed=None,
             started_estimated=0):
    """One show. `start` is an aware UTC datetime (use local(day, hour)). Pass sales_cents=None and
    orders=None for a show whose numbers are not known (they then come from orders / ledger rows, if any)."""
    with conn:
        conn.execute(
            "INSERT INTO shows(show_id, title, status, started_at, started_estimated, ended_at, stream_minutes, "
            "peak_viewers, distinct_viewers, impressions, sales_cents, orders_count, items_listed, "
            "analytics_status, source, first_seen_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (show_id, title or f"Yu-Gi-Oh packs {show_id}", status, iso(start), started_estimated,
             iso(start + timedelta(minutes=minutes)) if minutes else None, minutes, peak,
             distinct if distinct is not None else (peak * 6 if peak is not None else None), impressions,
             sales_cents, orders, items_listed, "GENERATED" if sales_cents is not None else None, source,
             iso(start), iso(start)))
    return show_id


def add_order(conn, order_id, show_id, created, subtotal_cents, status="completed", ttype="auction",
              buyer_key=None, title=None, quantity=1):
    with conn:
        conn.execute(
            "INSERT INTO orders(order_id, show_id, status, transaction_type, subtotal_cents, shipping_cents, "
            "tax_cents, discount_cents, total_cents, created_at, updated_at, buyer_key, source, fetched_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (order_id, show_id, status, ttype, subtotal_cents, 447, 0, 0, subtotal_cents + 447, iso(created),
             iso(created), buyer_key or BUYER_KEYS[zlib.crc32(order_id.encode()) % len(BUYER_KEYS)], "whatnot_api",
             iso(created)))
        if title:
            conn.execute("INSERT INTO order_items(order_id, line_no, title, quantity, unit_price_cents, source) "
                         "VALUES(?,?,?,?,?,?)", (order_id, 1, title, quantity, subtotal_cents // max(quantity, 1),
                                                 "whatnot_api"))
    return order_id


def add_ledger(conn, ledger_id, order_id, show_id, placed, amount_cents, txn_type="order earnings",
               buy_format="auction", title="Booster pack", quantity=1, show_title=None):
    """One imported money row. A refund is txn_type='refund' with the refunded amount."""
    with conn:
        conn.execute(
            "INSERT INTO ledger(ledger_id, order_id, show_id, show_title, order_placed_at, txn_type, buy_format, "
            "title, quantity, original_price_cents, net_cents, buyer_state, source) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ledger_id, order_id, show_id, show_title, iso(placed), txn_type, buy_format, title, quantity,
             amount_cents, amount_cents, BUYER_STATE, "whatnot_csv"))
    return ledger_id


def add_note(conn, at, live_shows, top_viewers=None, game="yugioh", note=None):
    with conn:
        cur = conn.execute("INSERT INTO category_notes(noted_at, game, live_shows, top_viewers, note, created_at) "
                           "VALUES(?,?,?,?,?,?)", (iso(at), game, live_shows, top_viewers, note, iso(at)))
    return cur.lastrowid


def add_event(conn, kind, title, start_date, end_date=None, game="yugioh", weight=1.0, source="newsbot",
              created_by="auto"):
    as_text = lambda d: d.isoformat() if isinstance(d, date) else d
    with conn:
        cur = conn.execute(
            "INSERT INTO events(kind, title, start_date, end_date, game, weight, source, created_by, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)", (kind, title, as_text(start_date), as_text(end_date) if end_date else None,
                                          game, weight, source, created_by, iso(NOW)))
    return cur.lastrowid


def add_group(conn, group_id, game, name, published_on):
    with conn:
        conn.execute("INSERT INTO tcg_groups(group_id, category_id, name, abbreviation, published_on, fetched_at) "
                     "VALUES(?,?,?,?,?,?)", (group_id, GAMES[game], name, name[:4].upper(),
                                             published_on.isoformat() if isinstance(published_on, date)
                                             else published_on, iso(NOW)))
    return group_id


def add_product(conn, product_id, game, group_id, name, kind="box", sealed=True):
    with conn:
        conn.execute("INSERT INTO tcg_products(product_id, category_id, group_id, name, kind, is_sealed, rarity, "
                     "fetched_at) VALUES(?,?,?,?,?,?,?,?)",
                     (product_id, GAMES[game], group_id, name, kind, 1 if sealed else 0,
                      None if sealed else "Secret Rare", iso(NOW)))
    return product_id


def add_price(conn, product_id, day, market_cents, sub_type="Normal", source="tcgcsv_daily"):
    with conn:
        conn.execute("INSERT OR REPLACE INTO tcg_prices(product_id, sub_type, day, market_cents, low_cents, "
                     "mid_cents, source) VALUES(?,?,?,?,?,?,?)",
                     (product_id, sub_type, day.isoformat() if isinstance(day, date) else day, market_cents,
                      market_cents, market_cents, source))


def add_prices(conn, rows, source="tcgcsv_daily"):
    """Many prices at once: rows of (product_id, day (date), market_cents)."""
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO tcg_prices(product_id, sub_type, day, market_cents, low_cents, mid_cents, "
            "source) VALUES(?,?,?,?,?,?,?)",
            [(p, "Normal", d.isoformat(), c, c, c, source) for p, d, c in rows])


def add_trends(conn, values_by_game, period="week", file_name="trends.csv", imported_at=None):
    """One imported Google Trends file. values_by_game = {game: {period start (date): value}}.
    Returns the import id."""
    imported_at = imported_at or NOW
    with conn:
        cur = conn.execute(
            "INSERT INTO imports(kind, file_name, sha256, imported_at, rows_new, rows_dup, rows_bad) "
            "VALUES('google_trends', ?, ?, ?, ?, 0, 0)",
            (file_name, hashlib.sha256((file_name + iso(imported_at)).encode()).hexdigest(), iso(imported_at),
             sum(len(v) for v in values_by_game.values())))
        imp = cur.lastrowid
        terms = {"yugioh": "Yu-Gi-Oh! Trading Card Game", "pokemon": "Pokemon Trading Card Game",
                 "onepiece": "One Piece Card Game", "sports": "Sports card", "whatnot": "Whatnot"}
        for game, values in values_by_game.items():
            conn.executemany(
                "INSERT INTO trends(import_id, term, game, period_start, period, value, below_one, region) "
                "VALUES(?,?,?,?,?,?,0,'United States')",
                [(imp, terms.get(game, game), game, d.isoformat(), period, v) for d, v in values.items()])
    return imp


def add_run(conn, source, at=None, ok=True, error=None, rows=1):
    at = at or NOW - timedelta(hours=1)
    with conn:
        conn.execute("INSERT INTO runs(source, started_at, finished_at, ok, rows, error) VALUES(?,?,?,?,?,?)",
                     (source, iso(at), iso(at + timedelta(minutes=1)), 1 if ok else 0, rows, error))


# ---------------------------------------------------------------- scenario parts
CATEGORY_LEVEL = {"slow": 0.93, "normal": 1.00, "busy": 1.07}        # sealed prices in the current week
TRENDS_LEVEL = {"slow": 36, "normal": 50, "busy": 66}                # search interest in the current week
NOTES_LEVEL = {"slow": 13, "normal": 20, "busy": 28}                 # live shows noted in the current week
IMPRESSIONS_LEVEL = {"slow": 0.70, "normal": 1.00, "busy": 1.35}     # tile impressions in the current week
ME_LEVEL = {"below": 0.60, "usual": 1.00, "above": 1.45}             # the owner's last 3 streams
SEALED = [("Booster Box", "box", 6500), ("Booster Box 1st run", "box", 7200), ("Display Box", "box", 8000),
          ("Bundle", "bundle", 9500), ("Collector Box", "box", 11000), ("Booster Case", "case", 60000)]
SINGLES = [("Chase card A", 2500), ("Chase card B", 4800), ("Chase card C", 12000)]


def fill_market(conn, rng, category="normal", weeks=44, gaps=(), market_wide=False):
    """Sealed and chase-card prices of three card games, one price every Wednesday for `weeks` weeks back.
    Every week the whole game moves by up to +-1% around its level, each product by another +-0.3%.
    In the current week Yu-Gi-Oh sits at CATEGORY_LEVEL[category]; the other games sit at 1.00, or at the
    same level as Yu-Gi-Oh with market_wide."""
    rows = []
    for gi, game in enumerate(GAMES):
        new_group = add_group(conn, 1000 + gi, game, f"{game} new set", date(2026, 1, 16))
        old_group = add_group(conn, 2000 + gi, game, f"{game} old set", date(2023, 3, 10))
        products = []
        for pi, (name, kind, base) in enumerate(SEALED):
            pid = add_product(conn, 10000 * (gi + 1) + pi, game, new_group, f"{game} new set {name}", kind)
            products.append((pid, base))
        old = add_product(conn, 10000 * (gi + 1) + 50, game, old_group, f"{game} old set Booster Box", "box")
        singles = [(add_product(conn, 10000 * (gi + 1) + 100 + si, game, new_group, name, "single", False), base)
                   for si, (name, base) in enumerate(SINGLES)]
        for back in range(weeks, -1, -1):
            if -back in gaps:
                continue
            day = monday(back) + timedelta(days=2)                       # Wednesday
            level = 1.0 + rng.uniform(-0.01, 0.01)
            if back == 0:                                                 # other games hold still this week
                level = CATEGORY_LEVEL[category] if (game == "yugioh" or market_wide) else 1.0
            for pid, base in products:
                rows.append((pid, day, int(round(base * level * (1.0 + rng.uniform(-0.003, 0.003))))))
            rows.append((old, day, int(round(30000 * (1.0 + 0.02 * (weeks - back))))))     # old box keeps climbing
            for si, (pid, base) in enumerate(singles):
                drift = 1.0 + (0.01 * (si - 1)) * (weeks - back)          # A falls, B flat, C rises
                rows.append((pid, day, int(round(base * max(drift, 0.3)))))
    add_prices(conn, rows)


def fill_trends(conn, rng, category="normal", weeks=60, imported_at=None):
    """One Google Trends file: weekly values (weeks start on Sunday, like Google's) around 50, with the last
    week (the Sunday before THIS_WEEK's Monday) at TRENDS_LEVEL[category] for Yu-Gi-Oh.

    By default the file was imported 2 hours before NOW, a Thursday: its last row (Sun Nov 29 to Sat Dec 5)
    was then a part-finished week, which the analysis leaves out, exactly as with a real download. Pass
    imported_at on or after Sunday Dec 6 for a file whose last week is complete."""
    values = {}
    for game in ("yugioh", "pokemon", "onepiece", "sports", "whatnot"):
        values[game] = {}
        for back in range(weeks, -1, -1):
            sunday = monday(back) - timedelta(days=1)
            v = 50 + rng.randint(-3, 3)
            if back == 0 and game == "yugioh":
                v = TRENDS_LEVEL[category]
            values[game][sunday] = float(v)
    return add_trends(conn, values, imported_at=imported_at or NOW - timedelta(hours=2))


def fill_notes(conn, rng, category="normal", weeks=10, gaps=()):
    """Three notes a week (Mon 8 PM, Tue 8 PM, Wed 9 PM): about 20 live shows, NOTES_LEVEL in the current week."""
    for back in range(weeks, -1, -1):
        if -back in gaps:
            continue
        for offset, hour in ((0, 20), (1, 20), (2, 21)):
            live = 20 + rng.randint(-2, 2)
            if back == 0:
                live = NOTES_LEVEL[category] + rng.randint(-1, 1)
            add_note(conn, local(monday(back) + timedelta(days=offset), hour), live, 150 + rng.randint(-15, 15))


def fill_shows(conn, rng, me="usual", category="normal", weeks=12, gaps=(), zero_sale=False, outliers=False,
               order_weeks=4):
    """The owner's shows: Tuesday, Thursday and Saturday at 7 PM Central, 3 hours, about 40 peak viewers and
    $600. The last 3 shows before NOW (Thu Nov 26, Sat Nov 28, Tue Dec 1) are scaled by ME_LEVEL[me].
    zero_sale: the Saturday three weeks ago sold nothing. outliers: Sat Nov 7 is a release day (x2.2) and
    Tue Nov 10 has one huge sale (x8). Shows of the last `order_weeks` weeks also get their orders."""
    starts = []
    for back in range(weeks, -1, -1):
        if -back in gaps:
            continue
        for offset in (1, 3, 5):
            start = local(monday(back) + timedelta(days=offset), 19)
            if start + timedelta(hours=3) <= NOW:
                starts.append((back, offset, start))
    last3 = {s for _, _, s in starts[-3:]}
    ids = []
    for back, offset, start in starts:
        peak = int(round(40 * (1 + rng.uniform(-0.10, 0.10))))
        sales = int(round(60000 * (1 + rng.uniform(-0.10, 0.10))))
        impressions = int(round(9000 * (1 + rng.uniform(-0.05, 0.05))))
        if back == 0:
            impressions = int(round(impressions * IMPRESSIONS_LEVEL[category]))
        if start in last3:
            peak = int(round(peak * ME_LEVEL[me]))
            sales = int(round(sales * ME_LEVEL[me]))
        if zero_sale and back == 3 and offset == 5:
            peak, sales = 12, 0
        if outliers and back == 4 and offset == 5:
            sales = int(round(sales * 2.2))                # release day, Sat 2026-11-07
        if outliers and back == 3 and offset == 1:
            sales = sales * 8                              # one huge sale, Tue 2026-11-10
        orders = sales // 2000
        sid = f"show-{monday(back) + timedelta(days=offset):%Y%m%d}"      # the local day
        add_show(conn, sid, start, 180, peak, sales, orders, impressions)
        ids.append(sid)
        if back <= order_weeks and orders:
            each, extra = divmod(sales, orders)
            for i in range(orders):
                add_order(conn, f"{sid}-o{i:03d}", sid, start + timedelta(minutes=5 + i * 170 // orders),
                          each + (extra if i == 0 else 0), buyer_key=BUYER_KEYS[i % len(BUYER_KEYS)],
                          title=["Booster pack", "Booster box", "Tin"][i % 3])
            add_order(conn, f"{sid}-give", sid, start + timedelta(minutes=30), 0, ttype="giveaway")
            add_order(conn, f"{sid}-canc", sid, start + timedelta(minutes=40), 2500, status="cancelled")
    if outliers:
        add_event(conn, "release", "Test Core Set (fake)", date(2026, 11, 7))
    return ids


def fill_calendar(conn):
    add_event(conn, "release", "Test Winter Set (fake)", date(2026, 12, 11))
    add_event(conn, "release", "Test Reprint Pack (fake)", date(2026, 12, 5), weight=0.3)
    add_event(conn, "release", "Pokemon Test Set (fake)", date(2026, 12, 4), game="pokemon", source="tcgcsv")
    add_event(conn, "holiday", "Christmas Day", date(2026, 12, 25), game="all", source="rules")
    add_event(conn, "holiday", "Labor Day", date(2026, 9, 7), game="all", source="rules")


def fill_runs(conn, stale=False):
    for source in ("whatnot_api", "newsbot", "calendar"):
        add_run(conn, source)
    if stale:
        add_run(conn, "tcgcsv_daily", NOW - timedelta(days=5))
        add_run(conn, "tcgcsv_daily", NOW - timedelta(days=1), ok=False, error="TCGCSV did not answer.")
    else:
        add_run(conn, "tcgcsv_daily")


# ---------------------------------------------------------------- whole scenarios
def build(category="normal", me="usual", weeks=12, market_weeks=44, trends_weeks=60, notes_weeks=10,
          gaps=(), zero_sale=False, outliers=False, market_wide=False, stale=False, seed=SEED, folder=None,
          trends_imported=None):
    """A full fake database. category: slow / normal / busy. me: below / usual / above.
    gaps: weeks (0 = this week, -1 = last week, ...) in which nothing was collected: no prices, no shows, no
    notes. Set a *_weeks number to None to leave that kind of data out. trends_imported: when the Google
    Trends file was imported (see fill_trends). Returns (conn, folder)."""
    rng = random.Random(seed)
    conn, folder = new_db(folder)
    if market_weeks is not None:
        fill_market(conn, rng, category, market_weeks, gaps, market_wide)
    if trends_weeks is not None:
        fill_trends(conn, rng, category, trends_weeks, trends_imported)
    if notes_weeks is not None:
        fill_notes(conn, rng, category, notes_weeks, gaps)
    if weeks is not None:
        fill_shows(conn, rng, me, category, weeks, gaps, zero_sale, outliers)
    fill_calendar(conn)
    fill_runs(conn, stale)
    return conn, folder


LATER = NOW + timedelta(days=5)                        # Tuesday 2026-12-08, 3:00 PM Central: the week after
TRENDS_COMPLETE = NOW + timedelta(days=3)              # Sunday 2026-12-06: an import after NOW's week ended


def slow(me="below", **kw):
    """A slow category week (prices, searches, notes and impressions all down)."""
    return build(category="slow", me=me, **kw)


def normal(me="usual", **kw):
    return build(category="normal", me=me, **kw)


def busy(me="above", **kw):
    return build(category="busy", me=me, **kw)


def empty():
    """Schema only: no shows, no prices, no notes, no runs."""
    return new_db()


def little(**kw):
    """Too little data: 2 earlier weeks of prices and searches, 1 of notes, and only 4 shows."""
    return build(weeks=1, market_weeks=2, trends_weeks=2, notes_weeks=1, **kw)


def gappy(**kw):
    """The PC was off for the weeks 5 and 6 weeks ago: no prices, no shows, no notes in them."""
    return build(gaps=(-5, -6), **kw)


def with_outliers(**kw):
    """A release-day show (Sat Nov 7, x2.2) and a show with one huge sale (Tue Nov 10, x8)."""
    return build(outliers=True, **kw)


def with_zero_sale(**kw):
    """The Saturday three weeks ago (Nov 14) sold nothing."""
    return build(zero_sale=True, **kw)


def dump_summary(conn):
    """Row counts per table, as JSON text (handy when a test fails)."""
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return json.dumps({n: conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in names})


__all__ = ["NOW", "LATER", "TRENDS_COMPLETE", "TZ", "THIS_WEEK", "new_db", "close", "monday", "local", "add_show", "add_order", "add_ledger",
           "add_note", "add_event", "add_group", "add_product", "add_price", "add_prices", "add_trends",
           "add_run", "build", "slow", "normal", "busy", "empty", "little", "gappy", "with_outliers",
           "with_zero_sale", "week_start"]
