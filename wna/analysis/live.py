"""The Live page: the owner's own show right now against 'your usual at this point of a show'.

Only the owner's show: there is no allowed source for the category live."""
from datetime import timedelta

from .. import db
from ..timeutil import parse_iso
from . import shows as showmod
from . import stats
from .common import envelope, fmt_money, get_now, r1, rint

MIN_SHOWS = 3


def usual_at(conn, minutes_in, now, skip_show_id=None):
    """Median sales count and value that the owner's usual shows had reached `minutes_in` minutes after their
    start. Usual shows = the shows of the baseline weeks that are not outliers. A show with stored order times
    counts what it had sold by then; a show that sold nothing counts as 0; a show whose sales have no stored
    times is left out. None with fewer than 3 shows."""
    weeks = db.get_setting(conn, "baseline_weeks") or 8
    shows = showmod.flag_outliers(showmod.load_shows(conn), conn, weeks)
    orders = showmod.paid_orders_by_show(conn)
    counts, cents = [], []
    for s in shows:
        if s["show_id"] == skip_show_id or s["outlier"]:
            continue
        if not (now - timedelta(weeks=weeks) <= s["start"] < now):
            continue
        rows = orders.get(s["show_id"])
        if rows:
            cutoff = s["start"] + timedelta(minutes=minutes_in)
            by_then = [c for at, c in rows if at is not None and at <= cutoff]
            counts.append(len(by_then))
            cents.append(sum(by_then))
        elif s["sales_count"] == 0:
            counts.append(0)
            cents.append(0)
    if len(counts) < MIN_SHOWS:
        return None
    return {"sales_count_median": r1(stats.median(counts)), "sales_cents_median": rint(stats.median(cents)),
            "shows": len(counts)}


def view(conn, poller_state, now=None):
    now = get_now(now)
    state = dict(poller_state or {})
    env = envelope(conn, now, ["whatnot_api"], estimate=False)
    env.update(state)
    env.update(minutes_in=None, usual_at_this_point=None, sentence="")
    show = state.get("show") or None
    if not state:
        env["status"] = "no_data"
        env["message"] = "The live check is not running."
        return env
    if not state.get("token", True):
        env["status"] = "no_data"
        env["message"] = "No Whatnot token yet: add one in Settings."
        return env
    if not state.get("live") or not show:
        env["status"] = "no_data"
        env["message"] = state.get("error") or "You are not live right now."
        return env
    start = parse_iso(show.get("started_at"))
    if start is None:
        env["message"] = "Live, but Whatnot has not reported the start time yet."
        return env
    minutes_in = max(0, int((now - start).total_seconds() // 60))
    usual = usual_at(conn, minutes_in, now, show.get("show_id"))
    env["minutes_in"] = minutes_in
    env["usual_at_this_point"] = usual
    count, cents = state.get("paid_count"), state.get("paid_cents")
    if usual is None:
        env["sentence"] = (f"{minutes_in} minutes in. Not enough earlier shows with order times yet to say what "
                           "is usual at this point.")
    elif count is not None and cents is not None:
        env["sentence"] = (f"{minutes_in} minutes in: {count} sales, {fmt_money(cents)}. Your usual at this point: "
                           f"{usual['sales_count_median']:g} sales, {fmt_money(usual['sales_cents_median'])} "
                           f"(middle of {usual['shows']} shows).")
    return env
