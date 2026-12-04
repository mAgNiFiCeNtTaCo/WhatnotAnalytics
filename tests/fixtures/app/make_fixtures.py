"""One-off: writes the hand-made sample answers in tests/fixtures/app/ (shapes from CONTRACT.md section 3).
Made-up numbers for tests and screenshots only; never shown by the real app."""
import json
import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
NOW = "2026-12-03T21:00:00Z"
MON = date(2026, 11, 30)


def src(source, label, updated, stale=None):
    return {"source": source, "label": label, "last_updated": updated, "stale_since": stale}


SOURCES = [
    src("whatnot_api", "Whatnot Seller API (your shows and orders)", "2026-12-03T20:05:00Z"),
    src("tcgcsv_daily", "TCGplayer prices (TCGCSV)", "2026-12-03T20:06:10Z"),
    src("google_trends", "Google Trends files you imported", "2026-10-20T15:00:00Z", "2026-11-24T15:00:00Z"),
    src("notes", "Your category notes", "2026-12-02T01:10:00Z"),
    src("newsbot", "Yugioh_NewsBot calendar (sets, banlist, tournaments)", "2026-12-03T20:05:30Z"),
    src("calendar", "Holidays, paydays and other calendar rules", "2026-12-01T20:05:00Z"),
]


def env(status="ok", estimate=False, sources=None, message=None, need_days=None):
    return {"status": status, "need_days": need_days, "message": message, "estimate": estimate,
            "sources": SOURCES if sources is None else sources, "generated_at": NOW}


def weeks(n):
    return [(MON - timedelta(weeks=n - 1 - i)).isoformat() for i in range(n)]


def wave(i, base, amp, period, drift=0.0, phase=0.0):
    return base + amp * math.sin((i + phase) * 2 * math.pi / period) + drift * i


def dump(name, obj):
    (OUT / name).write_text(json.dumps(obj, indent=1), encoding="utf-8")


# ------------------------------------------------------------------ overview
overview = env(estimate=True)
overview.update({
    "headline": "Yu-Gi-Oh this week: NORMAL (estimate, medium confidence). Your last 3 streams: BELOW your usual "
                "(viewers -30%, sales -45%). Most likely your streams, not the category.",
    "category": {
        "status": "ok", "need_days": None, "verdict": "normal", "score_z": -0.3, "change_pct": -2.1,
        "confidence": "medium", "week_start": MON.isoformat(),
        "sentence": "Yu-Gi-Oh looks normal this week: sealed prices are flat and your notes show the usual number of shows.",
        "parts": [
            {"key": "price_heat_yugioh", "label": "Yu-Gi-Oh sealed price heat", "change_pct": 0.8, "z": 0.2, "status": "ok",
             "detail": "booster boxes about flat (14 products)", "source": "tcgcsv_daily", "last_updated": "2026-12-03T20:06:10Z"},
            {"key": "trends_yugioh", "label": "Google searches for Yu-Gi-Oh", "change_pct": None, "z": None,
             "status": "no_data", "detail": "the last Trends file is older than 5 weeks", "source": "google_trends",
             "last_updated": "2026-10-20T15:00:00Z"},
            {"key": "my_impressions", "label": "How often Whatnot showed your stream", "change_pct": -6.5, "z": -0.6,
             "status": "ok", "detail": "1,840 an hour vs your usual 1,968", "source": "whatnot_api",
             "last_updated": "2026-12-03T20:05:00Z"},
            {"key": "notes_yugioh", "label": "Shows live in your notes", "change_pct": -3.0, "z": -0.2, "status": "ok",
             "detail": "median 32 shows vs 33 at similar hours", "source": "notes", "last_updated": "2026-12-02T01:10:00Z"},
            {"key": "price_heat_pokemon", "label": "Pokemon sealed price heat", "change_pct": 3.9, "z": 0.9, "status": "ok",
             "detail": "for comparison only", "source": "tcgcsv_daily", "last_updated": "2026-12-03T20:06:10Z"},
            {"key": "price_heat_onepiece", "label": "One Piece sealed price heat", "change_pct": None, "z": None,
             "status": "not_enough_data", "detail": "only 2 products this week", "source": "tcgcsv_daily",
             "last_updated": "2026-12-03T20:06:10Z"},
        ]},
    "me": {
        "status": "ok", "need_days": None, "verdict": "below",
        "metrics": {
            "peak_viewers": {"recent": 42, "usual_median": 60, "usual_mean": 63.4, "change_pct": -30.0},
            "sales_cents": {"recent": 28650, "usual_median": 52100, "usual_mean": 58730, "change_pct": -45.0},
            "sales_count": {"recent": 19, "usual_median": 31, "usual_mean": 33.2, "change_pct": -38.7},
            "impressions": {"recent": 5520, "usual_median": 5904, "usual_mean": 6110, "change_pct": -6.5},
        },
        "recent_show_ids": ["s23", "s24", "s25"],
        "sentence": "Your last 3 streams: viewers -30% and sales -45% against your usual (median of 14 streams in 8 weeks)."},
    "who": {"answer": "your_streams",
            "sentence": "You are down while the category looks normal, so it is more likely your streams than the category."},
    "best_time": {"weekday": 4, "hour": 19, "label": "Friday 7 pm"},
    "next_bump": {"title": "Burst Protocol", "date": "2027-01-22", "kind": "release", "game": "yugioh"},
})
dump("overview.json", overview)

# ------------------------------------------------------------------ category
W = weeks(52)


def pts(fn, gaps=()):
    return [{"week_start": w, "value": None if i in gaps else round(fn(i), 2)} for i, w in enumerate(W)]


series = []
for game, label, base, amp, drift, ph in (("yugioh", "Yu-Gi-Oh", 100, 4, 0.05, 0), ("pokemon", "Pokemon", 100, 7, 0.45, 9),
                                          ("onepiece", "One Piece", 100, 5, -0.12, 20)):
    gaps = set(range(0, 9)) if game == "onepiece" else {30, 31}
    series.append({"key": "price_index_" + game, "label": label + " sealed price index", "game": game, "unit": "index",
                   "estimate": True, "points": pts(lambda i: wave(i, base, amp, 26, drift, ph), gaps)})
    series.append({"key": "price_heat_" + game, "label": label + " price heat", "game": game, "unit": "pct",
                   "estimate": True, "points": pts(lambda i: wave(i, 0, amp * 0.8, 13, 0, ph), gaps | set(range(0, 8)))})
    series.append({"key": "breadth_" + game, "label": label + " share of products rising", "game": game, "unit": "pct",
                   "estimate": False, "points": pts(lambda i: wave(i, 50, 18, 11, 0, ph), gaps)})
for game, label, base, ph in (("yugioh", "Yu-Gi-Oh", 48, 0), ("pokemon", "Pokemon", 78, 5), ("onepiece", "One Piece", 22, 11),
                              ("sports", "Sports cards", 55, 17)):
    series.append({"key": "trends_" + game, "label": label + " search interest", "game": game, "unit": "index",
                   "estimate": False, "points": pts(lambda i: wave(i, base, 9, 17, 0, ph), set(range(46, 52)))})
note_gaps = set(range(0, 40)) | {44}
series.append({"key": "notes_live_shows_yugioh", "label": "Yu-Gi-Oh shows live (your notes)", "game": "yugioh",
               "unit": "count", "estimate": False, "points": pts(lambda i: wave(i, 32, 5, 6), note_gaps)})
series.append({"key": "notes_top_viewers_yugioh", "label": "Top Yu-Gi-Oh viewer count (your notes)", "game": "yugioh",
               "unit": "count", "estimate": False, "points": pts(lambda i: wave(i, 410, 90, 5), note_gaps)})
series.append({"key": "my_impressions_per_hour", "label": "Your tile impressions per hour live", "game": "yugioh",
               "unit": "count", "estimate": False,
               "points": pts(lambda i: wave(i, 1900, 240, 9, 2), set(range(0, 22)) | {33, 34, 41})})
category = env(estimate=True)
category.update({"series": series, "notes_by_hour": [
    {"weekday": 1, "hour": 19, "live_shows_median": 30, "top_viewers_median": 380, "notes": 4},
    {"weekday": 3, "hour": 20, "live_shows_median": 34.5, "top_viewers_median": 455, "notes": 6},
    {"weekday": 4, "hour": 19, "live_shows_median": 41, "top_viewers_median": 610, "notes": 5},
    {"weekday": 5, "hour": 14, "live_shows_median": 27, "top_viewers_median": None, "notes": 2},
    {"weekday": 6, "hour": 18, "live_shows_median": 36, "top_viewers_median": 520, "notes": 3},
]})
dump("category.json", category)

# ------------------------------------------------------------------ me
shows = []
start = datetime(2026, 9, 14, 0, 30, tzinfo=timezone.utc)
plan = [(0, 0), (2, 1), (4, 0), (7, 0), (9, 1), (11, 0), (14, 0), (16, 1), (18, 0), (21, 0), (23, 1), (25, 0), (28, 0),
        (30, 1), (32, 0), (35, 0), (39, 0), (42, 0), (46, 1), (49, 0), (53, 0), (60, 0), (67, 0), (72, 1), (77, 0)]
for n, (d, late) in enumerate(plan, 1):
    st = start + timedelta(days=d, hours=1 if late else 0)
    local = st - timedelta(hours=5 if st < datetime(2026, 11, 1, 7, tzinfo=timezone.utc) else 6)
    peak = round(wave(n, 60, 12, 7))
    sales = round(wave(n, 52000, 14000, 5))
    count = round(sales / 1650)
    row = {"show_id": "s%d" % n, "title": "Yu-Gi-Oh singles + packs #%d" % n, "started_at": st.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "started_local": local.strftime("%a %Y-%m-%d %H:%M"), "started_estimated": False,
           "weekday": local.weekday(), "hour": local.hour, "minutes": 150 + (n % 4) * 15, "peak_viewers": peak,
           "distinct_viewers": peak * 6, "impressions": round(wave(n, 5900, 700, 6)), "sales_count": count,
           "sales_cents": sales, "avg_price_cents": round(sales / count) if count else None,
           "sell_through_pct": None, "orders_per_100_viewers": round(count / (peak * 6) * 100, 1), "zero_sales": False,
           "competition_live_shows": None if n < 16 else 28 + n % 9, "category_change_pct": None if n < 9 else round(wave(n, 0, 4, 6), 1),
           "vs_usual": {"peak_viewers_pct": round((peak - 60) / 60 * 100, 1), "sales_cents_pct": round((sales - 52100) / 52100 * 100, 1)},
           "outlier": False, "outlier_reason": None}
    shows.append(row)
shows[11].update(sales_cents=189400, sales_count=58, avg_price_cents=3266, outlier=True,
                 outlier_reason="Sales far above your usual (one $900 box break).",
                 vs_usual={"peak_viewers_pct": 12.0, "sales_cents_pct": 263.5})
shows[15].update(sales_cents=0, sales_count=0, avg_price_cents=None, orders_per_100_viewers=0.0, zero_sales=True,
                 vs_usual={"peak_viewers_pct": -41.0, "sales_cents_pct": -100.0}, peak_viewers=35)
shows[19].update(peak_viewers=None, distinct_viewers=None, impressions=None, orders_per_100_viewers=None,
                 started_estimated=True, title="(from a Whatnot file) Friday night",
                 vs_usual={"peak_viewers_pct": None, "sales_cents_pct": -8.0})
for row, (pv, sc) in zip(shows[-3:], ((44, 30100), (41, 27900), (42, 28650))):
    row.update(peak_viewers=pv, sales_cents=sc, sales_count=round(sc / 1500), avg_price_cents=1500, sell_through_pct=62.0,
               vs_usual={"peak_viewers_pct": round((pv - 60) / 60 * 100, 1), "sales_cents_pct": round((sc - 52100) / 52100 * 100, 1)})
me = env()
me.update({"shows": shows, "usual": {"shows": 14, "peak_viewers_median": 60, "peak_viewers_mean": 63.4,
                                     "sales_cents_median": 52100, "sales_cents_mean": 58730,
                                     "sales_count_median": 31, "sales_count_mean": 33.2}})
dump("me.json", me)

# ------------------------------------------------------------------ best times
cells = []
streamed = {(0, 19): (3, 17800), (0, 20): (3, 21400), (0, 21): (3, 16100), (2, 19): (5, 19900), (2, 20): (5, 24800),
            (2, 21): (5, 18700), (2, 22): (2, 9800), (4, 19): (6, 30200), (4, 20): (6, 33900), (4, 21): (6, 25100),
            (4, 22): (4, 14900), (5, 14): (1, 12200), (5, 15): (1, 15800), (6, 18): (2, 20100), (6, 19): (2, 22600)}
noted = {(1, 19): 4, (3, 20): 6, (4, 19): 5, (5, 14): 2, (6, 18): 3}
for wd in range(7):
    for hr in range(24):
        n, sph = streamed.get((wd, hr), (0, None))
        nn = noted.get((wd, hr), 0)
        if n == 0 and nn == 0:
            cells.append({"weekday": wd, "hour": hr, "shows": 0, "notes": 0, "score": None, "sales_per_hour_cents": None,
                          "peak_viewers_median": None, "competition_median": None, "status": "no_data"})
            continue
        score = None if n == 0 else round((n * sph + 2 * 19900) / (n + 2))
        cells.append({"weekday": wd, "hour": hr, "shows": n, "notes": nn, "score": score, "sales_per_hour_cents": sph,
                      "peak_viewers_median": None if n == 0 else 48 + n * 3, "competition_median": 30 + nn if nn else None,
                      "status": "no_data" if n == 0 else ("few" if n <= 2 else "ok")})
best = env()
best.update({"cells": cells, "top": [{"weekday": 4, "hour": 20, "label": "Friday 8 pm", "score": 30400},
                                     {"weekday": 4, "hour": 19, "label": "Friday 7 pm", "score": 27625},
                                     {"weekday": 4, "hour": 21, "label": "Friday 9 pm", "score": 23800}]})
dump("besttimes.json", best)

# ------------------------------------------------------------------ products
events = [
    {"id": 11, "kind": "payday", "title": "Payday (Friday)", "start_date": "2026-12-04", "end_date": None, "game": "all",
     "weight": 0.3, "source": "rules", "created_by": "auto"},
    {"id": 12, "kind": "shopping", "title": "Christmas run-up", "start_date": "2026-12-01", "end_date": "2026-12-24",
     "game": "all", "weight": 1.0, "source": "rules", "created_by": "auto"},
    {"id": 13, "kind": "ycs", "title": "YCS (date typed in by hand)", "start_date": "2026-12-12", "end_date": "2026-12-13",
     "game": "yugioh", "weight": 1.0, "source": "owner", "created_by": "owner"},
    {"id": 14, "kind": "holiday", "title": "Christmas Day", "start_date": "2026-12-25", "end_date": None, "game": "all",
     "weight": 1.0, "source": "rules", "created_by": "auto"},
    {"id": 15, "kind": "release", "title": "Burst Protocol", "start_date": "2027-01-22", "end_date": None, "game": "yugioh",
     "weight": 1.0, "source": "newsbot", "created_by": "auto"},
    {"id": 16, "kind": "release", "title": "Pokemon: sample set", "start_date": "2027-01-29", "end_date": None,
     "game": "pokemon", "weight": 1.0, "source": "tcgcsv", "created_by": "auto"},
]
products = env()
products.update({
    "rising": [
        {"product_id": 101, "name": "Sample Set A Booster Box", "game": "yugioh", "kind": "box", "set_name": "Sample Set A", "market_cents": 8450, "change_pct_4w": 14.2},
        {"product_id": 102, "name": "Sample Set B Booster Case", "game": "yugioh", "kind": "case", "set_name": "Sample Set B", "market_cents": 81200, "change_pct_4w": 9.6},
        {"product_id": 103, "name": "Sample Pokemon Elite Bundle", "game": "pokemon", "kind": "bundle", "set_name": "Sample Pokemon Set", "market_cents": 6999, "change_pct_4w": 8.1},
    ],
    "falling": [
        {"product_id": 201, "name": "Sample Set C Booster Box", "game": "yugioh", "kind": "box", "set_name": "Sample Set C", "market_cents": 5210, "change_pct_4w": -11.4},
        {"product_id": 202, "name": "Sample One Piece Booster Box", "game": "onepiece", "kind": "box", "set_name": "Sample OP Set", "market_cents": 11900, "change_pct_4w": -6.3},
    ],
    "chase_rising": [
        {"product_id": 301, "name": "Sample Chase Card (Secret Rare)", "game": "yugioh", "kind": "single", "set_name": "Sample Set A", "market_cents": 14500, "change_pct_4w": 31.0},
        {"product_id": 302, "name": "Sample Chase Card 2 (Quarter Century)", "game": "yugioh", "kind": "single", "set_name": "Sample Set B", "market_cents": 4200, "change_pct_4w": None},
    ],
    "my_best_sellers": [
        {"title": "Mystery pack $10", "count": 212, "sales_cents": 212000},
        {"title": "Sample Set A booster pack", "count": 164, "sales_cents": 98400},
        {"title": "Singles pick-a-card $5", "count": 131, "sales_cents": 65500},
        {"title": "Sample Set B booster box", "count": 6, "sales_cents": 51000},
        {"title": "Sleeves bundle", "count": 22, "sales_cents": 17600},
    ],
    "upcoming": events[2:],
})
dump("products.json", products)

# ------------------------------------------------------------------ future
hw = weeks(14)
fw = [(MON + timedelta(weeks=i)).isoformat() for i in range(1, 5)]


def hist(fn, gaps=()):
    return [{"week_start": w, "value": None if i in gaps else round(fn(i))} for i, w in enumerate(hw)]


forecast = env(estimate=True, sources=[s for s in SOURCES if s["source"] in ("whatnot_api", "tcgcsv_daily", "calendar")])
forecast.update({
    "method": "Each week's middle estimate is the median of your last 8 streamed weeks, times what that kind of week "
              "(release, holiday, payday) did to your past weeks. The range is how much your weeks have really varied "
              "(10th to 90th percentile).",
    "series": [
        {"key": "my_sales_cents", "label": "Your weekly sales", "history": hist(lambda i: wave(i, 104000, 22000, 5), {4, 9}),
         "points": [{"week_start": w, "low": lo, "mid": mid, "high": hi} for w, lo, mid, hi in zip(
             fw, (71000, 76000, 80500, 64000), (101000, 108500, 115000, 92000), (139000, 150000, 158500, 127000))]},
        {"key": "my_peak_viewers", "label": "Your weekly best peak viewers", "history": hist(lambda i: wave(i, 62, 9, 6), {4, 9}),
         "points": [{"week_start": w, "low": lo, "mid": mid, "high": hi} for w, lo, mid, hi in zip(
             fw, (44, 46, 49, 40), (60, 63, 67, 55), (78, 82, 87, 71))]},
        {"key": "category_price_index_yugioh", "label": "Yu-Gi-Oh sealed price index",
         "history": hist(lambda i: wave(i, 101, 2.5, 9, 0.1)),
         "points": [{"week_start": w, "low": lo, "mid": mid, "high": hi} for w, lo, mid, hi in zip(
             fw, (99.1, 98.4, 97.9, 97.2), (101.6, 101.8, 102.0, 102.2), (104.0, 105.1, 106.0, 107.3))]},
    ],
    "calendar_effects": [{"kind": "release", "multiplier": 1.22, "examples": 3}, {"kind": "holiday", "multiplier": 0.8, "examples": 2},
                         {"kind": "payday", "multiplier": 1.0, "examples": 1}],
})
future = env(estimate=True)
future.update({"events": events, "forecast": forecast})
dump("future.json", future)

# ------------------------------------------------------------------ live (one live, one not)
live = env(sources=[SOURCES[0]])
live.update({"token": True, "live": True, "show": {"show_id": "s26", "title": "Friday night Yu-Gi-Oh", "started_at": "2026-12-03T20:10:00Z"},
             "orders": [
                 {"order_id": "o1", "created_at": "2026-12-03T20:16:10Z", "status": "pending_fulfillment", "transaction_type": "auction", "subtotal_cents": 1400},
                 {"order_id": "o2", "created_at": "2026-12-03T20:21:44Z", "status": "pending_fulfillment", "transaction_type": "buy_it_now", "subtotal_cents": 1000},
                 {"order_id": "o3", "created_at": "2026-12-03T20:30:02Z", "status": "pending", "transaction_type": "giveaway", "subtotal_cents": 0},
                 {"order_id": "o4", "created_at": "2026-12-03T20:41:37Z", "status": "pending_fulfillment", "transaction_type": "auction", "subtotal_cents": 2300},
             ],
             "paid_count": 3, "paid_cents": 4700, "giveaways": 1, "checked_at": "2026-12-03T20:59:45Z", "error": None,
             "minutes_in": 50, "usual_at_this_point": {"sales_count_median": 9, "sales_cents_median": 14800, "shows": 14}})
dump("live.json", live)

# ------------------------------------------------------------------ an empty database's answer, for the "no data" paths
empty = env(status="not_enough_data", estimate=True, sources=[], need_days=21,
            message="There are only 2 streams so far. About 21 more days of streams are needed before the app can say what is usual.")
empty.update({"headline": "Not enough data yet: about 21 more days needed.",
              "category": {"status": "not_enough_data", "need_days": 21, "verdict": None, "score_z": None, "change_pct": None,
                           "confidence": None, "week_start": MON.isoformat(), "sentence": "", "parts": []},
              "me": {"status": "not_enough_data", "need_days": 21, "verdict": None, "metrics": {}, "recent_show_ids": [], "sentence": ""},
              "who": {"answer": "unknown", "sentence": "Not enough data yet to say whether it is your streams or the category."},
              "best_time": None, "next_bump": None})
dump("overview_empty.json", empty)
print("wrote", sorted(p.name for p in OUT.glob("*.json")))
