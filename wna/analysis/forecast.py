"""The 2-4 week forecast. Always an estimate, always with a range.

Owner's series (sales value, peak viewers), over the weeks the owner streamed only:
  a week without any stream is not a zero (it is left out); a week with streams and no sales is a zero.
  Middle = median of the last 8 streamed weeks x calendar multiplier.
  Calendar multiplier of an event kind = the median, over past weeks that had that kind of event, of
  'that week / the median of the streamed weeks before it'. It needs 2 examples; with fewer it stays 1.0 and
  the range is made 1.5 times as wide.
  A week with several kinds of event uses ONE multiplier: the learned one furthest from 1.00. They are not
  multiplied together, because a past week with two kinds of event is an example for both (review R1, M5).
  The newest stream must be within the last 6 weeks, otherwise there is no forecast (R1, L2).
  Range = 10th to 90th percentile of the same ratio over all past weeks, stretched if needed so that it always
  holds the middle.
Category series: a straight line through the last 8 weeks of the Yu-Gi-Oh sealed price index, with the largest
miss of that line as the range (growing with the square root of the weeks ahead).
"""
from datetime import date, timedelta

from .. import db
from . import shows as showmod
from . import stats
from .category import price_series
from .common import current_week, envelope, fmt_date, get_now, r1, r2, rint, week_list

MIN_STREAMED_WEEKS = 6
RECENT_WEEKS = 6            # the newest stream must be in this week or one of the 6 before it
BASE_WEEKS = 8
MIN_PRIOR_WEEKS = 3         # a past week's ratio needs 3 streamed weeks before it
MIN_EXAMPLES = 2
WIDEN = 1.5
HISTORY_WEEKS = 26
INDEX_FIT_WEEKS = 8
INDEX_MIN_POINTS = 5
EVENT_KINDS = ("release", "promo", "shopping", "holiday", "tax_season", "banlist", "ycs")
KIND_LABELS = {"release": "Yu-Gi-Oh release week", "promo": "Whatnot promo days", "shopping": "big shopping days",
               "holiday": "holiday week", "tax_season": "tax refund season", "banlist": "banlist week",
               "ycs": "YCS week"}
METHOD = ("Middle line: the median of your last 8 weeks with a stream, times what your past weeks with the same "
          "calendar events did (only where there are at least 2 such weeks; a week with several kinds of event "
          "uses the one with the biggest effect, not all of them multiplied). Range: how much your weeks have "
          "really varied (10th to 90th percentile), wider when the calendar has no examples yet. The price line "
          "is the trend of the last 8 weeks. An estimate, not a promise.")


def weekly_owner(shows, before_week):
    """({week: total sales cents}, {week: median peak viewers}) for the streamed weeks before `before_week`."""
    sales, peaks = {}, {}
    for s in shows:
        if s["week"] >= before_week:
            continue
        if s["sales_cents"] is not None:
            sales[s["week"]] = sales.get(s["week"], 0) + s["sales_cents"]
        if s["peak_viewers"] is not None:
            peaks.setdefault(s["week"], []).append(s["peak_viewers"])
    return sales, {w: stats.median(v) for w, v in peaks.items()}


def event_kinds_by_week(conn, first_week, last_week):
    """{week: set of event kinds in that week} for the kinds the forecast learns from."""
    out = {}
    marks = ",".join("?" * len(EVENT_KINDS))
    rows = conn.execute(
        f"SELECT kind, start_date, end_date, game, weight FROM events WHERE kind IN ({marks}) "
        "AND start_date <= ? AND COALESCE(end_date, start_date) >= ?",
        (*EVENT_KINDS, (last_week + timedelta(days=6)).isoformat(), first_week.isoformat()))
    for r in rows:
        if r["kind"] in ("release", "banlist", "ycs") and r["game"] not in ("yugioh", "all"):
            continue
        if r["kind"] == "release" and r["weight"] is not None and r["weight"] < showmod.EVENT_MIN_WEIGHT:
            continue
        d = max(date.fromisoformat(r["start_date"][:10]), first_week)
        end = min(date.fromisoformat((r["end_date"] or r["start_date"])[:10]), last_week + timedelta(days=6))
        while d <= end:
            out.setdefault(d - timedelta(days=d.weekday()), set()).add(r["kind"])
            d += timedelta(days=1)
    return out


def ratios_of(values):
    """{week: value / median of up to 8 streamed weeks before it} for weeks with 3+ streamed weeks before
    and a base above 0."""
    weeks = sorted(values)
    out = {}
    for i, w in enumerate(weeks):
        prior = [values[x] for x in weeks[max(0, i - BASE_WEEKS):i]]
        if len(prior) < MIN_PRIOR_WEEKS:
            continue
        base = stats.median(prior)
        if base and base > 0:
            out[w] = values[w] / base
    return out


def multipliers(ratios, kinds_by_week):
    """{kind: (multiplier or None, number of examples)} from the past weeks that had each kind of event."""
    out = {}
    for kind in EVENT_KINDS:
        examples = [r for w, r in ratios.items() if kind in kinds_by_week.get(w, ())]
        out[kind] = (stats.median(examples) if len(examples) >= MIN_EXAMPLES else None, len(examples))
    return out


def week_multiplier(kinds, mult):
    """(multiplier, the kind it comes from or None, kinds without enough examples) for one coming week:
    the single learned multiplier furthest from 1.00."""
    m, source, missing = 1.0, None, []
    for k in kinds:
        if mult[k][0] is None:
            missing.append(k)
        elif abs(mult[k][0] - 1.0) > abs(m - 1.0):
            m, source = mult[k][0], k
    return m, source, missing


def owner_series(key, label, values, future_weeks, kinds_by_week, this_week, money, newest_stream_week=None):
    rnd = rint if money else r1
    streamed = sorted(values)
    history = [{"week_start": w.isoformat(), "value": rnd(values.get(w))}
               for w in week_list(this_week - timedelta(weeks=1), HISTORY_WEEKS)]
    out = {"key": key, "label": label, "status": "ok", "need_days": None, "message": "", "history": history,
           "points": [], "streamed_weeks": len(streamed)}
    if len(streamed) < MIN_STREAMED_WEEKS:
        missing = MIN_STREAMED_WEEKS - len(streamed)
        out["status"] = "not_enough_data" if streamed else "no_data"
        out["need_days"] = missing * 7
        out["message"] = (f"{len(streamed)} of the {MIN_STREAMED_WEEKS} weeks with a stream that a forecast "
                          f"needs: about {missing * 7} more days.")
        return out, {}
    if newest_stream_week is not None and newest_stream_week < this_week - timedelta(weeks=RECENT_WEEKS):
        out["status"] = "not_enough_data"
        out["stale"] = True
        out["message"] = (f"No recent streams: your last one was in the week of "
                          f"{fmt_date(newest_stream_week, this_week)}, more than {RECENT_WEEKS} weeks ago. A "
                          "forecast from streams that old would not mean much; it comes back once you stream "
                          "again.")
        return out, {}
    ratios = ratios_of(values)
    mult = multipliers(ratios, kinds_by_week)
    base = stats.median([values[w] for w in streamed[-BASE_WEEKS:]])
    p10 = stats.percentile(list(ratios.values()), 10)
    p90 = stats.percentile(list(ratios.values()), 90)
    for w in future_weeks:
        kinds = sorted(kinds_by_week.get(w, ()))
        m, source, missing = week_multiplier(kinds, mult)
        mid = base * m
        low = min(mid, mid * p10) if p10 is not None else mid
        high = max(mid, mid * p90) if p90 is not None else mid
        if missing:
            low = max(0.0, mid - (mid - low) * WIDEN)
            high = mid + (high - mid) * WIDEN
        out["points"].append({"week_start": w.isoformat(), "low": rnd(low), "mid": rnd(mid), "high": rnd(high),
                              "events": kinds, "multiplier": r2(m), "multiplier_from": source,
                              "no_examples_for": missing})
    return out, mult


def index_series(conn, this_week, future_weeks):
    weeks = week_list(this_week - timedelta(weeks=1), HISTORY_WEEKS)
    idx = {w: c["index"] for w, c in price_series(conn, "yugioh", weeks).items()}
    out = {"key": "category_price_index_yugioh", "label": "Yu-Gi-Oh sealed price index (first week = 100)",
           "status": "ok", "need_days": None, "message": "",
           "history": [{"week_start": w.isoformat(), "value": r2(idx[w])} for w in weeks], "points": []}
    recent = [(w, idx[w]) for w in weeks[-INDEX_FIT_WEEKS:] if idx[w] is not None]
    if len(recent) < INDEX_MIN_POINTS:
        have = len(recent)
        out["status"] = "not_enough_data" if any(v is not None for v in idx.values()) else "no_data"
        out["need_days"] = (INDEX_MIN_POINTS - have) * 7
        out["message"] = f"{have} of the {INDEX_MIN_POINTS} weeks of prices a trend needs."
        return out
    # Fit against the real week positions, so a missing week leaves a gap instead of squeezing the line.
    xs = [(w - recent[0][0]).days / 7.0 for w, _ in recent]
    ys = [v for _, v in recent]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = (sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx) if sxx else 0.0
    inter = my - slope * mx
    miss = max(abs(y - (inter + slope * x)) for x, y in zip(xs, ys))
    last_x = xs[-1]
    last_week = recent[-1][0]
    for w in future_weeks:
        ahead = (w - last_week).days / 7.0
        mid = inter + slope * (last_x + ahead)
        spread = miss * (ahead ** 0.5)
        out["points"].append({"week_start": w.isoformat(), "low": r2(mid - spread), "mid": r2(mid),
                              "high": r2(mid + spread)})
    return out


def forecast(conn, weeks=4, now=None, shows=None):
    now = get_now(now)
    weeks = max(1, min(int(weeks), 8))
    tz = db.tz(conn)
    this_week = current_week(now, tz)
    if shows is None:
        shows = showmod.load_shows(conn, tz)
    shows = [s for s in shows if s["start"] <= now]
    future_weeks = [this_week + timedelta(weeks=i) for i in range(1, weeks + 1)]
    sales, peaks = weekly_owner(shows, this_week)
    first = min(list(sales) + list(peaks) + [this_week])
    kinds = event_kinds_by_week(conn, first, future_weeks[-1])

    env = envelope(conn, now, ["whatnot_api", "whatnot_csv", "tcgcsv_daily", "tcgcsv_archive", "newsbot",
                               "calendar"])
    newest = max((s["week"] for s in shows), default=None)        # includes a stream of the running week
    s_sales, mult = owner_series("my_sales_cents", "Your sales per week", sales, future_weeks, kinds, this_week,
                                 True, newest)
    s_peak, _ = owner_series("my_peak_viewers", "Your peak viewers (middle show of the week)", peaks,
                             future_weeks, kinds, this_week, False, newest)
    s_index = index_series(conn, this_week, future_weeks)
    effects = []
    ahead = set().union(*[kinds.get(w, set()) for w in future_weeks]) if future_weeks else set()
    for kind in EVENT_KINDS:
        m, n = mult.get(kind, (None, 0))
        if n == 0 and kind not in ahead:
            continue
        effects.append({"kind": kind, "label": KIND_LABELS[kind], "multiplier": r2(m) if m is not None else 1.0,
                        "examples": n, "learned": m is not None, "coming_up": kind in ahead})
    env.update(method=METHOD, series=[s_sales, s_peak, s_index], calendar_effects=effects,
               weeks=[w.isoformat() for w in future_weeks])
    if s_sales["status"] != "ok":
        env["status"] = s_sales["status"]
        env["need_days"] = s_sales["need_days"]
        if s_sales.get("stale"):
            env["message"] = s_sales["message"]
        else:
            env["message"] = ("Not enough of your weeks yet for a forecast: " + s_sales["message"]
                              if s_sales["status"] == "not_enough_data" else
                              "No streams of yours yet, so there is nothing to forecast from.")
    return env
