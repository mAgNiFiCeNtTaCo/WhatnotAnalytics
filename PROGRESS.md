# WhatnotAnalytics: progress log

Analytics viewer for the owner's Whatnot Yu-Gi-Oh selling: is the category slow right now, or is it my streams?
Runs on the PC (port 5590) and the phone over Tailscale (port 5591, PIN).

## Where it stands (2026-12-08)
- Working and installed in `%LOCALAPPDATA%\Programs\WhatnotAnalytics` (Desktop + Start menu shortcuts, daily task 15:30).
  507 unit tests pass (`python -m unittest discover -s tests`), end-to-end check 206 of 206
  (`python tests\e2e_check.py`). After an update the app has to be stopped and opened again.
- Live data `%LOCALAPPDATA%\WhatnotAnalytics\data\analytics.db` (50 MB): the owner's token works (Seller API), prices
  from 2024-02-14 (406,753 rows, backfill done), Weftify's category snapshot of 2026-09-18 to 2026-10-08, Wikipedia
  readers per month since 2015. No Google Trends file and no hand notes yet.
- 12 tabs. New since 2026-12-03: **All sellers** and **Months**; **Best times** now comes from all sellers together.

## Log
### 2026-12-08: Category-wide sales, best times from all sellers, best months
- **All sellers tab** (`wna/collect/weftify.py`, `analysis/market.py`): Weftify's free public page has category sales per
  weekday hour. Read once a day (owner's OK), robots.txt checked each time, data never published. This corrects the
  2026-12-03 finding that no category numbers exist. The snapshot can be weeks old, so it never feeds the verdict.
- **Best times** (`analysis/plan.py`, `/api/plan`): first built on the owner's own order times; the owner rejected that:
  it must use all the data, now and as it grows, with their streams only counted in. Now every snapshot is pooled (a day
  never counts twice) and the owner is one seller among all. Ranked on dollars and items sold, half and half, because on
  dollars alone a few expensive cards made a quiet afternoon win. Page: next 7 days with calendar, hour map, how sure.
- **Months tab** (`wna/collect/interest.py`, `analysis/seasons.py`, `/api/seasons`): Wikipedia readers per month (official
  Wikimedia API, free) over 10 years, each month against the 12 months around it. "Better" or "slower" needs 8 in 10
  years to agree; at 7 in 10 the answer changed with the years chosen. Result: January and March a little better, June
  slower, seasons nearly equal. Plus a month-by-month record of the category; comparing months on sales starts by itself
  once all 12 months are recorded.
- Found on the way: the server's token filter blanks any text with `wn_` and 10 letters after it, so a field named
  `own_per_hour_cents` vanished from the page. Fields renamed `my_...`, and a test guards it.
- Requests to other sites no longer carry the project's name (`wna/fetch.py` USER_AGENT).
- Tests: 507 pass, e2e 206/206, wording scan 0 hits, pages checked on desktop and phone size.
- Resources 2026-12-08 03:31 (app open): WhatnotAnalytics 1 process, 0% CPU, 37 MB RAM, ports 5590 5591, 21 MB on disk;
  whole PC CPU 6% of 32 threads, RAM 29.8 of 64 GB, GPU 38%.
- Next: wait for newer Weftify snapshots (none since 2026-10-10; confidence stays low until 8 weeks of days are in).
  Possible: use Wikipedia interest as an automatic signal in the weekly verdict (not asked yet).

### 2026-12-03: First build with a canvas team (research, plan, build, review, fix)
- Research (4 stations) -> `DATA_SOURCES.md`: no allowed source of category-wide Whatnot numbers exists (Terms
  section 13 forbid automated reading; every third-party tool scrapes). The category is an estimate from
  TCGplayer sealed prices (TCGCSV), Google Trends files and the owner's hand notes. Own data from the Seller API.
- Plan approved (`PLAN.md`); owner chose PC + phone, a new token, daily run + one-time backfill, hand notes.
- Built by 5 stations against `CONTRACT.md`: collectors (Whatnot API, TCGCSV daily + archive, NewsBot read
  only, calendar rules), importers (Whatnot weekly/show reports, Trends), analysis, server + 10 tabs + phone
  page, installer. Python stdlib + py7zr; hand-coded US DST rules (no tzdata on this PC).
- Review panel: R1 maths (1 high, 7 medium, 8 low), R2 security (1 high, 1 medium, 3 low), R3 collection
  (1 high, 5 medium, 8 low). All fixed with tests (`specs/REPORT-F1.md`, `REPORT-F2.md`). Main ones:
  - The owner's own tile impressions no longer count toward the category score (they made a bad week of
    yours read as "the category"); only outside signals decide, impressions are shown beside them.
  - Imported Whatnot files are no longer kept on disk (they held buyer names); only their sha256.
  - Order catch-up remembers an unfinished walk, so an interrupted run can't skip orders for good.
  - TCGCSV counts as stale when its newest price day is over 2 days old; disk/memory errors no longer mark
    an archive day bad for ever; cut-off answers are retried; long Retry-After waits stop the run.
  - z-score now subtracts the usual change (a steady drift isn't a big move every week); the verdict judges
    last week until the current week has 2 outside signals; best times need 3 streams in a slot.
- Orchestrator after the fixes: guide labels matched to the screen, /slop-check (0 real hits; report
  `AI_SlopAgent/reports/2026-12-03-WhatnotAnalytics.md`), install, price backfill (97 weeks, then 429, stopped
  without retrying early), and an exception so "Battle Deck Case" and "Field Center Card Box" stay sealed
  product (F1's accessory rule had refiled 5 live products).
- Resources 2026-12-03 23:37 (app not running): WhatnotAnalytics 0 processes, project folder 19 MB (live data
  40 MB in %LOCALAPPDATA%); whole PC CPU 8% of 32 threads, RAM 28.3 of 64 GB, GPU 39%.
- Published: public GitHub repo https://github.com/mAgNiFiCeNtTaCo/WhatnotAnalytics (MIT), clean snapshots only from
  `tools/make_public.py` (leaves out the private research file, CLAUDE.md, user paths, the Downloads file name, the state).
- Next: owner's token and first real Whatnot collection; check the verdict on real data; finish the backfill;
  confirm the show report columns with one real file.
