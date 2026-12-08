# Data sources for WhatnotAnalytics

Researched 2026-12-03 by four research sessions. The full reports with every link and quote are in `research/`:
`A-whatnot.md` (Whatnot's own data and rules), `B-thirdparty.md` (outside Whatnot tools), `C-signals.md` (wider
Yu-Gi-Oh signals and the calendar).

## The honest answer first

**Whatnot gives out no Yu-Gi-Oh category numbers.** Corrected 2026-12-08: Weftify publishes some for free (see
"Outside Whatnot tools"), but as a snapshot that can be weeks old, so it can't judge the current week.

- Whatnot's Seller API only returns your own account's data. Ask for another seller's show and you get "No such
  show, or it belongs to another seller."
- Whatnot's Terms of Service (section 13) forbid "any automated use of the App" and using "any software,
  technology, or device to scrape, spider, or crawl the App or harvest or manipulate data". whatnot.com also
  refused every program that tried to read it (error 403). So the app will not count live Yu-Gi-Oh shows or
  viewers on whatnot.com by itself.
- The other outside tools that show category numbers get them by scraping (Apify robots, browser add-ons that "spy"
  on other sellers). Using them would put your seller account at risk. The one packaged product (WhatTrack) is a
  four-month-old beta that won't say how it gets its numbers, costs about $59 a month with a 12-month lock-in,
  and has no confirmed export.
- Whatnot's public reports never name Yu-Gi-Oh. They only say trading card games are the number 2 US category
  (after sports cards) and that Whatnot as a whole more than doubled in 2025 ($8B), with the growth coming
  from fashion, beauty and electronics.

So the app answers the two halves of your question differently:

| Half of the question | How the app answers it | How sure |
|---|---|---|
| "Is it my streams?" | **Measured directly.** Your own shows from Whatnot's Seller API: peak viewers, minutes live, how often Whatnot showed your stream's tile, sales, orders, buyers. Also shows that sold nothing. | Solid, once a few weeks of shows are in |
| "Is it the category?" | **Estimated** from stand-ins: Yu-Gi-Oh sealed and card prices (from TCGplayer data), Google search interest, the release, banlist and holiday calendar, how often Whatnot shows your tile, and (if you choose) a quick count you note by hand. | Medium at best. Always labelled "estimate" |

## Source by source

Each line: what it measures and how far back / how fresh / do the rules allow it / how to get it / cost /
how well it tracks real Yu-Gi-Oh buying on Whatnot / verdict.

### Whatnot

| Source | Measures, history | Fresh | Rules | How | Cost | Tracks buying | Verdict |
|---|---|---|---|---|---|---|---|
| **Seller API** (developers.whatnot.com) | Your shows (`/shows` with status ended, stopped, cancelled), each show's numbers (`/analytics/shows/{id}`: start time, minutes live, peak viewers, total and distinct viewers, tile impressions, click-through rate, sales, orders, buyers, giveaways), every order with its show id, status and amount. How far back: not stated in the docs; we find out on your account | Orders: seconds. Show numbers: after the show is calculated, 1-2 days. Money: up to 24 h | Whatnot's own door for programs. No separate API terms found; the docs say "Cache what doesn't change often". 10 requests a second | A personal access token you make in Seller Hub > Seller API, with read:shows, read:reports, read:orders (write:reports only for the daily CSV report). No buyer names needed | Free | **Good** for your own streams, **none** for the category | **USE** (needs your token) |
| **Seller Weekly Orders Report** (CSV) | Every completed money event: order time (UTC), show id and title, item, buy format, quantity, fees, net | Weekly, ready Monday 06:00 UTC | Your own data, Whatnot's own download button | Seller Hub > Financials > Statements | Free | Good for own sales; misses shows with 0 sales | **USE** as import (fallback and for the past) |
| **Show Report** (CSV, one show) | Items, sale prices, fees, totals of one show | After the show | Allowed | Seller Hub > Shipments > the show > Show Actions > Export Show Report | Free | Good, one show at a time | **USE** as import |
| **Seller Analytics screen** | Your viewers, follows, sales; shows tab only last 30 days | 1-2 days | Allowed | In the browser only, no download of the show table | Free | Good, own only | Read by eye; the API has the same numbers |
| **Category pages on whatnot.com** (live Yu-Gi-Oh shows, viewers) | Right now only, no history | Real time | **Automated collection forbidden.** The Terms also mention "any manual process to monitor or copy" without consent, so even hand notes are a grey area | By eye in your browser | Free | Would be the best category signal | **NO** automation. **MAYBE** an occasional hand note (your choice) |
| **Seller Leaderboards** (pilot) | Sellers ranked per category, hourly/daily/weekly | Live | On screen only | In the app, if your account has it | Free | Partial | By eye only |
| **Whatnot public reports** | Platform-wide yearly figures, 2024-2026 | Once or twice a year | Fine to quote | Blog and PDFs | Free | Weak (no Yu-Gi-Oh figures) | Background text only |

### Outside Whatnot tools

| Source | Verdict | Why |
|---|---|---|
| WhatCopilot / WhatTrack (about $59/mo, 12 months) | NO for now | Unproven beta, hidden method (likely scraping), no export. Look again mid-2027 |
| **Weftify's public best-time page** (free, added 2026-12-08) | **USE**, one read a day | Sales, dollars and live sellers per weekday hour for the Yu-Gi-Oh category (first snapshot: 2026-09-18 to 2026-10-08). robots.txt allows reading it; its terms allow internal business use, so its data never goes into the public repo. It calls the numbers observations, not a full count, and doesn't say how it collects them. Its paid plan and Chrome add-on are NOT used (the add-on works through your signed-in Whatnot account) |
| Selldeck, Viewnot, other own-shop add-ons ($0-25/mo) | NO | Only your own data, which the official API gives free; some read your logged-in pages |
| Whatnot Spy, Live Boost "Spy Live" | **NO, against the rules** | Watch other sellers with your login; could get the account closed |
| Apify scrapers, Bright Data ($250+/mo) | **NO, against the rules** | Scraping |
| Cross-listing tools (Vendoo, Nifty, ...) | NO | Built for reselling used items on many sites |

### Wider Yu-Gi-Oh demand signals

| Source | Measures, history | Fresh | Rules | How | Cost | Tracks buying | Verdict |
|---|---|---|---|---|---|---|---|
| **TCGCSV** (daily copy of TCGplayer prices) | Market, low, mid prices of every product including sealed boxes, for Yu-Gi-Oh (category 2), Pokemon (3), One Piece (68). Daily archives since 2024-02-08. No sales counts | Daily, about 20:00 UTC | "Permission is implicit"; own User-Agent, 100 ms between requests, under 10,000 a day, save to disk, never download the same archive twice | Plain web addresses, no account | Free | **Partial**: prices come from real TCGplayer sales and show heat, not volume | **USE** |
| **Google Trends** | Search interest 0-100, back to 2004; same scale for Yu-Gi-Oh, Pokemon, One Piece, sports cards, and Whatnot itself | Near real time | Manual CSV download allowed. robots.txt blocks programs on the explore pages. The official API is a closed test (apply). pytrends is archived and unofficial | You download a CSV (about once a month), the app imports it | Free | **Partial**: interest leads buying | **USE** by hand; MAYBE apply for the API |
| **Wikipedia page views** (added 2026-12-08) | Readers per month of each card game's English article, since July 2015 | Monthly, a day or two after the month ends | Wikimedia's official API, made for programs | Four small requests every three days, no account | Free | **Weak**: interest, not buying. The only long record there is, so it carries the Months page | **USE** |
| **YGOPRODeck sets** | Every Yu-Gi-Oh set with its TCG release date, past and announced | Daily | Free, 20 requests a second, "download and store locally" | `cardsets.php` | Free | Calendar, not a measurement | **USE** (through NewsBot) |
| **Yugioh_NewsBot database** | Sets 2001-2027, current banlist date, tournament results since 2026-10-11, single-card prices since 2026-11-03 | Twice a day | Your own database, read only | sqlite read-only, the same way YGOMath does | Free | Calendar + singles market | **USE** (with your OK) |
| **Calendar rules** | US holidays, Black Friday to Christmas, tax refund season (mid-Feb to April), paydays (Fridays, 1st and 15th), Social Security Wednesdays, Whatnot promo days | Known ahead | Rules, no website | Worked out in the app | Free | Explains ups and downs; the only input known in advance | **USE** |
| eBay sold listings | Would be the best outside count | n/a | Marketplace Insights: approved partners only. Finding API switched off 2025-02-05 | n/a | n/a | Good, but locked | **NO** |
| eBay active listings (Browse API) | Supply, not buying | Real time | Developer account, likely an application | API key | Free tier | Weak | MAYBE later, low value |
| Terapeak (eBay Seller Hub) | eBay sold counts per keyword, up to 3 years (from memory, unconfirmed) | n/a | Allowed by hand if you have eBay seller access | By hand | Free with a seller account | Good | MAYBE, by hand |
| TCGplayer official API | Prices | n/a | "We are no longer granting new API access" | n/a | n/a | n/a | **NO** (TCGCSV instead) |
| Reddit | Posts per day | Real time | robots.txt blocks programs; the API needs approval and may count as commercial | n/a | n/a | Weak | **NO** |
| YouTube | Videos and views | Real time | Developer policy forbids keeping statistics over 30 days and building metrics across channels | n/a | n/a | Weak | **NO** |
| Twitch | Live viewers in a category | Real time | Mostly the video game (Master Duel); short storage limits | n/a | n/a | Weak | **NO** |
| PriceCharting | Yearly units sold | n/a | API only on the $49/mo plan | n/a | $49/mo | Partial, yearly | **NO** (cost) |
| Cardmarket | European prices | n/a | Not accepting API applications | n/a | n/a | Europe | **NO** |
| Konami event calendar | YCS and regional dates | n/a | Konami's terms forbid any automatic access | Type the big ones in by hand | Free | Calendar | Hand entry only |


## What the app measures, and what it only estimates

| Number on screen | Measured or estimated |
|---|---|
| Your viewers, sales count, sales value, average price, sell-through, buyers, tile impressions per show | Measured (Seller API / your files) |
| Your shows with 0 sales | Measured (Seller API show list). Not visible in sales files alone |
| Yu-Gi-Oh price heat (sealed box and chase card prices this week vs the last 8 weeks), and the same for Pokemon and One Piece | Measured prices; using them as "demand" is an estimate |
| Google search interest | Measured interest; using it as "demand" is an estimate |
| "Yu-Gi-Oh on Whatnot this week: slower / normal / busier" | **Estimate**, combined from the stand-ins above, with a confidence level |
| Competition (how many other Yu-Gi-Oh shows were live) | **Not available** unless you note it by hand. Shown as "no data", never 0 |
| Best times to stream | Estimate from your own show results by day and hour (and your hand notes, if any) |
| 2-4 week forecast | Estimate with a range, built from your history and the calendar |

## Things only you can check (a minute each)

1. How far back the Seller API's show and order lists go on your account (the app will tell us at first run).
2. The live Terms page date at whatnot.com/terms, and what the Yu-Gi-Oh category page shows you.
3. Optional: ask Whatnot support in writing whether noting category counts for your own planning is fine, and
   whether a category report for sellers is planned.

Side note from the research (another project, nothing changed): Yugioh_NewsBot reads some Konami pages
automatically, and Konami's terms forbid any automatic access. Worth a look in that project some day.
