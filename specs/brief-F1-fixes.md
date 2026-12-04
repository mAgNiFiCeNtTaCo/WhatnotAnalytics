STATION F1: Fix the findings of reviewers R2 (security) and R3 (collection).
Your brief file: D:\ClaudeProjects\WhatnotAnalytics\specs\brief-F1-fixes.md
First read D:\ClaudeProjects\WhatnotAnalytics\specs\_build_common.md and follow it, except the ownership rule: you may edit any file EXCEPT wna\analysis\ and tests\test_analysis_*.py (a maths reviewer is reading those now; leave them alone).
Read specs\REVIEW-R2-security.md and specs\REVIEW-R3-collection.md. Fix every finding, each with a test that fails before the fix and passes after:

R2 HIGH 1: never keep a whole Whatnot import file. Keep only the sha256 in the imports table (enough to spot a repeat) and no raw copy for Whatnot kinds; Google Trends files may still be kept. Update CONTRACT.md section 2 (the privacy rule wins) and the test that checks the raw copy. Add a test that searches the WHOLE data folder (not only the database) for a buyer name after an import.
R2 MEDIUM 2: cap imports at 200,000 rows and parse the file once per request (detect + preview share one parse); refuse bigger files with a plain message.
R2 LOW 3: check the listed unpacked size of each archive entry before extracting; refuse entries over 20 MB and the archive over 200 MB unpacked.
R2 LOW 4: PIN lock time doubles after each lock (5, 10, 20 ... minutes, max 24 h) until a right PIN or New PIN; Settings shows how many wrong PIN tries since the last good login.
R2 maybe: tools\phone_firewall.py calls PowerShell by its full System32 path like install.py.
R3 H1: newest-first order walks remember an unfinished walk (cursor in meta) and finish it before the known-and-old stop rule is trusted; also after LivePoller gaps. Test with the reviewer's 35-day example.
R3 M1: only a real bad-archive or layout error marks a day bad; OSError, MemoryError and similar keep the file and fail the run.
R3 M2: TCGCSV counts as stale when the newest saved price day is more than 2 days old, even if runs say ok (source_status in wna\db.py may grow an optional per-source freshness check; keep it additive).
R3 M3: re-importing a show report updates the status of orders that became cancelled or failed (cancellations count even from files).
R3 M4: wna\fetch.py treats http.client.HTTPException (IncompleteRead, BadStatusLine) like a network error: retried, then FetchError.
R3 M5: keep the database bounded: daily tcg_prices rows older than 180 days are thinned to one day per week (the same weekday the backfill uses), in the daily run, in small batches.
R3 L1: a Retry-After longer than the cap means stop and report, not retry early; read the HTTP-date form too.
R3 L2: the daily TCGCSV run saves its progress during the loop, not only at the end.
R3 L3: re-reading show numbers never blanks a saved value with a missing one.
R3 L4: two NewsBot tournaments with the same name and day become one row with the higher weight, stable across runs.
R3 L5: Collect now from the server runs its worker thread at below-normal priority (Windows SetThreadPriority), as the scheduled run does.

Then run the whole suite and tests\e2e_check.py; both must pass. Add the new counts to TEST_RESULTS.md (a short Fixes section). Report file: specs\REPORT-F1.md listing each finding, the fix, and the test that proves it.
