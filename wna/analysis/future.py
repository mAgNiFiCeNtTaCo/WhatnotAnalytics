"""The Future page: the event calendar of the coming days plus the forecast."""
from datetime import timedelta

from .. import db
from ..timeutil import local_date
from . import forecast as forecastmod
from .common import envelope, get_now


def future(conn, days=60, now=None):
    now = get_now(now)
    days = max(1, min(int(days), 400))
    today = local_date(now, db.tz(conn))
    last = today + timedelta(days=days)
    events = [dict(r) for r in conn.execute(
        "SELECT id, kind, title, start_date, end_date, game, weight, source, created_by FROM events "
        "WHERE start_date <= ? AND COALESCE(end_date, start_date) >= ? ORDER BY start_date, kind, title, id",
        (last.isoformat(), today.isoformat()))]
    fc = forecastmod.forecast(conn, 4, now)
    env = envelope(conn, now, ["newsbot", "calendar", "whatnot_api", "whatnot_csv", "tcgcsv_daily"])
    env.update(events=events, forecast=fc, days=days, from_date=today.isoformat(), to_date=last.isoformat())
    if not events and fc["status"] != "ok":
        env["status"] = fc["status"] if fc["status"] != "ok" else "no_data"
        env["need_days"] = fc["need_days"]
        env["message"] = "No calendar events in this period. " + (fc["message"] or "")
    return env
