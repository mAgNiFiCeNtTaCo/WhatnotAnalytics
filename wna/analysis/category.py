"""Category heat: how busy Yu-Gi-Oh looks, estimated from stand-ins (there is no allowed direct count).

Parts (CONTRACT.md section 3), each 'the week's value against the median of the 8 weeks before':
  price_heat_yugioh  sealed box / bundle / case prices of sets published within 2 years (TCGCSV)   weight 1.0
  trends_yugioh      Google search interest, from the latest imported file that covers the week    weight 1.0
  notes_yugioh       the owner's hand counts of live Yu-Gi-Oh shows, against notes at similar hours weight 1.5
  my_impressions     how often Whatnot showed the owner's stream tile, per hour live     context only, weight 0

Only the three OUTSIDE signals (prices, searches, notes) make the score. The owner's own tile impressions are
worked out and shown beside it, and can lower the confidence when they point the other way, but they never
move the score: they fall with the owner's own streams, so counting them would blame the category for a bad
week of the owner's (review R1, finding H1). No outside signal with a value = no verdict.

Each part's change is also given as a z-score: (the change minus the median of that measure's past changes)
divided by how much the change has usually moved (1.4826 x MAD of the same 'week against its 8 weeks before'
figure over the 26 weeks before). Taking the usual change off first keeps a slow steady drift from being
scored as a huge move every week. Combined z = weighted average of the outside parts' z; below -1 = slower,
above +1 = busier, else normal.

Which week is judged: the current week once it has 2 outside signals, until then the last complete week.

Missing weeks are None and are skipped by every median: a gap is never a zero.
"""
from datetime import date, timedelta

from .. import db
from ..timeutil import parse_iso, to_local, week_start
from . import shows as showmod
from . import stats
from .common import (GAME_LABELS, GAMES, current_week, envelope, fmt_date, fmt_pct, get_now, last_updated_of,
                     r1, r2, week_list)

BASE_WEEKS = 8            # "the 8 weeks before"
MIN_BASE = 4              # at least this many of them must have a value
SPREAD_WEEKS = 26         # how far back the week-to-week spread is measured
MIN_SPREAD = 4            # at least this many past weeks with a change figure
Z_CAP = 4.0               # one part cannot count for more than 4 spreads
HISTORY = BASE_WEEKS + SPREAD_WEEKS + BASE_WEEKS   # weeks of series one verdict needs (42)
SEALED_KINDS = ("box", "bundle", "case")
SET_AGE_DAYS = 730
MIN_PRODUCTS = 3
NOTE_HOURS = 2            # "similar hour" = within 2 hours
# The owner's own tile impressions carry no weight: context beside the score, never part of it.
WEIGHTS = {"price_heat_yugioh": 1.0, "trends_yugioh": 1.0, "my_impressions": 0.0, "notes_yugioh": 1.5}
OUTSIDE = ("price_heat_yugioh", "trends_yugioh", "notes_yugioh")
MIN_SIGNALS_THIS_WEEK = 2  # the current week is judged once this many outside signals have a result in it
# Smallest spread used, so a measure that never moved cannot turn a tiny wiggle into a huge z.
SPREAD_FLOOR = {"price": 0.01, "trends": 0.02, "impressions": 0.02, "notes": 0.05}
SHORT = {"price_heat_yugioh": "sealed prices", "trends_yugioh": "Google searches",
         "my_impressions": "your tile impressions", "notes_yugioh": "live shows in your notes"}


# ---------------------------------------------------------------- weekly series
def price_series(conn, game, weeks):
    """Chain-linked weekly price index of one game's sealed boxes, bundles and cases.

    A product's weekly price is its last market price of the week. Week ratio = the median, over products
    priced in this week and in the last week that has an index value, of price now / price then (sets
    published within 2 years of the week; at least 3 products, else no value). Index = 100 in the first week
    with 3 priced products, then multiplied by each week ratio. Returns {week: {index, ratio, breadth_pct,
    products}} with None where there is no data."""
    out = {w: {"index": None, "ratio": None, "breadth_pct": None, "products": 0} for w in weeks}
    if not weeks or game not in GAMES:
        return out
    first, last = weeks[0], weeks[-1] + timedelta(days=6)
    marks = ",".join("?" * len(SEALED_KINDS))
    rows = conn.execute(
        "SELECT pr.product_id, pr.sub_type, pr.day, pr.market_cents, g.published_on "
        "FROM tcg_prices pr JOIN tcg_products p ON p.product_id = pr.product_id "
        "JOIN tcg_groups g ON g.group_id = p.group_id "
        f"WHERE p.category_id = ? AND p.is_sealed = 1 AND p.kind IN ({marks}) "
        "AND pr.day >= ? AND pr.day <= ? AND pr.market_cents IS NOT NULL AND pr.market_cents > 0 "
        "AND g.published_on IS NOT NULL ORDER BY pr.day",
        (GAMES[game], *SEALED_KINDS, first.isoformat(), last.isoformat())).fetchall()
    weekly = {}          # week -> {item: price}; rows come in day order, so the last one of the week wins
    published = {}
    for r in rows:
        item = (r["product_id"], r["sub_type"])
        weekly.setdefault(week_start(date.fromisoformat(r["day"][:10])), {})[item] = r["market_cents"]
        published[item] = r["published_on"][:10]
    prev = None
    for w in weeks:
        week_end = w + timedelta(days=6)
        oldest = (week_end - timedelta(days=SET_AGE_DAYS)).isoformat()
        prices = {i: p for i, p in weekly.get(w, {}).items() if oldest <= published[i] <= week_end.isoformat()}
        out[w]["products"] = len(prices)
        if prev is None:
            if len(prices) >= MIN_PRODUCTS:
                out[w]["index"] = 100.0
                prev = w
            continue
        then = weekly.get(prev, {})
        ratios = [p / then[i] for i, p in prices.items() if i in then]
        if len(ratios) < MIN_PRODUCTS:
            continue
        ratio = stats.median(ratios)
        out[w]["ratio"] = ratio
        out[w]["index"] = out[prev]["index"] * ratio
        out[w]["breadth_pct"] = 100.0 * sum(1 for x in ratios if x > 1.0) / len(ratios)
        out[w]["products"] = len(ratios)
        prev = w
    return out


def _trend_week(period_start, period):
    d = date.fromisoformat(period_start[:10])
    if period == "week":
        return [week_start(d + timedelta(days=3))]       # Google's weeks start on Sunday: most days fall here
    if period == "month":
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        out, w = [], week_start(d)                       # weeks whose Thursday is in the month
        while w + timedelta(days=3) < nxt:
            if w + timedelta(days=3) >= d:
                out.append(w)
            w += timedelta(weeks=1)
        return out
    return [week_start(d)]


def _period_end(start, period):
    """Last day of a Google Trends row that starts on `start`."""
    if period == "week":
        return start + timedelta(days=6)
    if period == "month":
        return date(start.year + (start.month == 12), start.month % 12 + 1, 1) - timedelta(days=1)
    return start


def trends_by_import(conn, game, tz=None):
    """{import_id: {week: value}} for one game. Values of different imports are not comparable (each file is
    scaled to its own peak), so they are kept apart.

    The newest row of a file is left out when its period holds the day the file was imported: Google had only
    part of that week (or month) then, and a part-week reads lower than the full weeks it is compared with."""
    tz = tz or db.tz(conn)
    rows = conn.execute("SELECT t.import_id, t.period_start, t.period, t.value, i.imported_at FROM trends t "
                        "LEFT JOIN imports i ON i.id = t.import_id "
                        "WHERE t.game = ? AND t.value IS NOT NULL", (game,)).fetchall()
    newest = {}
    for r in rows:
        if r["period_start"] > newest.get(r["import_id"], ""):
            newest[r["import_id"]] = r["period_start"]
    cells = {}
    for r in rows:
        if r["period_start"] == newest[r["import_id"]] and r["imported_at"]:
            at = parse_iso(r["imported_at"])
            start = date.fromisoformat(r["period_start"][:10])
            if at is not None and start <= to_local(at, tz).date() <= _period_end(start, r["period"]):
                continue                                   # a part-finished period
        for w in _trend_week(r["period_start"], r["period"]):
            cells.setdefault(r["import_id"], {}).setdefault(w, []).append(r["value"])
    return {imp: {w: stats.mean(v) for w, v in weeks.items()} for imp, weeks in cells.items()}


def trends_for_week(by_import, week):
    """(import_id, {week: value}) of the NEWEST import (highest number) that has a value for `week`, else
    (None, {})."""
    for imp in sorted(by_import, reverse=True):
        if week in by_import[imp]:
            return imp, by_import[imp]
    return None, {}


def load_notes(conn, tz, game="yugioh"):
    out = []
    for r in conn.execute("SELECT id, noted_at, live_shows, top_viewers, note FROM category_notes "
                          "WHERE game = ? ORDER BY noted_at", (game,)):
        at = parse_iso(r["noted_at"])
        if at is None:
            continue
        lt = to_local(at, tz)
        out.append({"id": r["id"], "at": at, "week": week_start(lt.date()), "weekday": lt.weekday(),
                    "hour": lt.hour, "live_shows": r["live_shows"], "top_viewers": r["top_viewers"],
                    "note": r["note"]})
    return out


def impressions_series(shows):
    """{week: tile impressions per hour live} over the weeks the owner streamed (others are absent)."""
    imp, hrs = {}, {}
    for s in shows:
        if s["impressions"] is None or not s["hours"]:
            continue
        imp[s["week"]] = imp.get(s["week"], 0) + s["impressions"]
        hrs[s["week"]] = hrs.get(s["week"], 0) + s["hours"]
    return {w: imp[w] / hrs[w] for w in imp}


# ---------------------------------------------------------------- one part
def base_of(values, week, base_weeks=BASE_WEEKS):
    """(median of the values of the 8 weeks before `week`, how many of them had a value)."""
    prior = [values.get(week - timedelta(weeks=i)) for i in range(1, base_weeks + 1)]
    prior = stats.clean(prior)
    return stats.median(prior), len(prior)


def rel_change(values, week):
    """value / median of the 8 weeks before - 1, or None (no value, fewer than 4 weeks before, base 0)."""
    cur = values.get(week)
    if cur is None:
        return None
    base, n = base_of(values, week)
    if n < MIN_BASE or not base or base <= 0:
        return None
    return cur / base - 1.0


def weeks_until_enough(values, week, limit=HISTORY):
    """How many more weeks, with a value arriving every week from now on, until a week can be scored: it needs
    4 of its 8 weeks before with a value, and 4 scoreable weeks among the 26 before it. Counted week by week,
    so rebuilding after a long hole is counted too. None if not within `limit` weeks."""
    have = {w for w, v in values.items() if v is not None}

    def has_change(w):
        return w in have and sum(1 for i in range(1, BASE_WEEKS + 1) if w - timedelta(weeks=i) in have) >= MIN_BASE

    for k in range(1, limit + 1):
        target = week + timedelta(weeks=k)
        have.add(target)
        if has_change(target) and sum(1 for i in range(1, SPREAD_WEEKS + 1)
                                      if has_change(target - timedelta(weeks=i))) >= MIN_SPREAD:
            return k
    return None


def series_part(values, week, floor):
    """The numbers of one part for one week, from its weekly series.

    change = value / median of the 8 weeks before - 1.
    z = (change - the median of the past changes) / spread of the past changes (never below `floor`),
    limited to -4..+4. Taking the usual change off means a measure that slides or grows by about the same
    amount every week scores near 0, not at the limit."""
    cur = values.get(week)
    history = sum(1 for i in range(1, HISTORY - BASE_WEEKS + 1) if values.get(week - timedelta(weeks=i)) is not None)
    base, n_base = base_of(values, week)
    out = {"status": "ok", "value": cur, "usual": base, "change": None, "z": None, "history_weeks": history,
           "need_days": None, "usual_change": None}
    if cur is None:
        out["status"] = "no_data"
        return out
    change = rel_change(values, week)
    past = [rel_change(values, week - timedelta(weeks=i)) for i in range(1, SPREAD_WEEKS + 1)]
    past = stats.clean(past)
    if change is None or len(past) < MIN_SPREAD:
        out["status"] = "not_enough_data"
        more = weeks_until_enough(values, week)
        out["need_days"] = None if more is None else more * 7
        return out
    spread = max(floor, stats.robust_spread(past) or 0.0)
    usual_change = stats.median(past)
    out["change"] = change
    out["usual_change"] = usual_change
    out["z"] = stats.clamp((change - usual_change) / spread, -Z_CAP, Z_CAP)
    out["spread"] = spread
    return out


def _hours_apart(a, b):
    d = abs(a - b) % 24
    return min(d, 24 - d)


def notes_ratio(notes, week):
    """(week figure, usable notes, earlier notes). Each note of the week with a live-show count is divided by
    the median count of the earlier notes (8 weeks before) taken within 2 hours of the same time of day; the
    week figure is the median of those ratios. Needs 2 usable notes in the week and 4 earlier notes."""
    mine = [n for n in notes if n["week"] == week and n["live_shows"] is not None]
    first = week - timedelta(weeks=BASE_WEEKS)
    earlier = [n for n in notes if first <= n["week"] < week and n["live_shows"] is not None]
    if len(earlier) < 4:
        return None, len(mine), len(earlier)
    ratios = []
    for n in mine:
        ref = [e["live_shows"] for e in earlier if _hours_apart(e["hour"], n["hour"]) <= NOTE_HOURS]
        med = stats.median(ref) if len(ref) >= 2 else None
        if med:
            ratios.append(n["live_shows"] / med)
    if len(ratios) < 2:
        return None, len(ratios), len(earlier)
    return stats.median(ratios), len(ratios), len(earlier)


def notes_part(notes, week):
    value, used, earlier = notes_ratio(notes, week)
    out = {"status": "ok", "value": value, "usual": 1.0, "change": None, "z": None, "history_weeks": 0,
           "need_days": None, "usual_change": None, "notes_used": used, "notes_before": earlier}
    weeks_with = {n["week"] for n in notes if n["week"] < week and n["live_shows"] is not None}
    out["history_weeks"] = len([w for w in weeks_with if w >= week - timedelta(weeks=HISTORY - BASE_WEEKS)])
    if value is None:
        out["status"] = "no_data" if (used == 0 and earlier == 0) else "not_enough_data"
        return out
    past = []
    for i in range(1, SPREAD_WEEKS + 1):
        v, _, _ = notes_ratio(notes, week - timedelta(weeks=i))
        if v is not None:
            past.append(v - 1.0)
    usual_change = 0.0
    if len(past) >= MIN_SPREAD:
        spread = stats.robust_spread(past)
        usual_change = stats.median(past)
    else:
        # Too few past weeks with notes: use how much the single earlier counts vary around their middle.
        first = week - timedelta(weeks=BASE_WEEKS)
        ref = [n["live_shows"] for n in notes if first <= n["week"] < week and n["live_shows"] is not None]
        med = stats.median(ref)
        spread = (stats.robust_spread(ref) / med) if med else None
    spread = max(SPREAD_FLOOR["notes"], spread or 0.0)
    out["change"] = value - 1.0
    out["usual_change"] = usual_change
    out["z"] = stats.clamp((out["change"] - usual_change) / spread, -Z_CAP, Z_CAP)
    out["spread"] = spread
    return out


# ---------------------------------------------------------------- everything loaded once
class CategoryData:
    """The weekly series behind the category estimate, loaded once and reused for several weeks."""

    def __init__(self, conn, now=None, shows=None, back_weeks=HISTORY + 2):
        self.conn = conn
        self.now = get_now(now)
        self.tz = db.tz(conn)
        self.this_week = current_week(self.now, self.tz)
        self.weeks = week_list(self.this_week, back_weeks + 1)
        if shows is None:
            shows = showmod.flag_outliers(showmod.load_shows(conn, self.tz), conn)
        self.shows = [s for s in shows if s["start"] <= self.now]
        self.prices = {g: price_series(conn, g, self.weeks) for g in GAMES}
        self.index = {g: {w: c["index"] for w, c in self.prices[g].items()} for g in GAMES}
        self.trends = {}
        self.notes = load_notes(conn, self.tz, "yugioh")
        self.impressions = impressions_series(self.shows)

    def trends_of(self, game):
        if game not in self.trends:
            self.trends[game] = trends_by_import(self.conn, game, self.tz)
        return self.trends[game]

    def price_heat_pct(self, game, week):
        c = rel_change(self.index[game], week)
        return None if c is None else c * 100.0

    def outside_signals(self, week):
        """How many outside signals (prices, searches, notes) can be scored for `week`."""
        n = 0
        if series_part(self.index["yugioh"], week, SPREAD_FLOOR["price"])["status"] == "ok":
            n += 1
        if series_part(trends_for_week(self.trends_of("yugioh"), week)[1], week,
                       SPREAD_FLOOR["trends"])["status"] == "ok":
            n += 1
        if notes_ratio(self.notes, week)[0] is not None:
            n += 1
        return n

    def _has_anything(self, week):
        return (self.index["yugioh"].get(week) is not None or self.impressions.get(week) is not None
                or trends_for_week(self.trends_of("yugioh"), week)[0] is not None
                or any(n["week"] == week and n["live_shows"] is not None for n in self.notes))

    def judged_week(self):
        """The current week once it has 2 outside signals; until then the last complete week (when that has
        at least 1). One day of prices on a Monday must not replace last week's fuller verdict (R1, M7).
        With nothing scoreable in either week: the newer week that has any value at all."""
        last = self.this_week - timedelta(weeks=1)
        now_n = self.outside_signals(self.this_week)
        if now_n >= MIN_SIGNALS_THIS_WEEK:
            return self.this_week
        if self.outside_signals(last) >= 1:
            return last
        if now_n >= 1 or self._has_anything(self.this_week):
            return self.this_week
        return last if self._has_anything(last) else self.this_week

    def parts(self, week, env=None):
        """The four parts for one week, in display order. Three are outside signals (in_score True); the
        owner's own tile impressions are context only."""
        upd = (lambda src: last_updated_of(env, src)) if env else (lambda src: None)
        out = []

        p = series_part(self.index["yugioh"], week, SPREAD_FLOOR["price"])
        n_products = self.prices["yugioh"].get(week, {}).get("products", 0)
        detail = {"ok": f"Sealed Yu-Gi-Oh boxes, bundles and cases: prices {fmt_pct(_pct(p), 1)} against the "
                        f"middle of the 8 weeks before ({n_products} products).",
                  "no_data": "No Yu-Gi-Oh sealed prices for this week yet (needs 3 products priced in two weeks).",
                  "not_enough_data": "Not enough weeks of Yu-Gi-Oh prices yet."}[p["status"]]
        out.append(_part("price_heat_yugioh", "Yu-Gi-Oh sealed prices (TCGplayer)", p, detail, "tcgcsv_daily",
                         upd("tcgcsv_daily") or upd("tcgcsv_archive")))

        imp_id, tvals = trends_for_week(self.trends_of("yugioh"), week)
        p = series_part(tvals, week, SPREAD_FLOOR["trends"])
        if imp_id is None:
            newest = max((max(v) for v in self.trends_of("yugioh").values() if v), default=None)
            if newest is None:
                detail = "No Google Trends file imported yet."
            elif newest == week - timedelta(weeks=1) and week == self.this_week:
                detail = ("Google Trends has no finished week for this week yet: a file only counts for a week "
                          "once that week is over (a part-week reads too low). Your file counts up to the week "
                          f"of {fmt_date(newest)}.")
            else:
                detail = (f"Your newest Google Trends file ends in the week of {fmt_date(newest)}: "
                          "download a fresh one to use it.")
        else:
            detail = {"ok": f"Google searches for Yu-Gi-Oh: {fmt_pct(_pct(p))} against the middle of the 8 weeks "
                            "before.",
                      "no_data": "No Google Trends value for this week.",
                      "not_enough_data": "This Google Trends file covers too few weeks to compare. Waiting "
                                         "does not add weeks to a file: download a longer one (on Google "
                                         "Trends choose Past 12 months) and import it."}[p["status"]]
            if p["status"] == "not_enough_data":
                p["need_days"] = None                      # waiting does not help: a longer file does
                p["action"] = "longer_trends_file"
        out.append(_part("trends_yugioh", "Google search interest in Yu-Gi-Oh", p, detail, "google_trends",
                         upd("google_trends")))

        p = series_part(self.impressions, week, SPREAD_FLOOR["impressions"])
        detail = {"ok": f"Not part of the score. Your stream tile was shown {fmt_pct(_pct(p))} per hour live "
                        "against the middle of your 8 weeks before. It falls with your own streams too, so it "
                        "cannot show the category by itself.",
                  "no_data": "Not part of the score. No stream with tile impressions this week.",
                  "not_enough_data": "Not part of the score. Not enough weeks of your tile impressions yet."
                  }[p["status"]]
        out.append(_part("my_impressions", "How often Whatnot showed your stream (your own, for context)", p,
                         detail, "whatnot_api", upd("whatnot_api")))

        p = notes_part(self.notes, week)
        detail = {"ok": f"Your notes: {fmt_pct(_pct(p))} live Yu-Gi-Oh shows against your earlier notes at "
                        f"similar hours ({p.get('notes_used', 0)} notes this week).",
                  "no_data": "No category notes yet.",
                  "not_enough_data": "Needs 2 notes this week and 4 earlier notes at similar hours "
                                     f"(have {p.get('notes_used', 0)} and {p.get('notes_before', 0)})."}[p["status"]]
        out.append(_part("notes_yugioh", "Your notes of live Yu-Gi-Oh shows", p, detail, "notes", upd("notes")))
        return out

    def other_games(self, week):
        out = []
        for g in ("pokemon", "onepiece"):
            p = series_part(self.index[g], week, SPREAD_FLOOR["price"])
            out.append({"game": g, "label": GAME_LABELS[g], "status": p["status"], "change_pct": r1(_pct(p)),
                        "z": r2(p["z"])})
        return out

    def heat(self, week=None, env=None):
        """The category block of the overview for one week.

        The score is the weighted average z of the OUTSIDE signals that have a result (prices, searches,
        notes). The owner's own tile impressions are reported beside it (`my_impressions`) and can only lower
        the confidence. `change_pct` / `median_change_pct` is the median of the outside signals' percent
        changes: a rough guide for the page, not a measurement of the category."""
        week = week or self.judged_week()
        parts = self.parts(week, env)
        outside = [p for p in parts if p["in_score"]]
        ok = [p for p in outside if p["status"] == "ok"]
        mine = next(p for p in parts if p["key"] == "my_impressions")
        is_current = week == self.this_week
        week_end = week + timedelta(days=6)
        out = {"status": "ok", "need_days": None, "verdict": None, "score_z": None, "change_pct": None,
               "median_change_pct": None, "signals_used": len(ok), "signals_down": None, "signals_up": None,
               "signals_sentence": "", "signals_short": "", "confidence": None, "confidence_lowered": False,
               "week_start": week.isoformat(), "week_end": week_end.isoformat(), "is_current_week": is_current,
               "judged_note": "", "sentence": "", "parts": parts, "other_games": self.other_games(week),
               "market_note": "",
               "my_impressions": {"status": mine["status"], "change_pct": mine["change_pct"], "z": mine["z"],
                                  "agrees": None, "sentence": ""}}
        span = f"{fmt_date(week)} to {fmt_date(week_end)}"
        when = "This week" if is_current else f"Last week ({span})"

        def strip():
            for p in parts:
                p.pop("_z", None)
                p.pop("_change_pct", None)

        if not ok:
            strip()
            waiting = [p["need_days"] for p in outside if p["status"] == "not_enough_data" and p["need_days"]]
            short_file = any(p.get("action") == "longer_trends_file" for p in outside)
            if any(p["status"] != "no_data" for p in parts):
                out["status"] = "not_enough_data"
                out["need_days"] = min(waiting) if waiting else None
                lead = "Not enough data yet to say how busy Yu-Gi-Oh on Whatnot is"
                if out["need_days"]:
                    out["sentence"] = f"{lead}: about {out['need_days']} more days needed."
                elif short_file:
                    out["sentence"] = (f"{lead}: your Google Trends file covers too few weeks. Download a "
                                       "longer one (on Google Trends choose Past 12 months) and import it.")
                elif all(p["status"] == "no_data" for p in outside):
                    out["sentence"] = (f"{lead}: there is no outside signal yet (sealed prices, a Google Trends "
                                       "file or your notes). Your own tile impressions alone cannot tell the "
                                       "category from your streams.")
                else:
                    out["sentence"] = f"{lead}."
            else:
                out["status"] = "no_data"
                out["sentence"] = "No category data yet (sealed prices, Google Trends or your notes)."
            return out

        total = sum(p["weight"] for p in ok)
        z = sum(p["weight"] * p["_z"] for p in ok) / total              # unrounded part values
        verdict = "slower" if z < -1 else ("busier" if z > 1 else "normal")
        confidence = _confidence(ok, verdict, z)

        # The owner's own impressions: beside the score. Pointing clearly the other way lowers the confidence.
        if mine["status"] == "ok":
            mz = mine["_z"]
            if verdict == "normal":
                agrees = abs(mz) <= 1
            else:
                agrees = (mz < -1) if verdict == "slower" else (mz > 1)
            against = (verdict == "slower" and mz > 1) or (verdict == "busier" and mz < -1)
            text = (f"Beside the score, not in it: your tile impressions were {fmt_pct(mine['change_pct'])} per "
                    "hour live. They fall with your own streams too, so they cannot show the category by "
                    "themselves.")
            if against:
                lowered = {"high": "medium", "medium": "low", "low": "low"}[confidence]
                out["confidence_lowered"] = lowered != confidence
                confidence = lowered
                text += " They point the other way from the outside signals, so the app is less sure."
            out["my_impressions"].update(agrees=agrees, sentence=text)

        changes = [p["change_pct"] for p in ok]                         # as shown: 1 decimal
        down, up = sum(1 for c in changes if c < 0), sum(1 for c in changes if c > 0)
        median_change = round(stats.median(changes), 1)
        n = len(ok)
        counts = (f"{n} outside signal{'s' if n != 1 else ''}: {down} down, {up} up; middle of their changes "
                  f"{fmt_pct(median_change, 1)}")
        out.update(verdict=verdict, score_z=round(z, 2), change_pct=median_change, median_change_pct=median_change,
                   signals_down=down, signals_up=up, confidence=confidence,
                   signals_sentence=f"{counts} (a rough guide, not a measurement of the category).",
                   signals_short=counts)
        bits = ", ".join(f"{SHORT[p['key']]} {fmt_pct(p['change_pct'], 1 if p['key'] == 'price_heat_yugioh' else 0)}"
                         for p in ok)
        out["sentence"] = (f"{when} Yu-Gi-Oh on Whatnot looks {verdict.upper()} "
                           f"(estimate, {confidence} confidence): {bits}.")
        plural = "s" if n != 1 else ""
        if is_current:
            out["judged_note"] = f"Judged: this week so far ({span}), on {n} outside signal{plural}."
        else:
            out["judged_note"] = (f"Judged: the week of {span}, on {n} outside signal{plural}.")
            if week == self.this_week - timedelta(weeks=1):
                now_n = self.outside_signals(self.this_week)
                out["this_week_signals"] = now_n
                out["judged_note"] = (f"Judged: last week ({span}), the last complete week, on {n} outside "
                                      f"signal{plural}. This week has {now_n} so far and is judged once it has "
                                      f"{MIN_SIGNALS_THIS_WEEK}.")
        out["market_note"] = _market_note(parts[0], out["other_games"])
        strip()
        return out


def _pct(p):
    return None if p.get("change") is None else p["change"] * 100.0


def _part(key, label, p, detail, source, last_updated):
    usual_change = p.get("usual_change")
    return {"key": key, "label": label, "change_pct": r1(_pct(p)), "z": r2(p["z"]), "status": p["status"],
            "detail": detail, "source": source, "last_updated": last_updated, "weight": WEIGHTS[key],
            "in_score": key in OUTSIDE,
            "usual_change_pct": None if usual_change is None else round(usual_change * 100.0, 1),
            "value": r2(p["value"]), "usual": r2(p["usual"]), "history_weeks": p["history_weeks"],
            "need_days": p["need_days"], "action": p.get("action"), "_z": p["z"], "_change_pct": _pct(p)}


def _confidence(ok, verdict, z):
    """high: 3 or more parts agree, each with 8+ weeks of history; medium: 2 or more parts and most agree;
    low: anything else. A part agrees when it points the same way as the result (for NORMAL: when it is
    itself inside -1..+1)."""
    def agrees(p):
        if verdict == "normal":
            return abs(p["z"]) <= 1
        pz = p.get("_z", p["z"])
        return (pz < 0) == (z < 0) and pz != 0
    agree = [p for p in ok if agrees(p)]
    if len([p for p in agree if p["history_weeks"] >= 8]) >= 3:
        return "high"
    if len(ok) >= 2 and len(agree) * 2 > len(ok):
        return "medium"
    return "low"


def _market_note(ygo_part, others):
    """Plain words on 'all card games' against 'only Yu-Gi-Oh', from the three price indexes."""
    if ygo_part["status"] != "ok":
        return ""
    known = [o for o in others if o["status"] == "ok"]
    if not known:
        return ""
    def side(z):
        return "down" if z < -1 else ("up" if z > 1 else "steady")
    mine = side(ygo_part["z"])
    names = " and ".join(f"{o['label']} {side(o['z'])} ({fmt_pct(o['change_pct'], 1)})" for o in known)
    same = [o for o in known if side(o["z"]) == mine]
    if mine == "steady":
        return f"Yu-Gi-Oh sealed prices are steady. Other card games: {names}."
    if len(same) == len(known):
        return f"Sealed prices are {mine} for Yu-Gi-Oh and for the other card games too ({names}): it looks market-wide."
    if not same:
        return f"Sealed prices are {mine} for Yu-Gi-Oh only. Other card games: {names}."
    return f"Yu-Gi-Oh sealed prices are {mine}. Other card games: {names}."


# ---------------------------------------------------------------- /api/category
def _points(weeks, values, digits=2):
    return [{"week_start": w.isoformat(), "value": (None if values.get(w) is None else round(values[w], digits))}
            for w in weeks]


def trends(conn, weeks=52, now=None):
    """Weekly series for the Category page. A week without data has value None (drawn as a gap)."""
    now = get_now(now)
    weeks = max(1, min(int(weeks), 260))
    data = CategoryData(conn, now, back_weeks=weeks + BASE_WEEKS)
    show_weeks = week_list(data.this_week, weeks)
    env = envelope(conn, now, ["tcgcsv_daily", "tcgcsv_archive", "google_trends", "notes", "whatnot_api",
                               "whatnot_csv"])
    series = []
    for g in GAMES:
        name = GAME_LABELS[g]
        idx = data.index[g]
        series.append({"key": f"price_index_{g}", "label": f"{name} sealed price index (first week = 100)",
                       "game": g, "unit": "index", "estimate": False, "source": "tcgcsv_daily",
                       "points": _points(show_weeks, idx)})
        heat = {w: data.price_heat_pct(g, w) for w in show_weeks}
        series.append({"key": f"price_heat_{g}", "label": f"{name} price heat (% against the 8 weeks before)",
                       "game": g, "unit": "percent", "estimate": True, "source": "tcgcsv_daily",
                       "points": _points(show_weeks, heat)})
        breadth = {w: data.prices[g][w]["breadth_pct"] for w in show_weeks}
        series.append({"key": f"breadth_{g}", "label": f"{name}: share of sealed products that rose in the week",
                       "game": g, "unit": "percent", "estimate": False, "source": "tcgcsv_daily",
                       "points": _points(show_weeks, breadth, 1)})
    trend_games = [r[0] for r in conn.execute("SELECT DISTINCT game FROM trends WHERE game IS NOT NULL")]
    for g in ["yugioh", "pokemon", "onepiece", "sports", "whatnot"]:
        if g != "yugioh" and g not in trend_games:
            continue
        by_import = trends_by_import(conn, g)
        newest = max(by_import) if by_import else None           # one file only: files are not comparable
        vals = by_import.get(newest, {})
        series.append({"key": f"trends_{g}", "label": f"Google search interest: {GAME_LABELS.get(g, g)} (0-100)",
                       "game": g, "unit": "index 0-100", "estimate": False, "source": "google_trends",
                       "import_id": newest, "points": _points(show_weeks, vals, 1)})
    note_games = [r[0] for r in conn.execute("SELECT DISTINCT game FROM category_notes")]
    for g in ["yugioh"] + [x for x in sorted(note_games) if x != "yugioh"]:
        notes = data.notes if g == "yugioh" else load_notes(conn, data.tz, g)
        for field, word in (("live_shows", "live shows"), ("top_viewers", "top viewer count")):
            by_week = {}
            for n in notes:
                if n[field] is not None:
                    by_week.setdefault(n["week"], []).append(n[field])
            vals = {w: stats.median(v) for w, v in by_week.items()}
            series.append({"key": f"notes_{field}_{g}",
                           "label": f"Your notes: {word} in {GAME_LABELS.get(g, g)} (week median)",
                           "game": g, "unit": "count", "estimate": False, "source": "notes",
                           "points": _points(show_weeks, vals, 1)})
    series.append({"key": "my_impressions_per_hour",
                   "label": "How often Whatnot showed your stream tile, per hour live",
                   "game": "yugioh", "unit": "per hour", "estimate": False, "source": "whatnot_api",
                   "points": _points(show_weeks, data.impressions, 0)})

    cells = {}
    for n in data.notes:
        cells.setdefault((n["weekday"], n["hour"]), []).append(n)
    by_hour = [{"weekday": wd, "hour": hr,
                "live_shows_median": r1(stats.median([n["live_shows"] for n in ns])),
                "top_viewers_median": r1(stats.median([n["top_viewers"] for n in ns])),
                "notes": len(ns)} for (wd, hr), ns in sorted(cells.items())]

    has_any = any(p["value"] is not None for s in series for p in s["points"])
    if not has_any:
        env["status"] = "no_data"
        env["message"] = ("No category data yet. Prices arrive with the daily collection; Google Trends and "
                          "notes come from you.")
    env.update(series=series, notes_by_hour=by_hour, weeks=[w.isoformat() for w in show_weeks])
    return env
