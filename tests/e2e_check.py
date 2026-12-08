"""End-to-end check of the whole app (not a unittest: run it by hand).

    python tests/e2e_check.py

What it does, with no network and nothing outside temp folders:
  1. Builds four data folders from tests/fakedata.py: normal, slow, busy and empty.
  2. For each one starts the REAL server (python -m wna.server --port 5595 --data <folder> --no-phone
     --no-background) and calls the page and every JSON endpoint of CONTRACT.md section 4.
  3. On the normal folder it also: previews and imports a Whatnot weekly file and a Google Trends file (and the
     same files again: all duplicates), adds and deletes a note and an owner date, saves settings, sets and
     removes a made-up token, and presses "Collect now" while another run holds the lock.
  4. Checks every analysis answer for the contract envelope, and every answer of any kind for the test token
     and for buyer names.
  5. Stops the server.

It prints PASS or FAIL for every step and exits with 1 when any step failed.

--no-background keeps the live watcher and the safety-net collection off: with a token set they would call
Whatnot and TCGCSV for real, which a test must never do. WNA_NOW makes the server read the fake data (built
around fakedata.NOW) as "this week".
"""
import http.client
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (str(ROOT), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

import fakedata  # noqa: E402
from wna.timeutil import iso  # noqa: E402

PORT = 5595
HOST = "127.0.0.1:%d" % PORT
ORIGIN = "http://" + HOST
TOKEN = "wn_e2e_" + "TestOnly9" * 4            # made up; right shape, opens nothing
WEEKLY = HERE / "fixtures" / "whatnot" / "weekly_title_case.csv"
TRENDS = HERE / "fixtures" / "trends" / "old_weekly_5terms.csv"
BUYER_NAMES = ["Sample Buyer", "cardcollector", "Card Collector"]      # names in the fixture files
ENVELOPE = ("status", "need_days", "message", "estimate", "sources", "generated_at")
STATUSES = ("ok", "not_enough_data", "no_data")
EXPORTS = ("shows", "orders", "category_weekly", "price_index", "trends", "notes", "besttimes", "forecast",
           "events", "market", "months")
# URL -> the keys CONTRACT.md section 3 promises beyond the envelope
PAGES = {
    "/api/overview": ("headline", "headline_details", "category", "me", "who", "best_time", "next_bump"),
    "/api/category": ("series", "notes_by_hour"),
    "/api/market": ("period", "yugioh", "games", "cells", "top", "my_shows"),
    "/api/plan": ("cells", "week", "next_days", "blocks", "basis", "sentence"),
    "/api/seasons": ("months", "seasons", "years", "better", "slower"),
    "/api/me": ("shows", "usual"),
    "/api/besttimes": ("cells", "top"),
    "/api/products": ("rising", "falling", "chase_rising", "my_best_sellers", "upcoming"),
    "/api/future": ("events", "forecast"),
    "/api/live": ("token", "live", "show", "orders", "minutes_in", "usual_at_this_point"),
}
UNITS = ("percent", "cents", "count", "index", "index 0-100", "per hour", "minutes")
EXPECT = {      # case -> (overview status, category verdict, me verdict, who)
    "normal": ("ok", "normal", "usual", "neither"),
    "slow": ("ok", "slower", "below", "category"),
    "busy": ("ok", "busier", "above", "neither"),
    "empty": ("no_data", None, None, "unknown"),
}

RESULTS = []        # (ok, step)
SEEN = []           # (what, body text) of every answer, for the leak check


def step(name, ok, detail=""):
    RESULTS.append((bool(ok), name))
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("   [" + str(detail)[:300] + "]") if detail and not ok else ""),
          flush=True)
    return bool(ok)


def call(method, path, body=None, headers=None, raw=None, host=HOST):
    """One request. Returns (status code, parsed JSON or None, body text, headers)."""
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=60)
    hdrs = {"Host": host}
    data = None
    if method in ("POST", "DELETE"):
        hdrs.update({"X-WNA": "1", "Origin": ORIGIN})
    if raw is not None:
        data = raw
        hdrs["Content-Type"] = "application/octet-stream"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if data is not None or method == "POST":
        hdrs["Content-Length"] = str(len(data or b""))
    hdrs.update(headers or {})
    hdrs = {k: v for k, v in hdrs.items() if v is not None}
    try:
        conn.putrequest(method, path, skip_host=True)
        for k, v in hdrs.items():
            conn.putheader(k, v)
        conn.endheaders(data)
        r = conn.getresponse()
        text = r.read().decode("utf-8", errors="replace")
        heads = {k.lower(): v for k, v in r.getheaders()}
        code = r.status
    finally:
        conn.close()
    SEEN.append(("%s %s" % (method, path), text + "\n" + json.dumps(heads)))
    obj = None
    if "json" in heads.get("content-type", ""):
        try:
            obj = json.loads(text)
        except ValueError:
            obj = None
    return code, obj, text, heads


def envelope_problem(obj):
    """'' when obj has the contract envelope, else what is wrong."""
    if not isinstance(obj, dict):
        return "not a JSON object"
    missing = [k for k in ENVELOPE if k not in obj]
    if missing:
        return "missing " + ", ".join(missing)
    if obj["status"] not in STATUSES:
        return "status is %r" % (obj["status"],)
    if obj["status"] != "ok" and not obj["message"]:
        return "status %s without a message" % obj["status"]
    if not isinstance(obj["estimate"], bool):
        return "estimate is not true/false"
    if not isinstance(obj["sources"], list):
        return "sources is not a list"
    for s in obj["sources"]:
        if not all(k in s for k in ("source", "label", "last_updated", "stale_since")):
            return "a source entry lacks source/label/last_updated/stale_since"
    if not (isinstance(obj["generated_at"], str) and obj["generated_at"].endswith("Z")):
        return "generated_at is not UTC text"
    return ""


# ------------------------------------------------------------------------------------------- server
def start_server(folder, log_path):
    env = dict(os.environ)
    env["WNA_NOW"] = iso(fakedata.NOW)
    env["WNA_NEWSBOT_DB"] = str(Path(folder) / "no-such-newsbot.db")     # never the live NewsBot database
    env.pop("WNA_DATA", None)
    env["PYTHONIOENCODING"] = "utf-8"
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, "-m", "wna.server", "--port", str(PORT), "--data", str(folder),
                             "--no-phone", "--no-background"], cwd=str(ROOT), env=env, stdout=log,
                            stderr=subprocess.STDOUT)
    proc._log = log
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return proc, False
        try:
            code, obj, _, _ = call("GET", "/api/status")
            if code == 200 and isinstance(obj, dict):
                return proc, True
        except OSError:
            time.sleep(0.2)
    return proc, False


def stop_server(proc):
    """Ask the server to stop (the same way launch.pyw --stop does); kill it only if it does not."""
    asked = False
    if proc.poll() is None:
        try:
            code, obj, _, _ = call("POST", "/api/quit", {})
            asked = code == 200
        except OSError:
            pass
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
            asked = False
    proc._log.close()
    # the port must be free again
    free = False
    for _ in range(50):
        try:
            call("GET", "/api/status")
            time.sleep(0.2)
        except OSError:
            free = True
            break
    return asked and free


# ------------------------------------------------------------------------------------------- steps
def check_pages(case):
    """The page files and every GET endpoint, on one data folder."""
    for path, need in (("/", "<!doctype html"), ("/app.js", "use strict"), ("/charts.js", "svg"),
                       ("/style.css", "{")):
        code, _, text, heads = call("GET", path)
        ok = code == 200 and need in text.lower()
        if path == "/":
            ok = ok and "content-security-policy" in heads
        step("%s: GET %s" % (case, path), ok, code)

    answers = {}
    for path, keys in PAGES.items():
        code, obj, text, _ = call("GET", path)
        problem = "" if code == 200 else "HTTP %d: %s" % (code, text[:200])
        problem = problem or envelope_problem(obj)
        if not problem:
            missing = [k for k in keys if k not in obj]
            problem = ("missing " + ", ".join(missing)) if missing else ""
        step("%s: GET %s (envelope + contract keys)" % (case, path), not problem, problem)
        answers[path] = obj if isinstance(obj, dict) else {}

    for path in ("/api/category?weeks=12", "/api/me?weeks=4", "/api/future?days=365"):
        code, obj, text, _ = call("GET", path)
        step("%s: GET %s" % (case, path), code == 200 and not envelope_problem(obj), text[:200])

    want = EXPECT[case]
    o = answers["/api/overview"]
    got = (o.get("status"), (o.get("category") or {}).get("verdict"), (o.get("me") or {}).get("verdict"),
           (o.get("who") or {}).get("answer"))
    step("%s: the verdict is %s" % (case, " / ".join(str(w) for w in want)), got == want, got)
    head = o.get("headline") or ""
    step("%s: the headline is one short sentence" % case,
         0 < len(head) <= 140 and head.count(". ") == 0 and isinstance(o.get("headline_details"), list), head)

    series = answers["/api/category"].get("series") or []
    bad_units = sorted({str(s.get("unit")) for s in series if s.get("unit") not in UNITS})
    step("%s: chart units are from the contract's list" % case, not bad_units, bad_units)
    cells = answers["/api/besttimes"].get("cells") or []
    step("%s: best times has 7 x 24 cells" % case, len(cells) == 168, len(cells))
    if case == "empty":
        nothing = (not answers["/api/me"].get("shows") and not answers["/api/besttimes"].get("top")
                   and all(p.get("value") is None for s in series for p in s.get("points", []))
                   and all(c.get("score") is None for c in cells))
        step("empty: no data is shown as no data (no invented numbers)", nothing)
    else:
        step("%s: the pages carry data" % case, len(answers["/api/me"].get("shows") or []) >= 3 and len(series) >= 10
             and bool(answers["/api/besttimes"].get("top")) and bool(answers["/api/future"].get("events")))

    for name in EXPORTS:
        code, _, text, heads = call("GET", "/api/export/%s.csv" % name)
        lines = [ln for ln in text.lstrip("﻿").splitlines() if ln.strip()]
        ok = (code == 200 and heads.get("content-type", "").startswith("text/csv") and len(lines) >= 1
              and "attachment" in heads.get("content-disposition", ""))
        if case != "empty" and name in ("shows", "orders", "price_index", "trends", "notes", "events"):
            ok = ok and len(lines) >= 2
        step("%s: GET /api/export/%s.csv" % (case, name), ok, "HTTP %d, %d lines" % (code, len(lines)))
    code, _, _, _ = call("GET", "/api/export/buyers.csv")
    step("%s: an unknown export name answers 404" % case, code == 404, code)

    code, obj, _, _ = call("GET", "/api/status")
    ok = code == 200 and isinstance(obj, dict) and all(k in obj for k in ("version", "sources", "token", "backfill"))
    ok = ok and len(obj["sources"]) == 10 and obj["token"].get("set") is False
    step("%s: GET /api/status (sources, token, price history, version)" % case, ok, obj)
    code, obj, _, _ = call("GET", "/api/notes")
    step("%s: GET /api/notes" % case, code == 200 and isinstance((obj or {}).get("notes"), list), code)
    code, obj, _, _ = call("GET", "/api/collect")
    step("%s: GET /api/collect" % case, code == 200 and (obj or {}).get("collect", {}).get("running") is False, obj)
    return answers


def check_import(label, path, kind):
    data = path.read_bytes()
    code, pre, text, _ = call("POST", "/api/import/preview", raw=data, headers={"X-File-Name": path.name})
    ok = (code == 200 and isinstance(pre, dict) and pre.get("kind") == kind and pre.get("rows_new", 0) > 0
          and pre.get("preview_id") and all(k in pre for k in ("kind_label", "rows_total", "rows_new", "rows_dup",
                                                               "rows_bad", "problems", "sample", "date_from",
                                                               "date_to", "message")))
    step("import %s: preview (kind %s, new rows, nothing written yet)" % (label, kind), ok, text[:300])
    if not ok:
        return
    new_rows = pre["rows_new"]
    code, obj, _, _ = call("GET", "/api/status")
    src = "google_trends" if kind == "google_trends" else "whatnot_csv"
    before = [s for s in obj["sources"] if s["source"] == src][0]

    code, done, text, _ = call("POST", "/api/import/commit", {"preview_id": pre["preview_id"]})
    ok = code == 200 and isinstance(done, dict) and done.get("import_id") and done.get("rows_new") == new_rows
    step("import %s: commit stores %d rows" % (label, new_rows), ok, text[:300])
    step("import %s: preview wrote nothing (the source had no run before the commit)" % label,
         before["never_run"] is True, before)

    code, again, text, _ = call("POST", "/api/import/preview", raw=data, headers={"X-File-Name": "copy of " + path.name})
    ok = (code == 200 and isinstance(again, dict) and again.get("rows_new") == 0
          and again.get("rows_dup", 0) > 0 and again.get("rows_dup") == again.get("rows_total") - again.get("rows_bad", 0))
    step("import %s: the same file again previews as all duplicates" % label, ok, text[:300])
    if code == 200 and again.get("preview_id"):
        code, twice, text, _ = call("POST", "/api/import/commit", {"preview_id": again["preview_id"]})
        step("import %s: committing it again adds nothing" % label,
             code == 200 and isinstance(twice, dict) and twice.get("rows_new") == 0, text[:300])
    code, obj, text, _ = call("POST", "/api/import/commit", {"preview_id": pre["preview_id"]})
    step("import %s: a used preview cannot be imported twice" % label, code == 400, "HTTP %d %s" % (code, text[:200]))


def check_changes(folder):
    """Everything that changes something, on the normal data folder."""
    # --- who may change things
    code, _, _, _ = call("POST", "/api/notes", {"game": "yugioh", "live_shows": 5}, headers={"X-WNA": None})
    step("a POST without the X-WNA header is refused", code == 403, code)
    code, _, _, _ = call("POST", "/api/notes", {"game": "yugioh", "live_shows": 5}, headers={"Origin": "http://evil.example"})
    step("a POST from another site's Origin is refused", code == 403, code)
    code, _, _, _ = call("GET", "/api/status", host="evil.example")
    step("a request for another Host is refused", code == 403, code)

    # --- imports
    check_import("Whatnot weekly report", WEEKLY, "whatnot_weekly")
    check_import("Google Trends", TRENDS, "google_trends")
    code, obj, text, _ = call("POST", "/api/import/preview", raw=b"just,some\nother,file\n", headers={"X-File-Name": "x.csv"})
    step("import: an unknown file is refused in plain words", code == 400 and (obj or {}).get("error"), text[:200])
    code, obj, _, _ = call("GET", "/api/me?weeks=12")
    ids = [s.get("show_id") for s in (obj or {}).get("shows", [])]
    step("the imported Whatnot show reaches the Me page (importer -> analysis -> server)",
         "show-aaa-111" in ids, ids[-5:])
    code, obj, _, _ = call("GET", "/api/category?weeks=12")
    step("category trends still answer after the Trends import", code == 200 and not envelope_problem(obj), code)

    # --- notes
    code, obj, text, _ = call("POST", "/api/notes", {"game": "yugioh", "live_shows": 23, "top_viewers": 410,
                                                     "note": "e2e check note"})
    note_id = (obj or {}).get("id")
    step("POST /api/notes adds a note", code == 200 and isinstance(note_id, int), text[:200])
    code, obj, _, _ = call("GET", "/api/notes")
    mine = [n for n in (obj or {}).get("notes", []) if n.get("id") == note_id]
    step("GET /api/notes lists it", len(mine) == 1 and mine[0].get("live_shows") == 23 and mine[0].get("note") == "e2e check note", mine)
    code, obj, text, _ = call("POST", "/api/notes", {"game": "yugioh", "live_shows": -4})
    step("POST /api/notes refuses a bad number", code == 400 and (obj or {}).get("error"), text[:200])
    code, obj, text, _ = call("DELETE", "/api/notes/%s" % note_id)
    step("DELETE /api/notes/<id> removes it", code == 200 and (obj or {}).get("ok") is True, text[:200])
    code, obj, _, _ = call("GET", "/api/notes")
    step("the note is gone", not [n for n in (obj or {}).get("notes", []) if n.get("id") == note_id])

    # --- owner dates
    code, obj, text, _ = call("POST", "/api/events", {"kind": "banlist", "title": "e2e banlist date",
                                                      "start_date": "2026-12-20", "game": "yugioh"})
    event_id = (obj or {}).get("id")
    step("POST /api/events adds an owner date", code == 200 and isinstance(event_id, int), text[:200])
    code, obj, _, _ = call("GET", "/api/future?days=60")
    mine = [e for e in (obj or {}).get("events", []) if e.get("title") == "e2e banlist date"]
    step("the date shows on the Future page as the owner's", len(mine) == 1 and mine[0].get("created_by") == "owner", mine)
    code, obj, text, _ = call("DELETE", "/api/events/%s" % event_id)
    step("DELETE /api/events/<id> removes it", code == 200 and (obj or {}).get("ok") is True, text[:200])
    code, obj, _, _ = call("GET", "/api/future?days=60")
    step("the date is gone", not [e for e in (obj or {}).get("events", []) if e.get("title") == "e2e banlist date"])
    auto = [e for e in (obj or {}).get("events", []) if e.get("created_by") != "owner"]
    if auto:
        call("DELETE", "/api/events/%s" % auto[0]["id"])
        code, obj, _, _ = call("GET", "/api/future?days=60")
        step("a calendar date the app made itself cannot be deleted",
             any(e.get("id") == auto[0]["id"] for e in (obj or {}).get("events", [])))

    # --- settings
    code, obj, text, _ = call("POST", "/api/settings", {"timezone": "America/Denver", "baseline_weeks": 6})
    step("POST /api/settings saves time zone and weeks", code == 200 and (obj or {}).get("timezone") == "America/Denver"
         and (obj or {}).get("baseline_weeks") == 6, text[:200])
    code, obj, _, _ = call("GET", "/api/status")
    step("GET /api/status shows the new settings", (obj or {}).get("timezone") == "America/Denver"
         and (obj or {}).get("baseline_weeks") == 6)
    code, obj, text, _ = call("POST", "/api/settings", {"timezone": "Mars/Olympus"})
    step("POST /api/settings refuses an unknown time zone", code == 400, code)
    call("POST", "/api/settings", {"timezone": "America/Chicago", "baseline_weeks": 8})
    code, obj, _, _ = call("GET", "/api/settings", headers={"X-WNA": "1"})
    step("GET /api/settings (PC page only)", code == 200 and (obj or {}).get("timezone") == "America/Chicago", code)

    # --- token
    code, obj, text, _ = call("POST", "/api/settings/token", {"token": "hello"})
    step("POST /api/settings/token refuses something that is not a token", code == 400 and (obj or {}).get("ok") is False, text[:200])
    code, obj, text, _ = call("POST", "/api/settings/token", {"token": "Bearer " + TOKEN})
    step("POST /api/settings/token saves the token and does not repeat it",
         code == 200 and (obj or {}).get("ok") is True and (obj or {}).get("token", {}).get("set") is True
         and TOKEN not in text, "HTTP %d" % code)
    token_file = Path(folder) / "whatnot-token.txt"
    step("the token file is in the test data folder", token_file.is_file())
    code, obj, _, _ = call("GET", "/api/status")
    step("GET /api/status says a token is set", (obj or {}).get("token") == {"set": True, "looks_valid": True}, (obj or {}).get("token"))
    for path in list(PAGES) + ["/api/export/shows.csv", "/api/export/orders.csv", "/api/settings"]:
        call("GET", path, headers={"X-WNA": "1"})            # answers made while the token is set, for the leak check
    code, obj, text, _ = call("DELETE", "/api/settings/token")
    step("DELETE /api/settings/token removes it", code == 200 and (obj or {}).get("token", {}).get("set") is False
         and not token_file.exists(), text[:200])

    # --- collect now: another run holds the lock, so nothing is fetched
    lock = Path(folder) / "collect.lock"
    lock.write_text("0 e2e-check\n", encoding="utf-8")
    try:
        code, obj, text, _ = call("POST", "/api/collect", {"backfill": False})
        step("POST /api/collect starts a collection", code == 202 and (obj or {}).get("ok") is True, text[:200])
        state = {}
        for _ in range(100):
            code, obj, _, _ = call("GET", "/api/collect")
            state = (obj or {}).get("collect", {})
            if state.get("running") is False and state.get("finished_at"):
                break
            time.sleep(0.1)
        results = state.get("results") or []
        step("GET /api/collect reports it: the other run's lock was respected, nothing was fetched",
             state.get("running") is False and state.get("ok") is False and len(results) == 1
             and "already running" in results[0].get("message", ""), state)
    finally:
        lock.unlink(missing_ok=True)
    code, obj, text, _ = call("POST", "/api/collect", {"stop": True})
    step("POST /api/collect {stop} answers", code == 200 and (obj or {}).get("ok") is True, text[:200])

    code, obj, _, _ = call("PUT", "/api/notes")
    step("PUT is not allowed", code == 405, code)
    code, obj, _, _ = call("GET", "/api/nothing-here")
    step("an unknown address answers 404", code == 404, code)


def check_database(folder):
    """After the imports: nothing in the database holds a buyer name or the token."""
    conn = sqlite3.connect(str(Path(folder) / "analytics.db"))
    try:
        cells = []
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            for row in conn.execute("SELECT * FROM %s" % name):
                cells.append(" ".join(str(v) for v in row))
        text = "\n".join(cells)
        ledger = conn.execute("SELECT COUNT(*) FROM ledger WHERE source='whatnot_csv'").fetchone()[0]
        trends = conn.execute("SELECT COUNT(*) FROM trends t JOIN imports i ON i.id=t.import_id "
                              "WHERE i.file_name LIKE '%old_weekly%'").fetchone()[0]
    finally:
        conn.close()
    step("the database holds the imported rows once (ledger %d, trends %d)" % (ledger, trends), ledger > 0 and trends > 0)
    step("the database holds no buyer name and no token",
         TOKEN not in text and not any(n in text for n in BUYER_NAMES))


def check_leaks():
    bad = []
    for what, text in SEEN:
        if TOKEN in text or "TestOnly9" in text:
            bad.append("token in " + what)
        for n in BUYER_NAMES:
            if n in text:
                bad.append("buyer name in " + what)
        for key in fakedata.BUYER_KEYS:
            if key in text:
                bad.append("buyer key in " + what)
        if "buyer_key" in text or "Buyer Name" in text:
            bad.append("buyer column in " + what)
    step("no answer (%d checked) holds the test token" % len(SEEN), not [b for b in bad if b.startswith("token")], bad[:5])
    step("no answer holds a buyer name, buyer key or buyer column", not [b for b in bad if b.startswith("buyer")], bad[:5])


def main():
    work = Path(tempfile.mkdtemp(prefix="wna-e2e-"))
    print("End-to-end check, temp folder %s, port %d" % (work, PORT), flush=True)
    try:
        try:
            call("GET", "/api/status")
            step("port %d is free before the check" % PORT, False, "something already answers there")
            return 1
        except OSError:
            pass
        for case in ("normal", "slow", "busy", "empty"):
            folder = work / case
            if case == "empty":
                conn, _ = fakedata.new_db(folder)
            else:
                conn, _ = fakedata.build(category=case, me={"normal": "usual", "slow": "below", "busy": "above"}[case],
                                         folder=folder)
            conn.close()
            proc, up = start_server(folder, work / (case + "-server.log"))
            step("%s: the real server starts on port %d (--data, --no-phone)" % (case, PORT), up)
            try:
                if up:
                    check_pages(case)
                    if case == "normal":
                        check_changes(folder)
            except Exception as e:                      # a broken step must not leave the server running
                step("%s: the check itself ran through" % case, False, "%s: %s" % (type(e).__name__, e))
            finally:
                stopped = stop_server(proc)
            step("%s: the server stops when asked and frees the port" % case, stopped)
            log_text = (work / (case + "-server.log")).read_text(encoding="utf-8", errors="replace")
            SEEN.append(("server log (%s)" % case, log_text))
            step("%s: the server log has no error" % case, "Traceback" not in log_text and "failed" not in log_text,
                 log_text[-400:])
            if case == "normal":
                check_database(folder)
        check_leaks()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    failed = [name for ok, name in RESULTS if not ok]
    print("\n%d steps: %d PASS, %d FAIL" % (len(RESULTS), len(RESULTS) - len(failed), len(failed)))
    for name in failed:
        print("  FAIL  " + name)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
