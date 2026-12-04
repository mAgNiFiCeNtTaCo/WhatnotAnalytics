"""Whatnot Seller API collector (source name: whatnot_api). The owner's own shows, show numbers and orders.

Safety rules kept here (ideas copied from Whatnot_Borders alerts.py, code only):
- The token lives in paths.token_path(). This is the ONLY module that reads or writes it. It is never printed,
  logged, put in an error message or returned; it is sent as a Bearer header to https://api.whatnot.com only.
- No redirects are followed (a redirect would carry the token's header somewhere else).
- At most 2 requests a second (Whatnot allows 10), Retry-After honoured by the shared Fetcher.
- Buyer names are never stored: only a salted hash of the buyer id, to count repeat buyers.
- An answer that is not in the expected form is rejected; rows are only built from answers that passed.

Field names checked against https://developers.whatnot.com on 2026-12-03 (docs only; the API itself was not
called): lists answer {"data": [...], "next_cursor": str|null}; money is {"amount": "42.00", "currency": "USD"};
times are ISO with Z; errors are problem+json with "type" (missing-scope adds "required_scopes").
"""
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .. import db, paths
from ..fetch import FetchError, Fetcher
from ..timeutil import iso, now_utc, parse_iso

SOURCE = "whatnot_api"
API_HOST = "api.whatnot.com"
API = "https://" + API_HOST + "/seller-api/rest/v2"
TOKEN_RE = re.compile(r"^wn_[A-Za-z0-9_-]{10,400}$")
TOKEN_MAX_BYTES = 1024
MIN_GAP = 0.5                      # seconds between requests: 2 a second at most
PAGE = 50                          # biggest page Whatnot allows

PAID = ("pending_fulfillment", "completed", "shipped", "delivered", "fulfilled", "partially_fulfilled")
DROPPED = ("cancelled", "failed")
SHOW_STATUSES = ("ended", "stopped", "cancelled", "live", "scheduled")
ANALYTICS_FINAL = ("GENERATED", "WILL_NOT_BE_CALCULATED")
ANALYTICS_RETRY_DAYS = 7
RECHECK_DAYS = 14                  # a normal run re-reads this many days of orders (late cancellations)
MAX_PAGES = 2000

NEEDED_SCOPES = "read:shows, read:reports and read:orders"
NO_TOKEN_MSG = "No Whatnot token yet: add one in Settings."
BAD_TOKEN_FILE_MSG = "The saved Whatnot token does not look right: paste it again in Settings."
SHAPE_MSG = "Whatnot's answer was not in the form this app expects, so nothing from it was saved."

K_NO_TOKEN = SOURCE + ".no_token_run_at"
K_CURSOR = SOURCE + ".orders_cursor"
K_BACKFILL_DONE = SOURCE + ".orders_backfill_done"
K_RECENT = SOURCE + ".orders_recent_walk"   # an unfinished newest-first walk: JSON {"cursor", "started"}
K_CLEAN = SOURCE + ".orders_clean_at"       # when the last walk that finished began: all older orders are saved
K_ITEMS_TODO = SOURCE + ".items_todo."      # one meta row per order whose items are still to fetch
K_SALT = "buyer_salt"


# ---------------------------------------------------------------- the token
def _read_token_file():
    """(exists and not empty, token or ''). Reads at most 1,024 bytes."""
    try:
        with open(paths.token_path(), "rb") as f:
            raw = f.read(TOKEN_MAX_BYTES)
    except OSError:
        return False, ""
    text = raw.decode("utf-8", "replace").strip()
    return bool(text), (text if TOKEN_RE.match(text) else "")


def _load_token() -> str:
    return _read_token_file()[1]


def token_status() -> dict:
    """{"set": a token file exists, "looks_valid": it has the shape of a Whatnot token}. Never the token."""
    present, token = _read_token_file()
    return {"set": present, "looks_valid": bool(token)}


def set_token(text):
    """Save the owner's token. Returns (ok, plain message). The message never repeats the token."""
    if not isinstance(text, str):
        return False, "Paste the token as text."
    token = text.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not TOKEN_RE.match(token):
        return False, ("That doesn't look like a Whatnot token (it starts with wn_). "
                       "Copy it again from Seller Hub > Seller API.")
    path = paths.token_path()
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(token.encode("ascii"))
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False, f"The token could not be saved on this PC ({type(e).__name__})."
    return True, "Token saved. The next collection will use it."


def clear_token():
    try:
        os.remove(paths.token_path())
    except OSError:
        pass


# ---------------------------------------------------------------- talking to the API
class ApiError(Exception):
    """An expected failure, with a plain-words message. kind: auth, scope, forbidden, rate, network, server,
    not_found, shape, cursor, http."""
    def __init__(self, message, status=None, kind="http", scopes=(), retry_after=None):
        super().__init__(message)
        self.status = status
        self.kind = kind
        self.scopes = tuple(scopes)
        self.retry_after = retry_after

    @property
    def fatal(self):
        """True when asking again right now cannot work (bad token, no internet, told to slow down)."""
        return self.kind in ("auth", "network", "rate", "server")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect from the API is an error: urllib would copy the token's header to wherever it points."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _default_fetcher(retries=3, timeout=20):
    return Fetcher(min_interval=MIN_GAP, timeout=timeout, max_bytes=8 * 1024 * 1024, retries=retries,
                   max_wait=60, opener=urllib.request.build_opener(_NoRedirect()))


def _translate(e: FetchError) -> ApiError:
    info = {}
    try:
        parsed = json.loads((e.body or b"").decode("utf-8", "replace"))
        if isinstance(parsed, dict):
            info = parsed
    except ValueError:
        pass
    typ = str(info.get("type") or "").rstrip("/").rsplit("/", 1)[-1]
    status = e.status
    if e.kind == "network":
        return ApiError("Could not reach Whatnot (no internet, or Whatnot is down). "
                        "What was saved before is kept.", kind="network")
    if e.kind == "bad_json":
        return ApiError(SHAPE_MSG, status=status, kind="shape")
    if e.kind == "too_big":
        return ApiError("Whatnot's answer was far bigger than expected, so it was not used.", kind="shape")
    if e.kind == "refused":
        return ApiError("The request was stopped because it would not have gone to Whatnot's own address.",
                        kind="shape")
    if status == 401:
        return ApiError("Whatnot did not accept the token (it may have expired or been deleted). "
                        "Make a new one in Seller Hub > Seller API and paste it in Settings.",
                        status=401, kind="auth")
    if status == 403:
        raw = info.get("required_scopes")
        scopes = [s for s in (raw if isinstance(raw, list) else [])
                  if isinstance(s, str) and re.fullmatch(r"[a-z]+:[a-z_]+", s)][:5]
        if typ == "missing-scope" or scopes:
            names = ", ".join(scopes) if scopes else "one this app needs"
            return ApiError(f"The Whatnot token is missing a permission: {names}. In Seller Hub > Seller API make "
                            f"a new token with that box ticked (this app needs {NEEDED_SCOPES}) and paste it in "
                            "Settings.", status=403, kind="scope", scopes=scopes)
        return ApiError("Whatnot refused this request (error 403).", status=403, kind="forbidden")
    if status == 404:
        return ApiError("Whatnot says this does not exist (error 404).", status=404, kind="not_found")
    if status == 429:
        return ApiError("Whatnot asked this app to slow down. It will try again on the next run.",
                        status=429, kind="rate", retry_after=e.retry_after)
    if status is not None and 500 <= status < 600:
        return ApiError(f"Whatnot had a problem on its side (error {status}). It will be tried again on the "
                        "next run.", status=status, kind="server")
    if status is not None and 300 <= status < 400:
        return ApiError("Whatnot tried to send the request to another address. It was not followed.",
                        status=status, kind="shape")
    return ApiError(f"Whatnot answered with an error ({status}).", status=status, kind="http")


class _Api:
    def __init__(self, token, fetcher=None, min_gap=MIN_GAP):
        self._token = token
        self.fetcher = fetcher or _default_fetcher()
        self._sleep = getattr(self.fetcher, "_sleep", time.sleep)
        self._min_gap = min_gap
        self._last = None

    def get(self, path, params=None):
        url = API + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.netloc != API_HOST:
            raise ApiError("The request was stopped because it would not have gone to Whatnot's own address.",
                           kind="shape")
        if self._last is not None:
            gap = time.monotonic() - self._last
            if gap < self._min_gap:
                self._sleep(self._min_gap - gap)
        self._last = time.monotonic()
        try:
            r = self.fetcher.get(url, headers={"Authorization": "Bearer " + self._token,
                                               "Accept": "application/json", "Accept-Encoding": "identity"},
                                 allow_hosts={API_HOST})
            return r.json()
        except FetchError as e:
            raise _translate(e) from None


def _page(api, path, params):
    """One page of a list -> (rows, next cursor or None). Raises ApiError(kind shape) on anything else."""
    data = api.get(path, params)
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise ApiError(SHAPE_MSG, kind="shape")
    nxt = data.get("next_cursor")
    if nxt in (None, ""):
        nxt = None
    elif not isinstance(nxt, str) or len(nxt) > 2048:
        raise ApiError(SHAPE_MSG, kind="shape")
    return data["data"], nxt


# ---------------------------------------------------------------- reading values safely
def _text(v, limit=300):
    if not isinstance(v, str):
        return None
    v = v.strip()
    return v[:limit] if v else None


def _id(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        v = str(v)
    if isinstance(v, str) and 0 < len(v.strip()) <= 100:
        return v.strip()
    return None


def _word(v, upper=False):
    """A short status-like word, or None."""
    if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z_]{1,40}", v.strip()):
        return None
    return v.strip().upper() if upper else v.strip().lower()


def _time(v):
    if not isinstance(v, str):
        return None
    try:
        dt = parse_iso(v)
    except (ValueError, TypeError):
        return None
    return iso(dt) if dt else None


def _int(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v if v >= 0 else None
    if isinstance(v, float) and v == int(v) and v >= 0:
        return int(v)
    return None


def _cents(v):
    """Whatnot money {"amount": "42.00", "currency": "USD"} (or a bare number / decimal text) -> cents.
    None when missing, not a number, or not US dollars."""
    if isinstance(v, dict):
        cur = v.get("currency")
        if cur is not None and str(cur).upper() != "USD":
            return None
        v = v.get("amount")
    if isinstance(v, bool) or v is None:
        return None
    try:
        d = Decimal(str(v).strip())
    except (InvalidOperation, ValueError):
        return None
    if not d.is_finite():
        return None
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _bps(v):
    """A percentage like 3.25 -> basis points 325."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None
    if not d.is_finite() or d < 0:
        return None
    return int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _set_meta_tx(conn, key, value):
    """Meta write inside the caller's transaction (db.set_meta commits by itself)."""
    if value is None:
        conn.execute("DELETE FROM meta WHERE key=?", (key,))
    else:
        conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, str(value)))


def _buyer_key(conn, buyer):
    if not isinstance(buyer, dict):
        return None
    bid = _id(buyer.get("id")) or _id(buyer.get("username"))
    if not bid:
        return None
    salt = db.get_meta(conn, K_SALT)
    if not salt:
        salt = secrets.token_hex(16)
        _set_meta_tx(conn, K_SALT, salt)
    return hashlib.sha256((salt + ":" + bid).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- storing
def _store_show(conn, raw, asked_status, now):
    """One show from /shows -> 'new' | 'changed' | 'same' | 'bad'. Call inside a transaction."""
    if not isinstance(raw, dict):
        return "bad"
    sid = _id(raw.get("id"))
    if not sid:
        return "bad"
    new = {"title": _text(raw.get("title")), "status": _word(raw.get("status")) or asked_status,
           "visibility": _word(raw.get("visibility")),
           "scheduled_start_at": _time(raw.get("scheduled_start_at")), "ended_at": _time(raw.get("ended_at"))}
    stamp = iso(now)
    old = conn.execute("SELECT title, status, visibility, scheduled_start_at, ended_at, source FROM shows "
                       "WHERE show_id=?", (sid,)).fetchone()
    if old is None:
        conn.execute("INSERT INTO shows(show_id, title, status, visibility, scheduled_start_at, ended_at, source, "
                     "first_seen_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                     (sid, new["title"], new["status"], new["visibility"], new["scheduled_start_at"],
                      new["ended_at"], SOURCE, stamp, stamp))
        return "new"
    merged = {k: (v if v is not None else old[k]) for k, v in new.items()}   # a missing field never wipes a value
    if all(merged[k] == old[k] for k in merged) and old["source"] == SOURCE:
        return "same"
    conn.execute("UPDATE shows SET title=?, status=?, visibility=?, scheduled_start_at=?, ended_at=?, source=?, "
                 "updated_at=? WHERE show_id=?",
                 (merged["title"], merged["status"], merged["visibility"], merged["scheduled_start_at"],
                  merged["ended_at"], SOURCE, stamp, sid))
    return "changed"


def _apply_analytics(conn, show_id, data, now):
    """The answer of /analytics/shows/{id} -> 'generated' | 'waiting'. Raises ApiError(shape) when unusable."""
    if not isinstance(data, dict):
        raise ApiError(SHAPE_MSG, kind="shape")
    got_id = data.get("show_id")
    if got_id is not None and _id(got_id) != show_id:
        raise ApiError(SHAPE_MSG, kind="shape")
    if "calculation_status" not in data:
        raise ApiError(SHAPE_MSG, kind="shape")
    status = _word(data.get("calculation_status"), upper=True) or "UNKNOWN"
    started = _time(data.get("start_time"))
    stamp = iso(now)
    with conn:
        if status != "GENERATED":
            conn.execute("UPDATE shows SET analytics_status=?, updated_at=? WHERE show_id=?",
                         (status, stamp, show_id))
            if started:
                conn.execute("UPDATE shows SET started_at=?, started_estimated=0 WHERE show_id=?",
                             (started, show_id))
            return "waiting"
        vals = {
            "stream_minutes": _int(data.get("stream_minutes")),
            "peak_viewers": _int(data.get("max_concurrent_viewers")),
            "total_views": _int(data.get("total_views")),
            "distinct_viewers": _int(data.get("distinct_viewers_count")),
            "impressions": _int(data.get("show_impression_count")),
            "clickthrough_bps": _bps(data.get("show_clickthrough_rate")),
            "sales_cents": _cents(data.get("sales")),
            "orders_count": _int(data.get("orders_count")),
            "buyers_count": _int(data.get("buyers_count")),
            "first_time_buyers": _int(data.get("first_time_buyers_count")),
            "returning_buyers": _int(data.get("returning_buyers_count")),
            "giveaway_orders": _int(data.get("giveaway_orders_count")),
            "giveaway_spend_cents": _cents(data.get("giveaway_spend")),
            "avg_order_cents": _cents(data.get("average_order_value")),
        }
        if all(v is None for v in vals.values()):
            # Says GENERATED but carries none of the numbers we know: the layout changed. Keep what we have.
            raise ApiError(SHAPE_MSG, kind="shape")
        # A number missing from this answer never blanks one saved before (a later re-read can lack a field).
        vals = {k: v for k, v in vals.items() if v is not None}
        sets = ", ".join(f"{k}=?" for k in vals)
        conn.execute(f"UPDATE shows SET {sets}, analytics_status='GENERATED', updated_at=? WHERE show_id=?",
                     (*vals.values(), stamp, show_id))
        if started:
            conn.execute("UPDATE shows SET started_at=?, started_estimated=0 WHERE show_id=?", (started, show_id))
    return "generated"


def _order_fields(raw):
    """A raw order -> dict of clean fields, or None when it has no usable id."""
    if not isinstance(raw, dict):
        return None
    oid = _id(raw.get("id"))
    if not oid:
        return None
    amounts = raw.get("amounts") if isinstance(raw.get("amounts"), dict) else {}
    disc = amounts.get("applied_discount")
    discount = None
    if isinstance(disc, dict) and disc.get("type") == "fixed_price":
        discount = _cents(disc.get("amount"))
    return {"order_id": oid, "show_id": _id(raw.get("show_id")), "status": _word(raw.get("status")),
            "transaction_type": _word(raw.get("transaction_type")),
            "subtotal_cents": _cents(amounts.get("subtotal")), "shipping_cents": _cents(amounts.get("shipping")),
            "tax_cents": _cents(amounts.get("tax")), "discount_cents": discount,
            "total_cents": _cents(amounts.get("total")), "created_at": _time(raw.get("created_at")),
            "updated_at": _time(raw.get("updated_at")), "cancelled_at": _time(raw.get("cancelled_at"))}


_ORDER_COLS = ("show_id", "status", "transaction_type", "subtotal_cents", "shipping_cents", "tax_cents",
               "discount_cents", "total_cents", "created_at", "updated_at", "cancelled_at")


def _store_order(conn, raw, now):
    """One order from /orders -> ('new' | 'changed' | 'same' | 'bad', clean fields or None). Call inside a
    transaction. New orders are queued for their items."""
    f = _order_fields(raw)
    if f is None:
        return "bad", None
    oid = f["order_id"]
    old = conn.execute("SELECT * FROM orders WHERE order_id=?", (oid,)).fetchone()
    stamp = iso(now)
    if old is None:
        key = _buyer_key(conn, raw.get("buyer"))
        conn.execute("INSERT INTO orders(order_id, " + ", ".join(_ORDER_COLS) + ", buyer_key, source, fetched_at) "
                     "VALUES(?" + ",?" * len(_ORDER_COLS) + ",?,?,?)",
                     (oid, *[f[c] for c in _ORDER_COLS], key, SOURCE, stamp))
        if f["status"] not in DROPPED:
            _set_meta_tx(conn, K_ITEMS_TODO + oid, stamp)
        return "new", f
    merged = {c: (f[c] if f[c] is not None else old[c]) for c in _ORDER_COLS}
    if old["source"] == SOURCE and all(merged[c] == old[c] for c in _ORDER_COLS):
        return "same", f
    key = _buyer_key(conn, raw.get("buyer")) or old["buyer_key"]
    conn.execute("UPDATE orders SET " + ", ".join(f"{c}=?" for c in _ORDER_COLS) +
                 ", buyer_key=?, source=?, fetched_at=? WHERE order_id=?",
                 (*[merged[c] for c in _ORDER_COLS], key, SOURCE, stamp, oid))
    if old["source"] != SOURCE and merged["status"] not in DROPPED:
        _set_meta_tx(conn, K_ITEMS_TODO + oid, stamp)
    return "changed", f


def _store_items(conn, order_id, rows):
    """Replace the items of one order. Returns how many were stored."""
    n = 0
    with conn:
        conn.execute("DELETE FROM order_items WHERE order_id=?", (order_id,))
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            inner = raw.get("purchased_item") if isinstance(raw.get("purchased_item"), dict) else {}
            n += 1
            conn.execute("INSERT INTO order_items(order_id, line_no, title, quantity, unit_price_cents, product_id, "
                         "sku, source) VALUES(?,?,?,?,?,?,?,?)",
                         (order_id, n, _text(inner.get("title")) or _text(raw.get("title")),
                          _int(raw.get("quantity")), _cents(raw.get("unit_price")), _id(raw.get("product_id")),
                          _text(raw.get("sku"), 100) or _text(inner.get("sku"), 100), SOURCE))
        _set_meta_tx(conn, K_ITEMS_TODO + order_id, None)
    return n


# ---------------------------------------------------------------- sync stages
def _walk(api, path, params, handle):
    """Page through a list, calling handle(rows, next_cursor) for each page; handle returns False to stop."""
    cursor, seen = params.pop("cursor", None), set()
    for _ in range(MAX_PAGES):
        p = dict(params)
        if cursor:
            p["cursor"] = cursor
        rows, nxt = _page(api, path, p)
        if handle(rows, nxt) is False or not nxt:
            return
        if nxt in seen:
            raise ApiError(SHAPE_MSG, kind="shape")     # the same page again and again
        seen.add(nxt)
        cursor = nxt


def _sync_shows(conn, api, now, stats):
    for status in SHOW_STATUSES:
        def handle(rows, nxt, status=status):
            with conn:
                for raw in rows:
                    stats["shows_" + _store_show(conn, raw, status, now)] += 1
        _walk(api, "/shows", {"status": status, "limit": PAGE}, handle)


def _analytics_candidates(conn, now, full):
    out = []
    limit = now - timedelta(days=ANALYTICS_RETRY_DAYS)
    for r in conn.execute("SELECT show_id, analytics_status, ended_at, started_at, scheduled_start_at, "
                          "first_seen_at FROM shows WHERE source=? AND status IN ('ended','stopped') "
                          "ORDER BY COALESCE(ended_at, started_at, scheduled_start_at, first_seen_at) DESC",
                          (SOURCE,)):
        st = r["analytics_status"]
        if st in ANALYTICS_FINAL:
            continue
        if st is not None and not full:
            ref = None
            for col in ("ended_at", "started_at", "scheduled_start_at", "first_seen_at"):
                try:
                    ref = parse_iso(r[col])
                except (ValueError, TypeError):
                    ref = None
                if ref:
                    break
            if ref is None or ref < limit:
                continue        # asked before, still no numbers a week after the show: stop asking
        out.append(r["show_id"])
    return out


def _sync_analytics(conn, api, now, stats, full, max_analytics):
    todo = _analytics_candidates(conn, now, full)
    stats["analytics_left"] = max(0, len(todo) - max_analytics)
    odd_in_a_row = 0
    for sid in todo[:max_analytics]:
        try:
            data = api.get("/analytics/shows/" + urllib.parse.quote(sid, safe=""))
            result = _apply_analytics(conn, sid, data, now)
        except ApiError as e:
            if e.kind == "not_found":
                with conn:
                    conn.execute("UPDATE shows SET analytics_status='NOT_FOUND', updated_at=? WHERE show_id=?",
                                 (iso(now), sid))
                stats["analytics_missing"] += 1
                continue
            if e.kind == "shape":
                stats["analytics_odd"] += 1
                odd_in_a_row += 1
                if odd_in_a_row >= 3:
                    raise
                continue
            raise
        odd_in_a_row = 0
        stats["analytics_" + result] += 1


def _count_orders(stats, results):
    for res, _ in results:
        stats["orders_" + res] += 1


def _orders_backfill(conn, api, now, stats):
    """First full pass: oldest first, the place in the list saved after every page so a crash continues."""
    start = db.get_meta(conn, K_CURSOR) or None

    def handle(rows, nxt):
        with conn:
            _count_orders(stats, [_store_order(conn, raw, now) for raw in rows])
            _set_meta_tx(conn, K_CURSOR, nxt)
            if not nxt:
                _set_meta_tx(conn, K_BACKFILL_DONE, "1")
                _set_meta_tx(conn, K_RECENT, None)
                _set_meta_tx(conn, K_CLEAN, iso(now))   # every order made before this run is now saved

    try:
        _walk(api, "/orders", {"limit": PAGE, "reverse": "false", "cursor": start}, handle)
    except ApiError as e:
        if start and e.status in (400, 422) and db.get_meta(conn, K_CURSOR) == start:
            with conn:
                conn.execute("DELETE FROM meta WHERE key=?", (K_CURSOR,))
            raise ApiError("Whatnot no longer accepted the saved place in your order list. The next run reads "
                           "the list again from the start (nothing is doubled).", status=e.status,
                           kind="cursor") from None
        raise


def _saved_time(conn, key):
    try:
        return parse_iso(db.get_meta(conn, key))
    except (ValueError, TypeError):
        return None


def _unfinished_walk(conn):
    """The newest-first walk a run was cut off in: {"cursor": next page to ask, "started": when that walk
    began}, or None."""
    try:
        saved = json.loads(db.get_meta(conn, K_RECENT) or "null")
        started = parse_iso(saved["started"])
        if isinstance(saved["cursor"], str) and saved["cursor"] and started:
            return {"cursor": saved["cursor"], "started": started}
    except (ValueError, TypeError, KeyError):
        pass
    return None


def _orders_recent(conn, api, now, stats):
    """Later runs: newest first.

    The old stop rule ("a page with nothing new that is also older than the re-check window") is only right
    when everything already saved is one unbroken block. It is not after a walk that was cut off (pages 1-2
    saved, page 3 never read) or when the live watcher saved the newest pages of a stream after a long gap.
    So two things are remembered in meta:
      - K_CLEAN: when the last walk that FINISHED began. Every order made before it is saved.
      - K_RECENT: the place in the list where an unfinished walk stopped.
    A walk now stops only on a page with nothing new that is older than K_CLEAN minus the re-check window (no
    K_CLEAN = read to the end of the list), and an unfinished walk is finished first, from its saved place."""
    clean = _saved_time(conn, K_CLEAN)

    def cutoff_for(clean_at):
        if clean_at is None:
            return None                                 # nothing proven yet: only the end of the list stops
        return iso(min(now, clean_at) - timedelta(days=RECHECK_DAYS))

    def walk(start_cursor, started, cutoff):
        """Returns True when the walk reached its end (stop rule or last page)."""
        state = {"finished": False}

        def handle(rows, nxt):
            with conn:
                results = [_store_order(conn, raw, now) for raw in rows]
                fresh = any(res in ("new", "changed") for res, _ in results)
                times = [f["created_at"] for _, f in results if f and f["created_at"]]
                stop = cutoff is not None and not fresh and (not times or min(times) < cutoff)
                if stop or not nxt:
                    state["finished"] = True
                    _set_meta_tx(conn, K_RECENT, None)
                    _set_meta_tx(conn, K_CLEAN, iso(started))
                else:                                   # saved with the page: a cut-off run continues from here
                    _set_meta_tx(conn, K_RECENT, json.dumps({"cursor": nxt, "started": iso(started)}))
            _count_orders(stats, results)
            if stop:
                return False

        params = {"limit": PAGE}
        if start_cursor:
            params["cursor"] = start_cursor
        _walk(api, "/orders", params, handle)
        return state["finished"]

    pending = _unfinished_walk(conn)
    if pending is not None:
        try:
            done = walk(pending["cursor"], pending["started"], cutoff_for(clean))
        except ApiError as e:
            same = _unfinished_walk(conn)
            if e.status in (400, 422) and same is not None and same["cursor"] == pending["cursor"]:
                # Whatnot no longer takes the saved place. Forget it; K_CLEAN is untouched, so the walk from
                # the top below reads all the way down to what is proven saved.
                with conn:
                    _set_meta_tx(conn, K_RECENT, None)
                done = False
            else:
                raise
        else:
            if not done:
                return                                  # page limit of one run reached: the next run continues
        clean = _saved_time(conn, K_CLEAN)
    walk(None, now, cutoff_for(clean))


def _sync_orders(conn, api, now, stats, full):
    if full:
        with conn:
            _set_meta_tx(conn, K_CURSOR, None)
            _set_meta_tx(conn, K_BACKFILL_DONE, None)
            _set_meta_tx(conn, K_RECENT, None)
            _set_meta_tx(conn, K_CLEAN, None)
    if db.get_meta(conn, K_BACKFILL_DONE) == "1":
        _orders_recent(conn, api, now, stats)
    else:
        _orders_backfill(conn, api, now, stats)


def _items_todo(conn):
    n = len(K_ITEMS_TODO)
    return [r[0][n:] for r in conn.execute("SELECT key FROM meta WHERE substr(key,1,?)=? ORDER BY value, key",
                                           (n, K_ITEMS_TODO))]


def _sync_items(conn, api, now, stats, max_items):
    todo = _items_todo(conn)
    stats["items_left"] = max(0, len(todo) - max_items)
    for oid in todo[:max_items]:
        rows = []
        try:
            _walk(api, "/orders/" + urllib.parse.quote(oid, safe="") + "/items", {"limit": PAGE},
                  lambda page, nxt: rows.extend(page) or len(rows) < 500)
        except ApiError as e:
            if e.kind == "not_found":
                with conn:
                    conn.execute("DELETE FROM meta WHERE key=?", (K_ITEMS_TODO + oid,))
                continue
            if e.kind == "shape":
                stats["items_odd"] += 1
                continue
            raise
        stats["items"] += _store_items(conn, oid, rows)
        stats["orders_with_items"] += 1


_STAGE_LABELS = {"shows": "Your show list", "analytics": "Show numbers", "orders": "Your orders",
                 "items": "Order items"}


def _summary(stats, problems):
    parts = []
    seen = stats["shows_new"] + stats["shows_changed"] + stats["shows_same"]
    parts.append(f"{seen} shows read ({stats['shows_new']} new)")
    parts.append(f"numbers fetched for {stats['analytics_generated']} shows")
    if stats["analytics_waiting"]:
        parts.append(f"{stats['analytics_waiting']} shows still being calculated by Whatnot")
    parts.append(f"{stats['orders_new']} new and {stats['orders_changed']} changed orders")
    msg = "Whatnot: " + ", ".join(parts) + "."
    odd = stats["shows_bad"] + stats["orders_bad"] + stats["analytics_odd"] + stats["items_odd"]
    if odd:
        msg += f" {odd} answers were not in the expected form and were left out."
    left = stats["analytics_left"] + stats["items_left"]
    if left:
        msg += " There is more history to fetch; the next run continues."
    if problems:
        msg = " ".join(problems) + " " + msg
    return msg


def sync(conn, fetcher=None, now=None, full=False, max_analytics=600, max_items=2000) -> dict:
    """Collect the owner's shows, show numbers, orders and order items. See CONTRACT.md section 2."""
    now = now or now_utc()
    present, token = _read_token_file()
    if not token:
        msg = BAD_TOKEN_FILE_MSG if present else NO_TOKEN_MSG
        last = None
        try:
            last = parse_iso(db.get_meta(conn, K_NO_TOKEN))
        except (ValueError, TypeError):
            pass
        if last is None or now < last or now - last >= timedelta(hours=24):
            run_id = db.start_run(conn, SOURCE)                 # a failed run once a day, not on every look
            db.finish_run(conn, run_id, ok=False, rows=0, error=msg)
            db.set_meta(conn, K_NO_TOKEN, iso(now))
        return {"ok": False, "rows": 0, "message": msg, "token": False}

    run_id = db.start_run(conn, SOURCE)
    api = _Api(token, fetcher)
    stats = dict.fromkeys(
        ("shows_new", "shows_changed", "shows_same", "shows_bad", "analytics_generated", "analytics_waiting",
         "analytics_missing", "analytics_odd", "analytics_left", "orders_new", "orders_changed", "orders_same",
         "orders_bad", "items", "orders_with_items", "items_odd", "items_left"), 0)
    stages = (("shows", lambda: _sync_shows(conn, api, now, stats)),
              ("analytics", lambda: _sync_analytics(conn, api, now, stats, full, max_analytics)),
              ("orders", lambda: _sync_orders(conn, api, now, stats, full)),
              ("items", lambda: _sync_items(conn, api, now, stats, max_items)))
    problems, scopes = [], []
    try:
        for name, fn in stages:
            try:
                fn()
            except ApiError as e:
                conn.rollback()
                problems.append(f"{_STAGE_LABELS[name]}: {e}")
                scopes.extend(s for s in e.scopes if s not in scopes)
                if e.fatal:
                    break
    except Exception as e:
        conn.rollback()
        db.finish_run(conn, run_id, ok=False, rows=0, error=f"Unexpected error in the Whatnot collector "
                                                             f"({type(e).__name__}).")
        raise
    rows = (stats["shows_new"] + stats["shows_changed"] + stats["analytics_generated"] + stats["orders_new"]
            + stats["orders_changed"] + stats["items"])
    ok = not problems
    message = _summary(stats, problems)
    db.finish_run(conn, run_id, ok=ok, rows=rows, error=None if ok else " ".join(problems), detail=stats)
    out = {"ok": ok, "rows": rows, "message": message, "token": True, "stats": stats}
    if scopes:
        out["missing_scopes"] = scopes
    return out


# ---------------------------------------------------------------- the live show, while the app is open
class LivePoller:
    """Watches the owner's own live show while the server runs. Looks for a live show every 60 s; while one
    is live, reads the newest orders every poll_seconds. state() is what the Live page shows."""

    SHOW_EVERY = 60
    GONE_LOOKS = 2          # the show must be missing this many looks in a row before it counts as ended

    def __init__(self, conn_factory, fetcher=None, poll_seconds=15):
        self._conn_factory = conn_factory
        self._fetcher = fetcher
        self.poll_seconds = max(5, int(poll_seconds or 15))
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._api = None
        self._api_token = None
        self._reset()
        self._state = self._build(token=False, error=None, checked_at=None)

    # -- inner state (only the polling thread touches these) --
    def _reset(self):
        self._show = None
        self._orders = {}
        self._primed = False
        self._gone = 0
        self._next_show_look = None

    def _build(self, token, error, checked_at):
        orders = sorted(self._orders.values(), key=lambda o: (o["created_at"] or "", o["order_id"]), reverse=True)
        paid = [o for o in orders if o["status"] in PAID]
        sales = [o for o in paid if o["transaction_type"] != "giveaway"]
        return {"token": token, "live": self._show is not None,
                "show": dict(self._show) if self._show else None,
                "orders": [dict(o) for o in orders[:500]],
                "paid_count": len(sales), "paid_cents": sum(o["subtotal_cents"] or 0 for o in sales),
                "giveaways": len(paid) - len(sales),
                "checked_at": checked_at, "error": error}

    def _publish(self, token, error, now):
        st = self._build(token, error, iso(now))
        with self._lock:
            self._state = st

    def state(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._state))

    # -- one look --
    def poll_once(self, now=None) -> float:
        """One look at Whatnot. Returns how many seconds to wait before the next one."""
        now = now or now_utc()
        token = _load_token()
        if not token:
            self._reset()
            self._api = self._api_token = None
            self._publish(False, None, now)
            return self.SHOW_EVERY
        if self._api is None or self._api_token != token:
            self._reset()
            self._api = _Api(token, self._fetcher or _default_fetcher(retries=1, timeout=15))
            self._api_token = token
        conn = self._conn_factory()
        try:
            if self._show is None or self._next_show_look is None or now >= self._next_show_look:
                self._look_for_show(conn, now)
                self._next_show_look = now + timedelta(seconds=self.SHOW_EVERY)
            if self._show is not None:
                self._read_orders(conn, now)
        except ApiError as e:
            conn.rollback()
            self._publish(True, str(e), now)
            wait = e.retry_after if isinstance(e.retry_after, (int, float)) else 0
            return float(max(self.SHOW_EVERY, min(wait, 600)))
        finally:
            conn.close()
        self._publish(True, None, now)
        return float(self.poll_seconds if self._show is not None else self.SHOW_EVERY)

    def _look_for_show(self, conn, now):
        rows, _ = _page(self._api, "/shows", {"status": "live", "limit": 5})
        first = next((r for r in rows if isinstance(r, dict) and _id(r.get("id"))), None)
        if first is None:
            if self._show is not None:
                self._gone += 1
                if self._gone >= self.GONE_LOOKS:
                    self._reset()
            return
        self._gone = 0
        with conn:
            _store_show(conn, first, "live", now)
        sid = _id(first.get("id"))
        if self._show is not None and self._show["show_id"] == sid:
            return
        started, estimated = None, True
        try:    # the real start time is in the show's numbers; it may not be there yet
            data = self._api.get("/analytics/shows/" + urllib.parse.quote(sid, safe=""))
            started = _time(data.get("start_time")) if isinstance(data, dict) else None
        except ApiError:
            started = None
        if started:
            estimated = False
        else:
            started = iso(now)      # when this app first saw it live
        self._orders, self._primed = {}, False
        self._show = {"show_id": sid, "title": _text(first.get("title")), "started_at": started,
                      "started_estimated": estimated}

    def _read_orders(self, conn, now):
        sid = self._show["show_id"]
        cursor = None
        for _ in range(1 if self._primed else 20):      # first look: page back through the show so far
            params = {"limit": PAGE}
            if cursor:
                params["cursor"] = cursor
            rows, nxt = _page(self._api, "/orders", params)
            with conn:
                results = [_store_order(conn, raw, now) for raw in rows]
            mine = 0
            for _, f in results:
                if f is None or f["show_id"] != sid:
                    continue
                mine += 1
                if f["status"] in DROPPED:
                    self._orders.pop(f["order_id"], None)
                else:
                    self._orders[f["order_id"]] = {k: f[k] for k in ("order_id", "created_at", "status",
                                                                     "transaction_type", "subtotal_cents")}
            if self._primed or not nxt or not mine:
                break
            cursor = nxt
        self._primed = True

    # -- the thread --
    def _loop(self):
        while not self._stop.is_set():
            try:
                wait = self.poll_once()
            except Exception as e:      # never let the loop die; say what happened
                with self._lock:
                    self._state = dict(self._state, error="Something went wrong while checking for a live show "
                                                          f"({type(e).__name__}).")
                wait = self.SHOW_EVERY
            self._stop.wait(wait)

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="wna-live-poller", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=5)
        self._thread = None
