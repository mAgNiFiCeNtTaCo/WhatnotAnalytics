# REPORT S2: market prices, NewsBot calendar, calendar rules, Google Trends import, daily run

Written 2026-12-03. Station S2. Outcome: built and tested, nothing left open that blocks the others.

## What was built

| File | What it does |
|---|---|
| `wna/collect/tcgcsv.py` | `sync` (source `tcgcsv_daily`) and `backfill` (source `tcgcsv_archive`), plus `backfill_status`, `classify`, `archive_days` |
| `wna/collect/newsbot.py` | `sync` (source `newsbot`): reads NewsBot read only, copies releases, banlist date, tournaments into `events` |
| `wna/collect/calendar.py` | `sync` (source `calendar`), `add_owner_event`, `delete_owner_event`, the date rules |
| `wna/importers/trends_csv.py` | `detect`, `preview`, `commit` for kind `google_trends` |
| `wna/run.py` | `python -m wna.run [--only ...] [--backfill] [--quiet] [--data DIR]`, `collect_all`, lock, log, priority |
| `tests/test_tcgcsv.py`, `test_newsbot.py`, `test_calendar.py`, `test_trends.py`, `test_run.py` | 85 tests |
| `tests/fixtures/tcgcsv/`, `newsbot/`, `trends/` | fixtures (see below) |

No shared file (`paths.py`, `timeutil.py`, `schema.sql`, `db.py`, `fetch.py`) was changed.

### TCGCSV daily (`sync`)
- First request is always `last-updated.txt`. If that build is already saved (`meta tcgcsv_daily.build`), nothing
  else is requested and the run is recorded as ok with 0 rows.
- Group lists of categories 2, 3, 68 once a week. Product lists for groups published in the last 3 years plus
  upcoming ones: weekly, daily for groups within 90 days of their release date, and at once when a price list
  names a product we have not seen. Prices for those groups every build.
- Stored: every price row of a sealed product; single cards only when the market price is $10 or more. A missing
  price stays empty, never 0. The price day is the UTC date of TCGCSV's build stamp.
- Kinds: a product with a card number is `single`; one with a rarity but no number (Pokemon code cards) is
  `other`, not sealed; the rest is sealed and sorted by name into case, tin, bundle, collection, deck, box, pack,
  other. Yu-Gi-Oh "Display" counts as `case`; Pokemon "Elite Trainer Box" and "Build & Battle Box" as `bundle`.
- Checks before anything is written: the wrapper must have a `results` list and not say `success: false`; a group
  list that is empty or mostly unreadable, or a product or price list that is mostly unreadable, is refused whole.
- Resumable: groups finished for a build are kept in `meta tcgcsv_daily.progress`; a run that stops half way
  continues with the rest. A 429 stops the run at once; 5 failed groups stop the run; at most 2,500 requests a run
  (a normal day needs about 200 to 400, about a minute).
- A group whose price file answers 403 or 404 (announced, no prices yet) is skipped quietly and tried again with
  the next build. If more than half of the groups (and at least 10) answer that way, the run is marked failed
  instead (it would mean we are blocked).

### TCGCSV history (`backfill`)
- One archive per week (Wednesdays) from 2024-02-14 to two days before now: 146 archives on 2026-12-03.
  **Newest first**, so the recent weeks the verdict needs arrive first if the backfill is interrupted.
- Each archive is downloaded once: written as `.part`, renamed, extracted with py7zr (only entries matching
  `DAY/<2|3|68>/<group>/prices`, checked by a strict pattern, so nothing can be written outside the work folder),
  rows upserted with source `tcgcsv_archive` for products already in `tcg_products`, then the archive and the work
  folder are deleted and the day goes into `meta tcgcsv_archive.done_days`.
- A file left on disk by an interrupted run is used as it is, never fetched again. A day that answers 404 goes
  into `tcgcsv_archive.missing_days`; an archive that cannot be opened or has a new layout goes into
  `tcgcsv_archive.bad_days`. Neither is ever requested again. Any other error (403, 500, no network) stops the run
  as failed and the day is tried again next time.
- An archive row never overwrites a daily row of the same day.
- At least 2 seconds between archive downloads; `stop` (threading.Event), `max_archives` and `max_seconds` end a
  run cleanly. Needs the daily sync to have run once (it only stores prices of known products), and says so.
- Additions beyond the contract signature: keyword options `now`, `max_seconds`, `sleep` on `backfill`, `force`
  on `sync`, and the helper `backfill_status(conn) -> {total, done, missing, bad, remaining, complete,
  oldest_done, newest_done}` for S4's status page.

Real requests made to tcgcsv.com during development (own User-Agent, half a second apart), 11 in total:
`last-updated.txt`, the group lists of 2, 3 and 68, products and prices of one group per category, and ONE archive
(2026-11-25, 4.2 MB). Layout seen: 4,765 entries, all `2026-11-25/<category>/<group>/prices`, each the same JSON
as the live prices address. Extracting the three categories (973 files, 17.6 MB) took 4.5 seconds.
The full backfill was not run.

### NewsBot
- Opens only through `db.connect_newsbot_ro()`. Reads `sets(set_name, tcg_date, kind, set_prefix)`,
  `meta.konami_tcg_banlist_date`, `events(name, date, kind, region, id)`. Checks that the needed tables and
  columns exist first; anything missing is a failed run with a plain message and no event is touched.
- Releases from January 1 three years back (weights: core 1, tin/deck/special 0.6, everything else 0.3); the
  banlist date as one event (older banlist dates we already copied stay, so a history builds up); tournaments
  (YCS `ycs`, WCQ Regional `regional`, others `tournament`; North America weight 1, others 0.3).
- An announced release whose date moved: the old, still-future entry is removed. Past events are never removed.

### Calendar
- Rule events for 3 years back to 1 year ahead (the year is taken in the owner's time zone): 11 federal holidays
  on their real date, Black Friday, Cyber Monday, Christmas run-up (Dec 1-24), Dec 26-31, tax refund season
  (Feb 15 - Apr 15), paydays (1st and 15th moved to the working day before; Fridays at weight 0.3), Social
  Security Wednesdays (weight 0.2, moved a day earlier when the Wednesday is a holiday), Whatnot promo
  2026-11-27 to 2026-11-30.
- Holiday dates checked against the OPM page on 2026-12-03: for 2024 to 2027 all 44 listed days off match
  (`observed(real date)` equals OPM's date, including Friday July 3, 2026, June 18 / July 5 / December 24, 2027).
  The test holds that table.
- Pokemon and One Piece releases from `tcg_groups.published_on` (source `tcgcsv`). Weight is a guess from the
  name: 0.3 for promo / event / prize sets, 0.6 for decks, collections and tins, 1 otherwise.
- `add_owner_event` raises `ValueError` with a plain sentence for a bad kind, name, date or game; the same event
  typed twice is stored once. `delete_owner_event` returns True or False and only removes owner rows.

### Google Trends importer
- Reads the old layout (`Category:` line, blank line, `Day|Week|Month,term: (Region),...`) and the newer
  `Time,term,...` layout; UTF-8 with or without BOM, UTF-16, cp1252; dates as `2026-11-01`, `2026-11`,
  `Nov 1, 2026`, `11/1/2026`. Period comes from the header word, else from the gaps between dates.
- `<1` is stored as 0.5 with `below_one = 1`. An empty cell is no data (no row). A value that is not 0-100 is
  reported and not stored. Hourly charts are refused with a sentence telling the owner to pick 90 days or more.
- Row counts are per date line: `rows_new` lines with at least one good value, `rows_dup` a date repeated in the
  file, `rows_bad` unreadable lines. A file already imported (same sha256) previews as all duplicates and commits
  nothing (`import_id` None). A different download covering the same weeks is a new import on purpose: each
  download is scaled to its own peak.
- Commit is one transaction (import row plus all trend rows), copies the raw file to `raw/imports/<sha256>.csv`
  and records a run under `google_trends`.
- Checked through S1's registry: `importers.detect / preview / commit` reach it and work.

### Daily run
- Order: calendar, newsbot, tcgcsv, whatnot; `--backfill` adds the history backfill (30 minutes at most).
  `--only` takes calendar, newsbot, tcgcsv, whatnot, backfill (the source names `tcgcsv_daily`, `whatnot_api`,
  `tcgcsv_archive` work too). Extra flag `--data DIR`, same as the server's.
- Each collector gets its own connection and is wrapped: an exception becomes a failed result, an open change is
  rolled back, and the `runs` table shows the source as failed. `wna.collect.whatnot` is imported lazily; an
  ImportError is a failed source ("This collector is not installed yet.").
- Lock file `collect.lock` (taken over when older than 2 hours). A second run returns one entry with
  `"locked": True` and does nothing. `collect_all` uses the same lock, so the button and the scheduled task cannot
  overlap.
- `collect.log`: one line per source, rotated to `collect.log.1` at 1 MB; anything shaped like a Whatnot token is
  replaced by `[hidden]` before it is written.
- Below-normal priority is set in `main()` only (the scheduled task), not in `collect_all`, because that would
  lower the whole server.
- Exit codes: 0 all ok, 1 a source failed, 2 bad arguments, 3 another run holds the lock.
- `collect_all(conn_factory=None, backfill=False, stop=None, only=None)` returns
  `[{"source", "ok", "rows", "message", "seconds"}]`.

## Fixtures
- `tests/fixtures/tcgcsv/`: cut from the real answers of 2026-12-03 by `make_fixtures.py` (kept there, not run by
  tests): `last-updated.txt`, three group lists (a few groups each), products and prices of Magnificent Maestros
  (2/24808), ME06 Delta Reign (3/24831), OP18 release event cards (68/24834), and `prices-2026-11-25.ppmd.7z`
  (816 bytes, real layout and PPMd compression, real numbers for those products, plus one Magic file that must be
  skipped).
- `tests/fixtures/newsbot/newsbot_fixture.sql`: the tables we read, public set names, made-up "Sample"
  tournaments. Tests build a temp database from it; `WNA_NEWSBOT_DB` points there. The live database is never
  opened.
- `tests/fixtures/trends/`: 9 hand-made files (old weekly 5 terms with CRLF, old monthly, newer daily with BOM,
  newer weekly in UTF-16, bad rows, hourly, header only, two files that are not Trends). Values are made up.

## Tests
Command, from the project folder: `python -m unittest discover -s tests`

Result on 2026-12-03: **286 tests, all pass** (the whole folder, all stations' tests present at that time).
S2's own files: test_tcgcsv 26, test_newsbot 15, test_calendar 17, test_trends 13, test_run 14 = **85, all pass**.
No test uses the network or the live data folder.

Covered: good replies; empty replies; changed layouts (groups, products, prices, archive contents); 404, 500,
403, 429 and timeouts; unchanged last-updated (exactly one request, no rows); a failed group resumed by the next
run without re-asking the finished ones; archive resume, each archive requested exactly once over several runs, a
saved file reused after an interruption, missing and damaged archives never requested again; archive rows not
overwriting daily rows; NewsBot missing, not a database, table missing, column renamed, empty; year window around
New Year in Central and Eastern time and in summer time; clock-change weeks; Trends files good and bad; one
collector crashing, one failing, one missing, while the others run.

Planted-mistake check (on a copy in the scratch folder, not in the project): 44 single mistakes planted in the
five modules; 43 were caught at first. The one missed (Thanksgiving as "last Thursday" instead of "fourth") now
has a test against OPM's 2023 and 2029 dates.

Seen while testing, not mine to fix: `db.connect_newsbot_ro()` leaves its connection unclosed when the file is
not a database (Python prints a ResourceWarning). Harmless; a `conn.close()` in that `except` would tidy it.

## Not done / to know
- The full backfill was not run (the orchestrator runs it). It needs the daily sync to have succeeded once.
- The daily sync was never run against the real site end to end (only the 11 sample requests above). The first
  real run will make about 400 requests.
- Database size: one real archive holds about 4,500 rows we would keep (sealed plus singles at $10 or more) for
  the 200 tracked groups. The backfill is therefore well under 1 million rows. The daily run adds about that many
  rows per day, which over a couple of years would pass the ~300 MB aim. Nothing thins old daily rows yet (for
  example keeping one day a week once a row is older than 6 months). Worth a decision later, not urgent.
- Single cards are stored only on days they are at $10 or more, so a card that dips below has a gap on those days.
- `kind` for sealed products is by name. Unusual names fall into `other`. S3's price heat uses box, bundle, case.
- No `/slop-check` was run on the owner-visible messages in these modules; that belongs to the integration step.

## Contract questions
1. Run order: the contract puts `calendar` before `tcgcsv`, so Pokemon and One Piece release dates come from the
   group list saved by the previous run (on the very first run there are none until the second run). Harmless, but
   swapping the order, or running calendar a second time after tcgcsv, would close that one-day gap. I kept the
   contract's order.
2. A skipped daily sync (TCGCSV has no newer build) is recorded as an ok run with 0 rows. So "last updated" for
   `tcgcsv_daily` means "last checked and up to date", and the price day itself is in `meta tcgcsv_daily.day`
   and in the run's detail. If the page should show the price day instead, S3/S4 can read that key.
3. Backfill order is newest first (the contract does not say). Say so if oldest first is wanted.
4. Trends `rows_*` count date lines, not single values (a line with 5 terms is 1 row, 5 stored values). The
   stored value count is in the run's `rows`.
5. `collect_all` when locked returns one entry with `source: "run"` and `locked: True`. S4's "Collect now"
   button should show its message.
