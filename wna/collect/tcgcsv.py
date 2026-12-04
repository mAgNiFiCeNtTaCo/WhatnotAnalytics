"""TCGplayer prices from TCGCSV (tcgcsv.com), a free daily copy. Sources `tcgcsv_daily` and `tcgcsv_archive`.

TCGCSV's rules (https://tcgcsv.com/docs and /faq, read 2026-12-03) and how each is kept here:
  - Custom User-Agent: every request goes through wna.fetch.Fetcher (its own User-Agent).
  - At least 100 ms between requests: MIN_INTERVAL (0.15 s).
  - Under 10,000 requests a day: one daily run stops at MAX_REQUESTS (about 400 are needed).
  - "Check last-updated.txt first": it is the first request of every daily run; when we already hold that
    build, nothing else is requested.
  - "Save the responses to disk, store the results in a DB": everything goes into tcg_groups, tcg_products and
    tcg_prices.
  - Price archives "do not change. Please do not download an archive again once you have it": an archive is
    downloaded at most once, ever (see backfill).

What is kept: every group (set) of Yu-Gi-Oh (2), Pokemon (3) and One Piece (68); products of the groups
published in the last 3 years plus the upcoming ones; a day's price for every sealed product and for single
cards worth $10 or more (chase cards). Money is whole cents; "no price" stays empty, never 0.

Archive layout (looked at on 2026-12-03, archive of 2026-11-25): a 7z file (PPMd) holding
`YYYY-MM-DD/<categoryId>/<groupId>/prices`, each the same JSON as the live prices address:
{"success": true, "errors": [], "results": [{"productId", "lowPrice", "midPrice", "highPrice", "marketPrice",
"directLowPrice", "subTypeName"}]}.
"""
import json
import lzma
import re
import shutil
import sqlite3
import struct
import time
import zlib
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from .. import db, paths
from ..fetch import FetchError, Fetcher
from ..timeutil import UTC, iso, now_utc

SOURCE_DAILY = "tcgcsv_daily"
SOURCE_ARCHIVE = "tcgcsv_archive"
CATEGORIES = {"yugioh": 2, "pokemon": 3, "onepiece": 68}
GAME_LABEL = {2: "Yu-Gi-Oh", 3: "Pokemon", 68: "One Piece"}
KINDS = ("box", "case", "pack", "bundle", "tin", "deck", "collection", "single", "other")

HOST = "tcgcsv.com"
BASE = "https://tcgcsv.com"
LAST_UPDATED_URL = BASE + "/last-updated.txt"
ARCHIVE_URL = BASE + "/archive/tcgplayer/prices-%s.ppmd.7z"
ARCHIVE_FIRST_DAY = "2024-02-08"

MIN_INTERVAL = 0.15              # seconds between requests (TCGCSV asks for 0.1)
MAX_REQUESTS = 2500              # one daily run never asks more than this
GROUPS_EVERY_DAYS = 7
PRODUCTS_EVERY_DAYS = 7
TRACK_YEARS = 3                  # products and prices for groups published in the last 3 years, plus upcoming
CHASE_MIN_CENTS = 1000           # single cards are stored only at $10 or more
MAX_FAILED_GROUPS = 5            # give up a daily run after this many groups failed
ARCHIVE_GAP_SECONDS = 2.0
ARCHIVE_MAX_BYTES = 60 * 1024 * 1024
ARCHIVE_ENTRY = re.compile(r"^(\d{4}-\d{2}-\d{2})/(\d{1,6})/(\d{1,9})/prices$")


ARCHIVE_ENTRY_MAX_BYTES = 20 * 1024 * 1024         # one unpacked price file (real ones are well under 1 MB)
ARCHIVE_UNPACKED_MAX_BYTES = 200 * 1024 * 1024     # everything one archive is allowed to unpack (real: ~18 MB)
THIN_AFTER_DAYS = 180            # daily prices older than this are thinned to one day a week
THIN_DAYS_PER_RUN = 14           # at most this many days are removed in one daily run (small batches)
ARCHIVE_WEEKDAY = 2              # Wednesday (Monday = 0): the day the backfill keeps, and the thinning too
# What a damaged archive raises besides py7zr's own ArchiveError family (checked with cut-off, garbled and
# not-7z files: all of those raise py7zr.exceptions.Bad7zFile).
_BAD_ARCHIVE_ERRORS = (lzma.LZMAError, zlib.error, EOFError, struct.error, UnicodeError)


class ShapeError(Exception):
    """An answer that is not laid out the way we expect. Nothing from it is stored."""


LOCAL_FAIL_RUNS = 3              # runs in a row one archive may fail for lack of memory before it is set aside


class LocalError(Exception):
    """This PC could not do the work (disk full, file locked, out of memory). Nothing is wrong with what
    TCGCSV sent, so nothing is thrown away: the run fails and the same file is tried again next time.
    disk is True for disk and file trouble (an OSError), which is retried for as long as it lasts."""
    def __init__(self, message, disk=False):
        super().__init__(message)
        self.disk = disk


def default_fetcher():
    return Fetcher(min_interval=MIN_INTERVAL, timeout=60, max_bytes=ARCHIVE_MAX_BYTES)


def _get(fetcher, url):
    return fetcher.get(url, allow_hosts={HOST})


# ---------------------------------------------------------------- small readers
def to_cents(value):
    """Dollars -> whole cents (half up). None for missing, zero, negative or not-a-number."""
    if value is None or isinstance(value, bool):
        return None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not d.is_finite() or d <= 0 or d > 100_000_000:
        return None
    return int((d * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def parse_stamp(text):
    """'2026-12-03T20:06:15+0000' -> aware UTC datetime, or None."""
    t = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", str(text or "").strip())
    if not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", t):
        return None
    try:
        dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).replace(microsecond=0)


def _results(body, what):
    """The 'results' list of a TCGCSV JSON answer, or ShapeError."""
    try:
        data = json.loads(body.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise ShapeError("the %s list from TCGCSV was not readable" % what) from None
    if not isinstance(data, dict) or not isinstance(data.get("results"), list) or data.get("success") is False:
        raise ShapeError("the %s list from TCGCSV has a new layout" % what)
    return data["results"]


def _ext(product):
    out = {}
    ext = product.get("extendedData")
    for e in ext if isinstance(ext, list) else []:
        if isinstance(e, dict) and e.get("name"):
            out[str(e["name"])] = e.get("value")
    return out


# Accessories whose names hold "case" or "box" but that are not sealed card product.
_ACCESSORY_WORDS = (" card case ", " deck case ", " storage box ", " card box ", " storage case ",
                    " carrying case ", " dice case ", " coin case ")
# Sealed products whose names contain an accessory word (a case of battle decks, a retail box of packs).
_SEALED_DESPITE = (" battle deck case ", " field center card box ")


def classify(name, ext=None):
    """(kind, is_sealed, rarity) for one TCGplayer product.
    A product with a card number is a single card. One without a number but with a rarity is an odd single
    (a code card): 'other', not sealed. Everything else is a sealed product, sorted by its name."""
    ext = ext or {}
    rarity = str(ext.get("Rarity") or "").strip()[:80] or None
    if str(ext.get("Number") or "").strip():
        return "single", 0, rarity
    n = " " + re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()) + " "
    if rarity or " code card " in n:
        return "other", 0, rarity
    if any(w in n for w in _ACCESSORY_WORDS) and not any(w in n for w in _SEALED_DESPITE):
        kind = "other"                      # a card case or storage box is not a case or box of cards
    elif " case " in n or " display " in n:
        kind = "case"
    elif " tin " in n or " tins " in n:
        kind = "tin"
    elif " deck box " in n or " tuck box " in n or " mini box " in n or " sleeves " in n or " playmat " in n \
            or " binder " in n or " portfolio " in n:
        kind = "other"
    elif " bundle " in n or " elite trainer box " in n or " build battle " in n or " set of " in n:
        kind = "bundle"
    elif " blister " in n:
        kind = "pack"
    elif " collection " in n or " box set " in n or " gift set " in n:
        kind = "collection"
    elif " deck " in n or " decks " in n or " deck set " in n:
        kind = "deck"
    elif " box " in n:
        kind = "box"
    elif " pack " in n or " packs " in n or " blister " in n or " booster " in n:
        kind = "pack"
    else:
        kind = "other"
    return kind, 1, None


def parse_groups(results, category_id):
    """Checked rows for tcg_groups. ShapeError when the list is empty or most rows are unreadable."""
    rows = []
    for g in results:
        if not isinstance(g, dict):
            continue
        try:
            gid = int(g["groupId"])
        except (KeyError, TypeError, ValueError):
            continue
        if isinstance(g["groupId"], bool) or gid <= 0:
            continue
        cat = g.get("categoryId", category_id)
        if cat != category_id:
            continue
        pub = str(g.get("publishedOn") or "")[:10]
        try:
            pub = date.fromisoformat(pub).isoformat()
        except ValueError:
            pub = None
        rows.append({"group_id": gid, "category_id": category_id, "name": str(g.get("name") or "").strip()[:200] or None,
                     "abbreviation": str(g.get("abbreviation") or "").strip()[:40] or None, "published_on": pub})
    if not results:
        raise ShapeError("TCGCSV sent an empty list of %s sets" % GAME_LABEL.get(category_id, category_id))
    if len(rows) * 2 < len(results):
        raise ShapeError("the %s set list from TCGCSV has a new layout" % GAME_LABEL.get(category_id, category_id))
    return rows


def parse_products(results, category_id, group_id):
    """Checked rows for tcg_products. An empty list is fine (a set announced without products yet)."""
    rows = []
    for p in results:
        if not isinstance(p, dict):
            continue
        try:
            pid = int(p["productId"])
        except (KeyError, TypeError, ValueError):
            continue
        name = str(p.get("name") or "").strip()[:200]
        if isinstance(p["productId"], bool) or pid <= 0 or not name:
            continue
        kind, sealed, rarity = classify(name, _ext(p))
        rows.append({"product_id": pid, "category_id": category_id, "group_id": group_id, "name": name,
                     "kind": kind, "is_sealed": sealed, "rarity": rarity})
    if results and len(rows) * 2 < len(results):
        raise ShapeError("a product list from TCGCSV has a new layout")
    return rows


def parse_prices(results):
    """Checked price rows: (product_id, sub_type, market_cents, low_cents, mid_cents). Rows without any price
    are dropped. ShapeError when most rows are unreadable."""
    rows, bad = [], 0
    for r in results:
        if not isinstance(r, dict) or "productId" not in r or isinstance(r.get("productId"), bool):
            bad += 1
            continue
        try:
            pid = int(r["productId"])
        except (TypeError, ValueError):
            bad += 1
            continue
        if not any(k in r for k in ("marketPrice", "lowPrice", "midPrice")):
            bad += 1
            continue
        market, low, mid = to_cents(r.get("marketPrice")), to_cents(r.get("lowPrice")), to_cents(r.get("midPrice"))
        if market is None and low is None and mid is None:
            continue
        rows.append((pid, str(r.get("subTypeName") or "")[:40], market, low, mid))
    if results and bad * 2 > len(results):
        raise ShapeError("a price list from TCGCSV has a new layout")
    return rows


# ---------------------------------------------------------------- database writes
def _meta_json(conn, key, default):
    raw = db.get_meta(conn, key)
    if not raw:
        return default
    try:
        value = json.loads(raw)
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def _save_groups(conn, rows, stamp):
    with conn:
        for g in rows:
            conn.execute(
                "INSERT INTO tcg_groups(group_id,category_id,name,abbreviation,published_on,fetched_at) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(group_id) DO UPDATE SET category_id=excluded.category_id, "
                "name=excluded.name, abbreviation=excluded.abbreviation, published_on=excluded.published_on, "
                "fetched_at=excluded.fetched_at",
                (g["group_id"], g["category_id"], g["name"], g["abbreviation"], g["published_on"], stamp))
    return len(rows)


def _save_products(conn, rows, stamp):
    with conn:
        for p in rows:
            conn.execute(
                "INSERT INTO tcg_products(product_id,category_id,group_id,name,kind,is_sealed,rarity,fetched_at) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(product_id) DO UPDATE SET category_id=excluded.category_id, "
                "group_id=excluded.group_id, name=excluded.name, kind=excluded.kind, is_sealed=excluded.is_sealed, "
                "rarity=excluded.rarity, fetched_at=excluded.fetched_at",
                (p["product_id"], p["category_id"], p["group_id"], p["name"], p["kind"], p["is_sealed"],
                 p["rarity"], stamp))
    return len(rows)


def _keep(price_row, sealed_by_id):
    """Store this price? Sealed products always; single cards at $10 or more; unknown products never."""
    sealed = sealed_by_id.get(price_row[0])
    if sealed is None:
        return False
    return bool(sealed) or (price_row[2] is not None and price_row[2] >= CHASE_MIN_CENTS)


def _save_prices(conn, rows, day, source):
    """Upsert price rows for one day. A daily row is never overwritten by an archive row. The caller owns the
    transaction. Returns the number of rows written."""
    guard = "" if source == SOURCE_DAILY else " WHERE tcg_prices.source='%s'" % SOURCE_ARCHIVE
    n = 0
    for pid, sub, market, low, mid in rows:
        cur = conn.execute(
            "INSERT INTO tcg_prices(product_id,sub_type,day,market_cents,low_cents,mid_cents,source) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(product_id,sub_type,day) DO UPDATE SET "
            "market_cents=excluded.market_cents, low_cents=excluded.low_cents, mid_cents=excluded.mid_cents, "
            "source=excluded.source" + guard, (pid, sub, day, market, low, mid, source))
        n += cur.rowcount if cur.rowcount > 0 else 0
    return n


def _sealed_map(conn, group_id=None):
    if group_id is None:
        marks = ",".join("?" * len(CATEGORIES))
        rows = conn.execute("SELECT product_id, is_sealed FROM tcg_products WHERE category_id IN (%s)" % marks,
                            tuple(CATEGORIES.values()))
    else:
        rows = conn.execute("SELECT product_id, is_sealed FROM tcg_products WHERE group_id=?", (group_id,))
    return {r[0]: r[1] for r in rows}


def tracked_groups(conn, today):
    """Groups whose products and prices we follow: published in the last TRACK_YEARS years, or upcoming."""
    try:
        cutoff = today.replace(year=today.year - TRACK_YEARS)
    except ValueError:                       # Feb 29
        cutoff = today.replace(year=today.year - TRACK_YEARS, day=28)
    marks = ",".join("?" * len(CATEGORIES))
    return conn.execute(
        "SELECT group_id, category_id, name, published_on FROM tcg_groups WHERE category_id IN (%s) AND "
        "published_on IS NOT NULL AND published_on>=? ORDER BY category_id, published_on DESC, group_id" % marks,
        (*CATEGORIES.values(), cutoff.isoformat())).fetchall()


# ---------------------------------------------------------------- daily sync
def sync(conn, fetcher=None, now=None, force=False, **opts) -> dict:
    """The daily run: skip when TCGCSV has nothing newer; else refresh group lists (weekly), product lists
    (weekly, or when a group is new) and today's prices for the tracked groups. Resumable: a run that stops
    half way continues with the groups it did not reach."""
    run_id = db.start_run(conn, SOURCE_DAILY)
    fetcher = fetcher or default_fetcher()
    now = now or now_utc()
    stamp_now = iso(now)
    first_request = fetcher.requests_made
    state = {"rows": 0, "groups": 0, "products": 0, "prices": 0}

    def detail(extra=None):
        d = dict(state, requests=fetcher.requests_made - first_request)
        d.update(extra or {})
        return d

    def fail(message, extra=None):
        d = detail(extra)
        db.finish_run(conn, run_id, False, rows=state["rows"], error=message, detail=d)
        return {"ok": False, "rows": state["rows"], "message": message, **d}

    def done(message, extra=None):
        d = detail(extra)
        db.finish_run(conn, run_id, True, rows=state["rows"], detail=d)
        return {"ok": True, "rows": state["rows"], "message": message, **d}

    def budget():
        if fetcher.requests_made - first_request >= MAX_REQUESTS:
            raise FetchError("this run's limit of %d requests to TCGCSV is used up" % MAX_REQUESTS, kind="refused")

    # 1. is there anything new?
    try:
        stamp = parse_stamp(_get(fetcher, LAST_UPDATED_URL).text())
    except FetchError as e:
        return fail("Could not get new card prices: %s. The prices already saved are kept." % e)
    if stamp is None or stamp > now + timedelta(days=2) or stamp.year < 2024:
        return fail("Could not get new card prices: TCGCSV's date stamp was not readable. The prices already "
                    "saved are kept.")
    build = iso(stamp)
    day = stamp.date().isoformat()
    if not force and db.get_meta(conn, "tcgcsv_daily.build") == build:
        age = (now.date() - stamp.date()).days
        if age > db.TCG_PRICE_MAX_AGE_DAYS:
            # TCGCSV answered, so the run is ok, but its prices are old: say so. The status page marks the
            # source stale from the newest saved price day (db.source_status).
            message = ("TCGCSV has not put out new card prices since %s (%d days ago). The saved prices are "
                       "that old." % (day, age))
        else:
            message = "No new card prices yet: TCGCSV's newest prices (%s) are already saved." % day
        return done(message, {"day": day, "skipped": True, "price_age_days": age, **_thin(conn, now)})

    today = now.date()
    problems = []

    # 2. group lists, weekly
    groups_at = _meta_json(conn, "tcgcsv_daily.groups_at", {})
    for game, cat in CATEGORIES.items():
        last = groups_at.get(str(cat))
        if last and not force and (today - date.fromisoformat(last)).days < GROUPS_EVERY_DAYS:
            continue
        try:
            budget()
            rows = parse_groups(_results(_get(fetcher, "%s/tcgplayer/%d/groups" % (BASE, cat)).body, "set"), cat)
        except (FetchError, ShapeError) as e:
            problems.append("%s sets: %s" % (GAME_LABEL[cat], e))
            continue
        state["groups"] += _save_groups(conn, rows, stamp_now)
        state["rows"] += len(rows)
        groups_at[str(cat)] = today.isoformat()
        db.set_meta(conn, "tcgcsv_daily.groups_at", json.dumps(groups_at))

    groups = tracked_groups(conn, today)
    if not groups:
        return fail("Could not get new card prices: %s. The prices already saved are kept."
                    % ("; ".join(problems) or "no card sets are known yet"))

    # 3. products (weekly, or new group) and prices (daily) per group
    progress = _meta_json(conn, "tcgcsv_daily.progress", {})
    if progress.get("build") != build:
        progress = {"build": build, "done": []}
    done_ids = set(progress.get("done") or [])
    products_at = _meta_json(conn, "tcgcsv_daily.products_at", {})
    failed, no_file, aborted = 0, 0, None
    saved = {"done": len(done_ids), "products": json.dumps(products_at, sort_keys=True)}

    def save_progress(force=False):
        """Write the progress note when it changed (both parts in one transaction)."""
        products_text = json.dumps(products_at, sort_keys=True)
        if not force and saved["done"] == len(done_ids) and saved["products"] == products_text:
            return
        progress["done"] = sorted(done_ids)
        with conn:
            for key, value in (("tcgcsv_daily.progress", json.dumps(progress)),
                               ("tcgcsv_daily.products_at", products_text)):
                conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET "
                             "value=excluded.value", (key, value))
        saved["done"], saved["products"] = len(done_ids), products_text

    def fetch_products(g):
        budget()
        rows = parse_products(_results(_get(fetcher, "%s/tcgplayer/%d/%d/products" % (
            BASE, g["category_id"], g["group_id"])).body, "product"), g["category_id"], g["group_id"])
        state["products"] += _save_products(conn, rows, stamp_now)
        state["rows"] += len(rows)
        products_at[str(g["group_id"])] = today.isoformat()

    for g in groups:
        gid = g["group_id"]
        if gid in done_ids:
            continue
        label = "%s set %s" % (GAME_LABEL[g["category_id"]], g["name"] or gid)
        try:
            last = products_at.get(str(gid))
            age = (today - date.fromisoformat(last)).days if last else None
            near = abs((date.fromisoformat(g["published_on"]) - today).days) <= 90
            fetched_products = False
            if force or age is None or age >= PRODUCTS_EVERY_DAYS or (near and age >= 1):
                try:
                    fetch_products(g)
                    fetched_products = True
                except FetchError as e:
                    if e.status not in (403, 404):
                        raise
                    # no product file yet (a set that was only just announced)
            budget()
            try:
                price_rows = parse_prices(_results(_get(fetcher, "%s/tcgplayer/%d/%d/prices" % (
                    BASE, g["category_id"], gid)).body, "price"))
            except FetchError as e:
                if e.status not in (403, 404):
                    raise
                no_file += 1
                price_rows = None
            if price_rows:
                sealed = _sealed_map(conn, gid)
                if not fetched_products and any(r[0] not in sealed for r in price_rows):
                    try:                                     # a product we have never seen: refresh the list once
                        fetch_products(g)
                        sealed = _sealed_map(conn, gid)
                    except FetchError as e:
                        if e.status not in (403, 404):
                            raise
                keep = [r for r in price_rows if _keep(r, sealed)]
                with conn:
                    n = _save_prices(conn, keep, day, SOURCE_DAILY)
                state["prices"] += n
                state["rows"] += n
            if price_rows is not None:
                done_ids.add(gid)
        except ShapeError as e:
            failed += 1
            problems.append("%s: %s" % (label, e))
        except FetchError as e:
            failed += 1
            problems.append("%s: %s" % (label, e))
            if e.status == 429:
                aborted = "TCGCSV asked us to slow down, so this run stopped early"
            elif e.kind == "refused":
                aborted = "%s, so this run stopped early" % e
        if aborted is None and failed >= MAX_FAILED_GROUPS:
            aborted = "too many sets failed, so this run stopped early"
        save_progress()             # after every set: a run that is killed loses one set at most
        if aborted:
            break
    save_progress(force=True)

    left = [g for g in groups if g["group_id"] not in done_ids]
    extra = {"day": day, "groups_tracked": len(groups), "groups_left": len(left), "no_price_file": no_file,
             "problems": problems[:10]}
    blocked = no_file >= 10 and no_file * 2 > len(groups)
    if aborted or failed or blocked or (problems and not state["prices"]):
        why = aborted or (problems[0] if problems else "TCGCSV refused most price lists")
        return fail("Card prices for %s were only partly saved (%d of %d sets): %s. The next run continues where "
                    "this one stopped." % (day, len(groups) - len(left), len(groups), why), extra)
    # sets without a price file yet (upcoming) are tried again with the next build
    db.set_meta(conn, "tcgcsv_daily.build", build)
    db.set_meta(conn, "tcgcsv_daily.day", day)
    message = "Card prices for %s saved: %d prices from %d sets (Yu-Gi-Oh, Pokemon, One Piece)." % (
        day, state["prices"], len(groups) - len(left))
    if problems:
        message += " One set list could not be refreshed and will be tried again."
    extra.update(_thin(conn, now))
    return done(message, extra)


# ---------------------------------------------------------------- keeping the database bounded
def thin_old_prices(conn, now=None, keep_days=THIN_AFTER_DAYS, weekday=ARCHIVE_WEEKDAY,
                    max_days=THIN_DAYS_PER_RUN) -> dict:
    """Daily price rows older than `keep_days` are thinned to one day a week: the weekday the archive backfill
    keeps (Wednesday), or, in a week that has no prices for that day, the day nearest to it. Rows from the
    archive are never removed. Works week by week (Monday to Sunday), oldest first, one small transaction per
    day removed and at most `max_days` days per call; where it got to is kept in meta, so the next daily run
    continues. Without this the daily rows alone would pass the 300 MB aim in about 15 months.
    Returns {"thinned_days": days removed, "thinned_rows": rows removed}."""
    now = now or now_utc()
    cutoff = now.astimezone(UTC).date() - timedelta(days=int(keep_days))
    after = db.get_meta(conn, "tcgcsv_daily.thinned_through") or ""
    days_gone = rows_gone = 0
    while days_gone < max_days:
        first = conn.execute("SELECT MIN(day) FROM tcg_prices WHERE day>?", (after,)).fetchone()[0]
        if not first:
            break
        try:
            d = date.fromisoformat(first)
        except ValueError:
            after = first                       # not a date: left alone
            continue
        monday = d - timedelta(days=d.weekday())
        sunday = monday + timedelta(days=6)
        if sunday >= cutoff:
            break                               # this week is not wholly older than the limit yet
        days = sorted(r[0] for r in conn.execute("SELECT DISTINCT day FROM tcg_prices WHERE day BETWEEN ? AND ?",
                                                 (monday.isoformat(), sunday.isoformat())))
        keep = min(days, key=lambda x: (abs(date.fromisoformat(x).weekday() - int(weekday)), x))
        week_done = True
        for x in days:
            if x == keep:
                continue
            if days_gone >= max_days:
                week_done = False
                break
            with conn:
                n = conn.execute("DELETE FROM tcg_prices WHERE day=? AND source=?", (x, SOURCE_DAILY)).rowcount
            if n > 0:
                days_gone += 1
                rows_gone += n
        if not week_done:
            break
        after = sunday.isoformat()
        db.set_meta(conn, "tcgcsv_daily.thinned_through", after)
    return {"thinned_days": days_gone, "thinned_rows": rows_gone}


def _thin(conn, now):
    """thin_old_prices for the daily run: a database hiccup here never fails the price run."""
    try:
        return thin_old_prices(conn, now)
    except sqlite3.Error:
        conn.rollback()
        return {"thinned_days": 0, "thinned_rows": 0}


# ---------------------------------------------------------------- weekly archive backfill
def archive_days(weekday=2, start=ARCHIVE_FIRST_DAY, now=None):
    """Every wanted archive day (default: Wednesdays) from `start` up to two days before now, oldest first."""
    now = now or now_utc()
    first = max(date.fromisoformat(start), date.fromisoformat(ARCHIVE_FIRST_DAY))
    last = now.astimezone(UTC).date() - timedelta(days=2)
    d = first + timedelta(days=(int(weekday) - first.weekday()) % 7)
    out = []
    while d <= last:
        out.append(d.isoformat())
        d += timedelta(days=7)
    return out


def _day_list(conn, name):
    return set(_meta_json(conn, "tcgcsv_archive." + name, []))


def _add_day(conn, name, day):
    days = _day_list(conn, name)
    days.add(day)
    db.set_meta(conn, "tcgcsv_archive." + name, json.dumps(sorted(days)))


def backfill_status(conn, weekday=2, start=ARCHIVE_FIRST_DAY, now=None) -> dict:
    """Progress of the price-history backfill, for the status page."""
    wanted = archive_days(weekday, start, now)
    done, missing, bad = _day_list(conn, "done_days"), _day_list(conn, "missing_days"), _day_list(conn, "bad_days")
    settled = done | missing | bad
    left = [d for d in wanted if d not in settled]
    return {"total": len(wanted), "done": len([d for d in wanted if d in done]),
            "missing": len([d for d in wanted if d in missing]), "bad": len([d for d in wanted if d in bad]),
            "remaining": len(left), "complete": not left,
            "oldest_done": min(done) if done else None, "newest_done": max(done) if done else None}


def read_archive(archive_path, day, work_dir):
    """Extract only the three categories' price files of one archive and return {(category, group): results}.
    Raises ShapeError when the archive cannot be read or holds nothing we know."""
    import py7zr                                    # ImportError is handled by backfill()
    work_dir = Path(work_dir)
    cats = {str(c) for c in CATEGORIES.values()}
    try:
        with py7zr.SevenZipFile(archive_path, "r") as z:
            wanted, total = [], 0
            for info in z.list():
                name = info.filename
                m = ARCHIVE_ENTRY.match(name.replace("\\", "/"))
                if not (m and m.group(1) == day and m.group(2) in cats) or info.is_directory:
                    continue
                # The size the archive itself lists, checked BEFORE anything is unpacked: a small download
                # must not be able to fill the disk or the memory.
                size = info.uncompressed
                if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                    raise ShapeError("the archive of %s does not say how big its files are" % day)
                if size > ARCHIVE_ENTRY_MAX_BYTES:
                    raise ShapeError("the archive of %s holds a price file of %d MB, far bigger than a real one, "
                                     "so it was not unpacked" % (day, size // (1024 * 1024)))
                total += size
                if total > ARCHIVE_UNPACKED_MAX_BYTES:
                    raise ShapeError("the archive of %s would unpack to more than %d MB, far more than a real "
                                     "one, so it was not unpacked" % (day, ARCHIVE_UNPACKED_MAX_BYTES // (1024 * 1024)))
                wanted.append(name)
            if not wanted:
                raise ShapeError("the archive of %s holds no price files in the layout we know" % day)
            if work_dir.exists():
                shutil.rmtree(work_dir, ignore_errors=True)
            work_dir.mkdir(parents=True)
            z.extract(path=work_dir, targets=wanted)
    except ShapeError:
        raise
    except _BAD_ARCHIVE_ERRORS + (py7zr.exceptions.ArchiveError,) as e:
        # the archive itself is damaged or not a 7z file: this day can never be read
        raise ShapeError("the archive of %s could not be opened (%s)" % (day, type(e).__name__)) from None
    except Exception as e:
        # Anything else (disk full, file locked by another program, out of memory ...) is this PC's trouble,
        # not the archive's: keep the file and say so; the day is tried again.
        raise LocalError("this PC could not unpack the archive of %s (%s)" % (day, type(e).__name__),
                         disk=isinstance(e, OSError)) from None
    out, bad = {}, 0
    root = work_dir.resolve()
    for name in wanted:
        m = ARCHIVE_ENTRY.match(name.replace("\\", "/"))
        p = (work_dir / name).resolve()
        if root not in p.parents or not p.is_file():
            bad += 1
            continue
        try:
            body = p.read_bytes()
        except (OSError, MemoryError) as e:
            raise LocalError("this PC could not read the unpacked archive of %s (%s)" % (day, type(e).__name__),
                             disk=isinstance(e, OSError)) from None
        try:
            out[(int(m.group(2)), int(m.group(3)))] = parse_prices(_results(body, "price"))
        except ShapeError:
            bad += 1
        except MemoryError:
            raise LocalError("this PC ran out of memory reading the archive of %s" % day) from None
    if not out or bad * 2 > len(wanted):
        raise ShapeError("the price files in the archive of %s have a new layout" % day)
    return out


def backfill(conn, fetcher=None, weekday=2, start=ARCHIVE_FIRST_DAY, max_archives=None, stop=None,
             now=None, max_seconds=None, sleep=None, **opts) -> dict:
    """One archive per week since `start`, newest first, each downloaded ONCE. Resumable and stoppable.
    Extra options beyond the contract: now (tests), max_seconds (time budget), sleep (tests)."""
    now = now or now_utc()
    wanted = archive_days(weekday, start, now)
    settled = _day_list(conn, "done_days") | _day_list(conn, "missing_days") | _day_list(conn, "bad_days")
    todo = [d for d in reversed(wanted) if d not in settled]
    if not todo:
        return {"ok": True, "rows": 0, "archives": 0, "remaining": 0, "complete": True,
                "message": "Price history is complete: nothing left to download."}

    run_id = db.start_run(conn, SOURCE_ARCHIVE)
    state = {"rows": 0, "archives": 0, "downloads": 0}

    def finish(ok, message, problems=()):
        left = backfill_status(conn, weekday, start, now)["remaining"]
        d = dict(state, remaining=left, complete=left == 0, problems=list(problems)[:10])
        db.finish_run(conn, run_id, ok, rows=state["rows"], error=None if ok else message, detail=d)
        return {"ok": ok, "message": message, **d}

    try:
        import py7zr  # noqa: F401
    except ImportError:
        return finish(False, "Price history needs the py7zr add-on, which is not installed on this PC.")
    sealed = _sealed_map(conn)
    if not sealed:
        return finish(False, "Price history waits for the first daily price update (no products are known yet).")

    fetcher = fetcher or default_fetcher()
    raw = paths.raw_dir("tcgcsv")
    wait = sleep or (stop.wait if stop is not None else time.sleep)
    started = time.monotonic()
    last_download = None
    problems = []
    stopped = None

    for day in todo:
        if stop is not None and stop.is_set():
            stopped = "stopped on request"
            break
        if max_archives is not None and state["archives"] >= max_archives:
            stopped = "this run's share is done"
            break
        if max_seconds is not None and time.monotonic() - started >= max_seconds:
            stopped = "this run's time is up"
            break
        archive = raw / ("prices-%s.ppmd.7z" % day)
        if not archive.exists():                    # a file left by an interrupted run is used, never fetched again
            if last_download is not None:
                gap = ARCHIVE_GAP_SECONDS - (time.monotonic() - last_download)
                if gap > 0:
                    wait(gap)
                    if stop is not None and stop.is_set():
                        stopped = "stopped on request"
                        break
            try:
                state["downloads"] += 1
                last_download = time.monotonic()
                body = _get(fetcher, ARCHIVE_URL % day).body
            except FetchError as e:
                last_download = time.monotonic()
                if e.status == 404:
                    _add_day(conn, "missing_days", day)     # TCGCSV has no archive for that day: never asked again
                    problems.append("no archive exists for %s" % day)
                    continue
                return finish(False, "Price history stopped at %s: %s. It continues with the next run." % (day, e),
                              problems)
            part = archive.with_name(archive.name + ".part")
            try:
                part.write_bytes(body)
                part.replace(archive)
            except OSError as e:
                part.unlink(missing_ok=True)
                return finish(False, "Price history stopped at %s: the downloaded archive could not be saved on "
                                     "this PC (%s; is the disk full?). It continues with the next run."
                              % (day, type(e).__name__), problems)
        work = raw / ("x-" + day)
        try:
            files = read_archive(archive, day, work)
        except LocalError as e:
            # Not the archive's fault: keep the file (it is never downloaded twice) and fail this run, so the
            # week is not written off and the status page shows that something is wrong.
            shutil.rmtree(work, ignore_errors=True)
            fails = _meta_json(conn, "tcgcsv_archive.local_fails", {})
            fails[day] = int(fails.get(day) or 0) + 1
            if not e.disk and fails[day] >= LOCAL_FAIL_RUNS:
                # Seen with a real test file: ONE damaged byte in an archive makes the unpacker ask for a huge
                # amount of memory (MemoryError), on every run. So a day that fails this way on three runs is
                # set aside like any other damaged archive, or the history would stop there for ever.
                # Disk and file trouble (OSError) never ends up here: that is always tried again.
                fails.pop(day, None)
                db.set_meta(conn, "tcgcsv_archive.local_fails", json.dumps(fails))
                _add_day(conn, "bad_days", day)
                problems.append("%s, on %d runs in a row" % (e, LOCAL_FAIL_RUNS))
                archive.unlink(missing_ok=True)
                continue
            db.set_meta(conn, "tcgcsv_archive.local_fails", json.dumps(fails))
            return finish(False, "Price history stopped at %s: %s. The downloaded file is kept and is tried "
                                 "again with the next run (check that the disk is not full)." % (day, e), problems)
        except ShapeError as e:
            # A damaged or changed archive is set aside for good (never downloaded a second time).
            _add_day(conn, "bad_days", day)
            problems.append(str(e))
            archive.unlink(missing_ok=True)
            shutil.rmtree(work, ignore_errors=True)
            continue
        with conn:
            n = 0
            for rows in files.values():
                n += _save_prices(conn, [r for r in rows if _keep(r, sealed)], day, SOURCE_ARCHIVE)
        shutil.rmtree(work, ignore_errors=True)
        _add_day(conn, "done_days", day)
        fails = _meta_json(conn, "tcgcsv_archive.local_fails", {})
        if fails.pop(day, None) is not None:
            db.set_meta(conn, "tcgcsv_archive.local_fails", json.dumps(fails))
        archive.unlink(missing_ok=True)
        state["rows"] += n
        state["archives"] += 1

    left = backfill_status(conn, weekday, start, now)["remaining"]
    if left == 0:
        message = "Price history is complete: %d weekly archives read in this run." % state["archives"]
    else:
        message = "Price history: %d weekly archives read in this run, %d still to go (%s)." % (
            state["archives"], left, stopped or "more next run")
    if problems:
        message += " %d could not be used." % len(problems)
    return finish(True, message, problems)
