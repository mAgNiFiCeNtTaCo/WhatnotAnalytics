# WhatnotAnalytics contract

The rulebook every build station follows. Written 2026-12-03 by the orchestrator. Read PLAN.md (what and why)
and DATA_SOURCES.md (sources and their rules) first. If something here is wrong or missing, write it under
"Contract questions" at the end of your station report instead of silently doing something else.

## 0. Ground rules

- Python 3.14 **standard library only**, plus `py7zr` (installed, approved by the owner, only for TCGCSV archives).
  No other installs. Plain HTML/CSS/JS in `web/`, no build step, nothing loaded from the internet by the page
  (charts drawn as inline SVG).
- Other projects in `D:\ClaudeProjects` are **read only**. Copy code into this project, never import across
  projects. Never open secrets of other projects (Whatnot_Borders `data/whatnot-token.txt`, any phone.json,
  remote.json, webhook, .env). This app's own token lives in `paths.token_path()`: only `wna/collect/whatnot.py`
  reads or writes it, it is never printed, logged, returned by the server, or sent anywhere but
  `https://api.whatnot.com`.
- **Never invent data.** NULL / None = no data, shown as "no data", never as 0. A stream with 0 sales IS data
  (0). Gaps stay gaps. Estimates are labelled estimates and carry a range.
- Store times as UTC text `YYYY-MM-DDTHH:MM:SSZ` (`timeutil.iso`), money as whole cents (int; parse money with
  `decimal.Decimal`, never float). Show local time with `timeutil.to_local(dt, db.tz(conn))`. Weeks run Monday to
  Sunday in local time (`timeutil.week_start`, `local_week_bounds_utc`).
- No personal data about buyers: never store buyer names, usernames or addresses. `orders.buyer_key` is a salted
  SHA-256 of the buyer's id (salt in `meta['buyer_salt']`, made once with `secrets.token_hex(16)`), only to count
  repeat buyers. Import `Buyer State` only (in `ledger.buyer_state`).
- Polite collection: every web request goes through `wna.fetch.Fetcher`. TCGCSV: >= 100 ms between requests,
  < 10,000 a day, check `last-updated.txt` before a daily run, never download the same archive twice. Whatnot API:
  <= 2 requests a second (well under the 10/s limit), honour `Retry-After`. Never scrape whatnot.com, Konami,
  Reddit, YouTube or Google Trends.
- A source that fails, changes shape or rate-limits: retry with back-off (Fetcher does), keep the last good data,
  record the run as failed with a plain-words error (`db.finish_run(..., ok=False, error=...)`), never crash the
  whole run, never write rows built from an answer that failed validation.
- Plain words in every message the owner can see (errors, page text). No jargon without a short explanation.
- Tests: `python -m unittest discover -s tests` from the project folder, standard library only, **no network**
  (saved replies in `tests/fixtures/`), temp data folder via the `WNA_DATA` environment variable, test ports
  5592-5599, clean up afterwards. Never touch the live data folder or the live NewsBot database in tests (point
  `WNA_NEWSBOT_DB` at a fixture file).
- Keep double quotes out of nodeterm command lines. Don't restart or kill anything you didn't start.

## 1. Files and owners

Already written by the orchestrator (shared; change only additively and say so in your report):
`wna/paths.py`, `wna/timeutil.py`, `wna/schema.sql`, `wna/db.py`, `wna/fetch.py`.

| Station | Owns (creates and edits) |
|---|---|
| S1 Whatnot | `wna/collect/whatnot.py`, `wna/importers/whatnot_csv.py`, `wna/importers/__init__.py` (the registry), `tests/test_whatnot_*.py`, `tests/fixtures/whatnot/` |
| S2 Market + calendar | `wna/collect/tcgcsv.py`, `wna/collect/newsbot.py`, `wna/collect/calendar.py`, `wna/importers/trends_csv.py`, `wna/run.py`, `tests/test_tcgcsv.py`, `tests/test_newsbot.py`, `tests/test_calendar.py`, `tests/test_trends.py`, `tests/test_run.py`, `tests/fixtures/tcgcsv/`, `tests/fixtures/newsbot/`, `tests/fixtures/trends/` |
| S3 Analysis | everything in `wna/analysis/`, `tests/test_analysis_*.py`, `tests/fakedata.py` (a shared builder of hand-made databases: slow, normal, busy, empty, gappy) |
| S4 App | `wna/server.py`, `wna/phone.py`, `wna/notes.py`, `web/`, `launch.pyw`, `tools/install.py`, `tools/phone_firewall.py`, `tools/make_icon.py`, `tests/test_server.py`, `tests/test_notes.py` |

Shared tables: each station writes only the tables of its sources (S1: shows, orders, order_items, ledger,
account_days, imports for Whatnot files; S2: tcg_*, events, trends, imports for Trends files; S4: category_notes,
settings; everyone: runs, meta via db.py). S3 only reads.

## 2. Collector interface (S1, S2)

Each collector module exposes:

```python
def sync(conn, fetcher=None, now=None, **opts) -> dict:
    """Collect what is new. Records its own run (db.start_run / db.finish_run) under its source name.
    Returns {"ok": bool, "rows": int, "message": "plain words", ...}. Never raises for an expected failure
    (network down, 4xx/5xx, changed shape); raises only for programming errors."""
```

Resumable: progress (cursors, which archive days are done, last order id seen) lives in `meta` under keys
prefixed with the source name (`whatnot_api.orders_cursor`, `tcgcsv_archive.done_days`, ...). A run that dies
half way continues next time; rows are written with INSERT ... ON CONFLICT (upsert), so re-running never doubles
anything.

### S1: `wna/collect/whatnot.py` (source `whatnot_api`)
- `token_status() -> {"set": bool, "looks_valid": bool}`; `set_token(text) -> (ok: bool, message)`;
  `clear_token()`. Shape check like Whatnot_Borders' loader (`wn_` + 10-400 of `[A-Za-z0-9_-]`, strip a leading
  `Bearer `). The token is written with no other content, read at most 1,024 bytes.
- `sync(conn, fetcher=None, now=None, full=False)`: pages `/shows` for ended, stopped, cancelled (and live,
  scheduled for the calendar), fetches `/analytics/shows/{id}` for shows whose numbers are missing or not yet
  `GENERATED` (re-try those for up to 7 days after the show), pages `/orders` (oldest first on the first full
  run, then newest first until a page with nothing new that is older than the last walk that FINISHED minus 14
  days; an unfinished walk is remembered in `whatnot_api.orders_recent_walk` and finished first, the time of the
  last finished walk is `whatnot_api.orders_clean_at`), fetches `/orders/{id}/items` for new orders.
  Without a token: returns ok False with message "No Whatnot token yet: add one in Settings." and records a
  failed run only once a day (not every page view). Missing scope (403 missing-scope): plain message naming the
  permission to tick. Only `https://api.whatnot.com` is ever contacted, no redirects.
  Optional: request the `analytics_overview_report` (needs write:reports) into `account_days`; skip quietly when
  the scope is missing.
- `class LivePoller(conn_factory, fetcher=None, poll_seconds=15)`: `start()`, `stop()`, `state() -> dict`:
  `{"token": bool, "live": bool, "show": {"show_id", "title", "started_at"} | None, "orders": [{"order_id",
  "created_at", "status", "transaction_type", "subtotal_cents"}], "paid_count", "paid_cents", "giveaways",
  "checked_at", "error": str|None}`. Looks for a live show every 60 s; while live, new orders every
  `poll_seconds`. Paid statuses only count (`pending_fulfillment, completed, shipped, delivered, fulfilled,
  partially_fulfilled`); cancelled/failed are dropped, others re-checked. Writes new orders into `orders` too.
  Runs in a daemon thread, only while the server runs.

### S1: `wna/importers/` (registry + Whatnot files)
- `wna/importers/__init__.py`: `detect(file_name, data: bytes) -> kind | None`, `preview(conn, file_name, data)
  -> dict`, `commit(conn, file_name, data) -> dict`, dispatching to `whatnot_csv` or `trends_csv` by kind.
- Preview / commit result: `{"kind", "kind_label", "rows_total", "rows_new", "rows_dup", "rows_bad",
  "problems": [{"row": n, "reason": "plain words"}] (first 50), "sample": [up to 10 dicts of what will be
  stored], "date_from", "date_to", "message"}`; commit adds `"import_id"`. Preview never writes. Commit is one
  transaction: all good rows or nothing. **No copy of a Whatnot file is kept** (changed 2026-12-03, review R2:
  these reports hold buyer names, usernames and addresses, and the privacy rule in section 0 wins): only the
  file's sha256 goes into `imports`, `raw_path` stays NULL. Google Trends files (no personal data) may still be
  copied to `paths.raw_dir('imports')` named by sha256.
  A file already imported (same sha256) previews as all duplicates. A file is read into a table once per
  request (`whatnot_csv.parse`; detect and preview / commit share it) and a file with more than 200,000 rows is
  refused with a plain message (`ok` False, `kind` None).
- Whatnot kinds: `whatnot_weekly` (Seller Weekly Orders Report; both header spellings, e.g. `Order Placed At UTC`
  and `ORDER_PLACED_AT_UTC`; UTF-8 with or without BOM, UTF-16, cp1252), `whatnot_show_report` (Show Report CSV,
  columns not published: map by fuzzy header names, keep what is recognised, report what is not),
  `whatnot_livestreams_report` (the API's per-show CSV). Duplicates by `Ledger Transaction ID`, else order id +
  type + amount. Refund rows reduce the order they belong to (keep both rows; analysis nets them). Cancelled
  orders never count as sales. Weekly rows also upsert `shows` (show_id + title, `started_at` = earliest order
  time, `started_estimated=1`, source `whatnot_csv`) unless the API already has that show.
  Copy the header normaliser and alias ideas from Card_Business `app/whatnot_import.py` and
  `docs/WHATNOT_EXPORTS.md` (read only).

### S2: `wna/collect/tcgcsv.py` (sources `tcgcsv_daily`, `tcgcsv_archive`)
- Categories: Yu-Gi-Oh 2, Pokemon 3, One Piece 68 (`CATEGORIES = {"yugioh": 2, "pokemon": 3, "onepiece": 68}`).
- `sync(conn, ...)` (daily): read `https://tcgcsv.com/last-updated.txt`; skip if already have that day. Refresh
  groups per category (weekly is enough), products for groups published in the last 3 years plus upcoming
  (weekly, or when a group is new), prices for those groups daily. Classify each product: `kind` in box, case,
  pack, bundle, tin, deck, collection, single, other; `is_sealed`. Store prices for sealed products, and for
  singles only when market price >= $10 (chase cards). Keep the database under ~300 MB: daily rows older than
  180 days are thinned to one day a week (Wednesday, the backfill's weekday) by `thin_old_prices`, at most 14
  days per daily run. The source counts as stale when the newest saved price day is more than 2 days old, even
  when the runs say ok (`db.FRESHNESS`, `source_status` field `data_day`).
- `backfill(conn, fetcher=None, weekday=2, start='2024-02-08', max_archives=None, stop=None)` (source
  `tcgcsv_archive`): one archive per week (default Wednesday) from `https://tcgcsv.com/archive/tcgplayer/
  prices-YYYY-MM-DD.ppmd.7z`, each downloaded ONCE to `paths.raw_dir('tcgcsv')`, extracted with py7zr, only the
  three categories' price files read, rows stored with source `tcgcsv_archive` for products already known in
  `tcg_products` (products unknown to us are skipped), archive deleted after extraction, the day marked done in
  meta. Resumable, stoppable (`stop` is a threading.Event), at least 2 s between archive downloads. Inspect one
  real archive's layout first and save a tiny fixture made from it (a few products) in `tests/fixtures/tcgcsv/`.
- Price index helpers belong to S3, not here.

### S2: `wna/collect/newsbot.py` (source `newsbot`)
- Opens NewsBot read-only (`db.connect_newsbot_ro()`), copies into `events`: set releases (`sets.tcg_date`,
  kind `release`, weight 1 for kind core, 0.6 tin/deck/special, 0.3 other/reprint; game yugioh), current TCG
  banlist date (`meta.konami_tcg_banlist_date`, kind `banlist`), tournaments (`events` table: YCS -> `ycs`,
  WCQ Regional -> `regional`, others `tournament`; NA region only for weight 1, others 0.3). Missing database or
  changed shape: failed run with a plain message, events kept.

### S2: `wna/collect/calendar.py` (source `calendar`)
- `sync(conn, now=None, years_back=3, years_ahead=1)`: rule events with `source='rules'`: US federal holidays
  (real date, not the observed day), Black Friday, Cyber Monday, Christmas run-up (Dec 1-24), Dec 26-31, tax
  refund season (Feb 15 - Apr 15), paydays (1st and 15th, moved to the working day before; Fridays as kind
  `payday` weight 0.3), Social Security Wednesdays (2nd/3rd/4th, weight 0.2), known Whatnot promo days
  (2026-11-27 to 2026-11-30, kind `promo`). TCGCSV `publishedOn` releases for Pokemon and One Piece groups
  (kind `release`, game pokemon/onepiece).
- `add_owner_event(conn, kind, title, start_date, end_date=None, game='yugioh') -> id` and
  `delete_owner_event(conn, id)` (only `created_by='owner'` rows) for banlist / YCS dates typed in by hand.

### S2: `wna/importers/trends_csv.py`
- Kind `google_trends`: Google Trends CSV exports (the old `Category: ...` + blank line + `Week,term: (United
  States),...` layout and the newer `Time,...` layout; daily, weekly or monthly rows). `<1` -> 0.5 with
  `below_one=1`. Map terms to `game` by keywords (yu-gi-oh/yugioh -> yugioh, pokemon/pokémon -> pokemon, one
  piece -> onepiece, sports card -> sports, whatnot -> whatnot). Same preview/commit functions and result shape
  as section 2 (S1's registry calls `trends_csv.detect/preview/commit`).

### S2: `wna/run.py`
- `python -m wna.run [--only SOURCE[,SOURCE]] [--backfill] [--quiet]`: one collection pass in this order:
  calendar, newsbot, tcgcsv daily, whatnot_api; `--backfill` then continues the TCGCSV archive backfill for at
  most 30 minutes per run. A lock file (`paths.lock_path()`, stale after 2 h) stops two runs at once. Sets the
  process to below-normal priority on Windows (ctypes `SetPriorityClass`, `BELOW_NORMAL_PRIORITY_CLASS`). Each
  collector isolated: one failing never stops the others. Writes a short log to `data/collect.log` (rotated at
  1 MB; never the token). Also `collect_all(conn_factory, backfill=False, stop=None) -> list[dict]` for the
  server's "Collect now" button.

## 3. Analysis interface (S3)

All functions take an open connection and an optional `now` (aware UTC datetime, for tests), only read, and
return JSON-ready dicts. Every top-level result carries:

```json
{"status": "ok | not_enough_data | no_data",
 "need_days": null,
 "message": "plain words when status is not ok",
 "estimate": true,
 "sources": [{"source": "tcgcsv_daily", "label": "...", "last_updated": "2026-12-03T20:05:00Z",
              "stale_since": null}],
 "generated_at": "2026-12-03T21:00:00Z"}
```

Modules and functions (the server maps each to one URL):

| Function | URL | Payload beyond the envelope |
|---|---|---|
| `verdict.overview(conn, now=None)` | `/api/overview` | `headline` (one plain sentence like the example in PLAN.md), `category` {status, need_days, verdict: slower/normal/busier/null, score_z, change_pct, confidence: low/medium/high/null, week_start, sentence, parts: [{key, label, change_pct, z, status, detail, source, last_updated}]}, `me` {status, need_days, verdict: below/usual/above/null, metrics: {peak_viewers, sales_cents, sales_count, impressions: {recent, usual_median, usual_mean, change_pct}}, recent_show_ids, sentence}, `who` {answer: your_streams/category/neither/unknown, sentence}, `best_time` {weekday, hour, label} or null, `next_bump` {title, date, kind, game} or null |
| `category.trends(conn, weeks=52, now=None)` | `/api/category` | `series`: [{key, label, game, unit, estimate, points: [{week_start, value or null}]}] including `price_index_<game>`, `price_heat_<game>`, `breadth_<game>`, `trends_<game>`, `notes_live_shows_<game>`, `notes_top_viewers_<game>`, `my_impressions_per_hour`; `notes_by_hour`: [{weekday, hour, live_shows_median, top_viewers_median, notes}] |
| `me.streams(conn, weeks=12, now=None)` | `/api/me` | `shows`: [{show_id, title, started_at, started_local (text), started_estimated, weekday, hour, minutes, peak_viewers, distinct_viewers, impressions, sales_count, sales_cents, avg_price_cents, sell_through_pct, orders_per_100_viewers, zero_sales, competition_live_shows, category_change_pct, vs_usual: {peak_viewers_pct, sales_cents_pct}, outlier, outlier_reason}], `usual` {shows, peak_viewers_median/mean, sales_cents_median/mean, sales_count_median/mean} |
| `besttimes.heatmap(conn, now=None)` | `/api/besttimes` | `cells`: 7 x 24 [{weekday (0 = Monday), hour, shows, notes, score or null, sales_per_hour_cents, peak_viewers_median, competition_median, status: ok/few/no_data}], `top`: [{weekday, hour, label, score}] (up to 3) |
| `products.summary(conn, now=None)` | `/api/products` | `rising`, `falling`: [{product_id, name, game, kind, set_name, market_cents, change_pct_4w}], `chase_rising` (singles), `my_best_sellers`: [{title, count, sales_cents}] (last 8 weeks), `upcoming`: events |
| `forecast.forecast(conn, weeks=4, now=None)` | part of `/api/future` | `method` (plain sentence), `series`: [{key: my_sales_cents / my_peak_viewers / category_price_index_yugioh, label, history: [{week_start, value}], points: [{week_start, low, mid, high}]}], `calendar_effects`: [{kind, multiplier, examples}] |
| `future.future(conn, days=60, now=None)` | `/api/future` | `events`: [{id, kind, title, start_date, end_date, game, weight, source, created_by}], `forecast`: forecast() |
| `live.view(conn, poller_state, now=None)` | `/api/live` | poller state plus `minutes_in`, `usual_at_this_point` {sales_count_median, sales_cents_median, shows} or null |
| `export.table(conn, name, now=None) -> (headers: list[str], rows: list[list])` | `/api/export/<name>.csv` | names: shows, orders, category_weekly, price_index, trends, notes, besttimes, forecast, events. No buyer data |

Rules S3 must follow (details in PLAN.md section 4):
- **Your usual** = median (and mean beside it) of shows in the previous `baseline_weeks` (setting, 8), excluding
  outliers; outlier = modified z-score > 3.5 on sales_cents or peak_viewers (`0.6745 * (x - median) / MAD`), or a
  show on a release / promo day flagged as such. Need >= 4 baseline shows, else not_enough_data with need_days
  from the owner's stream frequency.
- **Category heat** (changed 2026-12-03 after review R1, station F2): the score is built from OUTSIDE signals
  only: `price_heat_yugioh` (chain-linked median weekly ratio of sealed box/bundle/case prices of Yu-Gi-Oh sets
  published within 2 years; needs >= 3 products a week, else null), `trends_yugioh` (newest import covering
  the week; the newest row of an import is dropped when its period holds the import date, a part-week),
  `notes_yugioh` (median live shows in notes vs notes at similar hours, +-2 h; needs >= 2 notes in the week and
  >= 4 before). Weights 1.0, 1.0, 1.5. `my_impressions` (the owner's tile impressions per live hour) is still
  computed and returned as a part with `in_score: false`, weight 0, and in `category.my_impressions`: context
  beside the score; it never moves the score and can only lower the confidence one step when it points the
  other way. No outside signal with a result -> `not_enough_data`, verdict null, `who` = unknown.
  Each part: the week's value vs the median of the 8 weeks before (a % for display), and
  z = (that change - the median of the part's past changes) / the spread of those past changes (1.4826 x MAD,
  26 weeks), limited to +-4. Spread floors: prices 1%, searches 2%, impressions 2%, notes 5%. Combined z
  < -1 = slower, > +1 = busier, else normal. Confidence high: >= 3 outside parts agree in sign with >= 8 weeks
  of history; medium: >= 2 parts, majority agree; low: otherwise.
  **Judged week**: the current week once it has >= 2 outside signals with a result, until then the last
  complete week. The result says so: `week_start`, `week_end`, `is_current_week`, `signals_used`,
  `this_week_signals`, `judged_note`.
  **No blended percent**: `signals_down`, `signals_up`, `median_change_pct` (the median of the outside signals'
  percent changes; `change_pct` is the same number, kept for older readers), `signals_sentence`. A rough guide,
  never worded as a measurement of the category.
  `need_days` counts week by week until a week can be scored (so a long hole is counted); a Google Trends file
  that is too short has `need_days` null, `action: longer_trends_file` and says to download a longer one.
  Also report Pokemon and One Piece price heat so the page can say "all card games" vs "only Yu-Gi-Oh".
- **Me**: BELOW when sales or peak viewers is down 15% or more (`which` names them), ABOVE when one is up 15% or
  more and neither is down 15%, else usual. The two are never averaged. `change_pct` = the change that decided.
- **Who**: me below + category normal/busier -> your_streams; me below + category slower -> category; me
  usual/above -> neither; anything missing -> unknown. Sentences in plain words: which of the owner's numbers
  is down, and the outside signals counted (down / up, median change).
- **Best times**: each show counts for every local hour it covered; per cell the median sales per hour,
  shrunk toward the overall median with k = 2 (`(n*m + 2*M)/(n+2)`). `top` and the overview's `best_time` only
  come from cells with >= 3 scored shows (`status: ok`); otherwise `top` is empty and `top_note` says not enough
  streams in any slot yet. Cells with 1-2 shows stay on the map as `few`. The crowding adjustment
  (`1 / sqrt(cell_competition / overall_competition)`) needs >= 3 notes in the cell and is limited to 0.7-1.4
  (`crowding_factor`). Shows with an estimated length (imported file only) are counted in `shows` but left out
  of the score (`scored_shows`, `length_estimated_shows`). 0 shows and 0 notes = `no_data`.
- **Forecast**: weekly series over weeks the owner streamed (weeks without any stream are not zeros; weeks with
  streams and no sales are zeros). Mid = median of the last 8 streamed weeks x calendar multiplier (median ratio
  of past weeks with that event kind, needs >= 2 examples, else 1.0 and a wider range). A week with several
  event kinds uses the single learned multiplier furthest from 1.00 (`multiplier_from`), never the product.
  Range = 10th-90th percentile of past week/baseline ratios. Needs >= 6 streamed weeks and a stream within the
  last 6 weeks, else not_enough_data (the message says there are no recent streams). Category: price index
  trend over 8 weeks with a residual range.
- Sales count = paid orders that are not giveaways; cancelled/failed never count; refunds (ledger) subtract,
  in the show numbers and in `my_best_sellers`. Ledger types map by an explicit list (order_earnings = sale,
  order_refund / refund = refund); any other type is neither. Prefer API numbers for a show; fall back to
  ledger/CSV rows when the show has no API numbers.
- Overview extras: `best_time` carries `shows`; `best_time_note` (when no slot has 3 shows); `tables_note`
  (one sentence: the recent-streams table covers the last 3 streams, the category table the judged week).

## 4. App interface (S4)

- `python -m wna.server [--port 5590] [--data DIR] [--no-phone] [--open]`: PC page on `127.0.0.1:5590`; phone page
  on the Tailscale address only, port 5591, with a 6-digit PIN (copy the NewsBot / YGOMath phone pattern:
  `tailscale ip -4`, PIN in `paths.phone_path()`, 30-day cookie, 5 wrong tries = 5 minute lock and each further
  lock twice as long (24 hours at most) until a right PIN or New PIN, wrong tries shown in Settings, Host/Origin
  checks, strict CSP). Runs the LivePoller while it runs. Also a once-a-day safety net: if the scheduled task
  hasn't run in 30 h and the server is up, run `collect_all` in a background thread (low priority).
- JSON endpoints: GETs from section 3, plus `GET /api/status` (`db.source_status` + token_status + backfill
  progress + version), `GET/POST /api/notes`, `DELETE /api/notes/<id>`, `POST /api/events` / `DELETE
  /api/events/<id>` (owner events), `POST /api/import/preview` (raw body, file name in `X-File-Name`, max 20 MB;
  returns the preview plus a `preview_id` the server keeps 15 minutes), `POST /api/import/commit {preview_id}`,
  `POST /api/settings/token {token}` / `DELETE /api/settings/token` (PC only, never echoes the token),
  `POST /api/settings {timezone, baseline_weeks}`, `POST /api/collect {backfill: bool}` + `GET /api/collect`
  (progress). Every changing request needs header `X-WNA: 1` and a same-origin Origin.
  The phone may GET everything and POST notes; nothing else.
- Pages (one page app, tabs): Overview, Category, Me vs category, Best times, Products, Future, Live, Notes,
  Import, Settings. Every chart: title, plain-words caption, "Source: ... - updated <local date time>",
  a "stale since <date>" warning when the source is stale, "Estimate" badge and range where estimated, "no
  data" drawn as a gap, and an "Export CSV" link. Overview puts the headline sentence first, big, then the
  numbers and confidence. Works at phone width. Light/dark by system setting.
- `wna/notes.py`: `add_note(conn, noted_at, game, live_shows, top_viewers, note) -> id`, `list_notes(conn,
  days=60)`, `delete_note(conn, id)`; validates numbers (0-100000, NULL allowed for "didn't count").
- `launch.pyw`: start the server hidden (pythonw), open the browser, single instance.
- `tools/install.py [--check] [--uninstall] [--no-task]`: copies the app to `%LOCALAPPDATA%\Programs\
  WhatnotAnalytics`, Desktop + Start menu shortcuts (Whatnot Analytics, Stop Whatnot Analytics), and a Windows
  scheduled task "Whatnot Analytics" daily at 15:30 local, StartWhenAvailable, running `pythonw -m wna.run
  --backfill --quiet` from the installed copy (copy NewsBot's `tools/install.py` approach, read only). The
  station writes and tests it with `--dry-run` only; the orchestrator runs the real install.
- `tools/phone_firewall.py`: prints the one admin command (Tailscale range only, port 5591); runs nothing as admin.

## 5. Station reports

Each station writes `specs/REPORT-<station>.md`: what was built, tests run and their results, what is not done,
contract questions. Then runs `report-outcome` (see your brief).

## Contract questions
(stations add here via their reports; the orchestrator answers)

### Answers (orchestrator, 2026-12-03)
- S1 Q1 (re-check orders until 14 days old): accepted. Q2 (NOT_FOUND / UNKNOWN analytics_status): accepted; analysis
  treats anything but GENERATED as no numbers. Q4: import `date_from`/`date_to` are local days. Q5-Q7: accepted.
- S2: extra keyword options and `tcgcsv.backfill_status(conn)` are part of the contract now (the status page uses it).
- S4 Q1/Q2: the extra S3 fields are part of the contract. Units are a fixed list: `percent`, `cents`, `count`,
  `index`, `index 0-100`, `per hour`, `minutes`. Q3: `overview.headline` = ONE short sentence (the verdict, at
  most ~140 characters, e.g. "Yu-Gi-Oh on Whatnot looks NORMAL this week; your last 3 streams were below your
  usual."); the other sentences go in `overview.headline_details` (list of short sentences). S5 applies this in
  verdict.py and the Overview page. Q4: named above. Q5: refusing a missing Origin is right. Q6: a first collection
  with the app open is fine (the owner approved the daily run and the backfill).
- S3 Q1-Q4: accepted until a real file with a refund is seen (then re-check). Q5: CONTRACT wins (z-score rule);
  PLAN.md will be reworded; `verdict_band_pct` stays unused. Q6: fine.
