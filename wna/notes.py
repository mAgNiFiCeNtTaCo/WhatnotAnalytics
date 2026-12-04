"""The owner's hand notes on the category: "I looked at Whatnot and saw N Yu-Gi-Oh shows live, the biggest had
M viewers". The only direct reading of how busy the category is, so every value is checked before it is stored.

    add_note(conn, noted_at, game, live_shows, top_viewers, note) -> id
    list_notes(conn, days=60) -> [dict]
    delete_note(conn, id) -> bool

None for a number means "didn't count" and is stored as NULL (no data), never as 0.
"""
from datetime import datetime, timedelta

from . import db
from .timeutil import iso, now_utc, parse_iso, to_local

GAMES = ("yugioh", "pokemon", "onepiece", "sports")
GAME_LABELS = {"yugioh": "Yu-Gi-Oh", "pokemon": "Pokemon", "onepiece": "One Piece", "sports": "Sports cards"}
MAX_COUNT = 100000
MAX_NOTE = 500
EARLIEST = datetime(2020, 1, 1, tzinfo=now_utc().tzinfo)


class NoteError(ValueError):
    """A note we refuse, with a plain-words reason the page can show."""


def _count(value, what):
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise NoteError("%s must be a whole number from 0 to %d (or left empty)." % (what, MAX_COUNT))
    if not 0 <= value <= MAX_COUNT:
        raise NoteError("%s must be between 0 and %d." % (what, MAX_COUNT))
    return value


def _when(noted_at, now):
    if noted_at is None or noted_at == "":
        return now
    if isinstance(noted_at, datetime):
        if noted_at.tzinfo is None:
            raise NoteError("The time of the note needs a time zone.")
        dt = noted_at
    elif isinstance(noted_at, str) and len(noted_at) <= 40:
        try:
            dt = parse_iso(noted_at)
        except ValueError:
            dt = None
        if dt is None:
            raise NoteError("The time of the note could not be read.")
    else:
        raise NoteError("The time of the note could not be read.")
    if dt > now + timedelta(minutes=10):
        raise NoteError("The time of the note is in the future.")
    if dt < EARLIEST:
        raise NoteError("The time of the note is too far in the past.")
    return dt


def add_note(conn, noted_at=None, game="yugioh", live_shows=None, top_viewers=None, note=None, now=None) -> int:
    """Store one note and return its id. Raises NoteError (plain words) for anything that doesn't fit."""
    now = now or now_utc()
    when = _when(noted_at, now)
    game = "yugioh" if game in (None, "") else game
    if game not in GAMES:
        raise NoteError("The card game must be one of: %s." % ", ".join(GAMES))
    live = _count(live_shows, "The number of live shows")
    top = _count(top_viewers, "The top viewer count")
    if note is not None and not isinstance(note, str):
        raise NoteError("The note must be text.")
    text = (note or "").strip()
    if len(text) > MAX_NOTE:
        raise NoteError("The note can be %d letters at most." % MAX_NOTE)
    if live is None and top is None and not text:
        raise NoteError("Nothing to save: type the number of live shows, the top viewer count, or a note.")
    with conn:
        cur = conn.execute(
            "INSERT INTO category_notes(noted_at, game, live_shows, top_viewers, note, created_at) VALUES(?,?,?,?,?,?)",
            (iso(when), game, live, top, text or None, iso(now)))
    note_id = cur.lastrowid
    run = db.start_run(conn, "notes")          # so the pages can say when the notes were last added to
    db.finish_run(conn, run, ok=True, rows=1)
    return note_id


def list_notes(conn, days=60, now=None):
    """Newest first. Each: id, noted_at (UTC text), noted_local (text in the owner's zone), game, game_label,
    live_shows, top_viewers (None = not counted), note."""
    now = now or now_utc()
    days = max(1, min(int(days), 3650))
    since = iso(now - timedelta(days=days))
    zone = db.tz(conn)
    out = []
    for r in conn.execute("SELECT id, noted_at, game, live_shows, top_viewers, note FROM category_notes "
                          "WHERE noted_at >= ? ORDER BY noted_at DESC, id DESC", (since,)):
        try:
            local = to_local(parse_iso(r["noted_at"]), zone).strftime("%a %Y-%m-%d %H:%M")
        except (ValueError, TypeError):
            local = None
        out.append({"id": r["id"], "noted_at": r["noted_at"], "noted_local": local, "game": r["game"],
                    "game_label": GAME_LABELS.get(r["game"], r["game"]), "live_shows": r["live_shows"],
                    "top_viewers": r["top_viewers"], "note": r["note"]})
    return out


def delete_note(conn, note_id) -> bool:
    """True when a note was removed."""
    if isinstance(note_id, bool) or not isinstance(note_id, int) or note_id <= 0:
        raise NoteError("That is not a note number.")
    with conn:
        gone = conn.execute("DELETE FROM category_notes WHERE id=?", (note_id,)).rowcount
    return bool(gone)
