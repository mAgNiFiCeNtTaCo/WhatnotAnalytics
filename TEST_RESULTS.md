# WhatnotAnalytics: test results

Date: 2026-12-03. Run by station S5 (integration) on the owner's PC, Python 3.14, from the project folder.
No test used the network, the live data folder, the live NewsBot database or a real Whatnot token.

**Result: everything passes. Nothing is failing.**

| Check | Command | Result |
|---|---|---|
| Unit and integration tests | `python -m unittest discover -s tests` | 341 tests, 341 pass (about 51 s) |
| End-to-end check of the real server | `python tests/e2e_check.py` | 186 steps, 186 PASS, exit code 0 |
| Screenshots of every tab | `python tests/shots.py` | 46 pictures, 0 problems found by the script, all looked at |

## 1. Tests per file

| File | Station | Tests | Result |
|---|---|---|---|
| `test_analysis_besttimes.py` | S3 | 14 | pass |
| `test_analysis_forecast.py` | S3 | 17 | pass |
| `test_analysis_me.py` | S3 | 30 | pass |
| `test_analysis_pages.py` | S3 | 20 | pass |
| `test_analysis_stats.py` | S3 | 11 | pass |
| `test_analysis_verdict.py` | S3 | 36 | pass (9 checks reworded by S5 for the short headline) |
| `test_calendar.py` | S2 | 17 | pass |
| `test_newsbot.py` | S2 | 15 | pass |
| `test_run.py` | S2 | 14 | pass |
| `test_tcgcsv.py` | S2 | 26 | pass |
| `test_trends.py` | S2 | 13 | pass |
| `test_whatnot_api.py` | S1 | 34 | pass |
| `test_whatnot_import.py` | S1 | 29 | pass |
| `test_whatnot_support.py` | S1 | 0 | helpers only, no tests in it |
| `test_notes.py` | S4 | 10 | pass |
| `test_server.py` | S4 | 52 | pass |
| `test_integration_run.py` | S5, new | 3 | pass |
| **Total** | | **341** | **all pass** |

Before S5 changed anything the suite was 338 tests, all passing. The one failure S4 saw once
(`test_a_long_show_counts_for_every_hour`) did not come back in 5 full runs; that test uses a fixed clock, so
it was most likely seen while S3 was still saving the file.

The run prints a few `ResourceWarning` lines (made-up HTTP errors that Python tidies up by itself). They are
not failures.

## 2. The collectors through `wna.run`, no network (`tests/test_integration_run.py`)

The four real collectors run through `python -m wna.run` (its `main`), fed with the saved replies the stations
made: TCGCSV files, Whatnot API replies, a temp NewsBot database built from the fixture.

1. One run: exit code 0; the `runs` table has calendar, newsbot, tcgcsv_daily, whatnot_api in that order, all
   ok; the lock file is gone afterwards; `collect.log` names every source and never the token; 3 shows,
   4 orders, 1 order item, card groups, products, prices and over 650 calendar dates are stored; no buyer name
   and no token anywhere in the database; the analysis (overview, category, me, future, the shows export) reads
   what was stored.
2. A second run asks TCGCSV exactly one thing (is there a newer build: no) and doubles nothing. A third run adds
   nothing at all.
3. A lock held by another run: exit code 3, nothing asked of any site, nothing written, the other run's lock
   left alone. After it is gone, `--only calendar,whatnot` runs just those two.
4. TCGCSV unreachable: exit code 1, only `tcgcsv_daily` is marked failed with a plain message, the other three
   still collect, the lock is released.

## 3. End-to-end check (`tests/e2e_check.py`)

Builds four data folders from `tests/fakedata.py` and, for each, starts the real server
(`python -m wna.server --port 5595 --data <folder> --no-phone --no-background`), calls it over HTTP like the
page does, and stops it. Prints PASS or FAIL per step; exit code 1 on any FAIL.

On every folder (normal, slow, busy, empty: 35 steps each):
- the server starts; the page, `app.js`, `charts.js`, `style.css` are served;
- `/api/overview`, `/api/category`, `/api/me`, `/api/besttimes`, `/api/products`, `/api/future`, `/api/live`
  each have the contract envelope and the contract's keys; also with `?weeks=` and `?days=`;
- the verdict is the expected one: normal = normal / at your usual / neither; slow = slower / below / the
  category; busy = busier / above / neither; empty = no data / can't tell;
- the headline is one short sentence; chart units come from the contract's list; best times has 7 x 24 cells;
  the empty database shows no invented number anywhere;
- all 9 CSV exports download; an unknown export name answers 404;
- `/api/status`, `/api/notes`, `/api/collect` answer;
- the server stops when asked, frees the port, and its log has no error.

On the normal folder as well (44 more steps):
- a POST without the `X-WNA` header, from another site's Origin, or for another Host is refused;
- Whatnot weekly report (`weekly_title_case.csv`): preview (writes nothing), import (8 rows), the same file
  again = all duplicates, importing it again adds nothing, a used preview cannot be imported twice;
- Google Trends file (`old_weekly_5terms.csv`): the same five steps;
- an unknown file is refused in plain words; the imported Whatnot show appears on the Me page;
- a note: add, list, refuse a bad number, delete, gone;
- an owner date: add, shows on the Future page, delete, gone; a date the app made itself cannot be deleted;
- settings: save time zone and weeks, refuse an unknown zone, read back;
- token: a non-token is refused; a made-up token is saved without being repeated; status says "set"; removed;
- Collect now while another run holds the lock: the server reports "already running", nothing is fetched;
- PUT answers 405, an unknown address 404;
- the database holds the imported rows once, and no buyer name or token.

Last 2 steps: none of the 174 answers (pages, JSON, CSV, headers, server logs) holds the test token, a buyer
name from the files ("Sample Buyer ..."), a buyer key or a buyer column.

Proof that the check can fail: with two mistakes planted on purpose (the long headline put back, one chart
unit renamed) it printed 7 FAIL and exited with 1. Both were taken back and it is at 186 PASS again.

Two choices to know about:
- `--no-background` is used on top of the brief's flags. Without it the live watcher and the 30-hour safety
  net would start, and with a token saved they would call Whatnot and TCGCSV for real.
- "Collect now" is pressed while a lock file is in place, for the same reason: it proves the button, the
  background thread, `collect_all` and the lock, without one request leaving the PC.

## 4. Screenshots (`tests/shots.py`, pictures in `specs/shots/`)

Headless Microsoft Edge driven through its DevTools port, true 1366 px and 390 px pages, full page height.
- `specs/shots/s5-normal/`: all 10 tabs at 1366 and at 390, plus dark mode of Overview, Category and Best
  times at both widths (26 pictures), on `fakedata.build()` (normal category, usual streams).
- `specs/shots/s5-empty/`: all 10 tabs at both widths (20 pictures) on an empty database.

For each picture the script checks: no JavaScript error, no browser error, the page is not wider than the
screen, no "could not be shown" box. Result: 0 problems. S5 then looked at the pictures.

## 5. What was fixed

Between stations:
1. **Headline** (orchestrator's answer to S4 Q3): `overview.headline` is now one short sentence, for example
   "Yu-Gi-Oh on Whatnot looks NORMAL this week; your last 3 streams were at your usual." The sentences with
   the numbers moved to `overview.headline_details`. The Overview page shows the headline big and the details
   as a list under it.
2. **Units** (orchestrator's answer to S4 Q2): the two units outside the fixed list ("impressions per hour",
   "per hour live") are now "per hour".
3. **`wna.run` could not be given a fake fetcher**, so a whole run could not be proven without the network.
   Added `run.FETCHERS` (empty in real use).
4. **A test server could not show fake data as "this week"** once the real date moves past 2026-12-03. Added
   the `WNA_NOW` environment variable (read by the analysis only; never set in real use).
5. `db.connect_newsbot_ro()` now closes its connection when the file is not a database (S2's note).

Found in the screenshots:
6. Empty database, Overview: "No data yet." was written three times (headline, a blue box, and again inside
   the box). Now once, with the how-to under it.
7. Every "no data" / "not enough data" box repeated its first words ("No data yet. No data yet. ..."). Fixed
   for all tabs.
8. Empty database, Overview: the tile said "last 0 streams". It now says nothing there.

## 6. Still open (nothing failing)

- With the hand-made test data only: Settings and the Notes tab say "not collected yet" for notes and Google
  Trends although the data is there, because `fakedata.py` writes those rows without the run record the real
  app makes. In real use `add_note` and both importers record their run (checked in the code and by the e2e
  import steps), so the owner will not see this.
- Pokemon and One Piece release dates reach the calendar one run late (the calendar runs before TCGCSV, as
  the contract orders it). Harmless; S2 raised it as contract question 1, still unanswered.
- At phone width wide tables scroll sideways inside their card (S4's choice), and note times wrap onto
  several lines. Readable, not pretty.
- Not tested here because the rules forbid it or it needs the owner: the real Whatnot API, a real TCGCSV
  collection, the real install (`tools/install.py` without `--dry-run`), `launch.pyw`, the phone page on a
  real Tailscale address.
- `/slop-check WhatnotAnalytics diff` has not been run on the page text and messages (S1 to S5 all left it for
  the end). `D:\ClaudeProjects\CLAUDE.md` asks for it before this ships.

## 7. Fixes after reviews R2 (security) and R3 (collection), station F1, 2026-12-03

Every finding fixed has a test that fails on the code as it was and passes now. Details per finding:
`specs/REPORT-F1.md`.

| Check | Command | Result |
|---|---|---|
| New tests, on the code BEFORE the fixes (a copy of the last commit) | `python -m unittest discover -s tests -p "test_f*.py"` | 77 tests: 69 fail, 8 pass (those 8 check that things that worked still work) |
| New tests, now | same | 77 tests, 77 pass (about 8 s) |
| Whole suite, last commit + F1's changes only (a copy outside the project) | `python -m unittest discover -s tests` | 419 tests, 419 pass (341 before + 78 new) |
| Whole suite in the project folder (also holds station F2's analysis work) | `python -m unittest discover -s tests` | 462 tests, 462 pass (about 81 s) |
| End-to-end check of the real server | `python tests/e2e_check.py` | 186 steps, 186 PASS, in both places |

| File | Tests | What it proves |
|---|---|---|
| `test_fetch.py` (new) | 11 | cut-off and garbled web answers are retried; a long Retry-After stops the run; its date form is read |
| `test_fixes_security.py` (new) | 32 | no Whatnot file is kept (whole data folder searched for a buyer's name), 200,000-row cap, one reading per request, archive size limits, doubling PIN lock, PowerShell by full path |
| `test_fixes_collection.py` (new) | 34 | the 35-day order example, local trouble is not a bad archive, stale prices, cancellations on re-import, thinning of old prices, saved progress, and the smaller findings |
| `test_server.py` | +1 (now 53) | one importer call per preview |
| `test_whatnot_import.py` | 29, one changed | the check that a raw copy IS kept now checks that it is NOT |

The screenshots (`tests/shots.py`) were not taken again. One page text changed: Settings > Phone page now shows
the wrong PIN tries.

## 8. Fixes after review R1 (the numbers and the verdict), station F2, 2026-12-03

Details per finding: `specs/REPORT-F2.md`.

| Check | Result |
|---|---|
| `python -m unittest discover -s tests` | 462 tests, all pass |
| `tests/test_analysis_r1_fixes.py` (new, one class per finding H1, M1-M7, L1-L8) | 41 pass; 37 of them fail on the code as it was |
| The reviewer's 3 planted mistakes that no test noticed, planted again in a copy | all caught |
| `python tests/e2e_check.py` | 186 steps, 186 PASS, no expectation changed |
| `python tests/shots.py --out specs/shots/f2` | 46 pictures, 0 problems; Overview, Best times and Future looked at |

Older tests changed on purpose (the new rules give another answer): 18 in `test_analysis_verdict.py`,
`test_analysis_me.py`, `test_analysis_besttimes.py` and `test_analysis_forecast.py`; 4 tests were added there.
On the fake data the "slow" and "busy" cases now read medium confidence, not high: the fake Google Trends file
is downloaded mid-week and its unfinished week is left out.

Still open: `/slop-check` on the new page sentences; the heat map legend in `charts.js` still says
"only 1-2 shows: less sure" (the caption and hover text say such slots are not ranked).
