# REPORT S1: Whatnot collector and Whatnot file importers

Station S1, 2026-12-03. Status: **done, all tests pass.**

## What was built

| File | What it does |
|---|---|
| `wna/collect/whatnot.py` | Source `whatnot_api`. `token_status`, `set_token`, `clear_token`, `sync`, `LivePoller`. |
| `wna/importers/__init__.py` | The registry: `detect`, `preview`, `commit` (plus `kinds()`). Trends files go to `trends_csv`, imported only when needed. |
| `wna/importers/whatnot_csv.py` | Kinds `whatnot_weekly`, `whatnot_show_report`, `whatnot_livestreams_report`. |
| `tests/test_whatnot_api.py`, `tests/test_whatnot_import.py`, `tests/test_whatnot_support.py` | 63 tests and their helpers (fake web opener, temp data folder). |
| `tests/fixtures/whatnot/` | `api_replies.json` (saved API replies) and 7 hand-made CSV files. Every id, title and name is made up. |

No shared file was changed (`paths.py`, `timeutil.py`, `schema.sql`, `db.py`, `fetch.py` untouched).

### The collector (`sync`)
- Shows: pages `/shows` for ended, stopped, cancelled, live and scheduled, 50 a page.
- Show numbers: `/analytics/shows/{id}` for ended or stopped shows without final numbers. Numbers are only stored
  when Whatnot says `GENERATED`. A show still `PENDING` is asked again for 7 days after it ended, then left.
  `full=True` asks again regardless.
- Orders: the first run walks `/orders` oldest first and saves its place after every page
  (`whatnot_api.orders_cursor`), so a run that dies continues where it stopped. After that
  (`whatnot_api.orders_backfill_done` = 1) runs read newest first.
- Order items: `/orders/{id}/items` for new orders that are not cancelled or failed. The orders still owed their
  items are kept as one small `meta` row each (`whatnot_api.items_todo.<order id>`), so this also survives a crash.
- Everything is an upsert: running twice adds nothing (tested).
- No token: `ok False`, "No Whatnot token yet: add one in Settings.", one failed run a day at most.
- Failures give plain messages: token refused (401), missing permission named (403 missing-scope), told to slow
  down (429), no internet, Whatnot's own error (5xx), answer in an unexpected form. A missing permission on one
  part (say show numbers) does not stop the other parts (orders still come in).
- Safety: only `https://api.whatnot.com`, no redirects followed, 0.5 s between requests, token never in a message,
  log or database (tested by searching the whole database for it). Buyer names never stored: `buyer_key` is the
  salted hash from the contract (tested the same way).

### LivePoller
`start()`, `stop()`, `state()` as in the contract, plus `poll_once(now=None)` (one look, used by the thread and the
tests). Looks for a live show every 60 s; while live reads the newest orders every `poll_seconds`. Only paid
statuses count; cancelled and failed are dropped; others are listed but not counted until paid. A show must be
missing two looks in a row before it counts as ended. New orders are also written to `orders`.

### Importers
- Preview never writes (tested: no rows, no raw file). Commit is one transaction. Raw file kept as
  `raw/imports/<sha256>.csv`. The same file again (any name) is all duplicates and returns the first `import_id`.
- Weekly report: both header spellings, and the API's `seller_financial_report` headers. UTF-8 with or without BOM,
  UTF-16 (with or without BOM, comma or tab separated), cp1252. Duplicates by `Ledger Transaction ID`, else order
  id + type + amount (two real identical rows in one file stay two rows). Refund rows are kept as their own rows
  linked by order id. Blank cells are stored as "no data" (NULL), never 0. Only `Buyer State` is read.
- Weekly rows create `shows` (title, `started_at` = earliest order, `started_estimated=1`, source `whatnot_csv`)
  and never touch a show the API already has.
- Show report: headers matched by a list of likely names plus loose patterns; unknown columns are listed in the
  result. Goes to `orders` and `order_items`. Cancelled / failed rows get that status, so they never count.
- Livestreams report: fills the show numbers in `shows`. A show the API already has final numbers for is a
  duplicate (API wins).
- An unknown file is refused with a plain message and `"ok": False, "kind": None` (never an exception). The
  buyer's purchase history and the Ledger export get their own messages.

## Tests

Command (from the project folder): `python -m unittest discover -s tests`

- My files only (`-p "test_whatnot_*.py"`): **63 tests, all pass** (about 5 s).
- Whole project at the time of writing: **220 tests, all pass** (about 26 s). No test of another station failed.
- No test touches the network: the fake opener fails the test on any request that is not
  `https://api.whatnot.com/seller-api/rest/v2/...` with the test token's header, or that nobody expected.
- The run prints some harmless `ResourceWarning: Implicitly cleaning up <HTTPError ...>` lines (made-up error
  replies that Python tidies up by itself). They are not failures.

Covered, API: normal paging (2 pages of shows, 2 of orders), empty account, changed shape (missing fields, unknown
status, items with no id, a list that is not a list, a page that is not JSON, GENERATED without numbers, a cursor
that never ends), 429 then success, 429 that never stops, 401, 403 missing-scope (on show numbers and on shows),
network failure (saved data kept), 503, a show not yet GENERATED (retried, then left after a week, then filled),
resume after a crash half way, a saved place Whatnot no longer accepts, no token (one failed run a day), a damaged
token file, a later cancellation, `full=True`. LivePoller: no token, not live, live with paid / pending / cancelled
/ giveaway orders, show ending, real start time, errors, thread start and stop.

Covered, imports: good weekly file, capitals spelling, overlapping weeks, UTF-16 (3 variants), cp1252, UTF-8 BOM,
bad rows (6 kinds), same file twice, renamed copy, same rows re-saved, refunds, cancellations, show report,
livestreams report, API data not overwritten, header-only file, unknown CSV, purchase history, Ledger export,
empty and junk bytes.

## Not done

- **The optional `analytics_overview_report` into `account_days`.** It needs a POST to `/reports`, and the shared
  Fetcher only does GET. The request body for `POST /reports` was also not on the docs pages I could read. Nothing
  writes `account_days` yet.
- **Nothing was tried against the real API** (by the rules: no token yet). Field names come from the public docs
  read on 2026-12-03. Two things were not confirmed there and are read defensively: the exact layout of an order
  item (the code takes the title from `purchased_item.title` or `title`, the price from `unit_price`), and the
  literal body of a 403 (the code accepts `type: missing-scope` and/or `required_scopes`).
- A show that was `live` or `scheduled` and then deleted on Whatnot stays in the table with its last status.
- The real Show Report CSV has never been seen (Whatnot does not publish its columns); the importer is built from
  the likely names in Card_Business's notes. It needs one real file from the owner to confirm.

## Contract questions

1. **Order re-check window.** The contract says later runs read newest first "until an already-known unchanged
   order". I read a bit further: until a page has nothing new or changed AND its orders are older than 14 days.
   Reason: orders are listed by creation time, so stopping at the first unchanged one would miss an order that
   was cancelled a few days later. Costs a handful of extra requests a day. Say if you want the strict rule.
2. **Extra values in `shows.analytics_status`.** Besides Whatnot's own words (GENERATED, PENDING, NOT_ENDED,
   WILL_NOT_BE_CALCULATED) I store `NOT_FOUND` (Whatnot answered 404 for that show) and `UNKNOWN` (status missing
   in a valid answer), so those shows are not asked for again forever. S3 should treat anything but GENERATED as
   "no numbers".
3. **Extra keys in results** (all additive): `sync` also returns `token`, `stats`, and `missing_scopes` when a
   permission is missing. Import results also carry `ok`, `file_name`, `warnings` (rows kept but worth a look),
   `unrecognised_columns`, and per kind `shows_found` / `shows_new` / `refund_rows` / `orders_new` /
   `cancelled_rows`. LivePoller's `show` also has `started_estimated` (true when the start time is "when this app
   first saw it live", because Whatnot had not given the real one yet).
4. **`date_from` / `date_to`** in import results are local days (`YYYY-MM-DD` in the owner's time zone), not UTC
   times. The contract does not say which.
5. **Show Report with no show id.** If the file has no show column, its orders are saved with `show_id` empty (the
   result says so in `warnings`). I did not guess the show from the file name. If the real file turns out to have
   no show column, the Import page could ask the owner which show it is.
6. **Show Report prices.** `orders.subtotal_cents` = the file's subtotal column if it has one, else the sum of its
   "sold price" cells; `order_items.unit_price_cents` = the "sold price" cell as written. Whether that cell is per
   item or per line when quantity is above 1 is unknown until a real file is seen.
7. **Weekly files do not write `orders`**, only `ledger` and `shows` (section 3 says analysis falls back to ledger
   rows). Livestreams-report rows do not set `analytics_status` (the file does not carry Whatnot's status word).
8. **Shared Fetcher and redirects.** My own default fetcher follows no redirects at all. If `run.py` ever passes
   in a shared `Fetcher`, that one allows same-host https redirects; still only `api.whatnot.com`, but not
   strictly "no redirects". Today `run.py` calls `whatnot.sync(conn)` with no fetcher, so this does not arise.
