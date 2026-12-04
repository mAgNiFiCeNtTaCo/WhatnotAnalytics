"""Calendar events worked out from rules (source `calendar`), plus the owner's hand-typed events.

Nothing here uses the internet. Rule events (source 'rules'):
  - US federal holidays on their REAL date (Saturday July 4, not the Friday day off), checked once against
    https://www.opm.gov/policy-data-oversight/pay-leave/federal-holidays/ on 2026-12-03 (2024-2027 match; OPM
    lists the observed day off, this file keeps the real date and uses the observed day only for paydays).
  - Shopping days: Black Friday, Cyber Monday, the Christmas run-up (Dec 1-24), Dec 26-31.
  - Tax refund season (Feb 15 - Apr 15).
  - Paydays: the 1st and 15th, moved to the working day before when they fall on a weekend or a holiday;
    every Friday as a weaker payday (weight 0.3).
  - Social Security Wednesdays (2nd, 3rd, 4th of each month, weight 0.2).
  - Known Whatnot promo days (2026-11-27 to 2026-11-30).
Card-game releases (source 'tcgcsv'): Pokemon and One Piece sets from tcg_groups.published_on.

All dates are plain calendar days (the owner's local days); the only clock involved is "which year is it now",
taken in the owner's time zone.
"""
from datetime import date, timedelta

from .. import db
from ..timeutil import iso, local_date, now_utc

SOURCE = "calendar"

EVENT_KINDS = ("release", "banlist", "ycs", "regional", "tournament", "holiday", "shopping", "payday",
               "tax_season", "social_security", "promo", "other")
GAMES = ("yugioh", "pokemon", "onepiece", "sports", "all")

# Whatnot promotions we know about: (first day, last day, title).
WHATNOT_PROMOS = [
    ("2026-11-27", "2026-11-30", "Whatnot Black Friday weekend seller promotion"),
]

RELEASE_GAMES = {3: ("pokemon", "Pokemon"), 68: ("onepiece", "One Piece")}


# ---------------------------------------------------------------- date rules
def nth_weekday(year, month, weekday, n):
    """The n-th given weekday (Monday = 0) of a month."""
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def last_weekday(year, month, weekday):
    d = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def thanksgiving(year):
    return nth_weekday(year, 11, 3, 4)


def federal_holidays(year):
    """[(real date, official name)] for one year. Juneteenth exists since 2021."""
    out = [
        (date(year, 1, 1), "New Year's Day"),
        (nth_weekday(year, 1, 0, 3), "Birthday of Martin Luther King, Jr."),
        (nth_weekday(year, 2, 0, 3), "Washington's Birthday"),
        (last_weekday(year, 5, 0), "Memorial Day"),
        (date(year, 7, 4), "Independence Day"),
        (nth_weekday(year, 9, 0, 1), "Labor Day"),
        (nth_weekday(year, 10, 0, 2), "Columbus Day"),
        (date(year, 11, 11), "Veterans Day"),
        (thanksgiving(year), "Thanksgiving Day"),
        (date(year, 12, 25), "Christmas Day"),
    ]
    if year >= 2021:
        out.append((date(year, 6, 19), "Juneteenth National Independence Day"))
    return sorted(out)


def observed(d):
    """The day off for a holiday: Friday when it falls on a Saturday, Monday when on a Sunday."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _days_off(years):
    off = set()
    for y in years:
        for d, _ in federal_holidays(y):
            off.add(d)
            off.add(observed(d))
    return off


def working_day_on_or_before(d, days_off=None):
    """d itself, or the nearest earlier day that is not a weekend or a holiday."""
    if days_off is None:
        days_off = _days_off((d.year - 1, d.year, d.year + 1))
    while d.weekday() >= 5 or d in days_off:
        d -= timedelta(days=1)
    return d


def rule_events(first_year, last_year):
    """Every rule event from Jan 1 of first_year to Dec 31 of last_year, as dicts ready for the events table."""
    years = range(first_year, last_year + 1)
    days_off = _days_off(range(first_year - 1, last_year + 2))
    lo, hi = date(first_year, 1, 1), date(last_year, 12, 31)
    out = []

    def add(kind, title, start, end=None, weight=None):
        if lo <= start <= hi:
            out.append({"kind": kind, "title": title, "start_date": start.isoformat(),
                        "end_date": end.isoformat() if end else None, "game": "all", "weight": weight,
                        "source": "rules", "source_ref": None})

    for y in years:
        for d, name in federal_holidays(y):
            add("holiday", name, d, weight=1.0 if name in ("Thanksgiving Day", "Christmas Day") else 0.5)
        tg = thanksgiving(y)
        add("shopping", "Black Friday", tg + timedelta(days=1), weight=1.0)
        add("shopping", "Cyber Monday", tg + timedelta(days=4), weight=1.0)
        add("shopping", "Christmas shopping run-up", date(y, 12, 1), date(y, 12, 24), weight=0.8)
        add("shopping", "After-Christmas week (gift money)", date(y, 12, 26), date(y, 12, 31), weight=0.6)
        add("tax_season", "Tax refund season", date(y, 2, 15), date(y, 4, 15), weight=0.6)
        for m in range(1, 13):
            add("payday", "Payday (1st of the month)", working_day_on_or_before(date(y, m, 1), days_off), weight=0.6)
            add("payday", "Payday (15th of the month)", working_day_on_or_before(date(y, m, 15), days_off), weight=0.6)
            for n, label in ((2, "second"), (3, "third"), (4, "fourth")):
                add("social_security", "Social Security payment (%s Wednesday)" % label,
                    working_day_on_or_before(nth_weekday(y, m, 2, n), days_off), weight=0.2)
        d = date(y, 1, 1)
        d += timedelta(days=(4 - d.weekday()) % 7)
        while d.year == y:
            add("payday", "Friday payday", d, weight=0.3)
            d += timedelta(days=7)
    # a payday for January 1 of the year after the range falls in late December of the last year
    add("payday", "Payday (1st of the month)", working_day_on_or_before(date(last_year + 1, 1, 1), days_off), weight=0.6)
    for start, end, title in WHATNOT_PROMOS:
        add("promo", title, date.fromisoformat(start), date.fromisoformat(end), weight=1.0)
    # the same payday can be reached twice (Jan 1 moved back); keep one of each
    seen, unique = set(), []
    for e in out:
        key = (e["kind"], e["title"], e["start_date"])
        if key not in seen:
            seen.add(key)
            unique.append(e)
    return unique


# ---------------------------------------------------------------- writing events (shared with newsbot.py)
def upsert_event(conn, e, stamp, created_by="auto"):
    """Insert or update one event (matched on kind, title, start_date, source). Returns 1 when something was
    added or changed, else 0. The caller owns the transaction."""
    row = conn.execute("SELECT id, end_date, game, weight, source_ref FROM events WHERE kind=? AND title=? AND "
                       "start_date=? AND source=?", (e["kind"], e["title"], e["start_date"], e["source"])).fetchone()
    new = (e.get("end_date"), e.get("game") or "all", e.get("weight"), e.get("source_ref"))
    if row is None:
        conn.execute("INSERT INTO events(kind,title,start_date,end_date,game,weight,source,source_ref,created_by,"
                     "updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (e["kind"], e["title"], e["start_date"], new[0], new[1], new[2], e["source"], new[3],
                      created_by, stamp))
        return 1
    if (row["end_date"], row["game"], row["weight"], row["source_ref"]) == new:
        return 0
    conn.execute("UPDATE events SET end_date=?, game=?, weight=?, source_ref=?, updated_at=? WHERE id=?",
                 (new[0], new[1], new[2], new[3], stamp, row["id"]))
    return 1


def remove_stale(conn, source, fresh, where="", params=()):
    """Delete automatic events of one source that are no longer produced (a moved release date, a changed rule).
    `fresh` holds the (kind, title, start_date) keys that are still right. Owner rows are never touched."""
    gone = 0
    rows = conn.execute("SELECT id, kind, title, start_date FROM events WHERE source=? AND created_by='auto' " + where,
                        (source, *params)).fetchall()
    for r in rows:
        if (r["kind"], r["title"], r["start_date"]) not in fresh:
            conn.execute("DELETE FROM events WHERE id=?", (r["id"],))
            gone += 1
    return gone


def _release_weight(name):
    n = " " + "".join(c if c.isalnum() else " " for c in (name or "").lower()) + " "
    if any(w in n for w in (" promo ", " promos ", " event ", " prize ", " judge ", " tournament ",
                            " championship ", " championships ", " prerelease ", " pre release ")):
        return 0.3
    if any(w in n for w in (" deck ", " decks ", " collection ", " tin ", " tins ")):
        return 0.6
    return 1.0


def release_events(conn, first_year, last_year):
    """Pokemon and One Piece set releases from the TCGCSV group list we already saved."""
    out = []
    lo, hi = "%04d-01-01" % first_year, "%04d-12-31" % last_year
    for cat, (game, label) in RELEASE_GAMES.items():
        rows = conn.execute("SELECT group_id, name, published_on FROM tcg_groups WHERE category_id=? AND "
                            "published_on IS NOT NULL AND published_on BETWEEN ? AND ?", (cat, lo, hi)).fetchall()
        for r in rows:
            name = (r["name"] or "").strip()
            if not name:
                continue
            out.append({"kind": "release", "title": ("%s: %s" % (label, name))[:200], "start_date": r["published_on"],
                        "end_date": None, "game": game, "weight": _release_weight(name), "source": "tcgcsv",
                        "source_ref": str(r["group_id"])})
    return out


def sync(conn, now=None, years_back=3, years_ahead=1, **opts) -> dict:
    """Rebuild the rule events and the Pokemon / One Piece release dates. No internet."""
    run_id = db.start_run(conn, SOURCE)
    now = now or now_utc()
    today = local_date(now, db.tz(conn))
    first_year, last_year = today.year - int(years_back), today.year + int(years_ahead)
    stamp = iso(now)
    rules = rule_events(first_year, last_year)
    releases = release_events(conn, first_year, last_year)
    lo, hi = "%04d-01-01" % first_year, "%04d-12-31" % last_year
    changed = 0
    with conn:
        for e in rules + releases:
            changed += upsert_event(conn, e, stamp)
        changed += remove_stale(conn, "rules", {(e["kind"], e["title"], e["start_date"]) for e in rules},
                                "AND start_date BETWEEN ? AND ?", (lo, hi))
        changed += remove_stale(conn, "tcgcsv", {(e["kind"], e["title"], e["start_date"]) for e in releases},
                                "AND kind='release' AND start_date BETWEEN ? AND ?", (lo, hi))
    message = "Calendar ready for %d to %d: %d rule days (holidays, shopping days, paydays)" % (
        first_year, last_year, len(rules))
    if releases:
        message += " and %d Pokemon and One Piece release dates." % len(releases)
    else:
        message += ". Pokemon and One Piece release dates appear after the first price update."
    detail = {"rule_events": len(rules), "release_events": len(releases), "first_year": first_year,
              "last_year": last_year}
    db.finish_run(conn, run_id, True, rows=changed, detail=detail)
    return {"ok": True, "rows": changed, "message": message, **detail}


# ---------------------------------------------------------------- the owner's own events
def _day(text, what):
    try:
        return date.fromisoformat(str(text).strip()).isoformat()
    except (TypeError, ValueError):
        raise ValueError("The %s must be a date like 2027-01-29." % what) from None


def add_owner_event(conn, kind, title, start_date, end_date=None, game="yugioh") -> int:
    """Save an event the owner typed in (a banlist date, a YCS weekend). Returns its id. Raises ValueError with
    a plain message when something is wrong. The same event typed twice is stored once."""
    if kind not in EVENT_KINDS:
        raise ValueError("Pick a kind of event: " + ", ".join(EVENT_KINDS) + ".")
    title = " ".join(str(title or "").split())
    if not title:
        raise ValueError("Give the event a name.")
    if len(title) > 200:
        raise ValueError("The event name can be 200 letters at most.")
    if game not in GAMES:
        raise ValueError("Pick a game: " + ", ".join(GAMES) + ".")
    start = _day(start_date, "start date")
    end = None
    if end_date not in (None, ""):
        end = _day(end_date, "end date")
        if end < start:
            raise ValueError("The end date is before the start date.")
        if end == start:
            end = None
    stamp = iso(now_utc())
    with conn:
        row = conn.execute("SELECT id FROM events WHERE kind=? AND title=? AND start_date=? AND source='owner'",
                           (kind, title, start)).fetchone()
        if row:
            conn.execute("UPDATE events SET end_date=?, game=?, updated_at=? WHERE id=?", (end, game, stamp, row["id"]))
            return row["id"]
        cur = conn.execute("INSERT INTO events(kind,title,start_date,end_date,game,weight,source,source_ref,"
                           "created_by,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (kind, title, start, end, game, 1.0, "owner", None, "owner", stamp))
        return cur.lastrowid


def delete_owner_event(conn, event_id) -> bool:
    """Delete one event the owner typed in. Automatic events cannot be deleted this way. True when it was removed."""
    try:
        event_id = int(event_id)
    except (TypeError, ValueError):
        return False
    with conn:
        cur = conn.execute("DELETE FROM events WHERE id=? AND created_by='owner'", (event_id,))
    return cur.rowcount > 0
