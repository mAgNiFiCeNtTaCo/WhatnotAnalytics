"""The owner's own streams: each show's numbers, 'your usual', and whether the last streams were below it."""
import math
from datetime import timedelta

from .. import db
from . import shows as showmod
from . import stats
from .category import CategoryData, HISTORY, load_notes
from .common import current_week, envelope, fmt_money, fmt_pct, get_now, r1, rint

ME_BAND_PCT = 15.0     # sales or peak viewers 15% or more away from your usual counts as down / up;
                       # streams vary more than a whole category does
NAMES = {"peak_viewers": "viewers", "sales_cents": "sales"}


def judge(changes):
    """(verdict, which) from {metric: percent change as shown, 1 decimal}.

    BELOW when sales or viewers is down 15% or more (which = the ones that are down);
    ABOVE when one is up 15% or more and neither is down 15% (which = the ones that are up);
    else USUAL. The two are never averaged: a good viewer count must not hide a bad sales night
    (review R1, finding M6)."""
    down = [k for k, c in changes.items() if c <= -ME_BAND_PCT]
    up = [k for k, c in changes.items() if c >= ME_BAND_PCT]
    if down:
        return "below", down
    if up:
        return "above", up
    return "usual", []


def _metric(recent, usual_median, usual_mean, money=False):
    rnd = rint if money else r1
    return {"recent": rnd(recent), "usual_median": rnd(usual_median), "usual_mean": rnd(usual_mean),
            "change_pct": r1(stats.pct_change(recent, usual_median))}


def summary(conn, now=None, shows=None):
    """The `me` block of the overview: the median of the last 3 streams (last 28 days) against your usual
    (median of the shows in the baseline weeks before them, outliers left out)."""
    now = get_now(now)
    weeks = db.get_setting(conn, "baseline_weeks") or 8
    if shows is None:
        shows = showmod.flag_outliers(showmod.load_shows(conn), conn, weeks)
    recent, baseline, left_out = showmod.split_recent(shows, now, weeks)
    usual = showmod.usual_of(baseline, left_out)
    out = {"status": "ok", "need_days": None, "verdict": None, "metrics": None, "change_pct": None,
           "which": [], "which_text": "",
           "recent_show_ids": [s["show_id"] for s in recent], "recent_shows": len(recent),
           "usual_shows": len(baseline), "outliers_left_out": len(left_out), "sentence": ""}
    done = [s for s in shows if s["start"] <= now]
    if not done:
        out["status"] = "no_data"
        out["sentence"] = "No streams of yours in the app yet: add your Whatnot token in Settings or import a file."
        return out
    if not recent:
        out["status"] = "no_data"
        out["sentence"] = "You have not streamed in the last 4 weeks, so there is nothing recent to compare."
        return out
    if len(baseline) < showmod.MIN_BASELINE_SHOWS:
        # New streams first fill 'the last 3', then push older ones into the usual: count both.
        missing = showmod.MIN_BASELINE_SHOWS + showmod.RECENT_SHOWS - len(baseline) - len(recent)
        gap = showmod.days_between_shows(done)
        out["status"] = "not_enough_data"
        if gap:
            out["need_days"] = max(1, int(math.ceil(missing * gap)))
            how = f"about {out['need_days']} more days at your pace"
        else:
            out["need_days"] = missing * 7
            how = f"about {out['need_days']} more days if you stream once a week"
        out["sentence"] = (f"Not enough of your streams yet to know your usual ({len(baseline)} of "
                           f"{showmod.MIN_BASELINE_SHOWS} earlier streams): {how}.")
        return out

    med = lambda key: stats.median([s[key] for s in recent])
    metrics = {
        "peak_viewers": _metric(med("peak_viewers"), usual["peak_viewers_median"], usual["peak_viewers_mean"]),
        "sales_cents": _metric(med("sales_cents"), usual["sales_cents_median"], usual["sales_cents_mean"], True),
        "sales_count": _metric(med("sales_count"), usual["sales_count_median"], usual["sales_count_mean"]),
        "impressions": _metric(med("impressions_per_hour"), usual["impressions_per_hour_median"],
                               usual["impressions_per_hour_mean"]),
    }
    metrics["impressions"]["unit"] = "per hour"
    out["metrics"] = metrics
    changes = {k: metrics[k]["change_pct"] for k in ("peak_viewers", "sales_cents")
               if metrics[k]["change_pct"] is not None}
    if not changes:
        out["status"] = "not_enough_data"
        out["sentence"] = ("Your usual viewers and sales are both 0 or unknown, so the last streams cannot be "
                           "compared with them.")
        return out
    out["verdict"], decided_by = judge(changes)
    out["which"] = [NAMES[k] for k in decided_by]
    out["which_text"] = " and ".join(f"{NAMES[k]} ({fmt_pct(changes[k])})" for k in decided_by)
    # The change that decided it: the biggest drop when below, the biggest rise when above, otherwise the
    # one further from 0. (Not an average of the two.)
    pick = {"below": min, "above": max}.get(out["verdict"], lambda v: max(v, key=abs))
    out["change_pct"] = pick(list(changes.values()))
    n = len(recent)
    which = f"Your last {n} streams were" if n > 1 else "Your last stream was"
    word = {"below": "BELOW your usual", "above": "ABOVE your usual", "usual": "AT your usual"}[out["verdict"]]
    if out["which"]:
        word += " on " + " and ".join(out["which"])
    bits = []
    if metrics["peak_viewers"]["change_pct"] is not None:
        bits.append(f"viewers {fmt_pct(metrics['peak_viewers']['change_pct'])}")
    if metrics["sales_cents"]["change_pct"] is not None:
        bits.append(f"sales {fmt_pct(metrics['sales_cents']['change_pct'])}: "
                    f"{fmt_money(metrics['sales_cents']['recent'])} against a usual "
                    f"{fmt_money(metrics['sales_cents']['usual_median'])}")
    out["sentence"] = f"{which} {word} ({', '.join(bits)})."
    return out


def _competition(notes, show):
    """Median live-show count of the owner's notes taken while the show ran, or None."""
    if not show["minutes"]:
        return None
    end = show["start"] + timedelta(minutes=show["minutes"])
    vals = [n["live_shows"] for n in notes if show["start"] <= n["at"] <= end and n["live_shows"] is not None]
    return r1(stats.median(vals))


def streams(conn, weeks=12, now=None):
    """Every show of the last `weeks` weeks next to your usual and the category estimate of its week."""
    now = get_now(now)
    weeks = max(1, min(int(weeks), 260))
    tz = db.tz(conn)
    base_weeks = db.get_setting(conn, "baseline_weeks") or 8
    all_shows = showmod.flag_outliers(showmod.load_shows(conn, tz), conn, base_weeks)
    done = [s for s in all_shows if s["start"] <= now]
    first_week = current_week(now, tz) - timedelta(weeks=weeks - 1)
    wanted = [s for s in done if s["week"] >= first_week]
    env = envelope(conn, now, ["whatnot_api", "whatnot_csv", "notes", "tcgcsv_daily", "google_trends"],
                   estimate=False)
    data = CategoryData(conn, now, shows=all_shows, back_weeks=weeks + HISTORY)
    notes = load_notes(conn, tz, "yugioh")
    cat_by_week = {}
    rows = []
    for s in wanted:
        if s["week"] not in cat_by_week:
            heat = data.heat(s["week"])
            cat_by_week[s["week"]] = (heat["change_pct"], heat["verdict"])
        # This show against what was usual just before it: the shows of the baseline weeks before, no outliers.
        before = [o for o in done if s["start"] - timedelta(weeks=base_weeks) <= o["start"] < s["start"]
                  and not o["outlier"] and showmod.has_numbers(o)]
        vs = {"peak_viewers_pct": None, "sales_cents_pct": None, "shows": len(before)}
        if len(before) >= showmod.MIN_BASELINE_SHOWS:
            vs["peak_viewers_pct"] = r1(stats.pct_change(s["peak_viewers"],
                                                         stats.median([o["peak_viewers"] for o in before])))
            vs["sales_cents_pct"] = r1(stats.pct_change(s["sales_cents"],
                                                        stats.median([o["sales_cents"] for o in before])))
        rows.append({
            "show_id": s["show_id"], "title": s["title"], "started_at": s["started_at"],
            "started_local": s["started_local"], "started_estimated": s["started_estimated"],
            "weekday": s["weekday"], "hour": s["hour"], "minutes": s["minutes"],
            "minutes_estimated": s["minutes_estimated"],
            "peak_viewers": s["peak_viewers"], "distinct_viewers": s["distinct_viewers"],
            "impressions": s["impressions"], "sales_count": s["sales_count"], "sales_cents": s["sales_cents"],
            "sales_source": s["sales_source"], "avg_price_cents": s["avg_price_cents"],
            "sell_through_pct": s["sell_through_pct"], "orders_per_100_viewers": s["orders_per_100_viewers"],
            "zero_sales": s["zero_sales"], "competition_live_shows": _competition(notes, s),
            "category_change_pct": cat_by_week[s["week"]][0], "category_verdict": cat_by_week[s["week"]][1],
            "vs_usual": vs, "outlier": s["outlier"], "outlier_reason": s["outlier_reason"],
        })
    recent, baseline, left_out = showmod.split_recent(all_shows, now, base_weeks)
    env["shows"] = rows
    env["usual"] = showmod.usual_of(baseline, left_out)
    env["usual"]["weeks"] = base_weeks
    env["summary"] = summary(conn, now, all_shows)
    if not done:
        env["status"] = "no_data"
        env["message"] = "No streams of yours in the app yet: add your Whatnot token in Settings or import a file."
    elif env["summary"]["status"] == "not_enough_data":
        env["status"] = "not_enough_data"
        env["need_days"] = env["summary"]["need_days"]
        env["message"] = env["summary"]["sentence"]
    return env
