"""Importer for the CSV files a Whatnot seller can download.

Kinds:
- whatnot_weekly: the Seller Weekly Orders Report (and the API's seller_financial_report, the same data).
  One `ledger` row per money event. Both header spellings are read (`Order Placed At UTC` and
  `ORDER_PLACED_AT_UTC`). Rows also create or refresh `shows` (start time estimated from the first order).
- whatnot_show_report: the Show Report of one show. Whatnot does not publish its columns, so headers are
  matched loosely; what is recognised goes to `orders` and `order_items`, the rest is listed in the result.
- whatnot_livestreams_report: the API's per-show numbers file (analytics_livestreams_report) -> `shows`.

Rules: preview never writes; commit is one transaction; duplicates are found by Whatnot's own ids, never by
file name; money is read with Decimal into cents; times are UTC; blank means "no data" (NULL), never 0; buyer
names are never read (Buyer State only).
The file itself is NEVER kept: these reports hold buyer names, usernames and addresses, so only the file's
sha256 goes into `imports` (enough to spot the same file again). No copy is written anywhere on disk.
A file is read into a table once per request (parse(); detect, preview and commit share it) and files with
more than MAX_ROWS rows are refused before they can use up the PC's memory.
Header normaliser and alias ideas copied from Card_Business app/whatnot_import.py (read only).
"""
import csv
import hashlib
import io
import os
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .. import db
from ..timeutil import UTC, iso, local_date, now_utc, parse_iso

SOURCE = "whatnot_csv"
KINDS = {
    "whatnot_weekly": "Whatnot weekly orders report",
    "whatnot_show_report": "Whatnot show report (one show)",
    "whatnot_livestreams_report": "Whatnot livestreams report (numbers per show)",
}
MAX_PROBLEMS = 50
MAX_SAMPLE = 10
MAX_ROWS = 200_000          # more rows than this in one file: refused (a year of orders is far below it)


def too_many_rows_message(limit=None):
    return ("This file has more than {:,} rows, which is more than this app reads from one file. Download a "
            "shorter time range (for example one month at a time) and import the files one by one."
            ).format(MAX_ROWS if limit is None else limit)


class TooManyRows(ValueError):
    """The file holds more than MAX_ROWS rows. `header` is its first line (to say what kind of file it is)."""
    def __init__(self, header):
        super().__init__(too_many_rows_message())
        self.header = header


# ---------------------------------------------------------------- reading the file
def norm(h):
    """'ORDER_PLACED_AT_UTC' and 'Order Placed At UTC' -> 'order placed at utc'."""
    return re.sub(r"[^a-z0-9]+", " ", (h or "").replace("﻿", "").lower()).strip()


def decode(data: bytes) -> str:
    """UTF-8 (with or without BOM), UTF-16 (with a BOM, or guessed from its zero bytes), else cp1252."""
    if data[:3] == b"\xef\xbb\xbf":
        try:
            return data[3:].decode("utf-8")
        except UnicodeDecodeError:
            pass
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    head = data[:400]
    if len(head) >= 4 and head.count(0) > len(head) // 4:
        return data.decode("utf-16-le" if head[1:2] == b"\x00" else "utf-16-be", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def read_table(data: bytes):
    """-> (header cells, [(row number as a spreadsheet shows it, cells)]). Raises ValueError (plain words)."""
    if not isinstance(data, (bytes, bytearray)) or not data.strip():
        raise ValueError("That file is empty.")
    text = decode(bytes(data)).lstrip("﻿")
    first = next((ln for ln in io.StringIO(text) if ln.strip()), "")
    delim = max((",", "\t", ";"), key=first.count) if first else ","
    header, rows = None, []
    try:
        # read line by line and stop at the cap: a huge file never becomes a huge list in memory
        for i, r in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=delim), start=1):
            cells = [c.strip() for c in r]
            if not any(cells):
                continue
            if header is None:
                header = cells
                continue
            if len(rows) >= MAX_ROWS:
                raise TooManyRows(header)
            rows.append((i, cells))
    except csv.Error:
        raise ValueError("That file could not be read as a table (CSV).") from None
    if header is None:
        raise ValueError("That file is empty.")
    return header, rows


class Table:
    """One uploaded file, read once. kind is one of KINDS or None; error is plain words when the file could
    not be read as a table at all; too_many is True when it holds more than MAX_ROWS rows (body is then
    empty and nothing can be imported from it)."""
    __slots__ = ("header", "body", "kind", "error", "too_many", "sha")

    def __init__(self, data):
        self.header, self.body, self.kind, self.error, self.too_many = None, [], None, None, False
        self.sha = None
        try:
            self.header, self.body = read_table(data)
        except TooManyRows as e:
            self.header, self.too_many, self.error = e.header, True, str(e)
        except ValueError as e:
            self.error = str(e)
        if self.header is not None:
            self.kind = _kind_of([norm(h) for h in self.header])
        if isinstance(data, (bytes, bytearray)):
            self.sha = hashlib.sha256(bytes(data)).hexdigest()


def parse(data) -> Table:
    """Read the file once. Never raises; pass the result to detect / why_not / preview / commit as table=."""
    return Table(data)


def _money(text):
    """'$1,234.50' / '(5.10)' / '-5.10' -> cents. Blank -> None (no data). Junk -> ValueError."""
    s = (text or "").strip().replace("$", "").replace(" ", "")
    if s in ("", "-", "--"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    if re.fullmatch(r"-?\d+,\d{1,2}", s):
        raise ValueError(f"'{text}' has a comma where the cents should be (the file was saved again with "
                         "another language setting): download it again from Whatnot")
    s = s.replace(",", "")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"'{text}' is not an amount of money") from None
    if not d.is_finite():
        raise ValueError(f"'{text}' is not an amount of money")
    c = int((d * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return -c if neg else c


def _whole(text):
    """A whole number, or None when blank. Junk or a fraction -> ValueError."""
    s = (text or "").strip().replace(",", "")
    if s in ("", "-"):
        return None
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"'{text}' is not a number") from None
    if not d.is_finite() or d != d.to_integral_value() or d < 0:
        raise ValueError(f"'{text}' is not a whole number")
    return int(d)


def _decimal(text):
    s = (text or "").strip().replace(",", "").rstrip("%")
    if s in ("", "-"):
        return None
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"'{text}' is not a number") from None
    if not d.is_finite():
        raise ValueError(f"'{text}' is not a number")
    return d


_TIME_FORMATS = ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%y %H:%M", "%m/%d/%Y %I:%M:%S %p",
                 "%m/%d/%Y %I:%M %p", "%m/%d/%Y", "%m/%d/%y")


def _when(text):
    """A Whatnot time (UTC) -> 'YYYY-MM-DDTHH:MM:SSZ'. Blank -> None. Unreadable -> ValueError."""
    s = (text or "").strip()
    if not s:
        return None
    s = re.sub(r"\s*UTC$", "", s, flags=re.I)
    dt = None
    try:
        dt = parse_iso(s)
    except ValueError:
        for fmt in _TIME_FORMATS:
            try:
                dt = datetime.strptime(s, fmt).replace(tzinfo=UTC)
                break
            except ValueError:
                pass
    if dt is None or not 2015 <= dt.year <= 2100:
        raise ValueError(f"'{text}' is not a date and time this app can read")
    return iso(dt)


def _sentence(e):
    t = str(e)
    return t[:1].upper() + t[1:] + "."


def _snake(text):
    return norm(text).replace(" ", "_") or None


# ---------------------------------------------------------------- which file is it
WEEKLY_ALIASES = {
    "placed_at": ["order placed at utc", "order placed at"],
    "completed_at": ["transaction completed at utc", "transaction completed at"],
    "type": ["transaction type"],
    "message": ["transaction message"],
    "order_id": ["order id"],
    "ledger_id": ["ledger transaction id"],
    "title": ["listing title"],
    "category": ["product category"],
    "buy_format": ["buy format"],
    "sale_type": ["sale type"],
    "quantity": ["quantity sold", "quantity"],
    "show_id": ["livestream id"],
    "show_title": ["livestream title"],
    "currency": ["transaction currency"],
    "amount": ["transaction amount"],
    "buyer_paid": ["buyer paid"],
    "original_price": ["original item price"],
    "post_coupon": ["post coupon price"],
    "shipping_fee": ["shipping fee", "seller shipping charge"],
    "commission": ["commission fee"],
    "processing": ["payment processing fee", "processing fee"],
    "tax_commission": ["tax on commission", "tax on commission fee", "commission tax"],
    "tax_processing": ["tax on payment processing fee", "processing fee tax"],
    "buyer_state": ["buyer state"],
}
# Columns we know and leave out on purpose (buyer names are personal data; the rest is not needed).
WEEKLY_IGNORED = {"report start date", "week number", "seller id", "listing description", "sku", "cost of goods",
                  "buyer name", "buyer country", "shipment id", "coupon cost", "order refund shipping costs",
                  "appealed order refund", "appealed shipping refund"}

LIVE_ALIASES = {
    "show_id": ["livestream id", "show id"],
    "title": ["livestream title", "show title", "title"],
    "start": ["start time"],
    "currency": ["currency"],
    "impressions": ["livestream impression count", "show impression count"],
    "ctr": ["livestream clickthrough rate", "show clickthrough rate"],
    "sales": ["sales"],
    "orders": ["orders count"],
    "avg_order": ["average order value"],
    "giveaway_orders": ["giveaway orders count"],
    "giveaway_spend": ["giveaway spend"],
    "buyers": ["buyers count"],
    "first_time": ["first time buyers count"],
    "returning": ["returning buyers count"],
    "minutes": ["stream minutes"],
    "peak": ["max concurrent viewers"],
    "views": ["total views"],
    "distinct": ["distinct viewers count"],
}
LIVE_IGNORED = {"estimated earnings", "giveaway winners count", "first time giveaway winners count",
                "returning giveaway winners count", "buyer shares count", "average rating"}

SHOW_ALIASES = {
    "order_id": ["order id", "order numeric id", "order number", "order no"],
    "title": ["product name", "listing title", "item name", "item title", "item", "title", "product"],
    "quantity": ["product quantity", "quantity", "quantity sold", "qty"],
    "price": ["sold price", "sale price", "final price", "winning bid", "price", "original item price",
              "item price"],
    "subtotal": ["subtotal", "post coupon price"],
    "shipping": ["shipping price", "shipping", "buyer shipping"],
    "tax": ["taxes", "tax", "sales tax"],
    "total": ["total", "buyer paid", "order total"],
    "time": ["processed date", "order date", "sold at", "sold date", "placed at", "created at",
             "order placed at utc", "order placed at", "date"],
    "status": ["order status", "status"],
    "dropped": ["cancelled or failed", "canceled or failed"],
    "format": ["order style", "buy format", "sale type", "listing type"],
    "show_id": ["livestream id", "show id"],
    "show_title": ["livestream title", "show title", "show name"],
    "sku": ["sku"],
}
SHOW_FUZZY = [   # tried in order when no exact name fits
    ("order_id", r"\border\b.*\b(id|number|no)\b"),
    ("title", r"\b(product|item|listing)\b.*\b(name|title)\b"),
    ("quantity", r"\b(quantity|qty)\b"),
    ("price", r"\b(sold|sale|final|winning|item)\b.*\b(price|bid|amount)\b"),
    ("time", r"\b(processed|sold|ordered|placed|created|purchase|purchased)\b.*\b(date|time|at)\b"),
    ("status", r"\bstatus\b"),
]


def _colmap(hnorm, aliases):
    by_name = {h: k for k, hs in aliases.items() for h in hs}
    colmap = {}
    for i, h in enumerate(hnorm):
        k = by_name.get(h)
        if k and k not in colmap:
            colmap[k] = i
    return colmap


def _show_colmap(hnorm):
    colmap = _colmap(hnorm, SHOW_ALIASES)
    used = set(colmap.values())
    for i, h in enumerate(hnorm):
        if i in used or not h or "buyer" in h or "description" in h:
            continue
        for key, pattern in SHOW_FUZZY:
            if key not in colmap and re.search(pattern, h):
                colmap[key] = i
                used.add(i)
                break
    return colmap


def _kind_of(hnorm):
    h = set(hnorm)
    if "transaction type" in h and ({"post coupon price", "commission fee"} & h):
        return "whatnot_weekly"
    if ({"livestream id", "show id"} & h) and ({"max concurrent viewers", "stream minutes",
                                                 "livestream impression count", "show impression count"} & h):
        return "whatnot_livestreams_report"
    if "transaction type" in h or "seller" in h:
        return None     # a Ledger export, or the buyer's purchase history: not ours
    cm = _show_colmap(hnorm)
    if "order_id" in cm and ("price" in cm or "subtotal" in cm) and "title" in cm:
        return "whatnot_show_report"
    return None


def detect(file_name, data, table=None):
    """-> one of KINDS, or None when this is not a Whatnot file this module reads."""
    return (table or parse(data)).kind


def why_not(data, table=None):
    """Plain words for a file detect() refused."""
    table = table or parse(data)
    if table.header is None:
        return table.error
    header = table.header
    h = {norm(x) for x in header}
    if "seller" in h and ("processed date" in h or "subtotal" in h):
        return ("This looks like your Whatnot purchase history (things you bought). This app only reads files "
                "about what you sold.")
    if "transaction type" in h:
        return ("This looks like a Whatnot Ledger export. It has no show or fee details, so this app does not "
                "read it: download the Seller Weekly Orders Report instead (Seller Hub > Financials > "
                "Statements).")
    found = ", ".join(x for x in header if x)[:400]
    return ("This file is not one the app knows how to read. It reads the Seller Weekly Orders Report, a Show "
            "Report, the livestreams report and Google Trends downloads. Columns found in your file: "
            + (found or "none") + ".")


# ---------------------------------------------------------------- shared result building
class _Plan:
    def __init__(self, kind, file_name, sha):
        self.kind = kind
        self.file_name = os.path.basename(str(file_name or "whatnot.csv").replace("\\", "/"))[:200]
        self.sha = sha
        self.total = self.new = self.dup = self.bad = 0
        self.problems, self.warnings, self.sample, self.times = [], [], [], []
        self.unrecognised = []
        self.extra = {}
        self.actions = []           # functions (conn, import_id) run inside the commit transaction
        self.already = None         # the earlier import of this exact file (row), if any
        self.note = ""              # one more plain sentence for the message

    def problem(self, row, reason):
        self.bad += 1
        if len(self.problems) < MAX_PROBLEMS:
            self.problems.append({"row": row, "reason": reason})

    def warn(self, row, reason):
        if len(self.warnings) < MAX_PROBLEMS:
            self.warnings.append({"row": row, "reason": reason})

    def show(self, d):
        if len(self.sample) < MAX_SAMPLE:
            self.sample.append(d)

    def result(self, conn):
        d_from = d_to = None
        if self.times:
            tz = db.tz(conn)
            d_from = local_date(parse_iso(min(self.times)), tz).isoformat()
            d_to = local_date(parse_iso(max(self.times)), tz).isoformat()
        if self.already is not None:
            msg = (f"This exact file was already imported on {self.already['imported_at'][:10]} "
                   f"(as {self.already['file_name']}). Nothing new in it.")
        elif self.total == 0:
            msg = "The file has its header line but no rows."
        else:
            msg = (f"{self.new} new rows, {self.dup} already imported (skipped), "
                   f"{self.bad} with problems (left out).")
            if self.note:
                msg += " " + self.note
        if self.unrecognised:
            msg += " Columns this app does not know and left out: " + ", ".join(self.unrecognised[:20]) + "."
        out = {"ok": True, "kind": self.kind, "kind_label": KINDS[self.kind], "file_name": self.file_name,
               "rows_total": self.total, "rows_new": self.new, "rows_dup": self.dup, "rows_bad": self.bad,
               "problems": self.problems, "warnings": self.warnings, "sample": self.sample,
               "date_from": d_from, "date_to": d_to, "unrecognised_columns": self.unrecognised,
               "message": msg}
        out.update(self.extra)
        return out


def _cells(colmap, raw):
    return {k: (raw[i] if i < len(raw) else "") for k, i in colmap.items()}


def _unknown_columns(header, hnorm, colmap, ignored):
    used = set(colmap.values())
    return [header[i] for i, h in enumerate(hnorm) if h and i not in used and h not in ignored]


# ---------------------------------------------------------------- weekly orders report -> ledger (+ shows)
_LEDGER_COLS = ("ledger_id", "order_id", "show_id", "show_title", "order_placed_at", "completed_at", "txn_type",
                "buy_format", "sale_type", "title", "category", "quantity", "original_price_cents",
                "post_coupon_cents", "buyer_paid_cents", "shipping_fee_cents", "commission_cents",
                "processing_cents", "fee_tax_cents", "net_cents", "buyer_state")
KNOWN_TXN_TYPES = {"order_earnings", "order_refund", "tips", "tip", "shipping_charge"}


def _weekly_row(v):
    """Cells of one row -> ledger dict (without the key decided). Raises ValueError with the reason."""
    ledger_id = v.get("ledger_id", "")
    order_id = v.get("order_id", "")
    if order_id in ("-",):
        order_id = ""
    typ = _snake(v.get("type", ""))
    if not typ:
        raise ValueError("no transaction type")
    net = _money(v.get("amount", ""))
    if net is None:
        raise ValueError("no transaction amount")
    cur = v.get("currency", "").upper()
    if cur and cur != "USD":
        raise ValueError(f"the amounts are in {cur}, not US dollars")
    placed = _when(v.get("placed_at", ""))
    completed = _when(v.get("completed_at", ""))
    if not placed and not completed:
        raise ValueError("no date on this row")
    if not ledger_id and not order_id:
        raise ValueError("no Ledger Transaction ID and no Order ID, so it cannot be told apart from a duplicate")
    taxes = [_money(v.get("tax_commission", "")), _money(v.get("tax_processing", ""))]
    fee_tax = None if all(t is None for t in taxes) else sum(t or 0 for t in taxes)
    fmt = _snake(v.get("buy_format", ""))
    return {"ledger_id": ledger_id or None, "order_id": order_id or None,
            "show_id": v.get("show_id", "") or None, "show_title": v.get("show_title", "")[:300] or None,
            "order_placed_at": placed, "completed_at": completed, "txn_type": typ,
            "buy_format": fmt, "sale_type": (v.get("sale_type", "").lower() or None),
            "title": v.get("title", "")[:300] or None, "category": v.get("category", "")[:200] or None,
            "quantity": _whole(v.get("quantity", "")),
            "original_price_cents": _money(v.get("original_price", "")),
            "post_coupon_cents": _money(v.get("post_coupon", "")),
            "buyer_paid_cents": _money(v.get("buyer_paid", "")),
            "shipping_fee_cents": _money(v.get("shipping_fee", "")),
            "commission_cents": _money(v.get("commission", "")),
            "processing_cents": _money(v.get("processing", "")),
            "fee_tax_cents": fee_tax, "net_cents": net,
            "buyer_state": v.get("buyer_state", "")[:40] or None}


def _plan_weekly(conn, plan, header, body, now):
    hnorm = [norm(h) for h in header]
    colmap = _colmap(hnorm, WEEKLY_ALIASES)
    plan.unrecognised = _unknown_columns(header, hnorm, colmap, WEEKLY_IGNORED)
    seen, counts, new_rows, shows = set(), {}, [], {}
    refunds = unknown_types = 0
    for n, raw in body:
        plan.total += 1
        try:
            row = _weekly_row(_cells(colmap, raw))
        except ValueError as e:
            plan.problem(n, _sentence(e))
            continue
        when = row["order_placed_at"] or row["completed_at"]
        plan.times.append(when)
        if row["show_id"]:
            s = shows.setdefault(row["show_id"], {"title": None, "first": None})
            s["title"] = s["title"] or row["show_title"]
            if row["order_placed_at"] and (s["first"] is None or row["order_placed_at"] < s["first"]):
                s["first"] = row["order_placed_at"]
        if row["ledger_id"]:
            key = row["ledger_id"]
            if key in seen:
                plan.dup += 1
                plan.warn(n, "The same Ledger Transaction ID appears twice in this file; the second one was "
                             "skipped.")
                continue
        else:   # no ledger id: order id + type + amount; a 2nd, 3rd identical row in one file gets #2, #3
            base = f"order:{row['order_id']}:{row['txn_type']}:{row['net_cents']}"
            counts[base] = counts.get(base, 0) + 1
            key = base if counts[base] == 1 else f"{base}#{counts[base]}"
            row["ledger_id"] = key
        seen.add(key)
        if conn.execute("SELECT 1 FROM ledger WHERE ledger_id=?", (key,)).fetchone():
            plan.dup += 1
            continue
        plan.new += 1
        new_rows.append(row)
        plan.show(dict(row))
        if row["txn_type"] == "order_refund":
            refunds += 1
        elif row["txn_type"] not in KNOWN_TXN_TYPES:
            unknown_types += 1
            plan.warn(n, f"Transaction type '{row['txn_type']}' is new to this app. The row is kept but is not "
                         "counted as a sale.")

    show_new = 0
    for sid in shows:
        if not conn.execute("SELECT 1 FROM shows WHERE show_id=?", (sid,)).fetchone():
            show_new += 1
    plan.extra = {"shows_found": len(shows), "shows_new": show_new, "refund_rows": refunds}

    def apply(conn, import_id):
        for row in new_rows:
            conn.execute("INSERT INTO ledger(" + ", ".join(_LEDGER_COLS) + ", import_id, source) VALUES(" +
                         ",".join("?" * len(_LEDGER_COLS)) + ",?,?) ON CONFLICT(ledger_id) DO NOTHING",
                         (*[row[c] for c in _LEDGER_COLS], import_id, SOURCE))
        stamp = iso(now)
        for sid, s in shows.items():
            old = conn.execute("SELECT source, title, started_at, started_estimated FROM shows WHERE show_id=?",
                               (sid,)).fetchone()
            if old is None:
                conn.execute("INSERT INTO shows(show_id, title, started_at, started_estimated, source, "
                             "first_seen_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                             (sid, s["title"], s["first"], 1 if s["first"] else 0, SOURCE, stamp, stamp))
            elif old["source"] == SOURCE:
                # our own earlier estimate: an earlier first order moves the estimated start back
                start, est = old["started_at"], old["started_estimated"]
                if s["first"] and (start is None or (est and s["first"] < start)):
                    start, est = s["first"], 1
                title = old["title"] or s["title"]
                if (start, est, title) != (old["started_at"], old["started_estimated"], old["title"]):
                    conn.execute("UPDATE shows SET title=?, started_at=?, started_estimated=?, updated_at=? "
                                 "WHERE show_id=?", (title, start, est, stamp, sid))
            # a show the API already gave us is left alone: its numbers are the real ones
    plan.actions.append(apply)


# ---------------------------------------------------------------- livestreams report -> shows
_LIVE_TO_COL = {"minutes": "stream_minutes", "peak": "peak_viewers", "views": "total_views",
                "distinct": "distinct_viewers", "impressions": "impressions", "orders": "orders_count",
                "buyers": "buyers_count", "first_time": "first_time_buyers", "returning": "returning_buyers",
                "giveaway_orders": "giveaway_orders"}
_LIVE_MONEY = {"sales": "sales_cents", "avg_order": "avg_order_cents", "giveaway_spend": "giveaway_spend_cents"}


def _live_row(v):
    sid = v.get("show_id", "")
    if not sid:
        raise ValueError("no livestream id")
    cur = v.get("currency", "").upper()
    if cur and cur != "USD":
        raise ValueError(f"the amounts are in {cur}, not US dollars")
    row = {"show_id": sid, "title": v.get("title", "")[:300] or None, "started_at": _when(v.get("start", ""))}
    for key, col in _LIVE_TO_COL.items():
        row[col] = _whole(v.get(key, ""))
    for key, col in _LIVE_MONEY.items():
        row[col] = _money(v.get(key, ""))
    ctr = _decimal(v.get("ctr", ""))
    row["clickthrough_bps"] = None if ctr is None else int((ctr * 100).quantize(Decimal("1"),
                                                                                rounding=ROUND_HALF_UP))
    return row


def _plan_livestreams(conn, plan, header, body, now):
    hnorm = [norm(h) for h in header]
    colmap = _colmap(hnorm, LIVE_ALIASES)
    plan.unrecognised = _unknown_columns(header, hnorm, colmap, LIVE_IGNORED)
    todo, seen = [], set()
    for n, raw in body:
        plan.total += 1
        try:
            row = _live_row(_cells(colmap, raw))
        except ValueError as e:
            plan.problem(n, _sentence(e))
            continue
        if row["started_at"]:
            plan.times.append(row["started_at"])
        if row["show_id"] in seen:
            plan.dup += 1
            plan.warn(n, "The same show appears twice in this file; the second line was skipped.")
            continue
        seen.add(row["show_id"])
        old = conn.execute("SELECT * FROM shows WHERE show_id=?", (row["show_id"],)).fetchone()
        given = {k: val for k, val in row.items() if k != "show_id" and val is not None}
        if old is not None and (
                (old["source"] == "whatnot_api" and old["analytics_status"] == "GENERATED")
                or all(old[k] == val for k, val in given.items())):
            plan.dup += 1
            continue
        plan.new += 1
        todo.append((row["show_id"], given, old is None))
        plan.show(dict(row))

    def apply(conn, import_id):
        stamp = iso(now)
        for sid, given, _ in todo:
            if conn.execute("SELECT 1 FROM shows WHERE show_id=?", (sid,)).fetchone() is None:
                conn.execute("INSERT INTO shows(show_id, source, first_seen_at, updated_at) VALUES(?,?,?,?)",
                             (sid, SOURCE, stamp, stamp))
            sets = dict(given)
            if "started_at" in sets:
                sets["started_estimated"] = 0
            sets["updated_at"] = stamp
            conn.execute("UPDATE shows SET " + ", ".join(f"{k}=?" for k in sets) + " WHERE show_id=?",
                         (*sets.values(), sid))
    plan.actions.append(apply)


# ---------------------------------------------------------------- show report -> orders + order_items
_STATUS_WORDS = {"canceled": "cancelled", "cancelled": "cancelled", "canceling": "cancelled",
                 "cancelling": "cancelled", "failed": "failed", "refunded": "cancelled"}
_FORMAT_WORDS = {"auction": "auction", "buy it now": "buy_it_now", "buy now": "buy_it_now", "bin": "buy_it_now",
                 "direct order": "buy_it_now", "giveaway": "giveaway"}


def _show_report_row(v):
    oid = v.get("order_id", "")
    if not oid or oid == "-":
        raise ValueError("no order number")
    status = _snake(v.get("status", ""))
    status = _STATUS_WORDS.get(status, status)
    flag = norm(v.get("dropped", ""))
    if flag in ("true", "yes", "y", "1", "cancelled", "canceled"):
        status = "cancelled"
    elif flag == "failed":
        status = "failed"
    return {"order_id": oid, "title": v.get("title", "")[:300] or None,
            "quantity": _whole(v.get("quantity", "")), "price": _money(v.get("price", "")),
            "subtotal": _money(v.get("subtotal", "")), "shipping": _money(v.get("shipping", "")),
            "tax": _money(v.get("tax", "")), "total": _money(v.get("total", "")),
            "time": _when(v.get("time", "")), "status": status,
            "format": _FORMAT_WORDS.get(norm(v.get("format", ""))),
            "show_id": v.get("show_id", "") or None, "show_title": v.get("show_title", "")[:300] or None,
            "sku": v.get("sku", "")[:100] or None}


def _plan_show_report(conn, plan, header, body, now):
    hnorm = [norm(h) for h in header]
    colmap = _show_colmap(hnorm)
    used = set(colmap.values())
    known = {a for names in SHOW_ALIASES.values() for a in names}
    plan.unrecognised = [header[i] for i, h in enumerate(hnorm)
                         if h and i not in used and h not in known and "buyer" not in h
                         and "description" not in h]
    orders, cancelled = {}, 0
    dropped_now = {}        # order already saved as a sale, now cancelled or failed in this file -> new status
    for n, raw in body:
        plan.total += 1
        try:
            row = _show_report_row(_cells(colmap, raw))
        except ValueError as e:
            plan.problem(n, _sentence(e))
            continue
        if row["time"]:
            plan.times.append(row["time"])
        oid = row["order_id"]
        if oid not in orders:
            old = conn.execute("SELECT status FROM orders WHERE order_id=?", (oid,)).fetchone()
            orders[oid] = {"known": old is not None, "old_status": old["status"] if old else None, "lines": []}
        if orders[oid]["known"]:
            plan.dup += 1
            # A later download of the same report can show an order that has since been cancelled or has
            # failed. That is the one thing a known order takes from a file: cancelled orders never count.
            if row["status"] in ("cancelled", "failed") and orders[oid]["old_status"] not in ("cancelled",
                                                                                              "failed"):
                if dropped_now.get(oid) != "cancelled":
                    dropped_now[oid] = row["status"]
            continue
        plan.new += 1
        orders[oid]["lines"].append(row)
        if row["status"] in ("cancelled", "failed"):
            cancelled += 1
        plan.show({k: row[k] for k in ("order_id", "title", "quantity", "price", "time", "status", "format",
                                       "show_id")})
    new_orders = {oid: o["lines"] for oid, o in orders.items() if o["lines"]}
    has_show = any(line["show_id"] for lines in new_orders.values() for line in lines)
    plan.extra = {"orders_new": len(new_orders), "cancelled_rows": cancelled,
                  "orders_now_cancelled": len(dropped_now)}
    if dropped_now:
        plan.note = ("%d order%s already saved %s cancelled or failed in this file and will no longer count as "
                     "a sale." % (len(dropped_now), "" if len(dropped_now) == 1 else "s",
                                  "is now" if len(dropped_now) == 1 else "are now"))
    if new_orders and not has_show:
        plan.warn(0, "This file does not say which show it belongs to, so its sales are saved but not tied to a "
                     "show.")

    def first(lines, key):
        return next((ln[key] for ln in lines if ln[key] is not None), None)

    def apply(conn, import_id):
        stamp = iso(now)
        for oid, status in dropped_now.items():     # only the status changes; a cancelled order stays cancelled
            conn.execute("UPDATE orders SET status=?, fetched_at=? "
                         "WHERE order_id=? AND (status IS NULL OR status NOT IN ('cancelled','failed'))",
                         (status, stamp, oid))
        for oid, lines in new_orders.items():
            prices = [ln["price"] for ln in lines if ln["price"] is not None]
            subtotal = first(lines, "subtotal")
            if subtotal is None and prices:
                subtotal = sum(prices)
            statuses = {ln["status"] for ln in lines if ln["status"]}
            status = "cancelled" if "cancelled" in statuses else ("failed" if "failed" in statuses
                                                                  else first(lines, "status"))
            times = [ln["time"] for ln in lines if ln["time"]]
            conn.execute("INSERT INTO orders(order_id, show_id, status, transaction_type, subtotal_cents, "
                         "shipping_cents, tax_cents, total_cents, created_at, source, fetched_at) "
                         "VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(order_id) DO NOTHING",
                         (oid, first(lines, "show_id"), status, first(lines, "format"), subtotal,
                          first(lines, "shipping"), first(lines, "tax"), first(lines, "total"),
                          min(times) if times else None, SOURCE, stamp))
            for i, ln in enumerate(lines, start=1):
                conn.execute("INSERT INTO order_items(order_id, line_no, title, quantity, unit_price_cents, sku, "
                             "source) VALUES(?,?,?,?,?,?,?) ON CONFLICT(order_id, line_no) DO NOTHING",
                             (oid, i, ln["title"], ln["quantity"], ln["price"], ln["sku"], SOURCE))
            sid = first(lines, "show_id")
            if sid and conn.execute("SELECT 1 FROM shows WHERE show_id=?", (sid,)).fetchone() is None:
                conn.execute("INSERT INTO shows(show_id, title, started_at, started_estimated, source, "
                             "first_seen_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                             (sid, first(lines, "show_title"), min(times) if times else None,
                              1 if times else 0, SOURCE, stamp, stamp))
    plan.actions.append(apply)


_PLANNERS = {"whatnot_weekly": _plan_weekly, "whatnot_show_report": _plan_show_report,
             "whatnot_livestreams_report": _plan_livestreams}


# ---------------------------------------------------------------- preview and commit
def _refusal(file_name, message):
    return {"ok": False, "kind": None, "kind_label": "Unknown file",
            "file_name": os.path.basename(str(file_name or "").replace("\\", "/"))[:200],
            "rows_total": 0, "rows_new": 0, "rows_dup": 0, "rows_bad": 0, "problems": [], "warnings": [],
            "sample": [], "date_from": None, "date_to": None, "unrecognised_columns": [], "message": message}


def _make_plan(conn, file_name, data, now, table=None):
    table = table or parse(data)            # the file is read once; a caller that already read it passes it in
    if table.too_many or table.header is None:
        raise ValueError(table.error)
    header, body, kind = table.header, table.body, table.kind
    if kind is None:
        raise ValueError(why_not(data, table))
    plan = _Plan(kind, file_name, table.sha)
    plan.already = conn.execute("SELECT id, file_name, imported_at FROM imports WHERE sha256=? ORDER BY id LIMIT 1",
                                (plan.sha,)).fetchone()
    _PLANNERS[kind](conn, plan, header, body, now)
    if plan.already is not None:            # the very same file again: everything in it is a duplicate
        plan.dup += plan.new
        plan.new = 0
        plan.sample = []
        plan.actions = []
        plan.note = ""
        for k in ("shows_new", "orders_new", "orders_now_cancelled"):
            if k in plan.extra:
                plan.extra[k] = 0
    return plan


def preview(conn, file_name, data, now=None, table=None) -> dict:
    """Dry run: what commit() would do. Writes nothing."""
    try:
        plan = _make_plan(conn, file_name, data, now or now_utc(), table)
    except ValueError as e:
        return _refusal(file_name, str(e))
    return plan.result(conn)


def commit(conn, file_name, data, now=None, table=None) -> dict:
    """Import the file: all good rows in one transaction, or nothing. Adds "import_id" to the result.
    Nothing of the file itself is kept: only its sha256, in `imports`."""
    now = now or now_utc()
    try:
        plan = _make_plan(conn, file_name, data, now, table)
    except ValueError as e:
        return dict(_refusal(file_name, str(e)), import_id=None)
    res = plan.result(conn)
    if plan.already is not None:
        res["import_id"] = plan.already["id"]
        return res
    if plan.new == 0 and plan.dup == 0:
        res["ok"] = False
        res["import_id"] = None
        res["message"] = "Nothing was imported: " + res["message"]
        return res
    run_id = db.start_run(conn, SOURCE)
    try:
        with conn:
            cur = conn.execute("INSERT INTO imports(kind, file_name, sha256, imported_at, rows_new, rows_dup, "
                               "rows_bad, raw_path) VALUES(?,?,?,?,?,?,?,?)",
                               (plan.kind, plan.file_name, plan.sha, iso(now), plan.new, plan.dup, plan.bad,
                                None))          # no copy of a Whatnot file is kept (buyer names, addresses)
            import_id = cur.lastrowid
            for action in plan.actions:
                action(conn, import_id)
    except Exception as e:
        db.finish_run(conn, run_id, ok=False, rows=0,
                      error=f"The import of {plan.file_name} failed and nothing was saved ({type(e).__name__}).")
        raise
    db.finish_run(conn, run_id, ok=True, rows=plan.new, detail={"import_id": import_id, "kind": plan.kind})
    res["import_id"] = import_id
    res["message"] = "Imported. " + res["message"]
    return res
