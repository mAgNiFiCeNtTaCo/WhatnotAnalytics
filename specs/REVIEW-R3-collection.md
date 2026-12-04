# REVIEW R3: data collection rules and robustness

Written 2026-12-03 by reviewer R3. I changed no project file except this one.
Result: **1 high, 5 medium, 8 low.** The source rules themselves (who may be asked, how often) are kept.

How I proved things: the existing suite (`python -m unittest discover -s tests`: 341 tests, all pass, 51 s) and
two throwaway scripts of my own (`r3_proofs.py`, and `r3_proofs2.py` for sections T, K, N), run from the project folder with temp data folders and no network:
`python C:\Users\<you>\AppData\Local\Temp\claude\s\803876640646\scratchpad\r3_proofs.py D:/ClaudeProjects/WhatnotAnalytics <letters>`
(the scratch folder can be cleared by a reboot; the outputs that matter are quoted below). The letter after each
finding is the section of that script.

## High

### H1. Orders can be silently missed for good after an interrupted catch-up (proof A)
`wna/collect/whatnot.py:585-598` (`_orders_recent`). Later runs read orders newest first and stop at the first
page that holds nothing new and has an order older than 14 days. That is only safe if everything already stored
is one unbroken block. It is not after a run that was cut off while catching up on more than 14 days.

Example: the app did not run for 35 days (PC off, streams from the phone), 150 new orders 1 to 30 days old.
Run 1 stores pages 1 and 2, the connection drops on page 3. Run 2 sees pages 1 and 2 as "already known", page 2
reaches back past 14 days, so it stops. Page 3 is never asked again.

```
run 1 (drops on page 3): ok = False | orders stored: 105
run 2: ok = True | order pages asked: ['first page', 'c2'] | orders stored: 105 of 155 | ... 0 new and 0 changed orders.
run 3: ok = True | order pages asked: ['first page', 'c2'] | orders stored: 105 of 155
orders Whatnot has that the app never stored: 50
```

Every later run reports ok. The only cure is `sync(full=True)`, and the "Collect now" button has no such choice
(`wna/server.py:232` calls `collect_all` without it). The LivePoller can open the same hole: it stores the newest
order pages during a stream, so after a long gap the daily run can meet "known and old" before the gap is filled.
Fix idea: remember that a newest-first walk is unfinished (save its cursor in meta like the first full read
does) and only trust the "known + old = stop" rule after a walk that finished cleanly.
Reach: show totals come from Whatnot's show numbers, so the headline is mostly unaffected; order counts, buyers,
best sellers and the CSV-free fallback are short.

## Medium

### M1. A local hiccup writes an archive day off for ever (proof C)
`wna/collect/tcgcsv.py:534-535` turns ANY error while unpacking into "new layout", and `:627-633` then puts the
day in `bad_days`, deletes the archive and never asks again. A full disk, an antivirus lock or low memory counts
the same as a damaged archive. With `extract` made to raise "No space left on device":

```
run with the disk full: ok = True | Price history is complete: 0 weekly archives read in this run. 1 could not be used.
bad_days: ["2026-11-25"] | archive still on disk: False
next run, disk fine again: Price history is complete: nothing left to download. | archive rows: 0
```

A week of history is lost, the run says ok and "complete", and nothing can clear `bad_days`. Fix idea: only a
py7zr "bad archive" error or a layout mismatch marks a day bad; OSError / MemoryError keep the file and stop the
run as failed.

### M2. No "stale" warning when TCGCSV itself stops updating (proof D1)
`tcgcsv.py:353-355` records "nothing newer" as an ok run, and `db.source_status` (`wna/db.py:97-127`) only looks
at the time of the last ok run. Ten daily runs against a frozen `last-updated.txt`:

```
day 10 run: ok = True | No new card prices yet: TCGCSV's newest prices (2026-12-03) are already saved.
source_status: stale = False | stale_since = None
newest price day in the database: 2026-12-03
```

The pages take "updated" and "stale since" from `source_status` (`wna/analysis/common.py:47-56`), so ten-day-old
prices would show as fresh. S2 raised this as contract question 2; it is still open. Fix idea: use
`meta tcgcsv_daily.day` for the price date and warn when it is more than 2 days old.

### M3. A cancellation is not picked up when a show report is imported again (proof E)
`wna/importers/whatnot_csv.py:616-621`: an order already in `orders` is a duplicate and skipped whole. Import
the fixture show report, then the same report downloaded later with `ord-a1` now `Canceled,true`:

```
second import (ord-a1 now cancelled): True Imported. 0 new rows, 5 already imported (skipped) ...
ord-a1 in the database: ('completed', 2000)
```

The $20 sale keeps counting (contract: cancelled orders never count). Only matters for orders that came from a
file; the API path does catch later cancellations (their test `test_a_later_cancellation_is_picked_up`).

### M4. A cut-off or garbled web answer is not retried and escapes as a crash (proof B)
`wna/fetch.py:95-115` catches URLError/OSError but not `http.client.HTTPException`:

```
cut-off answer -> NOT a FetchError, escapes as IncompleteRead after 1 try (no retry)
garbled status line -> NOT a FetchError, escapes as BadStatusLine
```

`run.py` contains it ("Stopped by an unexpected error (IncompleteRead)") and nothing wrong is written, but there
is no retry, and the TCGCSV daily run then loses its progress note (see L2). A dropped connection half way
through a 4 MB archive is the likely case.

### M5. Database size: the backfill is fine, the daily rows are not bounded (proof J)
Measured: 450,000 rows shaped like real ones take 53.5 MB = 119 bytes a row (table plus both indexes). With S2's
count from one real archive (about 4,500 kept rows a day for the tracked sets; I could not re-count it, the
fixture archive holds 3 small groups: 5, 13 and 3 kept rows):

| What | Rows | Size |
|---|---|---|
| Backfill, 146 weeks, upper bound | 657,000 | 78 MB |
| Backfill, likely (older weeks hold fewer of today's sets) | about 360,000 | about 43 MB |
| Daily rows, 1 year | 1,640,000 | 195 MB |
| Daily rows, 2 years | 3,290,000 | 390 MB |

So the backfill is reasonable, but backfill + daily passes the contract's 300 MB aim after about 15 months and
nothing thins old rows. Estimate, not a measurement of real data. Fix ideas: keep one day a week for rows older
than 6 months; `WITHOUT ROWID` would save roughly a third.

## Low

- **L1. Retry-After is cut to 60 s (Whatnot) / 120 s, and the date form is ignored** (`fetch.py:105, 118-124`,
  proof B): `Retry-After '3600': 4 requests sent, waits [60, 60, 60]`; `'Wed, 03 Dec 2026 22:00:00 GMT': waits
  [2.0, 4.0, 8.0]`. Three more requests go out inside the time the site asked us to stay away. When the wait
  asked for is longer than the cap, stop instead of retrying.
- **L2. A killed daily price run forgets its progress** (`tcgcsv.py:455-457`, saved only after the loop; proof
  D2): `progress note: None`, the next run asks every address again. No doubled rows (checked: 0), at most about
  400 repeated requests. The killed run stays in `runs` with ok empty.
- **L3. Reading show numbers again can blank good ones** (`whatnot.py:381-402`, proof G): with `full=True`, an
  answer that lacks a field overwrites the saved value: `(42, 9000, 31000)` became `(None, None, 31000)`. Keep the
  old value when the new one is missing, as `_store_show` already does.
- **L4. Two NewsBot tournaments with the same name on the same day become one row that flips every run**
  (`calendar.py:148-164` matched on kind, title, date, source; proof M): stored 1 time, "rows changed 2" on every
  run, weight ends as whichever came last (0.3 instead of 1). I did not open the live NewsBot database to see
  whether such pairs exist.
- **L5. "Collect now" runs at normal priority.** Below-normal is set only in `run.main()` (the scheduled task,
  also `Priority 7` in the task XML) and for the safety net thread (`server.py:229-230`). A press during a stream
  unpacks archives at normal priority. One core, short bursts, so small.
- **L6. A 20 MB weekly report needs about 330 MB of memory for a few seconds** (proof I): 76,815 rows, preview
  4.7 s, commit 5.7 s, peak 328 MB, 15 bad rows left out, renamed copy and a copy with other line ends both all
  duplicates. Works; just heavy if pressed mid-stream.
- **L7. A run that outlives the 2-hour lock removes the next run's lock when it ends** (`run.py:120-126`,
  proof K): run A's lock is taken over by run B after 2 hours; when A finishes it deletes the file without
  checking it is still its own: `after A finishes, lock file exists: False (B is still running)`, `run C can
  start while B runs: True`. Two runs could then collect at once. Rows are upserts so nothing doubles, but the
  request pace to a site could double. The task is stopped at 2 hours anyway, so this needs a hung run started
  from the button. Fix idea: write a random id into the lock and only delete a lock that still holds it.
- **L8. Accessories with "Case" or "Box" in the name are filed as sealed card product** (`tcgcsv.py:130-146`,
  proof N): `Dark Magician Girl Card Case -> case`, `Duelist Card Case -> case`, `Deck Case -> case`,
  `Storage Box -> box`, all sealed=1. The price-heat index reads kinds box, bundle and case
  (`wna/analysis/category.py:30`), so such items would be mixed in with booster boxes. I could not count how many
  real products are hit (no network in a review). Game mats, sleeves, portfolios and deck boxes are filed
  correctly as `other`. The other 22 names I tried came out right.

## Maybe (not proven)

- The Whatnot API was never called, so field names, `reverse=false`, and what an expired cursor answers are from
  the docs only. If an expired cursor answers something other than 400/422 (`whatnot.py:576`), the first full
  read would fail the same way on every run.
- Memory needed to unpack a real PPMd archive (it is set inside the archive; the fixture was made locally).
- Rows without a Ledger Transaction ID are keyed by order + type + amount: two real, equal events in two
  different files (two equal part refunds) would count as one.
- If show-report order ids and API order ids are written differently, the same order would be stored twice.
- A copy of a weekly report re-saved by Excel could turn long ids into `1.23E+17`; real id shapes unknown.
- A future banlist date or tournament that moves in NewsBot leaves the old entry behind (only releases are
  cleaned).
- Payday for 2028-01-01 lands on Thursday 2027-12-30 because the Friday day off is treated as a bank holiday.
- First salt creation by the live watcher and the daily run at the same moment could hash a few buyers twice.

## Checked and found fine

- **TCGCSV rules** (proof Q, code, their tests): own User-Agent sent (`WhatnotAnalytics/1.0 ...`); 150 ms
  between requests measured (rule: 100 ms); `last-updated.txt` is the first request and a known build asks
  nothing else; a run is capped at 2,500 requests, a normal day about 400, the backfill at most one archive per
  2 s for 30 minutes, so far under 10,000 a day; every request limited to `tcgcsv.com`; an archive is written as
  `.part`, renamed, reused after an interruption and never fetched twice (their tests, and proof C shows 1
  download).
- **Whatnot rules**: only `https://api.whatnot.com`, redirects refused, 2.00 requests a second measured,
  nothing scraped anywhere in the lens (no whatnot.com, Konami, Reddit, YouTube or Trends address in the code).
- **NewsBot**: opened with `mode=ro`; a write through that connection is refused ("attempt to write a readonly
  database"); missing or changed database is a failed run and the events stay.
- **Re-running**: prices, groups, products, shows, orders, ledger and events are all upserts; the first full
  order read saves its place with each page in the same transaction; a backfill day is one transaction and is
  marked done only after it; 0 doubled rows after a killed run.
- **Failures**: 404/403/429/500/timeouts, empty and reshaped answers are refused whole with a plain message and
  the old data kept (their tests; I read the checks). One collector failing does not stop the others.
- **Imports**: same file under another name = all duplicates; both header spellings; UTF-8 with and without BOM,
  UTF-16, cp1252; refund rows kept as their own rows; bad rows listed and left out; commit is one transaction.
- **Calendar** (proof H): all 44 federal holidays 2024-2027 match my own table; Black Friday 11-29, 11-28,
  11-27, 11-26; Social Security Wednesdays moved to the day before on 2024-06-18, 2024-12-24, 2026-11-10 (the
  three holiday Wednesdays); 24 first/fifteenth paydays a year, none on a weekend.
- **Clock changes** (proof H2): for 2024-2027 the spring week is 167 hours, the autumn week 169, and the clock
  jumps at the right minute on the right Sunday.
- **Daily run weight**: scheduled task is below normal priority, stops after 2 hours, one at a time; lock file
  works; a normal day is about a minute of small requests; one archive took S2 4.5 s to unpack.

## Google Trends importer (proof T), found fine

UTF-8, cp1252 (accented "Pokemon") and UTF-16 with a mark all read 5 of 5 lines; quoted cells and Excel's US
dates read; `<1`, blank, "abc" and "150" cells: the good values are kept, the bad ones named, the empty line
counted bad; a date twice keeps the first; the same file under a new name is all duplicates. A 16 MB file takes
3.7 s. Refused with the general "not a file this app reads" message, which is safe but not helpful: UTF-16
without a mark, a copy saved with semicolons, and a file over 20 MB (the page stops those earlier). A copy with
the same numbers but other line ends is stored as a second import; that is the documented design (each download
is its own scale) and the analysis reads the latest one.
