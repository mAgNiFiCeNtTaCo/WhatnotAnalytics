"""Best times to stream: a weekday x hour map from the owner's own shows (and their notes).

Each show counts for every local hour it covered (15 minutes or more of that hour; a shorter show counts for
the hour it started in). A show's value is its sales per hour live. Per cell: the median of its shows, pulled
toward the overall median with k = 2: (n*m + 2*M) / (n + 2).

Rules added after review R1:
- Only a cell with 3 or more scored shows can be a "best time" (`top`, and the overview's best time). Cells
  with 1 or 2 stay on the map, marked "few": the pull toward the middle alone still let one lucky show win.
- The crowding adjustment (score x 1 / sqrt(cell competition / overall competition)) needs 3 or more notes
  in the cell and is kept between 0.7 and 1.4, so one note cannot crown or sink a slot.
- A show whose length is an estimate (known only from an imported file: first sale to last sale) is counted
  as a show in its cells but left out of the sales-per-hour score: its made-up short length would give a
  rate far too high.

Outlier shows (release days, one huge sale) are left out, like in 'your usual'. No shows and no notes in a
cell = no data, never 0.
"""
import math
from datetime import timedelta

from .. import db
from ..timeutil import to_local
from . import shows as showmod
from . import stats
from .category import load_notes
from .common import envelope, get_now, r1, rint, slot_label

LOOKBACK_WEEKS = 26
SHRINK_K = 2
MIN_OVERLAP_MINUTES = 15
OK_SHOWS = 3            # a cell with 1-2 scored shows is marked "few" and cannot be a best time
MIN_SHOWS = 4           # fewer scored shows than this in total: not enough data for a map
MIN_NOTES = 3           # notes a cell needs before its crowding changes the score
CROWD_MIN, CROWD_MAX = 0.7, 1.4      # the crowding adjustment never goes outside this


def crowding_factor(comp, overall_comp, notes):
    """What the score is multiplied by for how crowded the slot is, or None when it is not adjusted."""
    if notes < MIN_NOTES or not comp or not overall_comp:
        return None
    return stats.clamp(1.0 / math.sqrt(comp / overall_comp), CROWD_MIN, CROWD_MAX)


def covered_cells(start, minutes, tz):
    """The (weekday, hour) local cells a show covered. Walks real (UTC) hours, so the nights the clocks
    change are handled: the repeated or skipped local hour just follows from the conversion."""
    end = start + timedelta(minutes=minutes)
    t = start.replace(minute=0, second=0, microsecond=0)
    cells = []
    while t < end:
        overlap = (min(end, t + timedelta(hours=1)) - max(start, t)).total_seconds() / 60.0
        if overlap >= MIN_OVERLAP_MINUTES:
            lt = to_local(t, tz)
            cell = (lt.weekday(), lt.hour)
            if cell not in cells:
                cells.append(cell)
        t += timedelta(hours=1)
    if not cells:
        lt = to_local(start, tz)
        cells.append((lt.weekday(), lt.hour))
    return cells


def heatmap(conn, now=None, shows=None):
    now = get_now(now)
    tz = db.tz(conn)
    if shows is None:
        shows = showmod.flag_outliers(showmod.load_shows(conn, tz), conn)
    env = envelope(conn, now, ["whatnot_api", "whatnot_csv", "notes"])
    since = now - timedelta(weeks=LOOKBACK_WEEKS)
    counted = [s for s in shows if since <= s["start"] <= now and s["minutes"]
               and s["sales_per_hour_cents"] is not None and not s["outlier"]]
    usable = [s for s in counted if not s["minutes_estimated"]]          # the ones with a measured length
    estimated = [s for s in counted if s["minutes_estimated"]]
    left_out = sum(1 for s in shows if since <= s["start"] <= now and s["outlier"])
    overall = stats.median([s["sales_per_hour_cents"] for s in usable])

    by_cell, est_cell = {}, {}
    for s in usable:
        for cell in covered_cells(s["start"], s["minutes"], tz):
            by_cell.setdefault(cell, []).append(s)
    for s in estimated:
        for cell in covered_cells(s["start"], s["minutes"], tz):
            est_cell[cell] = est_cell.get(cell, 0) + 1
    notes = [n for n in load_notes(conn, tz, "yugioh") if n["at"] >= since and n["live_shows"] is not None]
    note_cells = {}
    for n in notes:
        note_cells.setdefault((n["weekday"], n["hour"]), []).append(n["live_shows"])
    overall_comp = stats.median([n["live_shows"] for n in notes])

    cells = []
    for wd in range(7):
        for hr in range(24):
            here = by_cell.get((wd, hr), [])
            comp = stats.median(note_cells.get((wd, hr), []))
            n = len(here)
            n_est = est_cell.get((wd, hr), 0)
            n_notes = len(note_cells.get((wd, hr), []))
            cell = {"weekday": wd, "hour": hr, "label": slot_label(wd, hr), "shows": n + n_est,
                    "scored_shows": n, "length_estimated_shows": n_est,
                    "notes": n_notes, "score": None, "sales_per_hour_cents": None,
                    "peak_viewers_median": None, "competition_median": r1(comp), "crowding_factor": None,
                    "status": "no_data"}
            if n:
                m = stats.median([s["sales_per_hour_cents"] for s in here])
                score = stats.shrink(n, m, overall, SHRINK_K)
                factor = crowding_factor(comp, overall_comp, n_notes)
                if factor is not None:
                    score = score * factor
                    cell["crowding_factor"] = round(factor, 2)
                cell["score"] = rint(score)
                cell["sales_per_hour_cents"] = rint(m)
                cell["peak_viewers_median"] = r1(stats.median([s["peak_viewers"] for s in here]))
                cell["status"] = "ok" if n >= OK_SHOWS else "few"
            elif n_est or cell["notes"]:
                # only notes, or only shows without a measured length: something is known, no score yet
                cell["status"] = "few"
            cells.append(cell)

    # Up to 3 best slots, from cells with 3 or more scored shows only; hours next to an already chosen slot
    # of the same day are skipped (same stream block).
    top = []
    for c in sorted([c for c in cells if c["status"] == "ok"], key=lambda c: (-c["score"], c["weekday"], c["hour"])):
        if any(t["weekday"] == c["weekday"] and abs(t["hour"] - c["hour"]) <= 2 for t in top):
            continue
        top.append({"weekday": c["weekday"], "hour": c["hour"], "label": c["label"], "score": c["score"],
                    "shows": c["shows"]})
        if len(top) == 3:
            break

    top_note = ""
    if not top:
        top_note = (f"Not enough streams in any slot yet (a slot needs {OK_SHOWS} before it can be called a best "
                    "time).")
    env.update(cells=cells, top=top, top_note=top_note, shows_used=len(usable),
               length_estimated_left_out=len(estimated), outliers_left_out=left_out,
               overall_sales_per_hour_cents=rint(overall), overall_competition=r1(overall_comp),
               lookback_weeks=LOOKBACK_WEEKS, min_shows_for_top=OK_SHOWS)
    if not usable and estimated:
        env["status"] = "no_data"
        env["top"] = []
        env["message"] = (f"Your {len(estimated)} streams so far come from imported files, which do not say how "
                          "long a stream ran, so sales per hour cannot be worked out. With your Whatnot token "
                          "in Settings the app gets the real length of each stream.")
    elif not usable:
        env["status"] = "no_data"
        env["top"] = []
        env["message"] = "No streams with sales numbers yet, so there is no map of your best times."
    elif len(usable) < MIN_SHOWS:
        gap = showmod.days_between_shows(usable)
        missing = MIN_SHOWS - len(usable)
        env["status"] = "not_enough_data"
        env["need_days"] = max(1, int(math.ceil(missing * gap))) if gap else missing * 7
        env["top"] = []
        env["message"] = (f"Only {len(usable)} of your streams so far: about {env['need_days']} more days "
                          "needed before the best times mean anything.")
    return env
