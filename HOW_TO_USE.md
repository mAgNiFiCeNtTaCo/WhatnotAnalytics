# How to use Whatnot Analytics

The app answers: **is Yu-Gi-Oh on Whatnot slow right now, or is it my streams?** Open it from the Desktop
shortcut, or on your phone (see README.md).

## Read this first: what the app can and can't know

**It can measure your own streams.** Whatnot's Seller API gives it every show you ran: when, how long, peak
viewers, how often Whatnot showed your stream's tile to people (impressions), sales, orders, buyers. It also
catches streams that sold nothing, which a sales file alone can't show.

**It can't measure this week's Yu-Gi-Oh sales across Whatnot.** Whatnot doesn't publish them, and its Terms forbid
programs that read the site. The **All sellers** tab shows sales a company called Weftify counted across sellers,
but those can be weeks old. So for this week the app **estimates** how busy Yu-Gi-Oh is from things it can see:

- **Sealed prices** on TCGplayer: booster boxes, bundles and cases from the last two years of sets. Prices come
  from real sales, so rising prices mean buyers are chasing product. They show heat, not how many sold.
- **Google searches** for Yu-Gi-Oh, from the file you download about once a month.
- **Your notes**: how many Yu-Gi-Oh shows you saw live when you looked. This is the only direct look at the
  category, so it counts the most. It only exists if you take notes.

How often Whatnot showed your stream's tile (impressions) is shown beside the category estimate but never
counts toward it. It's your own reach, and counting it would let a bad week of yours be blamed on the category.

Anything built on those is marked **Estimate**. "No data" always means the app doesn't know, never zero. A
stream with $0 in sales is a real zero and is counted.

## Overview

The top box is the verdict, one sentence, for example:

> Yu-Gi-Oh on Whatnot looks NORMAL this week; your last 3 streams were below your usual.

Under it are four tiles:

| Tile | What it means |
|---|---|
| Yu-Gi-Oh category | **Slower than normal**, **Normal** or **Busier than normal**, with how many signals are down or up. Always an estimate. It judges the current week once at least 2 signals have something for it; before that (early in the week) it judges last week and says so. |
| How sure the app is | **High**: 3 signals agree and there are 8+ weeks of history. **Medium**: 2 signals, most agree. **Low**: one signal, or they disagree. |
| Your recent streams | Your last 3 streams against your usual: **Below** when sales or viewers are down 15% or more (it says which), **Above** when one is up 15% or more and neither is down that much, otherwise **About your usual**. |
| So, is it me or the category? | See the table below. |

| Your streams | Category | The app says |
|---|---|---|
| Below your usual | Normal or busier | **More likely your streams**: buyers are around, they didn't buy from you. Look at time slot, products and price. |
| Below your usual | Slower | **More likely the category**: Yu-Gi-Oh is quiet everywhere, not just on your streams. |
| About or above your usual | Any | **Neither looks slow**: you're holding up. |
| Not enough data on either side | | **Can't tell yet**, and how many more days it needs. |

**"Your usual"** is the middle value (median) of your streams over the last 8 weeks. The middle value is used
because one huge sale can't drag it around the way it drags an average; the average is shown beside it. A
stream far outside your normal range is marked **Outlier** and left out of your usual, but still shown.

**How a category signal counts as "slower" or "busier".** Each signal is compared with the middle of its 8 weeks
before. The change is then measured against how much that signal normally moves from week to week. That's the
**Spread** column on the Overview: -1 means "one normal-sized move down". Prices move a few % a week and searches
move 20%, so this keeps one signal from shouting over the others. A slow, steady drift (sealed boxes often slide
for months after a release) counts as that signal's normal and doesn't set off the verdict every week. When the weighted spreads add up to below -1,
the week counts as slower. Above +1 counts as busier. Anything in between is normal.

The **What the category estimate is made of** table lists each signal, its change and its source. It also
compares Yu-Gi-Oh with Pokemon and One Piece prices. If all three are down, it's the card market or Whatnot as
a whole. If only Yu-Gi-Oh is down, it's the game.

## All sellers

Yu-Gi-Oh sales across Whatnot sellers, as published by Weftify. The top of the page says which dates they cover.
Weftify doesn't see every sale and doesn't say how it counts them. The app looks for newer numbers every day.

- **Your streams beside an average seller**: what you sold, next to what an average live Yu-Gi-Oh seller sold in
  the same weekday hours. 100% = the same. A few big sellers can pull the average up, so read it as a rough guide.
  Streams marked "same dates" ran during the days the numbers cover.
- **When Yu-Gi-Oh sells**: each hour's category sales shared over the sellers live in that hour.

These numbers don't change the verdict on the Overview.

## Category

Week-by-week lines for Yu-Gi-Oh, Pokemon and One Piece: sealed price index, price heat (this week against the 8
before), share of products whose price rose, Google search interest (sports cards too), your notes, and your
tile impressions per hour live. A break in a line means no data that week. The line is never pulled to zero.

## Me vs category

Your usual (peak viewers, sales, orders per stream), charts of every stream, and a table with one row per
stream:

- **Sales** and **Orders**: paid orders without giveaways. Cancelled and failed orders never count; refunds are
  taken off.
- **Average price**: sales divided by orders.
- **Sell-through**: items sold out of items listed. Only a Show Report file says how many were listed, so
  most streams show "no data" here.
- **Orders per 100 viewers**: how well viewers turned into buyers.
- **Shows live (notes)**: how many other Yu-Gi-Oh shows your notes saw around that time (competition).
- **Category that week**: the category estimate for that week.
- Labels: **0 sales** (a real zero), **Outlier**, **start estimated** (from a file without the real start time;
  the first order time is used).

## Best times

The best times to sell, from all Yu-Gi-Oh sellers together (Weftify's numbers). Your own streams are counted in as one
seller, by the hours you were live, so they make up a small part.

- **Your next 7 days**: the best 3 hours of each day, with paydays, releases and sales days from the calendar.
- **Every hour of the week**: a darker square is a better hour. Dollars and number of items count equally, so a few
  expensive cards can't make an hour look good.
- **How sure**: it grows with the days of sales collected. Low is under 8 weeks, high is half a year.

A few big sellers can pull an hour up, so a small stream may not see the same sales.

## Months

Which months and seasons are usually good, and a record of the whole category for every month.

- **The 12 months**: how much people look up the Yu-Gi-Oh card game in that month, against that year's average, over 10
  years (from Wikipedia's page counts). It shows interest, not sales, so read it as a hint.
- **Year, month by month**: what all sellers sold a day, interest and sealed prices, with your own sales beside them.
  Interest and prices are compared with the same month a year before, and category sales will be after a year.

## Products

Which sealed Yu-Gi-Oh products are rising or falling over 4 weeks, which chase cards are rising, what sold best
on your own streams in the last 8 weeks, and the releases coming up.

## Future

- **Calendar**: set releases (from Yugioh_NewsBot), the banlist, tournaments, US holidays, the Christmas
  run-up, tax refund season (mid-February to mid-April), paydays, Social Security days, Whatnot promo days.
  Use **Add a date by hand** for a banlist or YCS date the app doesn't know yet. Konami's site doesn't allow
  programs to read it, so those dates are typed in.
- **Forecast** for the next 2-4 weeks: your weekly sales and peak viewers, and the Yu-Gi-Oh sealed price index.
  The dashed line is the estimate. The shaded band is the range: 8 out of 10 of your past weeks fell inside a
  band that wide. It starts from the middle of your last 8 streamed weeks and adjusts for what that kind of week
  (release, holiday, payday) did to your past weeks. The **What the calendar has done to your weeks** table
  shows those adjustments. With fewer than 2 past examples a week type stays at 1.00 and the band gets wider.
  Weeks you didn't stream are skipped, not counted as zero. It needs about 6 streamed weeks before it shows
  anything. Treat it as a rough guide.

## Live

While you're live (and the app is open on the PC): your show, minutes in, paid orders and sales so far, and what
your usual stream had sold by the same point. Only your own show. There's no allowed way to watch the category
live.

## Notes

About 20 seconds: open Whatnot, look at the Yu-Gi-Oh category, and type how many shows are live and the biggest
viewer count you see. Pokemon and One Piece counts are optional. Leave a box empty if you didn't count: that's
saved as "no data", not 0. Good moments: just before you go live and right after you end. Notes from the same
hours each week are what make the comparison work. Keep them occasional and private. Whatnot's Terms are unclear
about copying what's on the site by hand, so the app never collects this itself.

## Import

Pick a file. The app shows a preview first: how many rows are new, how many it already has (skipped), and any
problems. Nothing is saved until you press Import. The same file twice, or a renamed copy, adds nothing.

The app takes the numbers it needs and does not keep your Whatnot files: they hold buyer names and addresses,
and none of that is stored. A Show Report downloaded again later also marks orders that were cancelled since.
A file with more than 200,000 rows is refused; download a shorter time range instead.

| File | Where to get it |
|---|---|
| Seller Weekly Orders Report | Whatnot Seller Hub > Financials > Statements (one per week). Fills in sales from before the token and shows without numbers. |
| Show Report | Seller Hub > Shipments > pick the show > Show Actions > Export Show Report. Gives sell-through. |
| Google Trends | trends.google.com > Explore. Region United States, time "Past 12 months" (that gives one point a week; longer ranges give one a month, which can't judge a week). Add these four together: Yu-Gi-Oh! Trading Card Game, Pokemon Trading Card Game, One Piece Card Game, sports cards. Leave Whatnot out: it gets so many more searches that Yu-Gi-Oh shows as 0. Download the chart's CSV. Use the same four about once a month. Each file is scaled to its own peak, so files are only compared within themselves. The preview warns you when a file has monthly points or a Yu-Gi-Oh line stuck at 0. |

## Settings

- **Where the data comes from**: every source, when it last updated, and **stale since <date>** when it's
  behind. A stale source keeps its last good data. Check here when something looks off.
- **Collect now**, and the price-history progress bar.
- **Whatnot token**: paste or remove it. It's never shown again and only goes to api.whatnot.com.
- **Time zone** and how many weeks make up "your usual" (8 by default).
- **Phone page**: its address, the PIN, and **New PIN** (logs every phone out). It also shows how many wrong
  PINs were typed since the last good login. Five wrong PINs lock the phone login for 5 minutes, then 10, then
  20, up to a day; the right PIN or New PIN starts that over. Wrong tries you didn't make? Press New PIN.

## Exporting

Every chart and table has **Export CSV**. The file holds the same numbers as the chart, for a spreadsheet. No
file ever contains buyer names. The app doesn't store them.

## When the app says "not enough data yet"

It needs:

- 4 of your streams in the 8 weeks before, to know your usual;
- about 4 weeks of a category signal, to compare a week against;
- 6 streamed weeks for a forecast.

The price history download gives the price signal from the first day. Your own streams need the token. Until
then it says how many more days it needs instead of guessing.
