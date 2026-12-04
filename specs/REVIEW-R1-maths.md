# REVIEW R1: are the numbers and the verdict right?

Reviewer R1, 2026-12-03. Lens: everything in `wna/analysis/` against PLAN.md sections 4-5 and CONTRACT.md
section 3. I changed no project file except this one. No secret was opened, no network was used, the live data
folder was not touched.

**Result: 1 high, 7 medium, 8 low.** The basic arithmetic is right (medians, the price index, the z-score, the
time zone, refunds and cancelled orders in the show numbers, gaps, zero-sale shows, forecast ranges). The
problems are in what the numbers are allowed to decide: the biggest one is that your own stream's reach is
counted as "the category", so a bad week of yours can be blamed on Yu-Gi-Oh as a whole.

## How I proved things

- Ran the analysis tests as they are: `python -m unittest discover -s tests -p "test_analysis_*.py"` ->
  128 tests, OK.
- Wrote one proof script that builds small fake databases with `tests/fakedata.py` and prints what the analysis
  says. Each finding below names its part (P1 to P16) and quotes the output.
  Script: `C:\Users\<you>\AppData\Local\Temp\claude\s\237155213087\scratchpad\r1\proofs.py`
  Output: `C:\Users\<you>\AppData\Local\Temp\claude\s\237155213087\scratchpad\r1\proofs_out.txt`
  (a temp folder: it can be cleared by a reboot, so the key output lines are copied into this file).
- Planted 30 mistakes, one at a time, in a copy of the code in my temp folder and ran the 128 tests on each copy
  (`C:\Users\<you>\AppData\Local\Temp\claude\s\237155213087\scratchpad\r1\mutate.py`). 27 were caught,
  3 were not (see L8).

---

## HIGH

### H1. Your own tile impressions can decide the category verdict, and then the app answers "it's the category"
`wna/analysis/category.py` lines 34, 314-320, 363-366; `wna/analysis/verdict.py` lines 31-41.

"How often Whatnot showed your stream" is one of the four category signals (weight 0.75). The Google Trends
file and the hand notes are optional, so in ordinary use the category is judged from sealed prices and your own
impressions only, and in the first weeks from your impressions alone. Each signal is capped at 4 "spreads", and
a 30% drop on one stream reaches that cap. Prices at about 0 and impressions at -4 give
(1.0 x 0.2 + 0.75 x -4.0) / 1.75 = -1.6, which is below -1: SLOWER.

Proof (P2): the fake database "normal category, my streams below", no Trends file, no notes. Then I lowered the
impressions of ONE show (Tue Dec 1) by 30% and changed nothing else:

```
before category: normal z 0.55 conf low | me: below | who: your_streams
after  category: slower z -1.6 conf low | me: below | who: category
   parts: price_heat_yugioh ok +0.1% z 0.2 | my_impressions ok -28.6% z -4.0 | trends no_data | notes no_data
headline: Yu-Gi-Oh on Whatnot looks SLOWER this week; your last 3 streams were below your usual.
who: Mostly the category: Yu-Gi-Oh as a whole looks slower (-12.2%, estimate) and your streams are down too (-42%).
```

With no prices yet (impressions the only signal) it is the same, at z -4.0. So the one question the app exists
for gets the wrong answer in the most likely real set-up: when your streams are down and your reach is down
with them (which is what "it's my streams" usually looks like), the app says "mostly the category". It is the
same signal counted on both sides. The confidence does say "low", but the headline and the "More likely the
category" tile do not carry that.

Suggested fix (for the builders): do not let `my_impressions` produce a verdict without at least one outside
signal (prices, Trends or notes) pointing the same way; or keep it out of the score and show it beside it. When
the category verdict rests on your own data only, `who` should answer "unknown", not "category".

---

## MEDIUM

### M1. A slow steady drift is scored as the largest possible move, every week
`wna/analysis/category.py` lines 169-191 (`series_part`).

The z-score is "this week's change against the 8 weeks before" divided by how much that change has wobbled.
When a measure drifts steadily, the change is about the same every week, the wobble is tiny, and the result
hits the cap of 4 week after week.

Proof (P4), made-up series, (change %, z) of the last 7 weeks:

```
prices drifting down 0.5% a week, +-0.1% wobble -> (-2.18, -4.0) (-2.22, -4.0) (-2.12, -4.0) (-2.2, -4.0) ...
impressions growing 2% a week, +-1% wobble      -> (8.2, 4.0) (8.53, 4.0) (9.97, 4.0) (9.05, 4.0) ...
```

Sealed boxes of recent sets often slide slowly for months after release. With real prices that would read
"sealed prices z -4.0" permanently, and with H1's arithmetic that alone is SLOWER every week. A growing seller
gets "BUSIER" from their own growth the same way. Not provable on real data (none collected yet), but the
arithmetic is certain. Suggested fix: measure the week against the usual change (subtract the median of the past
changes before dividing), or raise the floors (0.5% for prices is very small).

### M2. Best times: one lucky show can still take the top slot
`wna/analysis/besttimes.py` lines 78-99.

The pull toward the overall middle (k = 2) moves a single show only two thirds of the way back. A show at 1.5
times the middle is not flagged as an outlier when your nights vary normally, and it still wins.

Proof (P5): ten Tuesday 7 PM shows between $420 and $780 (middle $600), and one Friday 2 PM show of $900:

```
top: Friday 2 PM score 23333 (shows: 1), Tuesday 7 PM score 20000 (shows: 10)
lucky flagged as outlier? False
overview: "Best time this week: Friday 2 PM (from your own past streams)."
```

The overview names it without saying it comes from one show. Suggested fix: only cells with 3 or more shows
(status "ok") may be in `top` and in the overview; show "few" cells on the map only.

### M3. Best times: one note can crown a slot
`wna/analysis/besttimes.py` lines 73, 81-82.

The crowding adjustment divides by sqrt(slot count / overall count) with no pull toward the middle and no
minimum number of notes. One note that counted 2 live shows where the usual is 20 multiplies the score by 3.2.

Proof (P5, second part): Tuesday shows sell $215 an hour, Thursday shows $133 an hour; one single note on a
Thursday at 8 PM says "2 live shows":

```
top: Thursday 8 PM score 43921, Tuesday 7 PM score 20694
Thu 7PM 13889, Thu 8PM 43921 (same shows, same sales per hour)
```

Suggested fix: need 3 notes in a cell before adjusting, and limit the adjustment (for example 0.7 to 1.4).

### M4. Shows that come from an imported file get a made-up short length, so their sales per hour is far too high
`wna/analysis/shows.py` lines 167-172; used by `besttimes.py`.

A show known only from the weekly orders file has no length, so the code takes first sale to last sale (at
least 15 minutes). That is always shorter than the real stream, sometimes much shorter.

Proof (P9): eight API shows of 3 hours and $600 ($200 an hour) and one imported show with $600 in 3 sales
within 20 minutes:

```
minutes 20 estimated True sales/hour $ 1800.0
top: Friday 2 PM score 73333 (shows: 1), Tuesday 7 PM score 20000 (shows: 8)
```

The Me page marks the length as an estimate, but best times uses it as if it were measured. It also covers only
the hours between first and last sale. Suggested fix: leave shows with an estimated length out of the
sales-per-hour score (or compare their total sales, not a rate).

### M5. Forecast: one good week is counted once for every event kind in it, then the effects are multiplied
`wna/analysis/forecast.py` lines 89-95 and 119-125.

Proof (P6): two past weeks had both a holiday and a shopping day and did $1,200 against a usual $600. The next
week with a holiday and a shopping day is forecast at:

```
effects: shopping x2.0 (2 examples), holiday x2.0 (2 examples)
point: mid 240000, multiplier 4.0      -> $2,400, where the past such weeks did $1,200
```

On the real calendar this is the Thanksgiving week (holiday + shopping + promo) and the Christmas run-up
(shopping + holiday). Suggested fix: learn from the combination, or use the largest single multiplier of the
week instead of the product.

### M6. "At your usual" while sales are down 40%
`wna/analysis/me.py` lines 67-76.

The verdict is the plain average of the viewer change and the sales change, so one hides the other.

Proof (P10): usual 40 viewers and $600; last 3 streams 48 viewers and $360:

```
usual -10.0 | Your last 3 streams were AT your usual (viewers +20%, sales -40%: $360 against a usual $600).
who: neither - "Nothing looks wrong on your side: your streams are at your usual."
```

The sentence shows both numbers, but the headline, the tile and the who-answer say nothing is wrong. Station S3
listed the 15% average as its own choice (report, decision 3). Suggested fix: "below" when either sales or
viewers is 15% or more down, and say which.

### M7. On Mondays the verdict flips to "prices only"
`wna/analysis/category.py` lines 276-283 (`judged_week`).

The current week is judged as soon as any one signal has a value in it. The daily collection at 3:30 PM on a
Monday brings one day of prices, so from then until your first stream or note of the week the verdict stands on
prices alone, and last week's full four-signal verdict is gone.

Proof (P12), the "slow" fake database, Monday Dec 7, 4 PM:

```
before Monday's prices: week 2026-11-30 slower high   (4 signals)
after Monday's prices:  week 2026-12-07 normal low    (prices ok; trends no_data; impressions no_data; notes not enough)
headline: Yu-Gi-Oh on Whatnot looks NORMAL this week; your last 3 streams were below your usual.
```

With this, the who-answer changes from "category" to "your streams" within a day without anything new being
known about Whatnot. Related: a Google Trends file only covers the week it was downloaded in, so that signal
drops out every following week. Suggested fix: judge last week (the last complete one) until the current week
has at least 2 signals, and say on the page which week and how many signals.

---

## LOW

### L1. A fully refunded sale is still listed as a best seller
`wna/analysis/products.py` lines 46-79: refund rows are skipped, never subtracted. Proof (P8): a $500 sale and
its $500 refund, plus a $30 sale:

```
my_best_sellers: Refunded case 1 x $500.00, Kept pack 1 x $30.00
the show itself (right): 1 sale, 3000 cents
```

The show numbers handle the same rows correctly; only the Products list is wrong.

### L2. The forecast runs on history of any age
`wna/analysis/forecast.py` lines 40-50, 114: "the last 8 streamed weeks" has no age limit. Proof (P7): six
weekly shows in October-November 2025, nothing since:

```
forecast status: ok | points: Dec 7 2026 low 60000 mid 60000 high 60000
me: "You have not streamed in the last 4 weeks, so there is nothing recent to compare."
```

A forecast of exactly $600 with a zero-width range, from year-old shows. PLAN says "your recent weekly median".

### L3. The category "change %" is an average of unlike things
`wna/analysis/category.py` line 365. Proof (P11): `-26.7` is the weighted mean of prices -6.9%, searches -28%,
impressions -28.8% and note counts -38.1%. With prices only, the same SLOWER week shows -6.9. The Overview tile
prints it as "-27% vs the 8 weeks before" and the who-sentence as "Yu-Gi-Oh as a whole looks slower (-26.7%,
estimate)", which reads as "the category is down 27%". It is not a measurement of anything; the per-signal
numbers are the honest ones. The "you fell a good deal more than the category" test (`verdict.py` line 39)
compares your sales and viewers with this blend.

### L4. need_days can promise too little
`wna/analysis/category.py` lines 182-186, 350-357. Proof (P13):
- 9 old weeks, a 10-week hole, then this week: `not_enough_data need_days 7` (really about 8 more weeks, since 4
  base weeks and 4 past changes must be rebuilt).
- Only a Google Trends file that is too short: "about 35 more days needed". Waiting adds nothing to a file; the
  owner has to download a longer one.
- Checked and fine: `little()` gives 42 days for prices (8 weeks needed, 2 held) and 6 days for your streams
  (3 more shows at a 2-day pace); the forecast gives 7 days for 5 of 6 weeks.

### L5. `ledger_kind` reads any type with "sale" or "earning" in it as a sale
`wna/analysis/shows.py` lines 26-35. Proof (P16): `sales_tax -> sale`, `tip_earnings -> sale`,
`shipping_refund -> refund`. The importer tells the owner that a type it does not know "is not counted as a
sale"; the analysis would count these. No such type is known to exist in Whatnot's files today.

### L6. "Best time this week" is not about this week
`wna/analysis/verdict.py` line 106: the slot is the best of the last 26 weeks. The page card words it correctly
("Your best time so far").

### L7. The screenshot: impressions 0% in one table, -28.8% in the other. Two honest windows, not a bug, but not explained
Proof (P1) on the "slow" fake database:

```
recent show-20261126 week 2026-11-23 impressions/hour 3026.0
recent show-20261128 week 2026-11-23 impressions/hour 3103.7
recent show-20261201 week 2026-11-30 impressions/hour 2145.3
median of the 3: 3026.0   usual: 3038.3      -> -0.4%, shown as 0%
this week's value: 2145.3   base (8 weeks before): 3012.3   -> -28.8%
```

The upper table is the middle one of your last 3 streams (two of them last week); the lower table is this
week only, and this week has one stream so far. Both are computed correctly. On the page the lower table says
"Each signal is this week compared with the middle of the 8 weeks before" and the upper one says "last 3
streams", but nothing tells the reader that the same measure appears twice with different windows. One
sentence under the upper table would do. Note that the -28.8% here comes from a single stream (see H1).

### L8. Three planted mistakes the tests did not notice
27 of 30 were caught (medians, refunds, cancelled orders, giveaways, gaps as zeros, zero-sale shows, outliers,
the clock change, local weeks, the index chain, the cap, weights, shrinkage, forecast range and base,
confidence, the live cut-off). Not caught:

| Planted mistake | Why it matters |
|---|---|
| SLOWER from z below -0.5 instead of -1 (`category.py` line 366) | the main threshold has no test near it: every test database is far beyond it (all signals at the cap) |
| my streams band 15% changed to 25% (`me.py` line 11) | same: no test between 15% and 25% |
| the OLDEST Google Trends file used instead of the newest (`category.py` line 119) | the report says files are "never mixed" and old ones "not used"; no test has two files covering the same week |

---

## Maybe (not proven)

- **Google's last row is a partial week.** A Trends export's newest week is unfinished and is often lower than
  full weeks. The app compares it with 8 full weeks, so "Google searches" may read down every time a fresh file
  is imported. Needs a real file.
- **The same show twice.** If the API's show id and the file's Livestream ID are written differently for the
  same show, the show would exist twice (once with real numbers, once estimated). Needs real data.
- **A zero-sale show without analytics.** A show whose Whatnot numbers never arrive and that has no orders is
  "no data", not 0 (P16, `unknown`). Right while the numbers are pending; if Whatnot never produces them for
  short shows, real zero-sale nights would be missing from your usual. Shows known only from the weekly file
  can never be zero-sale shows at all (a show with no orders is not in that file).
- **Partial refunds** (S3's own question 1): if a refund row carries the full item price, a partly refunded
  order disappears. Needs a real file with a refund.
- **API show numbers and refunds** (S3 question 4, accepted): Whatnot's own `sales` for a show is used as is;
  later refunds and cancellations are not taken off. Shows from files do have them taken off, so the two kinds
  are not measured quite the same way.
- **The price index starts at 100 wherever the chart starts**, so the same week has different index values on
  the Category page, the Future page and the export. The verdict is not affected (it uses ratios).
- **The category baseline follows a long slump.** After about 8 slow weeks "slow" becomes the usual and the
  verdict returns to NORMAL. That is how "against the 8 weeks before" works, but the page does not say so.
- **A sale in the spring "missing hour"**: `local_to_utc` reads 2:30 AM on the clock-change night as 3:30 AM
  daylight time; its comment says otherwise. No effect on stored data (everything stored is UTC).

## Checked and found fine

- **Chain-linked price index**, by hand (P3): week 1 ratios 1.10, 1.00, 0.95 -> median 1.00 -> index 100,
  breadth 33.3%; an empty week is None, not 0; the next week is compared with the last week that had an index:
  1.10, 1.05, 1.00, 1.10 -> 1.075 -> 107.5, breadth 75%. The code gives exactly that. A product that appears
  later joins only once it has two prices; old sets, singles and tins stay out (tests, and planted mistakes
  M12, M15, M26 were caught).
- **z-score**, by hand (P3): 17-week series ending at 90: change -0.1, spread 0.022239 (1.4826 x MAD of 12 past
  changes), z capped at -4.0. Code and hand agree to 6 decimals.
- **Gaps are not zeros**: every median skips missing weeks; weeks without a stream are left out of the forecast,
  weeks with a stream and no sales count as 0 (planted mistakes M10, M21 caught).
- **Zero-sale streams are kept** (P16: API show with 0 sales, and a show with only a giveaway and a cancelled
  order, both count as 0; M14 caught). Only the high side is flagged as an outlier.
- **Outliers leave the usual**: release days, promo days, one huge sale, viral viewers (tests; M08 caught).
  The 10% spread floor is sensible.
- **Refunds, cancelled, failed, giveaways** in the show numbers (P16: a refunded order is taken out, 1 sale of
  $30 left; M02, M03, M19, M27 caught).
- **Forecast range holds its middle**: 61 random histories with zero weeks, missing viewers and random events,
  every point low <= mid <= high and low >= 0 (P15); also by reading lines 126-130.
- **Time zone and daylight saving** (P14): this PC has no time-zone data, so the hand-coded rule is used. Spring
  2026 and 2027 and autumn 2026 switch at the right second; Sunday 11:59 PM / Monday 12:00 AM Central land in
  the right week; a show across the repeated hour and one across the skipped hour cover the right local hours;
  7 PM local is 00:00 UTC before and 01:00 UTC after the change (M09, M13 caught).
- **Money**: stored and summed as whole cents; divisions (average price, per hour, forecast) are rounded back
  to whole cents at the end; `fmt_money` and `usd` use integer maths.
- **Who-is-it rule table** matches the contract (M17 caught); missing data gives "unknown", never a guess.
- **Confidence levels** match the contract (M29 caught).
- **Not-enough-data rules**: 4 baseline shows, 6 streamed weeks, 3 products a week, 2 notes this week and 4
  before, 4 base weeks and 4 past changes: all enforced; an empty database shows no number anywhere.
- **Trends files are never mixed**: one file per series and per verdict (by reading; but see L8, third row).
- **Analytics not yet GENERATED**: the collector writes a show's numbers only with status GENERATED
  (`collect/whatnot.py` line 374), so the analysis never reads half-made numbers.
- **Live page**: usual at this point counts only orders up to that minute, giveaways and cancelled out
  (M28 caught).
