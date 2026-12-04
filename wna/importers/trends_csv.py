"""Google Trends CSV files the owner downloads by hand (kind `google_trends`).

Two layouts are read:
  old:   Category: All categories
         (blank line)
         Week,Yu-Gi-Oh! Trading Card Game: (United States),Pokemon Trading Card Game: (United States)
         2026-11-01,45,100
  newer: Time,Yu-Gi-Oh! Trading Card Game,Pokemon Trading Card Game
         2026-11-01,45,100
Rows can be days, weeks or months ("2026-11" or "2026-11-01"). "<1" is stored as 0.5 with below_one = 1.
Every download is scaled to its own peak, so values are only comparable inside one import: each import keeps
its own rows (trends.import_id). The same file twice (same sha256) is all duplicates.

Result shape: CONTRACT.md section 2 (same as the Whatnot importers).
"""
import csv
import hashlib
import io
import re
import unicodedata
from datetime import date, datetime

from .. import db, paths
from ..timeutil import iso, now_utc

KIND = "google_trends"
KIND_LABEL = "Google Trends chart (CSV)"
SOURCE = "google_trends"
TIME_HEADERS = {"day": "day", "week": "week", "month": "month", "time": None, "date": None}
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), 1)}
MAX_PROBLEMS = 50
MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 200_000          # the same cap as the Whatnot importer; a real chart has a few hundred lines


class _Refuse(Exception):
    """The file cannot be imported at all; the message says why in plain words."""


# ---------------------------------------------------------------- reading
def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def term_game(term: str) -> str:
    """Which game a search term is about: yugioh, pokemon, onepiece, sports, whatnot or other."""
    t = unicodedata.normalize("NFKD", term or "").encode("ascii", "ignore").decode().lower()
    flat = re.sub(r"[^a-z0-9]+", " ", t)
    squeezed = flat.replace(" ", "")
    if "yugioh" in squeezed:
        return "yugioh"
    if "pokemon" in squeezed:
        return "pokemon"
    if "one piece" in flat or "onepiece" in squeezed:
        return "onepiece"
    if "sports card" in flat or "sportscard" in squeezed or "baseball card" in flat or "football card" in flat \
            or "basketball card" in flat:
        return "sports"
    if "whatnot" in squeezed:
        return "whatnot"
    return "other"


def _split_term(cell: str):
    """'Yu-Gi-Oh! Trading Card Game: (United States)' -> (term, region)."""
    cell = " ".join((cell or "").split())
    m = re.match(r"^(.*?):\s*\((.+)\)$", cell)
    if m and m.group(1).strip():
        return m.group(1).strip(), m.group(2).strip()
    return cell, None


def _parse_time(cell: str):
    """-> (date of the period start, is_month_only, has_clock) or None."""
    s = (cell or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", s)
    if m and 1 <= int(m.group(2)) <= 12:
        return date(int(m.group(1)), int(m.group(2)), 1), True, False
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})(?:[T ](\d{2})(?::?\d{2}){0,2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?", s)
    if m:
        try:
            return date.fromisoformat(m.group(1)), False, m.group(2) is not None
        except ValueError:
            return None
    m = re.fullmatch(r"([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})", s)
    if m and m.group(1).lower() in MONTHS:
        try:
            return date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2))), False, False
        except ValueError:
            return None
    m = re.fullmatch(r"([A-Za-z]{3})[a-z]*\.? (\d{4})", s)
    if m and m.group(1).lower() in MONTHS:
        return date(int(m.group(2)), MONTHS[m.group(1).lower()], 1), True, False
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2))), False, False
        except ValueError:
            return None
    return None


def _parse_value(cell: str):
    """-> (value, below_one) | None for an empty cell (no data). Raises ValueError for anything else."""
    s = (cell or "").strip().replace(" ", "")
    if s == "":
        return None
    if re.fullmatch(r"<\s*1", s):
        return 0.5, 1
    v = float(s.rstrip("%"))
    if not 0 <= v <= 100:
        raise ValueError("out of range")
    return v, 0


def _find_header(lines):
    """Index and cells of the header line, or (None, None). Lines before it may be 'Category: ...' and blanks."""
    for i, line in enumerate(lines[:6]):
        if not line.strip():
            continue
        cells = next(csv.reader([line]), [])
        first = cells[0].strip().lower() if cells else ""
        if first in TIME_HEADERS and len(cells) >= 2 and any(c.strip() for c in cells[1:]):
            return i, cells
        if first.startswith("category:") and len(cells) == 1:
            continue
        return None, None
    return None, None


def detect(file_name, data: bytes):
    """'google_trends' when the bytes look like a Google Trends chart export, else None."""
    if not data or len(data) > MAX_BYTES:
        return None
    lines = _decode(data[:8192]).splitlines()
    idx, cells = _find_header(lines)
    if idx is None:
        return None
    for line in lines[idx + 1: idx + 6]:
        if line.strip():
            row = next(csv.reader([line]), [])
            return KIND if row and _parse_time(row[0]) else None
    # a header with no rows: still ours when the old 'Category:' line or a 'term: (Region)' column is there
    old_style = any(l.strip().lower().startswith("category:") for l in lines[:idx])
    return KIND if old_style or any(_split_term(c)[1] for c in cells[1:]) else None


def _parse(data: bytes) -> dict:
    """Read the whole file. -> {"rows": [stored dicts], "rows_total", "rows_dup", "rows_bad", "problems",
    "period"}. Raises _Refuse when the file cannot be used at all."""
    if len(data) > MAX_BYTES:
        raise _Refuse("This file is too big to be a Google Trends chart.")
    if max(data.count(b"\n"), data.count(b"\r")) > MAX_ROWS + 10:       # counted before anything is built
        raise _Refuse("This file has more than {:,} lines, far more than a Google Trends chart has, so it was "
                      "not read. Download the chart again from Google Trends.".format(MAX_ROWS))
    lines = _decode(data).splitlines()
    idx, header = _find_header(lines)
    if idx is None:
        raise _Refuse("This does not look like a Google Trends chart file (no Day, Week, Month or Time column).")
    terms = []
    for col, cell in enumerate(header[1:], 1):
        term, region = _split_term(cell)
        if term:
            terms.append((col, term[:200], region))
    if not terms:
        raise _Refuse("The Google Trends file names no search terms.")
    if len({t[1] for t in terms}) != len(terms):
        raise _Refuse("The Google Trends file has the same search term in two columns.")
    header_period = TIME_HEADERS.get(header[0].strip().lower())

    parsed, problems, bad, dup, total = [], [], 0, 0, 0
    seen_days, clock = set(), False

    def problem(line_no, reason):
        if len(problems) < MAX_PROBLEMS:
            problems.append({"row": line_no, "reason": reason})

    reader = csv.reader(lines[idx + 1:])
    for offset, cells in enumerate(reader):
        line_no = idx + 2 + offset
        if not cells or not any(c.strip() for c in cells):
            continue
        total += 1
        when = _parse_time(cells[0])
        if when is None:
            bad += 1
            problem(line_no, "The date '%s' could not be read." % cells[0].strip()[:40])
            continue
        day, month_only, has_clock = when
        if day in seen_days:
            dup += 1
            if has_clock:
                clock = True            # several points on one day: an hourly chart
            else:
                problem(line_no, "The date %s is in the file twice; the first one is kept." % day.isoformat())
            continue
        seen_days.add(day)
        values, cell_bad = [], 0
        for col, term, region in terms:
            raw = cells[col] if col < len(cells) else ""
            try:
                v = _parse_value(raw)
            except ValueError:
                cell_bad += 1
                problem(line_no, "The value '%s' for %s is not a number from 0 to 100." % (raw.strip()[:20], term))
                continue
            if v is not None:
                values.append((term, region, v[0], v[1]))
        if not values:
            bad += 1
            if not cell_bad:
                problem(line_no, "No values on this line.")
            continue
        parsed.append((day, month_only, values))

    if clock:
        raise _Refuse("This Google Trends file has hourly points. Pick a time range of 90 days or longer on "
                      "Google Trends and download again.")
    period = header_period or _guess_period(parsed)
    rows = []
    for day, _month_only, values in parsed:
        for term, region, value, below in values:
            rows.append({"term": term, "game": term_game(term), "period_start": day.isoformat(), "period": period,
                         "value": value, "below_one": below, "region": region})
    return {"rows": rows, "rows_total": total, "rows_good": len(parsed), "rows_dup": dup, "rows_bad": bad,
            "problems": problems, "period": period}


def _guess_period(parsed):
    if parsed and all(p[1] for p in parsed):
        return "month"
    days = sorted(p[0] for p in parsed)
    gaps = sorted((b - a).days for a, b in zip(days, days[1:]))
    if not gaps:
        return "week"
    mid = gaps[len(gaps) // 2]
    if mid <= 2:
        return "day"
    if mid <= 10:
        return "week"
    return "month"


# ---------------------------------------------------------------- preview and commit
def _result(conn, file_name, data, parsed, sha):
    already = conn.execute("SELECT id, imported_at FROM imports WHERE sha256=? AND kind=?", (sha, KIND)).fetchone()
    rows = parsed["rows"]
    days = [r["period_start"] for r in rows]
    new, dup = parsed["rows_good"], parsed["rows_dup"]
    if already:
        new, dup = 0, parsed["rows_good"] + parsed["rows_dup"]
    terms = sorted({r["term"] for r in rows})
    words = {"day": "daily", "week": "weekly", "month": "monthly"}
    if already:
        message = "This exact file was already imported on %s. Nothing new to add." % already["imported_at"][:10]
    elif not rows:
        message = "No usable rows were found in this Google Trends file."
    else:
        message = "Google Trends, %s points from %s to %s for %d search term%s: %s." % (
            words[parsed["period"]], min(days), max(days), len(terms), "" if len(terms) == 1 else "s",
            ", ".join(terms)[:300])
        if parsed["rows_bad"]:
            message += " %d line%s could not be read." % (parsed["rows_bad"], "" if parsed["rows_bad"] == 1 else "s")
        message += _warnings(rows, parsed["period"])
    return {"kind": KIND, "kind_label": KIND_LABEL, "rows_total": parsed["rows_total"], "rows_new": new,
            "rows_dup": dup, "rows_bad": parsed["rows_bad"], "problems": parsed["problems"],
            "sample": [dict(r) for r in rows[:10]], "date_from": min(days) if days else None,
            "date_to": max(days) if days else None, "message": message}


def _warnings(rows, period):
    """Plain warnings for a file that imports fine but helps the weekly verdict little or not at all
    (seen on the owner's first real download, 2026-12-04: monthly points, Yu-Gi-Oh 0 in every month next to
    Whatnot)."""
    out = []
    if period == "month":
        out.append(" Warning: these are monthly points, and the verdict judges one week at a time. On Google "
                   "Trends pick \"Past 12 months\" to get weekly points.")
    per_term = {}
    for r in rows:
        n, low = per_term.get(r["term"], (0, 0))
        per_term[r["term"]] = (n + 1, low + (1 if r["below_one"] or not r["value"] else 0))
    for term, (n, low) in sorted(per_term.items()):
        if term_game(term) == "yugioh" and n and low * 5 >= n * 4:
            out.append(" Warning: %s is 0 or below 1 in %d of %d points, so it shows no ups and downs. A much "
                       "bigger search term in the same chart (often Whatnot) squashes it: download again without "
                       "that term." % (term, low, n))
    return "".join(out)


def _refused(reason):
    return {"kind": KIND, "kind_label": KIND_LABEL, "rows_total": 0, "rows_new": 0, "rows_dup": 0, "rows_bad": 0,
            "problems": [{"row": 0, "reason": reason}], "sample": [], "date_from": None, "date_to": None,
            "message": reason}


def preview(conn, file_name, data: bytes) -> dict:
    """What an import would do. Never writes."""
    try:
        parsed = _parse(data)
    except _Refuse as e:
        return _refused(str(e))
    return _result(conn, file_name, data, parsed, hashlib.sha256(data).hexdigest())


def commit(conn, file_name, data: bytes) -> dict:
    """Import the file: one transaction, all good rows or nothing. Adds "import_id" (None when nothing was
    stored: an unreadable file, or a file already imported)."""
    try:
        parsed = _parse(data)
    except _Refuse as e:
        return dict(_refused(str(e)), import_id=None)
    sha = hashlib.sha256(data).hexdigest()
    result = _result(conn, file_name, data, parsed, sha)
    if result["rows_new"] == 0:
        return dict(result, import_id=None)
    run_id = db.start_run(conn, SOURCE)
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", str(file_name or "trends.csv")).strip()[-200:] or "trends.csv"
    raw_path = paths.raw_dir("imports") / (sha + ".csv")
    try:
        if not raw_path.exists():
            raw_path.write_bytes(data)
        with conn:
            cur = conn.execute("INSERT INTO imports(kind,file_name,sha256,imported_at,rows_new,rows_dup,rows_bad,"
                               "raw_path) VALUES(?,?,?,?,?,?,?,?)",
                               (KIND, name, sha, iso(now_utc()), result["rows_new"], result["rows_dup"],
                                result["rows_bad"], str(raw_path)))
            import_id = cur.lastrowid
            conn.executemany(
                "INSERT INTO trends(import_id,term,game,period_start,period,value,below_one,region) "
                "VALUES(?,?,?,?,?,?,?,?)",
                [(import_id, r["term"], r["game"], r["period_start"], r["period"], r["value"], r["below_one"],
                  r["region"]) for r in parsed["rows"]])
    except Exception:
        db.finish_run(conn, run_id, False, error="The Google Trends file could not be saved.")
        raise
    db.finish_run(conn, run_id, True, rows=len(parsed["rows"]),
                  detail={"import_id": import_id, "date_from": result["date_from"], "date_to": result["date_to"]})
    return dict(result, import_id=import_id)
