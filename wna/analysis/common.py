"""Shared pieces of the analysis: the result envelope, week helpers and plain-words formatting."""
import os
from datetime import date, timedelta

from .. import db
from ..timeutil import iso, local_date, now_utc, parse_iso, to_local, week_start

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WEEKDAYS_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

GAMES = {"yugioh": 2, "pokemon": 3, "onepiece": 68}
GAME_LABELS = {"yugioh": "Yu-Gi-Oh", "pokemon": "Pokemon", "onepiece": "One Piece", "sports": "Sports cards",
               "whatnot": "Whatnot", "all": "All", "other": "Other"}

ALL_SOURCES = ["whatnot_api", "whatnot_csv", "tcgcsv_daily", "tcgcsv_archive", "newsbot", "calendar",
               "google_trends", "notes"]


def get_now(now=None):
    """The moment the analysis is made for. Tests and screenshots of hand-made databases set the WNA_NOW
    environment variable (a UTC time like 2026-12-03T21:00:00Z) so a test server reads fake data as current;
    it is never set in real use."""
    if now is None:
        fixed = os.environ.get("WNA_NOW")
        if fixed:
            try:
                now = parse_iso(fixed)
            except ValueError:
                now = None
    return (now or now_utc()).replace(microsecond=0)


def _data_fallback(conn, source):
    """When a source has no recorded run, the newest moment its data came in (or None)."""
    q = {
        "notes": "SELECT MAX(created_at) FROM category_notes",
        "whatnot_csv": "SELECT MAX(imported_at) FROM imports WHERE kind LIKE 'whatnot%'",
        "google_trends": "SELECT MAX(imported_at) FROM imports WHERE kind='google_trends'",
    }.get(source)
    if not q:
        return None
    return conn.execute(q).fetchone()[0]


def source_list(conn, now, sources):
    """[{source, label, last_updated, stale_since}] for the named sources, from db.source_status."""
    status = {s["source"]: s for s in db.source_status(conn, now)}
    out = []
    for src in sources:
        s = status.get(src)
        if s is None:
            continue
        out.append({"source": src, "label": s["label"],
                    "last_updated": s["last_ok_at"] or _data_fallback(conn, src),
                    "stale_since": s["stale_since"]})
    return out


def envelope(conn, now, sources, status="ok", need_days=None, message="", estimate=True):
    """The fields every top-level result carries (CONTRACT.md section 3)."""
    return {"status": status, "need_days": need_days, "message": message, "estimate": estimate,
            "sources": source_list(conn, now, sources), "generated_at": iso(now)}


def last_updated_of(env, source):
    for s in env["sources"]:
        if s["source"] == source:
            return s["last_updated"]
    return None


# ---------------------------------------------------------------- weeks
def current_week(now, tz) -> date:
    """Monday (local) of the week that holds `now`."""
    return week_start(local_date(now, tz))


def week_list(last_week: date, n: int):
    """n Mondays ending with last_week, oldest first."""
    return [last_week - timedelta(weeks=i) for i in range(n - 1, -1, -1)]


def week_of_day(day_text: str) -> date:
    return week_start(date.fromisoformat(day_text[:10]))


# ---------------------------------------------------------------- plain-words formatting
def fmt_pct(p, digits=0):
    """-30.4 -> '-30%', 12 -> '+12%'. None -> 'no data'."""
    if p is None:
        return "no data"
    r = round(p, digits)
    if r == 0:
        return "0%"
    text = f"{r:+.{digits}f}"
    return text + "%"


def fmt_money(cents):
    """Whole cents -> '$12.34'; from $100 up, whole dollars ('$1,235'). None -> 'no data'."""
    if cents is None:
        return "no data"
    cents = int(round(cents))
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    if cents >= 10000:
        return f"{sign}${(cents + 50) // 100:,}"
    return f"{sign}${cents // 100:,}.{cents % 100:02d}"


def usd(cents):
    """Whole cents -> '12.34' for CSV files (no float maths). None -> ''."""
    if cents is None:
        return ""
    cents = int(round(cents))
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def fmt_date(d, today=None):
    """date -> 'Dec 12' (with the year when it is not this year)."""
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    text = f"{MONTHS[d.month - 1]} {d.day}"
    if today is not None and d.year != today.year:
        text += f", {d.year}"
    return text


def hour_label(hour):
    """19 -> '7 PM', 0 -> '12 AM'."""
    h12 = hour % 12 or 12
    return f"{h12} {'AM' if hour < 12 else 'PM'}"


def slot_label(weekday, hour):
    return f"{WEEKDAYS[weekday]} {hour_label(hour)}"


def local_text(dt, tz):
    """UTC datetime -> 'Tue Dec 1, 2026 7:00 PM' in the owner's time."""
    lt = to_local(dt, tz)
    h12 = lt.hour % 12 or 12
    return (f"{WEEKDAYS_SHORT[lt.weekday()]} {MONTHS[lt.month - 1]} {lt.day}, {lt.year} "
            f"{h12}:{lt.minute:02d} {'AM' if lt.hour < 12 else 'PM'}")


def r1(x):
    return None if x is None else round(x, 1)


def r2(x):
    return None if x is None else round(x, 2)


def rint(x):
    return None if x is None else int(round(x))
