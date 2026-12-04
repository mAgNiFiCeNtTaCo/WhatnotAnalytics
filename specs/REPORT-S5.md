# REPORT S5: integration and test pass

Station S5, 2026-12-03. Outcome: **the parts fit together; everything passes.** Details and step lists are in
`TEST_RESULTS.md` (project folder).

| Check | Command | Result |
|---|---|---|
| Whole suite | `python -m unittest discover -s tests` | 341 tests, all pass (338 before S5, all passing then too) |
| End-to-end | `python tests/e2e_check.py` | 186 steps, 186 PASS, exit 0 |
| Screenshots | `python tests/shots.py` | 46 pictures in `specs/shots/s5-normal` and `s5-empty`, 0 problems, all looked at |

No git command that changes anything was run. Nothing was installed, nothing live was touched, no outside
site was contacted. Test ports used: 5595 (e2e server), 5596 (screenshot server), 5597 (Edge DevTools, this
PC only). All are closed again.

## What the brief asked, step by step

1. **Reports and contract read.** The stations' code already matched on names and shapes: the registry
   reaches `trends_csv`, `run.py` calls `whatnot.sync`, the server calls the analysis functions. The suite
   passed as found (338). What was left were the orchestrator's own answers addressed to S5 (headline, units).
2. **Fixes between stations**: see "Changes to other stations' files".
3. **`tests/e2e_check.py`**: written as asked. Four folders from `fakedata.py` (normal, slow, busy, empty), the
   real server on 5595, every endpoint of section 4, both imports and the same files again, a note and an owner
   date added and deleted, envelope and leak checks, PASS/FAIL per step, exit 1 on any FAIL. Proven to fail:
   two planted mistakes gave 7 FAIL and exit 1, then were taken back.
4. **Collectors through `wna.run` with fake fetchers**: `tests/test_integration_run.py` (3 tests, part of the
   suite). One run, a second and third run (nothing doubled), a held lock (exit 3), one site down (only its
   source fails).
5. **Screenshots**: `tests/shots.py`, every tab at 1366 and 390 on the normal fake data and on the empty
   database, plus dark mode of three tabs. Three wording/layout bugs found and fixed (below).
6. **`TEST_RESULTS.md`**: written.

## New files (S5)

- `tests/e2e_check.py`, `tests/test_integration_run.py`, `tests/shots.py`
- `TEST_RESULTS.md`, `specs/REPORT-S5.md`, pictures in `specs/shots/s5-normal/` and `specs/shots/s5-empty/`
  (the folder is gitignored, as S4 set it up)

## Changes to other stations' files (every one)

| File | Owner | Change | Why |
|---|---|---|---|
| `wna/analysis/verdict.py` | S3 | New `_headline()`: `headline` is one short sentence; the old sentences are the list `headline_details`. Empty database: headline "No data yet.", the how-to in the details. Too little data on both sides: headline = the message. | Orchestrator's answer to S4 Q3 |
| `wna/analysis/category.py` | S3 | Unit of `my_impressions_per_hour`: "impressions per hour" -> "per hour" | Orchestrator's fixed unit list |
| `wna/analysis/me.py` | S3 | Unit of the impressions metric: "per hour live" -> "per hour" | Same |
| `wna/analysis/common.py` | S3 | `get_now()` reads the `WNA_NOW` environment variable when no `now` is passed | So a test server shows the fake data as "this week" on any later date. Never set in real use |
| `tests/test_analysis_verdict.py` | S3 | 9 checks reworded: the exact short headline is checked, the old wording is checked in `headline_details` | Follows the headline change. No check was removed or weakened |
| `wna/run.py` | S2 | New `FETCHERS = {}`; the tcgcsv, whatnot and backfill steps pass `fetcher=FETCHERS.get(...)` | So a whole run can be proven with saved replies. Empty in real use: each collector makes its own fetcher as before |
| `wna/db.py` | shared | `connect_newsbot_ro()` closes its connection when the file is not a database | S2's note. Additive |
| `web/app.js` | S4 | Overview shows `headline_details` as a list under the headline; no second "no data" box on the Overview when the headline says it; the "no data" boxes on every tab no longer repeat their first words; no "last 0 streams" tile text | Headline change + bugs seen in the screenshots |
| `web/style.css` | S4 | 2 rules for the details list (`.headdetails`) | Same |

Not changed: S1's files, `wna/server.py`, `wna/phone.py`, `wna/notes.py`, `tests/fakedata.py`, every other
test, `CONTRACT.md`, `PLAN.md`. S4's sample answers in `tests/fixtures/app/` still have the old long headline
and the unit "pct"; the page handles both and S4's tests pass, so I left them.

## Not done / to know

- **`/slop-check` was not run.** Every station left it for the end and it is not in my brief; the shared
  rules ask for it before the page text ships. The orchestrator should run `/slop-check WhatnotAnalytics diff`.
- The e2e check adds `--no-background` to the brief's flags and presses "Collect now" only while a lock file
  is in place. Otherwise the live watcher, the safety net or the button would call Whatnot and TCGCSV for real.
  So the live watcher thread is still only covered by S1's own tests, never started inside a running server.
- With the fake data only, Settings and the Notes tab say "not collected yet" for notes and Google Trends:
  `fakedata.py` writes those rows without a run record. The real `add_note` and importers do record one.
- Not tested (forbidden or needs the owner): the real Whatnot API, a real TCGCSV run, the real install,
  `launch.pyw`, the phone page on Tailscale.
- No PROGRESS.md entry and no intel-card update (the orchestrator's `/save-progress`).

## Contract questions

1. **`headline_details`** is a list of up to 5 sentences (category, your streams, who, best time, next bump).
   CONTRACT section 3 still lists only `headline` in the table; the Answers block names both. Worth adding to
   the table.
2. **S2 Q1 is still unanswered**: the calendar runs before TCGCSV, so Pokemon and One Piece release dates
   arrive one run late (the integration test shows it: 4 dates appear on the second run). Running the
   calendar step after tcgcsv would close it. I kept the contract's order.
3. **`WNA_NOW` and `run.FETCHERS`** are test hooks added by S5. If they should be in the contract (section 0,
   tests), one line each would do.
4. The Overview's four-part breakdown table and the Me table are wide for a phone; they scroll inside their
   card. If the owner reads mostly on the phone, a stacked layout for those two tables would be the next thing
   to do.
