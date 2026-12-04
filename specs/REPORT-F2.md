# REPORT F2: the fixes for review R1 (the numbers and the verdict)

Station F2, 2026-12-03. Every finding of `specs/REVIEW-R1-maths.md` is fixed as the brief decided.
No network, no real Whatnot call, no secret opened, the live data folder not touched, no git command that
changes anything.

## Results

| Check | Command | Result |
|---|---|---|
| Whole suite | `python -m unittest discover -s tests` | 462 tests, all pass (341 before F1 and F2 started) |
| Analysis tests only | `python -m unittest discover -s tests -p "test_analysis_*.py"` | 171 pass (128 before) |
| New tests for the fixes | `tests/test_analysis_r1_fixes.py` | 41 pass |
| The same 41 on the code as it was (a copy of the last commit, in my temp folder) | | 37 fail, 4 pass (see "Fails before") |
| The reviewer's 3 unnoticed planted mistakes (L8), planted again in a copy | | all caught now |
| End-to-end check | `python tests/e2e_check.py` | 186 steps, 186 PASS |
| Screenshots | `python tests/shots.py --out specs/shots/f2` | 46 pictures, 0 problems; Overview, Best times, Future looked at |

**e2e expectations: none had to change.** The four expected answers (normal / slower / busier / empty) are the
same under the new rules. What does differ on the fake data is the confidence of the "slow" and "busy" cases
(medium, was high), because the fake Google Trends file is "downloaded" mid-week and its unfinished week is now
left out; the e2e check does not look at confidence.

## Each finding, the fix, its test

Tests are in `tests/test_analysis_r1_fixes.py` unless another file is named. Class name first.

| # | Fix | Where | Test |
|---|---|---|---|
| H1 | Your tile impressions no longer count toward the category score (weight 0, `in_score: false`). The score is built from sealed prices, Google Trends and your notes only. Impressions are still worked out and shown in the table as "your own, for context", and in `category.my_impressions`. They can lower the confidence one step when they point clearly the other way; they never move the score. No outside signal with a result = `not_enough_data`, verdict none, who = unknown. | `category.py` (`OUTSIDE`, `heat`) | `H1_OwnImpressionsStayOutOfTheScore`: 4 tests (a 30% drop in impressions leaves NORMAL at +0.34, was SLOWER at -1.52; impressions alone = no verdict and who unknown; the whole "slow" fake database without outside signals = unknown; impressions against the verdict change the confidence medium -> low and the score not at all) |
| M1 | z = (this week's change minus the median of the past changes) / spread. Price spread floor 1% (was 0.5%). Same rule for the notes when they have 4 past weeks. | `category.py` `series_part`, `notes_part`, `SPREAD_FLOOR` | `M1_SteadyDriftIsNotAHugeMove`: 5 tests (prices sliding 0.5% a week score 0.0, was -4.0 every week; with a wobble under 0.5 for 7 weeks running; a seller growing 2% a week is under 1; a real 3% drop on top of the slide still scores -2.93; the floor) |
| M2 | `top` and the overview's best time only come from slots with 3 or more scored streams. Otherwise `top` is empty and `top_note` says "Not enough streams in any slot yet". Slots with 1-2 streams stay on the map, marked "few". | `besttimes.py`, `verdict.py` | `M2_BestTimeNeedsThreeShows`: 2 tests (the reviewer's lucky $900 Friday show no longer wins; four shows in four slots = no best time, said in plain words) |
| M3 | The crowding adjustment needs 3 or more notes in the slot and stays between 0.7 and 1.4. | `besttimes.py` `crowding_factor` | `M3_CrowdingNeedsThreeNotesAndIsLimited`: 3 tests |
| M4 | A stream whose length is an estimate (known only from an imported file) is counted as a stream in its slots but left out of the sales-per-hour score. | `besttimes.py` | `M4_EstimatedLengthStaysOutOfSalesPerHour`: 2 tests (the $1,800-an-hour imported show no longer tops the map; only imported shows = no map, and the page says why) |
| M5 | A week with several kinds of event uses the one learned multiplier furthest from 1.00, never the product. | `forecast.py` `week_multiplier` | `M5_OneMultiplierPerWeek`: 2 tests (holiday + shopping week forecast $1,200, was $2,400) |
| M6 | Your streams are BELOW when sales or viewers is down 15% or more (the sentence says which), ABOVE when one is up 15% or more and neither is down 15%, else AT. No averaging. | `me.py` `judge` | `M6_BelowWhenEitherIsDown`: 3 tests (viewers +20%, sales -40% is BELOW on sales, was "at your usual"); also `test_analysis_me.py` |
| M7 | The last complete week is judged until the current week has 2 outside signals. The result carries `week_start`, `week_end`, `is_current_week`, `signals_used`, `this_week_signals`, `judged_note`; the Overview shows it in the tile label and in bold above the signals table. The newest row of a Google Trends import is dropped when its period holds the import date. | `category.py` `judged_week`, `trends_by_import` | `M7_JudgeTheLastCompleteWeek`: 4 tests (part-week and part-month dropped; Monday's prices do not replace last week's verdict; prices alone never make the running week the judged one) |
| L1 | Refunds subtract in `my_best_sellers`: a fully refunded order is gone, a partly refunded one counts for what was kept. | `products.py` | `L1_RefundsComeOffTheBestSellers` |
| L2 | The forecast needs a stream in this week or the 6 before it, else `not_enough_data` with "No recent streams: your last one was in the week of ...". | `forecast.py` | `L2_ForecastNeedsRecentStreams`: 3 tests (year-old shows; right at 6 and 7 weeks; a stream this week counts) |
| L3 | The blended percent is gone from the page and the sentences. Shown instead: how many outside signals are down / up and the median of their percent changes, labelled "a rough guide, not a measurement of the category". The who-sentence uses that and names which of your numbers is down. | `category.py`, `verdict.py` `who`, `app.js` | `L3_NoBlendedPercent`: 3 tests; `test_analysis_verdict.py` `WhoIsIt` |
| L4 | `need_days` is counted week by week until a week can really be scored, so a long hole is counted (28 or 56 days in the two test cases, was 7). A Trends file that is too short has no `need_days` and says to download a longer one (Past 5 years). | `category.py` `weeks_until_enough` | `L4_NeedDaysIsHonest`: 2 tests |
| L5 | Ledger types map by an explicit list. `sales_tax`, `tip_earnings`, `shipping_refund` and any unknown type are neither a sale nor a refund. | `shows.py` `ledger_kind` | `L5_LedgerTypesByAnExplicitList`: 2 tests |
| L6 | Wording "Best time so far". | `verdict.py` | `L6_L7_Wording.test_best_time_so_far` |
| L7 | One sentence under the Overview's recent-streams table (`tables_note`): it covers your last 3 streams, the category table covers the judged week. | `verdict.py`, `app.js` | `L6_L7_Wording.test_one_sentence_explains_the_two_windows`; seen in the screenshot |
| L8 | Tests right at the thresholds: z -1.01 / -0.98 / +0.98 / +1.01, exactly 1.0 is NORMAL, the 15% band from both sides for sales and viewers, and two Trends files covering the same week (the newest wins). | | `L8_RightAtTheThresholds`: 3 tests; `M6_...test_right_at_the_fifteen_percent_band` |

### Fails before, passes after
I ran the 41 new tests against a copy of the code from the last commit. 37 fail there. The 4 that pass on the
old code are the three L8 tests (they exist to catch mistakes near the thresholds, the old code was right
there) and one L2 guard ("a stream this week counts as recent"). For L8 I planted the reviewer's three
mistakes again in a copy (SLOWER from -0.5, the band at 25%, the oldest Trends file): each one now fails
1 to 4 tests.

## Older tests changed on purpose
- `test_analysis_verdict.py`: the impressions tests were rewritten (class `OutsideSignals`); the price floor
  test expects z 1.0; the one-signal price test asks for its week by name and also checks that last week is
  the judged one; `WhoIsIt` uses the new sentences; the "slow" overview expects medium confidence and a new
  test covers the 3-signal, high-confidence case a few days later.
- `test_analysis_me.py`: the sentences name what is down; "just inside the band" uses -14%; a new test at
  exactly -15%.
- `test_analysis_besttimes.py`: the single Friday show is not in `top`; the crowding test uses 3 notes.
- `test_analysis_forecast.py`: forecast points carry `multiplier_from`.
- `tests/fakedata.py`: `build(..., trends_imported=...)`, plus `LATER` and `TRENDS_COMPLETE`. Nothing else.

## Files I changed
`wna/analysis/`: category.py, verdict.py, me.py, besttimes.py, forecast.py, products.py, shows.py.
`tests/`: test_analysis_r1_fixes.py (new), test_analysis_verdict.py, test_analysis_me.py,
test_analysis_besttimes.py, test_analysis_forecast.py, fakedata.py.
`web/app.js`: only inside `overview()`, `besttimes()` and the calendar-effects caption in `future()`.
`CONTRACT.md` section 3 and `PLAN.md` sections 4 and 5. `TEST_RESULTS.md`: one new section.
Nothing in wna/collect, wna/importers, server.py, fetch.py or db.py.

## Choices I made that the brief did not spell out
1. **The part-week Trends row is dropped when the analysis reads it, not at import.** I may not edit the
   importer, so the row stays stored (and in the trends export) and is left out of every calculation and
   chart. The import date is taken in the owner's time zone.
2. **"A bit of both" changed.** It used to compare your percent with the blended category percent, which is
   exactly the number L3 removes. It is now added when the category reading is low confidence.
3. **Impressions lower the confidence only when clearly opposite** (beyond 1 spread the other way from a
   SLOWER or BUSIER verdict). With a NORMAL category they change nothing: impressions down while the category
   is normal is the ordinary picture of "it's your streams".
4. **"Down / up" is the sign of each signal's percent change** as shown in the table.
5. **`change_pct` is kept in the category result** and now equals `median_change_pct`, so the Me page's
   "Category" column and the shows export keep working. `me.change_pct` is now the change that decided the
   verdict (the bigger drop or rise), not an average.
6. **Which week is judged with one signal only:** this week needs 2 outside signals; if it has fewer and last
   week has at least 1, last week is judged. With prices only (no Trends file, no notes) that means the app
   always judges the last complete week. If neither week can be scored, the newer week with any data is shown.
7. **The hole case gives 28 days, not the reviewer's "about 8 weeks",** when the old weeks are still within
   the 26 weeks the spread looks back on (then only the 4 base weeks need rebuilding). With the old weeks out
   of reach it is 56 days. The test feeds a value every week and checks the first scoreable week is that one.
8. **An owner who only imports files gets no best-times map** (M4: every length is an estimate). The page
   says so and points to the token. The orchestrator may want total sales per slot there instead.

## Not done / to know
- `charts.js` is not mine: the heat map legend still says "only 1-2 shows: less sure". The caption and the
  hover text now say such slots are not ranked.
- `/slop-check` was not run on the new page sentences (still open for the whole project, see TEST_RESULTS).
- The Me page (not mine) labels `category_change_pct` as "Category": it is now the median of the outside
  signals' changes for that week. A label like "outside signals, middle change" would be more honest.
- The reviewer's "Maybe" list was not in the brief and is untouched, except the first item (Google's last
  row is a partial week), which M7 covers.

## Contract questions
1. Is choice 8 acceptable, or should file-only owners get a map built on total sales per stream?
2. The contract table in section 3 (the `/api/overview` row) still lists the old key set; I added the new keys
   in the rules below it rather than rewrite the table. Say if the table should be rewritten too.
