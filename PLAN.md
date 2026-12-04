# WhatnotAnalytics: plan (waiting for the owner's OK)

Written 2026-12-03 after the research in DATA_SOURCES.md. Nothing is built yet.

## 1. Sources and why

| Source | Why | Needs |
|---|---|---|
| Whatnot Seller API, your own account | The only allowed source of show-level numbers: viewers, tile impressions, sales, orders, and shows that sold nothing | A new token just for this app (read:shows, read:reports, read:orders; write:reports optional). You paste it into the app's Settings; nobody else sees it |
| Whatnot CSV files you download (weekly orders report, show report) | The past before the API reaches, and a backup if you'd rather not use a token | You download them; the app imports them |
| TCGCSV (TCGplayer prices) for Yu-Gi-Oh, Pokemon, One Piece | Best free, allowed "is the market hot" signal, and it allows comparing card games | Nothing (free). The history backfill needs a small add-on (`py7zr`) to open the archive files |
| Google Trends CSV (you download monthly) | Interest in Yu-Gi-Oh vs Pokemon vs One Piece vs sports cards vs Whatnot, back to 2004 | A 1-minute download once a month |
| Yugioh_NewsBot database (read only) | Set release dates, current banlist, tournaments | Your OK |
| Calendar rules + a few hand entries | Holidays, Black Friday to Christmas, tax refunds, paydays, Whatnot promo days, banlist and YCS dates | Nothing |
| Optional quick category note | The only direct "how busy is Yu-Gi-Oh on Whatnot" number: you type how many Yu-Gi-Oh shows are live and the top viewer count when you look | Your choice (the Terms are unclear on hand notes) |

Not used: scrapers, paid tools, eBay, Reddit, YouTube, Twitch (reasons in DATA_SOURCES.md).

## 2. What gets collected, how often, where

- **Once a day** (one short run, about a minute, mostly waiting politely between requests; missed runs catch up
  when the PC wakes): new shows and their numbers, new orders, today's sealed-product and chase-card prices for
  the three card games, NewsBot's calendar. About 1-3 MB a day.
- **Only while the app is open and you are live**: your live show's orders every 15 seconds (lighter than the
  overlay's 4 seconds). Nothing runs in the background during a show unless the app is open.
- **Once, at the start**: every past show and order the API still has; TCGCSV price history from 2024-02-08,
  sampled once a week (about 150 downloads of ~3 MB, spread over about an hour at low priority, only the numbers
  we need are kept); any CSV files you import.
- **Where**: one SQLite database in `%LOCALAPPDATA%\WhatnotAnalytics\data\` (same style as NewsBot), raw
  downloads kept beside it. Every data point keeps its time (stored in UTC) and its source. A `runs` table
  records every collection: when, what, how many rows, any error. Buyer names are never stored.

## 3. Screens

1. **Overview**: the verdict in one sentence, for example: "Yu-Gi-Oh this week: NORMAL (estimate, medium
   confidence). Your last 3 streams: BELOW your usual (viewers -30%, sales -45%). Most likely your streams, not
   the category." Then the numbers behind it, how sure the app is, and the next demand bump (release date).
2. **Category trends**: Yu-Gi-Oh price heat and search interest over time, beside Pokemon and One Piece (sports
   cards: Google Trends only, since TCGplayer doesn't sell them); your hand notes by hour and weekday, if any.
3. **Me vs the category**: each of your streams next to the category estimate for the same week, day and hour:
   viewers, sales count, sales value, sell-through, average price, impressions, competition (from hand notes, or
   "no data").
4. **Best times**: a weekday x hour heat map from your own results (and your notes). Slots you have never
   streamed say "no data", not 0.
5. **Products**: which sets' boxes and chase cards are rising or falling, what you sold best (from your orders),
   and the coming releases.
6. **Future**: the event calendar and the 2-4 week forecast with a range, labelled as an estimate, with how it
   was made.
7. **Live**: your own show right now (orders, sales so far vs your usual at this point of a show). The category
   live view is not possible: no allowed source.
8. **Import**: drop a Whatnot CSV or a Google Trends CSV, see a dry-run preview (new rows, duplicates skipped,
   problems), then confirm.
9. **Settings / data status**: token, time zone, each source's last update and "stale since" warnings.

Every chart shows its source and last update, and has an "Export CSV" button.

## 4. How each number is calculated

- **A stream's numbers** (from the API): peak viewers, sales count = paid orders without giveaways (cancelled
  and failed orders taken out), sales value, average price = value / count, orders per 100 viewers,
  **sell-through** = items sold / items listed when a show report gives the listed count, otherwise shown as
  "no data". A show with 0 sales counts as 0 sales (it is a real data point).
- **Your usual**: the median (the middle value, which one huge sale can't drag) of your last 8 weeks of shows,
  for similar weekday and time. Averages are shown beside medians. A show more than about 3 typical spreads away
  from your usual is flagged as an outlier and left out of the usual.
- **Category heat (estimate)**: built only from signals that come from OUTSIDE your own streams, each "the week
  compared with the median of the 8 weeks before":
  1. Yu-Gi-Oh sealed price heat: median price change of booster boxes from sets of the last 2 years, plus the
     share of those products that rose.
  2. Google Trends for Yu-Gi-Oh (full weeks only: the unfinished week of a download is left out).
  3. Your hand notes, if any: Yu-Gi-Oh shows live vs your earlier notes at similar times.
  Beside it, for context: Yu-Gi-Oh vs Pokemon and One Piece prices (all card games down = market-wide), and
  your tile impressions per hour live. **Your tile impressions never move the score** (changed 2026-12-03 after
  review R1): they fall together with your own streams, so counting them blamed the category for a bad week of
  yours. They are shown next to the score and can only make the app less sure. With no outside signal there is
  no category verdict, and "me or the category" answers "can't tell yet".
  Each part's change is measured against how that part normally changes (a "z-score": the change, minus its
  usual change, divided by how much it normally moves; -1 means "one normal-sized move down"), so a slow steady
  slide is not read as a big move every week. Result: SLOWER if the weighted combination is below -1, BUSIER
  above +1, NORMAL between. Confidence: high when 3 outside parts agree on 8+ weeks of history, medium with 2,
  low with 1. The page shows how many outside signals are down / up and the middle of their changes, labelled
  a rough guide; it does not show one blended "category percent".
  The week judged is the last complete week until the current week has 2 outside signals; the page says which.
  (Changed from a flat +-10% on 2026-12-03: prices move a few % a week while search interest moves 20%, so one
  flat band would let search interest decide alone.) With too little data it says "not
  enough data yet: about N more days needed".
- **Your streams**: BELOW when sales or viewers is down 15% or more against your usual (it says which), ABOVE
  when one is up 15% or more and neither is down, otherwise AT your usual. The two are not averaged.
- **Me or the category**: you down and the category normal: "more likely your streams". You down and the
  category slower: "mostly the category", with "it may be a bit of both" when the category reading is low
  confidence.
- **Best times score**: for each weekday and hour, your median sales per hour and viewers there, pulled toward
  your overall median. Only a slot with 3 or more streams can be named a best time; slots with 1-2 stay on the
  map, marked. Competition from hand notes changes a slot's score only from 3 notes on, by 30% down or 40% up
  at most. Streams known only from an imported file are counted but not scored (their length is a guess).

## 5. The forecast

- Your weekly sales and viewers for the next 2-4 weeks: your recent weekly median, times calendar effects
  (release weeks, holidays, the Christmas run-up, tax refund season, paydays), learned from your own history
  where there are enough examples and left neutral otherwise. A week with several kinds of event uses the one
  with the biggest effect, not all of them multiplied. No forecast without a stream in the last 6 weeks.
- The range comes from how much your weeks have actually varied (10th to 90th percentile).
- The category line: price heat trend plus the same calendar.
- Needs about 6 weeks of shows. Before that: "not enough data yet: about N more days needed".
- Always labelled an estimate, with one sentence on how it was made.

## 6. Assumptions and edge cases

- You are in US Central time: times stored in UTC, shown in Central time, daylight saving handled by the computer's time
  zone data.
- A source that is down, changed or rate-limited: retry with back-off, keep the last good data, show "source
  stale since <date>". Odd answers are rejected, never stored as garbage.
- Gaps (PC off, no internet): shown as gaps, never zeros, and left out of averages.
- Duplicate imports: matched on Whatnot's own ids (ledger transaction id, order id), not file names. Files with
  other header spellings or encodings are read; refunds and cancellations reduce the sale they belong to.
- Outliers (one huge sale, a viral stream, release day) are flagged; medians shown beside averages.
- Black Friday weekend and other promo days are marked, so they don't skew "your usual".

## 7. How it will be built

A shared contract (database tables, page API) first, then a team on the canvas working in the same folder:
collectors (Seller API, TCGCSV, NewsBot, calendar), importers, the analysis (verdict, best times, forecast), the
web pages, then tests and a review panel. Python 3.14 standard library, plain HTML/JS, charts drawn in SVG
(nothing from the internet at page load). Desktop shortcut like your other tools. PC page on this computer; phone
page over Tailscale with a PIN if you want it (same as YGOMath).

## 8. What I need from you

See the questions with this plan: where it runs, your Whatnot data, background collection, hand notes, and the
price-history add-on. Plus, when convenient: your usual stream days/times and products (the app can also learn
them from your show list).
