"""Time helpers. Everything is STORED in UTC as text 'YYYY-MM-DDTHH:MM:SSZ' and SHOWN in the owner's local time.

This PC's Python has no time-zone database (no tzdata package), so the US zones are worked out from the US
daylight-saving rule in force since 2007 (second Sunday of March 02:00 to first Sunday of November 02:00).
If zoneinfo data is available it is used instead.
"""
from datetime import date, datetime, time, timedelta, timezone

UTC = timezone.utc
DEFAULT_TZ = "America/Chicago"

# name -> (standard offset hours, observes DST)
US_ZONES = {
    "America/New_York": (-5, True),
    "America/Chicago": (-6, True),
    "America/Denver": (-7, True),
    "America/Phoenix": (-7, False),
    "America/Los_Angeles": (-8, True),
}


def now_utc() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def iso(dt: datetime) -> str:
    """Aware datetime -> 'YYYY-MM-DDTHH:MM:SSZ' (UTC). Naive datetimes are refused."""
    if dt.tzinfo is None:
        raise ValueError("naive datetime: say which zone it is in")
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    """Parse an ISO time ('...Z', '+00:00', fractional seconds, or a plain date) to an aware UTC datetime.
    Returns None for empty input. A value without a zone is taken as UTC."""
    if s is None:
        return None
    s = str(s).strip()
    if not s:
        return None
    if len(s) == 10:
        d = date.fromisoformat(s)
        return datetime(d.year, d.month, d.day, tzinfo=UTC)
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    s = s.replace(" ", "T", 1)
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).replace(microsecond=0)


def _nth_sunday(year: int, month: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _rule_offset_hours(tz_name: str, utc_dt: datetime) -> int:
    std, dst = US_ZONES.get(tz_name, US_ZONES[DEFAULT_TZ])
    if not dst:
        return std
    y = utc_dt.year
    start_local = datetime.combine(_nth_sunday(y, 3, 2), time(2))      # 02:00 standard time
    end_local = datetime.combine(_nth_sunday(y, 11, 1), time(2))       # 02:00 daylight time
    start_utc = (start_local - timedelta(hours=std)).replace(tzinfo=UTC)
    end_utc = (end_local - timedelta(hours=std + 1)).replace(tzinfo=UTC)
    return std + 1 if start_utc <= utc_dt < end_utc else std


def _zoneinfo(tz_name):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(tz_name)
    except Exception:
        return None


def to_local(dt: datetime, tz_name: str = DEFAULT_TZ) -> datetime:
    """UTC (aware) -> aware local datetime with the right offset for that moment."""
    dt = dt.astimezone(UTC)
    zi = _zoneinfo(tz_name)
    if zi is not None:
        return dt.astimezone(zi)
    off = _rule_offset_hours(tz_name, dt)
    return dt.astimezone(timezone(timedelta(hours=off)))


def local_to_utc(naive_local: datetime, tz_name: str = DEFAULT_TZ) -> datetime:
    """A wall-clock local time (naive) -> aware UTC. In the autumn repeated hour the first (daylight) one is
    taken; a time inside the spring gap is read as daylight time."""
    if naive_local.tzinfo is not None:
        return naive_local.astimezone(UTC)
    zi = _zoneinfo(tz_name)
    if zi is not None:
        return naive_local.replace(tzinfo=zi).astimezone(UTC)
    std, dst = US_ZONES.get(tz_name, US_ZONES[DEFAULT_TZ])
    if dst:
        guess = (naive_local - timedelta(hours=std + 1)).replace(tzinfo=UTC)
        if _rule_offset_hours(tz_name, guess) == std + 1:
            return guess
    return (naive_local - timedelta(hours=std)).replace(tzinfo=UTC)


def local_date(dt: datetime, tz_name: str = DEFAULT_TZ) -> date:
    return to_local(dt, tz_name).date()


def week_start(d: date) -> date:
    """Monday of the week containing d (weeks run Monday to Sunday, local time)."""
    return d - timedelta(days=d.weekday())


def local_week_bounds_utc(monday: date, tz_name: str = DEFAULT_TZ):
    """(start_utc, end_utc) of the local Monday 00:00 .. next Monday 00:00 week."""
    start = local_to_utc(datetime.combine(monday, time(0)), tz_name)
    end = local_to_utc(datetime.combine(monday + timedelta(days=7), time(0)), tz_name)
    return start, end
