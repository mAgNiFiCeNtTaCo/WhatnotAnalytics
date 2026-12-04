# WhatnotAnalytics: progress log

Analytics viewer for the owner's Whatnot Yu-Gi-Oh selling: is the category slow right now, or is it my streams?
Runs on the PC (port 5590) and the phone over Tailscale (port 5591, PIN).

## Where it stands (2026-12-03)
- Built, reviewed, fixed and installed. 463 unit tests pass (`python -m unittest discover -s tests`), the
  end-to-end check passes 186 of 186 (`python tests\e2e_check.py`).
- Installed in `%LOCALAPPDATA%\Programs\WhatnotAnalytics`, Desktop + Start menu shortcuts, scheduled task
  "Whatnot Analytics" daily 15:30 (first run 2026-12-04), below-normal priority, `--backfill --quiet`.
- Live data `%LOCALAPPDATA%\WhatnotAnalytics\data\analytics.db` (40 MB): calendar 642 rows, NewsBot 234 events,
  23,420 TCGplayer products, prices for 2026-12-03 plus weekly history 2025-01-29 to 2026-12-02 (97 weeks,
  319,645 rows). The older weeks back to 2024-02-08 load on the next daily runs (tcgcsv.com answered 429).
- No Whatnot data yet: the owner still has to make the new token and paste it in Settings.
- Owner to-do: token (read:shows, read:reports, read:orders); `python tools\phone_firewall.py` and run its
  command as admin for the phone; optional monthly Google Trends CSV.

## Log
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
