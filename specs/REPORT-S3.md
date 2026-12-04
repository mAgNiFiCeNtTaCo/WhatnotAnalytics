# REPORT S3: the analysis

Station S3, 2026-12-03. Everything in `wna/analysis/`, `tests/test_analysis_*.py` and `tests/fakedata.py`.
No shared file was changed. No git commands that change anything were run.

## What was built

| File | What it does |
|---|---|
| `wna/analysis/stats.py` | median, mean, MAD, modified z-score, robust spread, percentiles, shrinkage, % change, straight-line fit. None is skipped everywhere, 0 is counted |
| `wna/analysis/common.py` | the result envelope (status, need_days, message, estimate, sources with last_updated and stale_since from `db.source_status`, generated_at), week helpers, plain-words formatting (money, %, dates, "Tuesday 7 PM") |
| `wna/analysis/shows.py` | the owner's shows with their numbers (API numbers first, then stored orders, then imported file rows; refunds taken off), outlier flags, "your usual" |
| `wna/analysis/category.py` | `trends(conn, weeks=52, now=None)` and the category estimate (4 parts, weights 1.0 / 1.0 / 0.75 / 1.5, combined z, confidence, Pokemon and One Piece beside it) |
| `wna/analysis/me.py` | `streams(conn, weeks=12, now=None)`, and `summary()` (the `me` block of the overview) |
| `wna/analysis/verdict.py` | `overview(conn, now=None)`: headline, category, me, who, best_time, next_bump |
| `wna/analysis/besttimes.py` | `heatmap(conn, now=None)`: 7 x 24 cells, shrinkage k = 2, competition from notes, top 3 |
| `wna/analysis/products.py` | `summary(conn, now=None)`: rising, falling, chase_rising, my_best_sellers, upcoming |
| `wna/analysis/forecast.py` | `forecast(conn, weeks=4, now=None)`: my_sales_cents, my_peak_viewers, category_price_index_yugioh, calendar_effects, method |
| `wna/analysis/future.py` | `future(conn, days=60, now=None)`: events + forecast |
| `wna/analysis/live.py` | `view(conn, poller_state, now=None)`: poller state + minutes_in + usual_at_this_point |
| `wna/analysis/export.py` | `table(conn, name, now=None) -> (headers, rows)` for the 9 names; `export.NAMES`; unknown name raises ValueError |
| `tests/fakedata.py` | hand-made databases for every station (below) |

Every function only reads. Function names, arguments and payload keys are the ones in CONTRACT.md section 3;
the server (S4) already calls them with those names and all its tests pass against this code.

A headline from the fake "slow" database, as the owner would read it:

> This week Yu-Gi-Oh on Whatnot looks SLOWER (estimate, high confidence): sealed prices -6.9%, Google searches
> -28%, your tile impressions -29%, live shows in your notes -38%. Your last 3 streams were BELOW your usual
> (viewers -36%, sales -40%: $354 against a usual $588). Mostly the category: Yu-Gi-Oh as a whole looks slower
> (-26.7%, estimate) and your streams are down too (-38%). Best time this week: Thursday 7 PM (from your own
> past streams). Next demand bump: Test Winter Set (fake) releases on Dec 11.

## tests/fakedata.py (for the other stations too)

`conn, folder = fakedata.build(category="slow|normal|busy", me="below|usual|above", ...)`, then
`fakedata.close(conn, folder)`. The file is `<folder>/analytics.db`, so a test server can point `WNA_DATA` at
the folder. Everything is placed around `fakedata.NOW` (Thursday 2026-12-03, 3 PM Central); pass `now=fakedata.NOW`
to the analysis. Fixed seed: two builds are identical.

- Shortcuts: `slow()`, `normal()`, `busy()`, `empty()` (schema only), `little()` (too little data), `gappy()`
  (nothing collected 5 and 6 weeks ago: no prices, no shows, no notes), `with_outliers()` (a release-day show and
  one huge sale), `with_zero_sale()`. Options: `market_wide=True` (Pokemon and One Piece move with Yu-Gi-Oh),
  `stale=True` (TCGCSV stale with a failed run), `gaps=(-5, -6)`, `weeks`, `market_weeks`, `trends_weeks`,
  `notes_weeks` (None leaves that kind of data out).
- Contents: 3 card games with sealed products, an old set and chase cards (weekly prices); one Google Trends
  file; 3 notes a week; shows Tue / Thu / Sat 7 PM Central across the 2026-11-01 clock change, the last 4 weeks
  with their orders (plus a giveaway and a cancelled order per show, and fake buyer keys so "no buyer data" can
  be tested); a small calendar; collector runs.
- Adders for exact hand-made cases: `add_show`, `add_order`, `add_ledger`, `add_note`, `add_event`, `add_group`,
  `add_product`, `add_price(s)`, `add_trends`, `add_run`, and `local(day, hour)` / `monday(weeks_ago)`.

## Tests

Command: `python -m unittest discover -s tests` (from the project folder).

Result on 2026-12-03: **338 tests, all pass** (the whole project, every station). Mine alone
(`python -m unittest discover -s tests -p "test_analysis_*.py"`): **128 tests, all pass**, about 30 seconds.
No network, temp folders only, all cleaned up.

| File | Tests | What is proven (expected numbers worked out by hand in the comments) |
|---|---|---|
| `test_analysis_stats.py` | 11 | median, mean, MAD, modified z, percentiles, shrinkage; None skipped, 0 counted |
| `test_analysis_me.py` | 30 | below / at / above your usual (-45% sales, -30% viewers example); a 0-sale stream counts as 0; unknown sales are not 0; weeks without a stream do not count; one huge sale, viral viewers, release day and promo day are flagged and left out of the usual; ordinary shows are not flagged; need_days from the owner's pace; sales from API / orders / file rows with refunds, cancelled, failed and giveaways; scheduled / live / cancelled shows ignored; local time across the clock change; the envelope with a stale source |
| `test_analysis_verdict.py` | 36 | z-scores of a hand-made series; cap and floor; gaps are not zeros and do not drag the median; need_days; confidence levels; the price index (chain, breadth, old sets / singles / tins kept out, fewer than 3 products = no data, gap weeks = None and the chain goes on); the weighted score; old Trends files not used and files never mixed; "last week" when this week has nothing; notes at similar hours; **who** for all four answers (rule table and whole databases); slow / normal / busy databases say slower / normal / busier; too little data says not enough with need_days 42; empty database; PC-off weeks; all card games vs only Yu-Gi-Oh; same seed = same result |
| `test_analysis_besttimes.py` | 14 | hours covered (short ends, past midnight, both clock-change nights); **one lucky show does not top the map** ($142.50 beats $140.00 beats $104.00 by hand); never-streamed slots are "no data"; a crowded slot scores lower; 0-sale show counts; unknown sales left out; outliers left out; too few shows |
| `test_analysis_forecast.py` | 17 | middle $1,100 from a history with a 0-sale week and a no-stream week ($900 or $1,200 would mean a bug); range $366.67-$1,300; **wider range when the calendar has no examples**; a learned multiplier with 2 examples; 1 example is not enough; small / other-game releases and paydays ignored; **every range holds its middle** on 6 fake databases and for a seller who only grows; price-index line; not enough data (5 of 6 weeks = 7 days); the Future page |
| `test_analysis_pages.py` | 20 | live: usual at 2, 45 and 100 minutes, giveaways and cancelled orders out, not live, no token; products: 4-week changes, best sellers, upcoming; **exports never contain buyer data** (headers, every cell, and every page result as JSON), zero vs unknown, gap weeks as empty cells, unknown export name refused |

## Decisions that go beyond the wording of the contract (please check)

1. **Outlier spread floor.** The modified z-score uses the MAD, but never less than 10% of the median. Without
   it, a run of nearly equal shows (MAD close to 0) flagged a perfectly ordinary $600 show: my tests caught
   that. In effect a show is only an outlier from about 1.5 times the median up. Only the high side is flagged
   (a bad night is real and stays in). The shows a show is compared with: those of the 8 weeks before it plus
   itself; with fewer than 5, those within 8 weeks either side.
2. **Release days that count:** Yu-Gi-Oh (or "all") releases with weight 0.6 or more (core sets, tins, decks,
   specials), not 0.3 reprints, plus `promo` events. `shopping` days (Black Friday, the whole December run-up)
   are NOT flagged, because S2 stores Dec 1-24 as one `shopping` event and that would throw out a month of
   shows. Black Friday 2026 is covered by the promo days anyway.
3. **"The last streams" = the last 3 shows of the last 28 days.** Below / above your usual from 15% (average of
   the peak-viewer change and the sales change); the category uses z = 1 as the contract says. The 15% is my
   choice: the contract gives no number for the owner's side.
4. **Category z-score:** change = week / median of the 8 weeks before - 1; z = change / (1.4826 x MAD of the
   same figure over the 26 weeks before), needs 4 weeks for the base and 4 past changes (so 8 earlier weeks:
   need_days counts toward that). Each part's z is capped at +-4 and its spread has a floor (prices 0.5%,
   searches 2%, impressions 2%, notes 5%), so a measure that never moved cannot turn a wiggle into "busier".
   `change_pct` of the category is the weighted average of the parts' % changes (mixed measures: shown as an
   estimate, the sentence lists each part's own number).
5. **Which week is judged:** this week when any part has a value in it, else last week (the sentence then says
   "Last week (Nov 23 to Nov 29)").
6. **Notes part** with fewer than 4 past weeks of notes: the spread comes from how much the single earlier
   counts vary. A note is only used when 2 earlier notes exist within 2 hours of its time of day.
7. **Price index over a gap:** a week with no prices is None; the next week is compared with the last week that
   had an index, so the chain goes on. A product counts per printing (sub type).
8. **Best times** use the last 26 weeks, leave out outlier shows, count an hour when the show covered 15 minutes
   of it, and skip neighbouring hours of the same day in the top 3. Cells with a note but no show are `few`
   with score None.
9. **Forecast** points are the next full weeks (the running week is neither history nor forecast). Event kinds
   it learns from: release (Yu-Gi-Oh, weight 0.6+), promo, shopping, holiday, tax_season, banlist, ycs; paydays
   and Social Security days fall in nearly every week, so they carry no signal. No examples = multiplier 1.0
   and the range 1.5 times as wide. The top-level status follows the owner's sales series; each series also has
   its own status.
10. **`vs_usual` on the Me page** compares each show with what was usual just before that show (the 8 weeks
    before it); the `usual` block is the one the verdict uses.
11. **Exports** are written for a spreadsheet: plain-words headers, dollars as text ("12.34"), empty cell for
    no data. No buyer key, no buyer state, no buyer counts.
12. Extra keys beside the contract's (all additive): category `other_games`, `market_note`, `is_current_week`;
    parts `weight`, `value`, `usual`, `history_weeks`, `need_days`; me `change_pct`, `usual_shows`,
    `outliers_left_out`; shows `sales_source`, `minutes_estimated`, `category_verdict`; heat map
    `shows_used`, `overall_sales_per_hour_cents`, `overall_competition`; forecast points `events`,
    `multiplier`, `no_examples_for`; `/api/me` also carries `summary`.

## Not done

- Not run against real data: there is no token and no collected prices yet. Thresholds (15%, the floors, the
  outlier floor) are reasoned, not tuned.
- The PLAN's "for similar weekday and time" for your usual is not in: the contract defines the usual as the
  median of all shows in the baseline weeks, and with 2-3 shows a week there are too few per weekday.
- Sell-through needs `items_listed`, which only a show report gives; otherwise it is None ("no data").
- `/slop-check` on the owner-facing sentences was not run by this station (the sentences reach the owner
  through S4's pages; best run once on the integrated app).
- No intel-card or PROGRESS.md update (the orchestrator's `/save-progress`).

## Contract questions

1. **Refund rows in the ledger.** I take a refund's size from `original_price_cents` (else post-coupon, buyer
   paid, net) and drop an order when its refunds reach its sale amount. If Whatnot's file puts the full item
   price on a partial refund row, a partly refunded order would vanish. A real file with a refund is needed
   to settle it.
2. **Ledger sale amount:** `original_price_cents` is read as the line total, not the unit price. S1 to confirm.
3. **Unknown ledger types** are not counted as sales (matches the importer's own warning). A row with no type
   is counted as a sale.
4. **API numbers vs refunds:** when a show has Whatnot's own `sales_cents` / `orders_count`, they are used as
   they are; ledger refunds are only taken off when sales come from stored orders or file rows.
5. **PLAN vs CONTRACT on the category rule:** PLAN section 4 says +-10% combined change and "high with 6+
   weeks"; CONTRACT section 3 says z < -1 / > +1 and 8+ weeks. I followed the CONTRACT. The setting
   `verdict_band_pct` is therefore unused.
6. `shopping` covers both single big days and the whole December run-up (S2). For "next demand bump" I accept
   any `shopping` start; if the December run-up should not appear as a bump, a separate kind would help.
