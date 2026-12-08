"""The overview: is Yu-Gi-Oh on Whatnot slow right now, or is it the owner's streams?"""
from datetime import timedelta

from .. import db
from ..timeutil import local_date
from . import besttimes, me, plan
from . import shows as showmod
from .category import CategoryData
from .common import ALL_SOURCES, envelope, fmt_date, fmt_pct, get_now

BUMP_KINDS = ("release", "promo", "shopping")


def who(me_block, cat_block):
    """Me against the category (CONTRACT.md): below + normal/busier -> your_streams; below + slower ->
    category; usual/above -> neither; anything missing -> unknown.

    The category verdict only exists when an outside signal (prices, searches, notes) has a result, so the
    owner's own tile impressions can never make this answer 'category'. The sentences name which of the
    owner's numbers is down and how many outside signals are down / up with the middle of their changes
    (a rough guide): no blended 'category percent' is quoted."""
    mv, cv = me_block.get("verdict"), cat_block.get("verdict")
    if mv is None:
        why = "there are not enough of your streams yet" if me_block["status"] == "not_enough_data" \
            else "there is no recent stream of yours to compare"
        return {"answer": "unknown", "sentence": f"Can't say whose side it is yet: {why}."}
    if mv in ("usual", "above"):
        text = "Nothing looks wrong on your side: your streams are at your usual." if mv == "usual" \
            else "Nothing to fix: your streams are above your usual."
        return {"answer": "neither", "sentence": text}
    mine = me_block.get("which_text") or fmt_pct(me_block.get("change_pct"))
    if cv is None:
        return {"answer": "unknown",
                "sentence": f"Your streams are down on {mine}, but there is not enough outside category data "
                            "yet to say whether Yu-Gi-Oh as a whole is slow too."}
    signals = cat_block.get("signals_short") or "no signal count"
    if cv in ("normal", "busier"):
        return {"answer": "your_streams",
                "sentence": f"Most likely your streams, not the category: you are down on {mine} while "
                            f"Yu-Gi-Oh as a whole looks {cv} (estimate; {signals})."}
    text = (f"Mostly the category: Yu-Gi-Oh as a whole looks slower (estimate; {signals}) and your streams "
            f"are down too, on {mine}.")
    if cat_block.get("confidence") == "low":
        text += " The category reading is low confidence, so it may be a bit of both."
    return {"answer": "category", "sentence": text}


def next_bump(conn, now):
    """The next thing on the calendar that usually lifts demand: a Yu-Gi-Oh release (core set, tin, deck),
    a Whatnot promo or a shopping day. None when the calendar has nothing ahead."""
    today = local_date(now, db.tz(conn))
    best = None
    for row in conn.execute(
            "SELECT id, kind, title, start_date, end_date, game, weight FROM events "
            "WHERE start_date >= ? AND kind IN ('release', 'promo', 'shopping') "
            "ORDER BY start_date, COALESCE(weight, 1) DESC, id", (today.isoformat(),)):
        if row["kind"] == "release":
            if row["game"] not in ("yugioh", "all"):
                continue
            if row["weight"] is not None and row["weight"] < showmod.EVENT_MIN_WEIGHT:
                continue
        best = {"title": row["title"], "date": row["start_date"], "kind": row["kind"], "game": row["game"],
                "days_away": (type(today).fromisoformat(row["start_date"]) - today).days}
        break
    return best


def _headline(cat, mine):
    """ONE short sentence (CONTRACT answers, S4 Q3): the category verdict, then the owner's streams.
    The longer sentences with the numbers go in `headline_details`."""
    if cat.get("verdict"):
        word = cat["verdict"].upper()
        first = f"Yu-Gi-Oh on Whatnot looks {word} this week" if cat.get("is_current_week", True) \
            else f"Yu-Gi-Oh on Whatnot looked {word} last week"
    elif cat["status"] == "not_enough_data":
        first = "Not enough category data yet to say how busy Yu-Gi-Oh on Whatnot is"
    else:
        first = "No category data yet"
    if mine.get("verdict"):
        n = len(mine.get("recent_show_ids") or [])
        which = f"your last {n} streams were" if n > 1 else "your last stream was"
        second = f"{which} {'at' if mine['verdict'] == 'usual' else mine['verdict']} your usual"
    elif mine["status"] == "not_enough_data":
        second = "not enough of your streams yet to know your usual"
    else:
        second = "no recent stream of yours to compare"
    return f"{first}; {second}."


def _tables_note(cat, mine):
    """One plain sentence for under the 'recent streams' table: it and the category table look at different
    stretches of time, so the same measure (tile impressions) can show two different changes (R1, L7)."""
    n = len(mine.get("recent_show_ids") or [])
    if not n or not cat.get("week_start"):
        return ""
    which = f"your last {n} streams" if n > 1 else "your last stream"
    week = f"{fmt_date(cat['week_start'])} to {fmt_date(cat['week_end'])}"
    return (f"This table covers {which}, whenever they were. The category table covers one week only, the "
            f"judged week ({week}), so the same measure, such as your tile impressions, can show a different "
            "change in each.")


def overview(conn, now=None):
    now = get_now(now)
    tz = db.tz(conn)
    env = envelope(conn, now, ALL_SOURCES)
    shows = showmod.flag_outliers(showmod.load_shows(conn, tz), conn)
    data = CategoryData(conn, now, shows=shows)
    cat = data.heat(env=env)
    mine = me.summary(conn, now, shows)
    answer = who(mine, cat)

    # Best time: only a slot with 3 or more streams may be named (besttimes puts nothing else in `top`).
    best = None
    best_note = ""
    bt = besttimes.heatmap(conn, now, shows)
    if bt["status"] == "ok" and bt["top"]:
        t = bt["top"][0]
        best = {"weekday": t["weekday"], "hour": t["hour"], "label": t["label"], "shows": t["shows"]}
    elif bt["status"] == "ok":
        best_note = bt.get("top_note") or ""
    bump = next_bump(conn, now)

    today = local_date(now, tz)
    bits = [cat["sentence"], mine["sentence"], answer["sentence"]]
    hours = plan.plan(conn, now)
    best_hours = hours["sentence"]          # from all sellers; the own-streams line below is only for when there are none
    if best_hours:
        bits.append(best_hours)
    elif best:
        bits.append(f"Best time so far: {best['label']} (from {best['shows']} of your own past streams).")
    elif best_note:
        bits.append(f"Best time so far: {best_note[0].lower()}{best_note[1:]}")
    if bump:
        when = fmt_date(bump["date"], today)
        if bump["kind"] == "release":
            bits.append(f"Next demand bump: {bump['title']} releases on {when}.")
        else:
            bits.append(f"Next demand bump: {bump['title']} on {when}.")
    env.update(headline=_headline(cat, mine), headline_details=[b for b in bits if b], category=cat, me=mine,
               who=answer, best_time=best, best_time_note=best_note,
               best_hours=best_hours, next_bump=bump,
               tables_note=_tables_note(cat, mine))

    states = (cat["status"], mine["status"])
    if "ok" not in states:
        if "not_enough_data" in states:
            needs = [b["need_days"] for b in (cat, mine) if b["status"] == "not_enough_data" and b["need_days"]]
            env["status"] = "not_enough_data"
            env["need_days"] = min(needs) if needs else None
            more = f": about {env['need_days']} more days needed" if env["need_days"] else ""
            env["message"] = f"Not enough data yet{more}."
            env["headline"] = env["message"]
        else:
            env["status"] = "no_data"
            env["message"] = ("No data yet. Add your Whatnot token in Settings or import a Whatnot file; prices "
                              "arrive with the first daily collection.")
            env["headline"] = "No data yet."
            env["headline_details"] = ["Add your Whatnot token in Settings or import a Whatnot file; prices "
                                       "arrive with the first daily collection."]
    return env
