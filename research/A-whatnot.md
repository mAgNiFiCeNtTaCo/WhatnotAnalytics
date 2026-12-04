# Station A: Whatnot official data and public category signals

Checked on **2026-12-03**. Research only: no login, no API call, no token opened.
Each claim is marked **confirmed** (with the page it came from) or **unconfirmed**.

## The short answer

- **The owner's own numbers: yes, and in good detail.** Whatnot's Seller API gives every past show with its
  start time, minutes live, peak viewers, total views, distinct viewers, sales, orders and buyers, plus every
  order. This is the backbone of the app.
- **The category (other sellers' Yu-Gi-Oh shows, how many are live, their viewers): no official source exists.**
  The API only ever returns the token owner's data. Whatnot's Terms forbid scraping and "any automated use",
  and whatnot.com refused every automated fetch we tried (error 403).
- **Yu-Gi-Oh is not named in any Whatnot report we could read.** Whatnot publishes only platform-wide figures
  and a coarse "TCG" (trading card games) rank.

So the question "is Yu-Gi-Oh slow, or is it my streams?" cannot be answered from Whatnot data alone. Whatnot
gives the "my streams" half. The "is Yu-Gi-Oh slow" half has to come from outside stand-ins (other stations)
plus a few numbers the owner notes by hand.

---

## 1. Whatnot Seller API

Official docs: https://developers.whatnot.com/ (confirmed). Base address
`https://api.whatnot.com/seller-api/rest/v2`. The changelog entry of 2026-10-29 reads "Seller API v2 is
generally available". Whatnot's blog post says "every seller approved to sell live on Whatnot can now access
the Whatnot Seller API" (https://blog.teamwhatnot.com/unitedstates/whatnot-seller-api).

**Token.** A personal access token is made by the account owner in the developer dashboard
(whatnot.com/dashboard/developer, Personal access tokens tab; the blog calls it Seller Hub > Seller API). It is
shown once. It can expire after 7/30/60/90 days, a custom date, or never. You tick the permissions ("scopes")
it gets. Source: https://developers.whatnot.com/getting-started/authentication

### 1.1 Does it cover what we need?

| Question | Answer | Status |
|---|---|---|
| Only the seller's own data? | Yes. Shows are "owned by the authenticated seller"; asking for another seller's show gives 404 "No such show, or it belongs to another seller." | confirmed |
| Anything category-wide or about other sellers? | No. No endpoint for category stats, other sellers or marketplace totals was found. | confirmed for the pages read (see gaps, 1.6) |
| Past shows listed? | Yes: `GET /shows?status=ended`, paged. | confirmed |
| Start and end time of a past show? | The show list gives `scheduled_start_at` (the planned time, "Not updated when the show goes live") and `ended_at`. The real start time is in the show's analytics (`start_time`). | confirmed |
| Show duration? | Yes, `stream_minutes` in analytics. | confirmed |
| Peak viewers? | Yes, `max_concurrent_viewers` ("Peak number of simultaneous viewers."). Also `total_views` and `distinct_viewers_count`. | confirmed |
| Viewers minute by minute? | No. One final number per show. The minute-by-minute chart exists only on screen during a live show (section 2). | confirmed |
| Show category? | Not in the API's show or analytics objects. It appears only in a "show details" CSV that the docs describe but that is not in the list of reports the API can make. | confirmed absent / CSV unconfirmed |
| Average watch time, followers gained? | Not per show in the API. Per **day** in the overview report CSV (`average_watch_time_seconds`, `follows_count`, `viewers_per_hour`). | confirmed |
| How far back does history go? | **Not stated anywhere in the docs.** No retention or lookback limit is written. We will only know by paging back on the owner's account. | unconfirmed |

### 1.2 Endpoints

All need the owner's token. Lists are paged (see 1.4).

| Endpoint | What it returns | Scope needed |
|---|---|---|
| `GET /shows` | The owner's shows of one status at a time: `scheduled` (the default), `live`, `stopped`, `ended`, `cancelled`. Newest first. **No date filter.** Fields: id, title, url, description, status, visibility (public/private), scheduled_start_at, ended_at, thumbnail, created_at, updated_at. | read:shows |
| `GET /shows/{id}` | One show, same fields. | read:shows |
| `GET /analytics/shows/{id}` | One show's final numbers: start_time, started_by_username, stream_minutes, max_concurrent_viewers, total_views, distinct_viewers_count, sales (gross), estimated_earnings, orders_count (no giveaways), average_order_value, buyers_count, first_time_buyers_count, returning_buyers_count, giveaway_orders_count, giveaway_spend, giveaway winner counts, show_impression_count, show_clickthrough_rate, buyer_shares_count, average_rating. Also `calculation_status`: numbers are empty until it says GENERATED (after the show ends and is calculated; private and rehearsal shows never get numbers). | read:reports |
| `GET /orders` | The owner's orders, newest first (or oldest first with reverse=false). **No date, status or show filter.** Fields: id, status (pending, pending_fulfillment, completed, cancelled, failed), transaction_type (buy_it_now, auction, giveaway, other), show_id (empty for non-show orders), amounts (subtotal, shipping, tax, total, discount), created_at, updated_at, cancelled_at, url, buyer. | read:orders (buyer name also needs read:customers) |
| `GET /orders/{id}/items` | The items in an order: title, description, sku, quantity, unit_price, product and variant ids, shipment_id. | read:orders |
| `POST /reports`, `GET /reports`, `GET /reports/{id}` | Asks Whatnot to build a CSV file, then gives a download link. Three kinds: **seller_financial_report** (one row per money event, with fees: the same data as the weekly orders CSV), **analytics_overview_report** (one row per calendar day: sales, orders, buyers, follows, number of shows, stream_minutes, viewers_per_hour, average_watch_time_seconds), **analytics_livestreams_report** (one row per show, same numbers as the analytics endpoint; "An empty filter covers all shows", or up to 100 named shows). | write:reports to ask, read:reports to fetch |
| `GET /products`, `/products/{id}`, variants | The owner's listings and stock. | read:inventory |
| `GET /shipments` and items | The owner's parcels. | read:shipments |
| `GET /merchandising/products/{id}/shows` | Which shows a product was pinned to. | read:merchandising + read:shows |
| `GET /users/me` | The account's username. | none named |
| Webhooks | Whatnot can push events (shows.started, shows.ended, orders.created ...). They need a web address Whatnot can reach, so they do not suit a home PC. Polling is simpler. | not read in detail |

All scopes that exist (from the docs' machine-readable spec): read/write inventory, merchandising, orders,
shipments, reports; read:customers; read:shows. There is no "read:analytics"; analytics sits under
read:reports.

**For WhatnotAnalytics the token needs:** read:shows, read:reports, read:orders, and write:reports only if we
use the CSV reports. Leave read:customers off: we do not need buyer names.

### 1.3 Backfill plan (all past shows and orders)

1. Page `GET /shows` once for each of ended, stopped and cancelled.
2. For each show id call `GET /analytics/shows/{id}` (or ask for one livestreams report covering all shows).
3. Page `GET /orders` oldest first, 50 a page. Each order carries its show_id, so sales per show can be counted.
4. Optional: the overview report for daily watch time and follows.

Whether step 1 and 3 reach back to the owner's very first show is **unconfirmed**: the docs state no limit, in
either direction. Also unconfirmed: whether old shows still have analytics (the Seller Hub screen only shows
shows from the last 30 days; the API docs state no such limit).

### 1.4 Paging, speed limit, errors (confirmed)

- Paging: each list answer has `data` and `next_cursor`; pass the cursor back for the next page; empty means
  done. Page size 1 to 50, default 10.
- Speed limit: "The Seller API enforces a rate limit per seller, per connected app: 10 requests per second.
  This limit is subject to change without notice." Over the limit gives error 429 with a `Retry-After` wait
  time. (https://developers.whatnot.com/getting-started/rate-limits)
- A token missing a permission gives 403 "missing-scope" with the names needed.
- "Financial data can lag by up to 24 hours." Show analytics appear after the show is calculated; the Seller
  Hub help page says "typically updates within one to two days".

### 1.5 Terms for the API

- **No separate developer or API terms were found** (unconfirmed that none exist). The docs link only to the
  general Terms of Service and Privacy Policy. Guessed addresses for developer terms gave 404 or 403. The spec
  marks the API "Proprietary".
- Storing the owner's own history on the owner's PC: **nothing found forbids it**, and the docs point that way.
  The rate-limit page says "Cache what doesn't change often", the API hands out CSV files, and the help
  center says of the show report "upload data into a spreadsheet". The API is Whatnot's own approved way to
  read this data by program.
- Buyer names and locations are personal data. Keep them out of the database (skip read:customers), or keep
  them only on this PC and never share them.
- The token is a secret: one file, never printed or logged, sent only to api.whatnot.com.

### 1.6 Gaps in this reading

- About 40% of the docs' big spec file (openapi.json) was not read. The sitemap and every section page were,
  so a hidden category endpoint is unlikely, but it is not ruled out.
- The "show details" CSV (with `category`, `duration_minutes`, `avg_watch_time`, `new_followers`,
  `sales_per_hour`, and `_benchmark` columns that compare a show to the seller's own trailing average) is
  described on https://developers.whatnot.com/reports but is not one of the three report types the API
  accepts. Treat it as not available until tried.

### 1.7 What Whatnot_Borders already uses (read from alerts.py, code only)

`GET /users/me` (username), `GET /shows?status=live&limit=5` (id, title, url of the live show),
`GET /orders?limit=20` (id, status, show_id, transaction_type, amounts.subtotal or total, buyer.username),
`GET /orders/{id}/items?limit=10` (purchased_item.title, quantity, product_id, variant_id) and
`GET /products/{id}` plus its variants (pictures). It sends the token as a Bearer header only to
api.whatnot.com, honours Retry-After, and copes with a token that lacks read:shows. So the token route already
works on this PC. Whether that token also has read:reports is unknown (we did not look); the owner may need to
make a new token with it ticked.

### 1.8 Source card: Seller API

| | |
|---|---|
| 1. Measures / history | The owner's shows (time, minutes, peak viewers, views, sales, orders, buyers) and orders. History depth not stated. |
| 2. Freshness | Orders and live status: seconds. Show analytics: after the show, up to 1 to 2 days. Money reports: up to 24 hours behind. |
| 3. Terms | No API-specific terms found. Own data, own PC: nothing forbids it; docs encourage caching. |
| 4. How | Web API with the owner's personal access token (scopes read:shows, read:reports, read:orders). |
| 5. Cost | Free. |
| 6. Tracks Yu-Gi-Oh buying on Whatnot | Good for the owner's own streams. Says nothing about the rest of the category. |
| 7. Verdict | **USE.** Needs the owner to make or widen a token. |

---

## 2. Seller Hub analytics and downloads

Read through the help center's public article feed on 2026-12-03 (the normal help pages refuse automated
fetches).

### 2.1 Seller Analytics screen (web only)

"Track post-show performance with Seller Analytics", updated 2026-12-02:
https://help.whatnot.com/hc/en-us/articles/12231027226637

- Two tabs, Overview and Shows. Overview has a date picker (for example "Last 30 Days"). Times are Pacific.
- "Analytics data typically updates within one to two days."
- Shows tab: "You can only view Shows hosted within the last 30 days." Private shows are left out.
- Numbers: Estimated Sales, Estimated and Completed Earnings, Order Count, Average Order Value, Giveaways and
  Giveaway Spend, Buyer Count, Follows, Buyer Referrals, Buyer Shares, Top Buyers, **Max Concurrent Viewers**
  ("The highest number of viewers watching one of your shows at the same time."), Number of Shows, Streamed
  Time.
- Download: only the top-buyers table ("You can also export this data as a CSV file."). No download of the
  show table or charts is described.
- How far back the Overview goes: not stated.
- Nothing about other sellers or the category.

### 2.2 Live Analytics (web only, while a show is running)

"Understand your show's performance while you're live", updated 2026-12-01:
https://help.whatnot.com/hc/en-us/articles/47552166935181

Tabs Overview, Sales, Audience (beta), Trends. Sales and orders per hour, average order value, average watch
time, current viewers, viewers per hour, unique viewers, bidders, buyers, share of viewers who are followers
or past buyers, and charts of viewers over time, orders per hour and follower growth (last 5 minutes, 30
minutes, 1 hour, whole show). Benchmarks compare only with "your own trailing 30-day average across your
qualifying shows". No download described. This is the richest view of one show, and it is on screen only.

### 2.3 Files a seller can download

| File | Where | What is in it | Notes |
|---|---|---|---|
| Seller Weekly Orders Report (CSV) | Seller Hub > Financials > Statements | One row per money event: order time, completed time, type, order id, listing title, category, auction/buy-now/giveaway, quantity, **Livestream ID and Livestream Title**, buyer, prices, every fee, net amount. | One file per week (Mon to Sun UTC), ready Monday 06:00 UTC. How many past weeks stay downloadable: not stated. |
| Show Report (CSV) | Seller Hub > Shipments > pick the show > Open Sidebar > Show Actions > Export Show Report (CSV) | "item details, sale prices, fees, and totals from a live show". Column names not published. | One show at a time. No viewer numbers. |
| Ledger export (CSV) | Seller Hub > Finances > Ledger | Everything that moved the balance, including payouts and Promote spend. | At most 31 days per file. |
| Monthly and annual statements | Financials > Statements | Totals: gross sales, each fee, refunds, payouts. | File type not stated. |
| Top buyers (CSV) | Analytics | Best buyers by sales or orders. | Not needed. |

The API's financial report is the same data as the weekly orders report without the one-week cap, so the app
should prefer the API and keep the CSV files as a fallback if the owner does not want a token.

### 2.4 Summary of Card_Business\docs\WHATNOT_EXPORTS.md (written 2026-10-17)

That file was written for the tax app. What it says that matters here:

- It lists the same downloads as 2.3, with the full column list of the weekly report (36 published columns)
  and a warning that the downloaded file may write headers in capitals with underscores (`POST_COUPON_PRICE`),
  which was third-party evidence, not confirmed by Whatnot. Use `Ledger Transaction ID` as the unique key.
- The weekly report covers only **completed** transactions, in UTC. A late-evening Central-time show falls on the
  next day in UTC, so convert times before grouping by day.
- Giveaways show as a $0 sale with a negative amount (the shipping the seller paid).
- Fees: 8% commission on trading card games at the owner's volume, plus 2.9% + $0.30 processing. Always take
  fees from the file, never recompute.
- It records that the owner had about $11.6k of Whatnot payouts from February to early October 2026, which
  hints that the owner's Whatnot history starts around February 2026.
- Still open there: the exact header spelling of each downloaded file.

It has nothing on viewers or show performance; that was outside its job.

### 2.5 Source card: Seller Hub screens and downloads

| | |
|---|---|
| 1. Measures / history | Own sales per order and per show; own viewers on screen. Shows tab: last 30 days only. |
| 2. Freshness | Live screen: real time. Analytics: 1 to 2 days. Weekly CSV: weekly. |
| 3. Terms | The owner's own account data, downloaded with Whatnot's own buttons. Allowed. |
| 4. How | By hand in a browser, logged in as the owner. |
| 5. Cost | Free. |
| 6. Tracks Yu-Gi-Oh buying | Good for own streams only. |
| 7. Verdict | **USE as fallback** (CSV import), and for live-only numbers the API lacks. |

---

## 3. Public category signals and the rules on collecting them

### 3.1 What we could see

Nothing, by program. One look each at the Yu-Gi-Oh, Pokemon and sports card category pages on 2026-12-03
returned **403 Forbidden** (the site refuses automated visitors). The same happened for
https://www.whatnot.com/robots.txt, https://www.whatnot.com/terms and the legal pages. We did not try to get
around it.

So this is **unconfirmed** for today and comes from general knowledge of the site: in a normal browser a
category page shows tiles of shows that are live now, each with a viewer count, plus upcoming shows and
buy-now listings. Whatnot does not publish a total such as "214 Yu-Gi-Oh shows live", and has no public page
of sold prices. The owner can confirm what the Yu-Gi-Oh page shows in one minute by opening it.

**robots.txt: could not be read (403), so its rules are unknown.** That does not help us either way, because
the Terms below settle the question.

### 3.2 The Terms of Service clauses

Source: Whatnot Terms of Service, the copy on Whatnot's own contract host,
https://whatnot.pactsafe.io/versions/67d2070dbc6bd1b56ce71969.pdf (file created 2025-03-12; text read
2026-12-03). The live page https://www.whatnot.com/terms refused our fetch; a web search on 2026-12-03 showed
the same sentences on it. The owner should glance at the live page for a newer date.

Section 13, "General Prohibitions and Whatnot's Enforcement Right. You agree that you will not and will not
encourage or enable another User or third party to:"

> "Make any automated use of the App, or take any action that we deem to impose or to potentially impose an
> unreasonable or disproportionately large load on the App;"

> "Use any manual process to monitor or copy any of the material on the App or for any other unauthorized
> purpose without our prior written consent;"

> "Use any software, technology, or device to scrape, spider, or crawl the App or harvest or manipulate data;"

> "Bypass any measures we take to restrict access to the App;"

"The App" is defined as the website, the platform and the mobile app together.

### 3.3 Plain verdict

**Automated collection of category numbers from whatnot.com is not allowed, however polite.** A script that
opens the Yu-Gi-Oh page every 15 minutes and counts live shows and viewers is "automated use", is "software
... to scrape", and would have to get past the 403 block, which is "bypass". The owner is a seller whose
income depends on the account, and Whatnot can suspend accounts for breaking the Terms. Verdict: **NO.**

The same goes for paid third-party scrapers (Apify "Whatnot Seller Scraper", Decodo "Whatnot Scraper API"
turned up in search). They do the forbidden thing on our behalf, and the Terms also forbid to "encourage or
enable" a third party. **NO.**

An honest caution on doing it by hand: the second clause also names "any manual process to monitor or copy"
material without written consent. Read word for word, that could cover a person noting numbers down. In
practice a seller glancing at their own category and jotting "about 30 shows live, top one 400 viewers" in a
private notebook is ordinary use of the site and nobody is harmed, but it is not something the Terms clearly
bless. Keep it light, private and occasional, or ask Whatnot.

### 3.4 Allowed alternatives

1. **The Seller API for the owner's own shows** (section 1). Fully allowed. This is the main source.
2. **A quick hand note** before or after a stream: number of Yu-Gi-Oh shows live and the top few viewer
   counts, typed into the app by the owner. Small, private, low risk; see the caution above.
3. **Ask Whatnot in writing.** A message to seller support, or to an account manager if the owner has one:
   may I record category-level counts for my own planning, and is there a category report for sellers? A
   written yes removes the doubt. The API docs also say "more analytics endpoints will be added", so a
   category benchmark may come later; check the changelog (https://developers.whatnot.com/changelog) now and
   then.
4. **The owner's own numbers as a market gauge.** Peak viewers and `show_impression_count` (how many times
   Whatnot showed the stream's tile) per show, compared at the same weekday and hour, tell a lot. If
   impressions hold up but sales drop, the room is there and the offer is the problem. If impressions and
   viewers drop across all of the owner's shows at once, the whole category is likely quiet.
5. **Outside stand-ins for Yu-Gi-Oh demand** (other stations: card prices, search interest, release and
   banlist dates).

### 3.5 Source card: public category pages

| | |
|---|---|
| 1. Measures / history | Live shows and viewer counts right now. No history at all; you only get what you record. |
| 2. Freshness | Real time. |
| 3. Terms | Automated collection forbidden (clauses in 3.2). Manual noting is a grey area. |
| 4. How | By program: blocked (403). By hand in a browser. |
| 5. Cost | Free. |
| 6. Tracks Yu-Gi-Oh buying | Would be the best direct signal of category health, which is why its absence matters. Viewers are still only a partial stand-in for buying. |
| 7. Verdict | **NO** for automation and for scraper services. **MAYBE** for occasional hand notes (owner's choice; better with Whatnot's written OK). |

---

## 4. Public Whatnot market reports

All platform-wide. **Yu-Gi-Oh and Pokemon are not named in any of them.** Useful only as coarse background.

| Date | Source | Figures | Status |
|---|---|---|---|
| 2024-10 | State of Livestream Selling Report (PDF) | "surpassed $2B in annual GMV livestream sales" in 2024 so far; "more than 175,000 hours of livestreams are hosted on the platform each week". TCG appears in a category chart whose numbers did not come through clearly in text form. | confirmed (PDF text) |
| 2024-10-02 | TechCrunch | Same $2B and 175,000 hours; top 500 sellers each sold $1M or more. | confirmed |
| 2026-01-28 | 2026 State of Live Selling Report (PDF and blog post) | "$8B GMV in live sales in 2025", more than double 2024. "Over 500,000 hours of live shows hosted per week (up 186% YoY)". 20M+ accounts created in 2025. Users spend 95 minutes a day on the app (up 19%). Live shopping market about $22 billion across North America and Europe; Whatnot "nearly 60% market share". | confirmed |
| same | same, US page | "Top Five Categories Sold: #1 Sports Cards #2 TCG #3 Women's Fashion #4 Toys & Hobbies #5 Beauty". US top trending items include Topps Bowman Chrome hobby boxes; no TCG product. | confirmed |
| same | same, other countries | TCG is #1 in the UK, France and Germany. Top trending item in France: "One Piece TCG OP-11 Booster Boxes"; in Germany: "One Piece TCG Emperors in the New World Singles". France: TCG sellers host 25,000 hours of shows a month. | confirmed |
| same | same | Fastest growth is outside cards: Beauty +791%, Electronics +444%, Jewelry +259%, Women's Fashion +223%. "Collectibles built the foundation; everyday categories are driving what comes next." | confirmed |
| 2026-06-18 | Blog "From One to One Billion" | One billion orders in total; "more than 20 items are sold every second"; "Fashion has become our biggest category by order volume." | confirmed |
| 2026-07-20 | Blog on the World Cup | "sports cards remain one of the most popular shopping categories on Whatnot". | blog index excerpt only |
| 2026-08-07 | Blog, Series G funding | $545 million raised. "Halfway through this year, sellers have already sold more than they did in all of 2025" (so over $8B in the first half of 2026). "more than 650,000 people are joining Whatnot every week". | confirmed |
| 2026-10-28 | Blog on fashion | Fashion order volume "more than doubling since last year". | blog index excerpt only |
| 2026-11-17 | Blog "Black Friday Weekend Live" | Nov 27 to 30, 2026: 0% commission for all sellers on Black Friday, 0% for small sellers on Saturday, half commission Nov 29 to 30. Called "the Biggest Shopping Weekend Of The Year". No sales figures. | confirmed |
| 2026-10-20 | "2027 Consumer Trends Report" | Exists; not read. | unconfirmed |
| 2026-05 / 09 | Auction Compass (third party) | A timeline of the same figures, plus $3B for 2024 and a $20B valuation quoted from other press. | third party, not checked |

What this tells the owner, in plain words: Whatnot as a whole is growing very fast (2024 about $3B, 2025 $8B,
2026 well past that), but the growth is coming from fashion, beauty and electronics. Cards are still the top
US categories by sales, with sports cards ahead of TCG. Inside TCG, the only game Whatnot names is One Piece.
Hours of shows hosted nearly tripled in a year (175,000 a week in 2024, 500,000 a week by early 2026), so
there are far more streams competing for viewers. None of this proves anything about Yu-Gi-Oh, but it fits
"more sellers, attention moving to other games" better than "Whatnot is quiet".

Source card for these reports: history 2024 to 2026, yearly at best; free public pages; fine to quote for
personal use; **weak** stand-in for Yu-Gi-Oh buying (no game-level data). Verdict: **USE as background text
only**, not as data in charts.

---

## 5. Plain-words summary

**What we can get legally**

- For the owner: everything about their own selling. Every show (when it ran, how long, peak viewers, total
  and distinct viewers, how often the tile was shown, sales, orders, buyers, giveaways) and every order,
  through the free Seller API with the owner's own token. Daily watch time and new followers come through an
  API report. If the owner prefers no token, the weekly orders CSV and the show report CSV cover sales, but
  not viewers.
- For the category: only coarse yearly facts from Whatnot's public reports (TCG is the number 2 US category;
  Whatnot overall more than doubled; Yu-Gi-Oh never named), and whatever the owner notes by hand now and
  then.

**What we cannot get**

- Other sellers' shows, viewer counts or sales, or a count of live Yu-Gi-Oh shows, by any automated means.
  The API does not offer it, the Terms forbid scraping and automated use, and the site blocks it.
- Any Whatnot figure for Yu-Gi-Oh specifically. Whatnot publishes none.
- Past category activity. Even if it were allowed, the pages show only "right now".

**Still to confirm with the owner's account** (needs the owner, not research)

1. How far back `GET /shows` and `GET /orders` really go, and whether old shows still return analytics.
2. Whether the current token has read:reports, or a new one is needed.
3. Whether the "show details" report (with category and watch time per show) can be requested.
4. A one-minute look at the live https://www.whatnot.com/terms page for its current date, and at the Yu-Gi-Oh
   category page to see what it shows.
5. Optional: ask Whatnot support in writing about noting category counts and about category benchmarks.

---

## Sources

Seller API (all read 2026-12-03)
- https://developers.whatnot.com/
- https://developers.whatnot.com/getting-started/introduction
- https://developers.whatnot.com/getting-started/authentication
- https://developers.whatnot.com/getting-started/rate-limits
- https://developers.whatnot.com/errors
- https://developers.whatnot.com/changelog
- https://developers.whatnot.com/reports
- https://developers.whatnot.com/api-reference/openapi.json (partly read)
- https://developers.whatnot.com/api-reference/tag/shows , /tag/shows/get/shows , /tag/shows/models/Show
- https://developers.whatnot.com/api-reference/tag/analytics/get/analytics/shows/show_id
- https://developers.whatnot.com/api-reference/tag/orders/get/orders , /tag/orders/models/Order
- https://developers.whatnot.com/api-reference/tag/reports-and-statements/post/reports
- https://developers.whatnot.com/llms.txt , https://developers.whatnot.com/sitemap.xml
- https://blog.teamwhatnot.com/unitedstates/whatnot-seller-api
- D:\ClaudeProjects\Whatnot_Borders\alerts.py (code only)

Help center
- https://help.whatnot.com/hc/en-us/articles/12231027226637 (Seller Analytics)
- https://help.whatnot.com/hc/en-us/articles/47552166935181 (Live Analytics)
- https://help.whatnot.com/hc/en-us/articles/36107067835533 (Show Report CSV)
- https://help.whatnot.com/hc/en-us/articles/23951958152461 (Show management)
- https://help.whatnot.com/hc/en-us/articles/36772664621837 (Weekly Orders Report)
- https://help.whatnot.com/hc/en-us/articles/44413003987981 (Ledger; via WHATNOT_EXPORTS.md)
- D:\ClaudeProjects\Card_Business\docs\WHATNOT_EXPORTS.md

Terms and public pages
- https://whatnot.pactsafe.io/versions/67d2070dbc6bd1b56ce71969.pdf (Terms of Service copy, read)
- https://www.whatnot.com/terms (403, not read)
- https://www.whatnot.com/robots.txt (403, not read)
- https://www.whatnot.com/category/yugioh , /category/pokemon_cards , /category/sports_cards (403, not read)
- https://apify.com/devcake/whatnot-seller-scraper , https://decodo.com/scraping/web/whatnot-scraper-api
  (seen in search results only; not to be used)

Market reports
- https://static1.squarespace.com/static/657b3fad0a9a2455ae47b3c1/t/697a3dc42282e948f2b91579/1769618884728/Whatnot+Live+Selling+Report+US+1.28.pdf
- https://static1.squarespace.com/static/657b3fad0a9a2455ae47b3c1/t/66fb49c279b8f42fc2e8171e/1727744457613/Whatnot_State_of_Livestream_Selling_Report.pdf
- https://blog.teamwhatnot.com/unitedstates/2026livesellingreport
- https://blog.teamwhatnot.com/unitedstates/seriesg
- https://blog.teamwhatnot.com/unitedstates/1-billion-orders
- https://blog.teamwhatnot.com/unitedstates/blackfridayweekendlive
- https://blog.teamwhatnot.com/ (index)
- https://techcrunch.com/2024/10/02/whatnots-annual-gmv-hits-2b-introduces-new-rewards-program
- https://getauctioncompass.com/blog/whatnot-growth-history (third party)
