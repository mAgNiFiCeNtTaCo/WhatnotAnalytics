# Station B: Third-party Whatnot analytics tools, sites and reports

Checked on 2026-12-03. Research only: nothing was installed, bought, logged into or run. Each tool page was looked at once.

## The short answer

**No trustworthy, category-wide Whatnot analytics tool exists.** Nobody sells a clean history of how many Yu-Gi-Oh shows were live, how many people watched, or how much was sold in the category.

What does exist falls into four groups:

| Group | What it gives | Good for our question? |
|---|---|---|
| A. Tools that read your own Whatnot sales file | Profit, buyers, show results for your own shop | Only the "my streams" half. We can build this ourselves for free. |
| B. Browser add-ons that sit on the Whatnot page | Live numbers for your own show; two of them also watch other sellers | The ones that watch others break Whatnot's rules as far as we can tell. |
| C. Scrapers for hire (Apify, Bright Data) | Category viewer counts and show counts, taken from Whatnot's pages by robots | This is the only place the category numbers exist, and it is scraping. We will not use it. |
| D. Public reports and news | Yearly figures for all of Whatnot | Background only. None of them mentions Yu-Gi-Oh. |

One product, **WhatCopilot's WhatTrack**, claims a daily table of category viewers and live shows that includes a Yu-Gi-Oh row. It is the closest thing to what we want. It is also a four-month-old beta that does not say how it gets the numbers, costs about $59 a month with a 12-month commitment, and has no confirmed export. Verdict below: NO for now.

Words used below:
- **Scraping**: a program reads Whatnot's pages or its hidden data feeds by itself, instead of a person looking.
- **CSV**: a plain spreadsheet file. Whatnot lets a seller download their own orders as one.
- **API**: an official door a company opens so programs can ask for data. Whatnot has one for a seller's own data only.
- **GMV**: total value of goods sold.
- **Confirmed** means I or a helper read it on the page named. **Unconfirmed** means the page did not say, or would not load.

## Whatnot's rules that matter here

- Whatnot's own terms pages refused automated reading on 2026-12-03 (whatnot.com/terms, robots.txt and the help-centre terms article all answered 403, which means "refused"). I did not work around that. **Unconfirmed from Whatnot directly.**
- A third-party tracker of legal terms (ConductAtlas) quotes Whatnot's legal terms as barring "automated use of the App" and using "any software, technology, or device to scrape, spider, or crawl the App or harvest or manipulate data". **Secondhand; Station A should confirm the exact clause on Whatnot's own page.**
- Whatnot does have an official Seller API (developers.whatnot.com, confirmed reachable). It covers the seller's own products, orders, shows and shipments. It has no market-wide or category data.
- Whatnot runs Seller Leaderboards: sellers ranked per category, with Live (resets hourly), Daily and Weekly tabs, the same for everyone in a region, still a pilot so not every seller sees it. Source: search summary of Whatnot's help article (the article itself refused the fetch). This is official, on-screen only, with no export that I could find. Station A's area; noted here because scrapers copy it.

Rule of thumb used for the verdicts: a tool that only reads a file you downloaded yourself is fine. A tool that reads other sellers' shows or category pages by robot is scraping. A tool that works inside your logged-in Whatnot page sits in between: it acts as you, on your account, so any trouble lands on your account.

---

## Group A: tools that analyse your own Whatnot data

### A1. WhatCopilot, with its WhatTrack market add-on

| Point | Finding |
|---|---|
| 1. What it measures | Own shop: revenue, estimated margin, products, buyers, show results, from the CSV you upload (confirmed, whatcopilot.com). WhatTrack: "Daily category viewers, lives, and momentum by market", with heat and peak hours (confirmed wording, whatcopilot.com/en/whattrack). The page's sample table has rows for Yu-Gi-Oh!, Pokemon Cards, Football Cards, Coins, Funko, Sneakers and more. The Yu-Gi-Oh! row on 2026-12-03 read: viewers 5, lives 29, heat 52.6. Whether that row is real or a demo is unconfirmed (another chart on the same page is labelled "Illustrative"). History depth: unconfirmed. |
| 2. Freshness | Market data "updated about once a day" (confirmed wording). Own data: as fresh as your last upload. |
| 3. Terms | Own data: you upload "the official Seller Weekly Orders Report CSV" (confirmed). That is your own file, so no problem. Market data: the page does not say how it is collected. The FAQ question "Does WhatTrack scrape private seller accounts?" is there but its answer did not load. Whatnot offers no category feed, so robot collection is the likely method. **Unconfirmed, treat as scraping until shown otherwise.** |
| 4. How to get it | Account on whatcopilot.com. WhatTrack needs the Business or Entreprise plan with a 12-month commitment, or a read-only demo. Export or API for the market data: unconfirmed, none mentioned. |
| 5. Cost | Committed 12-month prices on the pricing page: Pro 31.52/mo (no WhatTrack), Business 58.70/mo, Entreprise 96.74/mo, shown with a $ sign. A directory (TrustMRR) lists the same plans in pounds at 24.90 / 46.37 / 76.42. No free plan listed. No-commitment prices are higher and not shown. |
| 6. Fit | Partial at best. Viewer and show counts per category are the right kind of number, but one reading a day misses the hour-by-hour picture, and viewers are not sales. |
| 7. Verdict | **NO for now.** Reasons: undisclosed method, no export confirmed, 12-month lock-in, and it is very young. TrustMRR says founded August 2026 in France, about 240 users, $28 revenue so far and no active subscriptions (self-reported listing, read 2026-12-03). The site says it is "not affiliated with Whatnot". Worth one more look in six months. |

### A2. Selldeck (selldeck.io)

| Point | Finding |
|---|---|
| 1. What it measures | Your own orders, shows, payouts, buyers, inventory, profit. "Only YOUR seller dashboard data is read" (confirmed, Chrome listing). No market data. No mention of Yu-Gi-Oh. |
| 2. Freshness | Live during a show through its browser add-on; otherwise by report import. History depth unconfirmed. |
| 3. Terms | Two ways in: importing your Whatnot report file (fine), or a Chrome add-on that reads your Seller Hub pages while you are logged in and sends the data to Selldeck's server. The listing itself names "GraphQL capture" and a "DOM scraper", meaning it copies the data your own page loads. Own data only, but it is automated reading of the app. **Flag: grey area.** |
| 4. How to get it | Selldeck account, plus the add-on. Export or API for the customer: unconfirmed. |
| 5. Cost | Free (25 items, 2 shows a month); Starter $8.99/mo; Pro $14.99/mo; Business $24.99/mo (confirmed, selldeck.io). |
| 6. Fit | Weak for the category question. Covers only your own shop. |
| 7. Verdict | **NO.** 27 users on the Chrome store, no ratings. Our own viewer can do the same from the official Seller API and the CSV. |

### A3. Aftershows

Search results and a G2 listing describe it as turning Whatnot's weekly Seller Hub CSV into profit-per-show, fee and buyer reports. On 2026-12-03 its domain redirected to a "domain for sale" page and G2 refused the fetch. **Unconfirmed, and it looks closed. Verdict: NO.**

### A4. WhatSales

Turned up in a search but is an Amazon seller profit tool (Slashdot listing; vendor site had an expired security certificate). No Whatnot link found. **Not relevant.**

### A5. Cross-listing and inventory tools

These copy listings between marketplaces (eBay, Poshmark, Whatnot) and mark items sold. Their "analytics" is your own sales and profit. None has market or category data, and none mentions trading cards.

| Tool | Whatnot support | How it connects | Price | Verdict |
|---|---|---|---|---|
| Vendoo | Import active listings, cross-post, sale detection; "Whatnot is in BETA" (confirmed, help article updated 2026-10-07) | Not stated. "Your computer must be on and connected to Vendoo for sale detection", which points to a browser add-on working in your logged-in session (my reading, unconfirmed) | $14.99 / $29.99 / $59.99 a month, 14-day trial | NO |
| Nifty (nifty.ai) | Import listings, cross-post, auto-delist, and "import up to one year of past Whatnot sales data" (confirmed, post dated 2026-05-05) | "passwordless Chrome Extension on desktop": works through your logged-in browser | From $39.99/mo, 7-day trial | NO |
| List Perfectly | Whatnot not named on its pricing page (unconfirmed) | n/a | $29 to $99+/mo; analytics and CSV from the $49 plan | NO |
| Crosslist | Whatnot not named on its pricing page (unconfirmed) | n/a | $29.99 to $44.99/mo | NO |
| SellerAider, OneShop | No Whatnot mention found | n/a | $12.99 to $45/mo | NO |
| Flyp | Site rate-limited the fetch twice; not checked | unconfirmed | unconfirmed | NO |
| Whatnot's own Shopify app | Made by Whatnot (launched 2025-12-09). Syncs products, stock and orders between a Shopify store and Whatnot. No analytics. Rated 2.8 from 12 reviews. | Official | Free | Not relevant |

These are built for people who sell the same used item on five sites. The owner sells sealed product on live streams, so they add cost and nothing we need.

---

## Group B: Chrome add-ons

All figures are from each Chrome Web Store listing on 2026-12-03. Every one is tiny. None mentions Yu-Gi-Oh.

| Add-on | Users, rating | What it tracks | How it gets data, where it goes | Price | Verdict |
|---|---|---|---|---|---|
| Viewnot for Whatnot | 168 users, 3.7 (3 ratings), updated 2026-12-02 | Own show: orders, revenue, units, average price per hour; shipping help | "Your data syncs automatically", destination not stated. Declares it handles login and payment information | Not shown | NO |
| Whatnot Live Boost (LeLiveBoost, France) | 77 users, 4.7 (18 ratings), updated 2026-10-24 | Own show plus buyer list and automated messages. Expert plan adds "Spy Live: competitor tracking, viewer counters, category heatmaps" | Method not described. Advertises automated messages with "anti-detection" | Free, Starter, Pro, Expert; prices not shown | **NO. Flag: breaks the rules.** Watching competitors by robot and hiding automation from Whatnot is exactly what gets accounts closed. |
| Whatnot Seller Analytics, Live Stream Insights | 75 users, no ratings, updated 2026-05-09 | Own show: sales, buyers by spend, profit | Reads what is on your screen; says data stays in your browser | Free; a paid Pro "announced soon" | NO (harmless, but we can do it ourselves) |
| LiveStreamPro for Whatnot and TikTok Shop | 62 users, no ratings, updated 2026-12-03 | Own show sales panel | Needs a LiveStreamPro account; data saved there | Paid, price not shown | NO |
| Whatnot Live Show Insights | 46 users, no ratings, last updated 2025-08-30 | Own show: viewers, sales, orders, top buyers | Read-only overlay on your show page | 7-day trial then monthly, price not shown | NO |
| Selldeck add-on | 27 users | See A2 | See A2 | See A2 | NO |
| Whatnot Seller Tools (BlingXUtils) | 9 users, no ratings | Own show: break profit and loss sheet in Excel | "fetched directly from your active Whatnot session", kept on your PC | Not shown | NO (the owner's YGOMath project already does this job) |
| Whatnot Spy, by "Resellbot" | About 1,000 users, 4.2 (5 reviews) per a third-party snapshot site, which also marks it "suspected delisted". The store page itself loaded empty. | **Any seller's stream**: "Monitor any livestream in real-time, track sales velocity, identify top buyers, and export detailed CSV reports". Also downloads up to 5,000 followers from profile pages. | Runs in your logged-in browser. Changelog 2026-01-10: fixed to work with "Whatnot's new requirement for the user to be logged in to fetch sold item data". | Unconfirmed | **NO. Flag: breaks the rules.** It pulls other sellers' sales and buyers using your login. Note what that changelog tells us: since January 2026 Whatnot hides sold-item data from anyone not logged in. |
| Whatnot Double Check, by "Resellbot" | Store page loaded empty | Unconfirmed | Unconfirmed | Unconfirmed | NO |

The resellbot.com site does not mention Whatnot at all (confirmed), so who is behind the two "Resellbot" add-ons is unconfirmed.

---

## Group C: scrapers for hire

These are the only places where category-level Whatnot numbers are on offer. **All of them are scraping. We will not use them.** They are listed so the owner knows they exist and what they show is possible.

Apify is a marketplace where anyone can publish a scraping robot ("actor") and charge per row. Figures from each actor's page on 2026-12-03. None has a rating.

| Actor | What it returns | How | Keeps history? | Price | Users (total / this month) |
|---|---|---|---|---|---|
| maximedupre/whatnot | Listings, live shows with viewer counts, seller profiles, and "category insights": viewer count and number of live shows per category and subcategory. Its sample output shows Trading Card Games with a subcategory "Yu-Gi-Oh! Cards" (viewers 320, live shows 23, sample dated October 2026; the author's example, not checked by me) | "reads public Whatnot data", no login | Snapshot each run; can compare with its own earlier runs | from $0.80 per 1,000 rows | 9 / 3 |
| dami_studio/whatnot-scraper | Live and upcoming shows filtered by category, with viewers and start time; 120 categories | "searches the way Whatnot's own search box does", no login | Snapshot | about $0.95 per 1,000 rows | 2 / 0 |
| getascraper/whatnot-scraper | Shows per category with viewers, listings, sellers, daily seller leaderboards. Says sold prices are not available: "Whatnot only shows those to logged-in users, and this Actor never logs in" | No account; switches to a proxy if Whatnot refuses | Can remember earlier runs | from $0.67 per 1,000 rows | 25 / 2 |
| jungle_synthesizer/whatnot-scraper | Shows per category tag with active viewers | "intercepts Whatnot's internal GetFeed and LiveShopFeed GraphQL responses" with a real browser; "Whatnot's bot challenge clears automatically" | Snapshot | about $1.60 per 1,000 rows | 24 / 1 |
| parseforge/whatnot-scraper | Search results: shows with viewers, products, sellers, categories | "reads the public search feeds directly" | Snapshot | about $6 per 1,000 rows | 43 / 0 |
| epicscrapers/whatnot-search-scraper | Search by keyword: shows sorted by viewers, products, sellers | Public search; cookies optional | Snapshot | $1 to $3 per 1,000 rows | 17 / 1 |
| devcake/whatnot-seller-scraper | Seller profiles, their products, reviews and streams | Not stated | Not stated | from $1.20 per 1,000 rows | 77 / 4 |
| blackfalcondata/whatnot-scraper | Listings, seller shops, seller shows, reviews | "Whatnot's GraphQL API" | Tracks changes between runs | about $4 per 1,000 rows | 19 / 0 |
| xtracto/whatnot-live-scraper | Listings only | Opens listing pages with "rotating identities" | Snapshot | from $1.33 per 1,000 rows | 3 / 0 |
| automation-lab/whatnot-seller-rankings-scraper | Search snippet says: "public 30-day Whatnot seller rankings with revenue, sales, streams, viewers, categories". Page gave a 404 (not found) when fetched. | Unconfirmed | Unconfirmed | Unconfirmed | Unconfirmed |

**Bright Data "Whatnot SKU Tracking"**: a large data company's product that tracks products on Whatnot, including competitors' ("units sold, sales velocity, search rankings"). Web scraping at company scale. "Starting from $250/month", then a custom quote. Updates hourly to daily. Built for brands, not a one-person shop. No Yu-Gi-Oh mention.

**GitHub**: one unofficial Python library, `wxllow/whatnot` (made 2022, last change April 2024). Its own notes say the logged-in parts are broken. No Kaggle or other public dataset of Whatnot shows or categories turned up.

For every row in this group, against the common checklist:
1. Measures: viewers and show counts per category at the moment the robot runs. No real history: you would have to run it on a timer and build history yourself. Sold prices are not available without logging in.
2. Freshness: whenever it is run.
3. Terms: against Whatnot's reported ban on scraping and automated use. Several actor pages themselves tell the buyer to check Whatnot's terms. One brags about getting past Whatnot's bot check.
4. How: Apify account, pay per row.
5. Cost: cents per run for one category; the real cost is the risk.
6. Fit: partial. Viewers and number of shows in the Yu-Gi-Oh category are a fair stand-in for buyer traffic. They are not sales.
7. Verdict: **NO.** Scraping, tiny user counts, likely to break whenever Whatnot changes its site.

What this group does teach us: Whatnot's category pages show a viewer count and a count of live shows for a "Yu-Gi-Oh! Cards" subcategory to anyone who opens them. A person can look at that page. Whether our app may record what the owner sees there is a question for Station A (Whatnot's own rules).

---

## Group D: sites that might hold Whatnot prices or stream stats, and do not

| Source | Finding | Verdict |
|---|---|---|
| Card price tools (Card Ladder, Alt, Market Movers, Collectr, 130point) | No source found saying any of them includes Whatnot sales. A card-shop blog (2026-08-19) makes the point that live sales are invisible to the price tools collectors use. Unconfirmed for each tool, but nothing points to yes. | NO as a Whatnot source |
| hobbyDB | Search summary says it runs a small pilot adding Whatnot live auction sales to its price guide, from pre-approved sellers only. The help page asked for payment to fetch, so details are unconfirmed. Toys and collectibles site, not a Yu-Gi-Oh source. | NO |
| Stream stat sites (SullyGnome, TwitchTracker, Streams Charts, Esports Charts) | Cover Twitch and esports only. They have Yu-Gi-Oh pages (Master Duel had about 1,077 average Twitch viewers in November 2026 per Streams Charts), which measures interest in the video game, not Whatnot buying. | Weak stand-in at most; Station C's area |
| App trackers (Apptopia, Appfigures, Similarweb) | Whatnot app downloads, whole app, monthly. No categories. Full data is paid. | Background only |

---

## Group E: public reports and figures

None of these mentions Yu-Gi-Oh. Whatnot does not publish numbers for it, and it does not split Pokemon out of "trading card games" in its US figures either (per the Underpriced guide).

All Whatnot figures below are the company's own claims, not audited. I could not read Whatnot's report PDFs: both the 2024 and 2026 files downloaded but have no readable text on this PC, and whatnot.com refused the fetch. The 2026 figures come from Whatnot's blog post and from news sites quoting the report.

| Date | Source | Figure | Who says so |
|---|---|---|---|
| 2026-01-28 | Whatnot blog, 2026 State of Live Selling Report | Sellers made $8 billion in live sales in 2025, more than double 2024 | Whatnot (confirmed on its blog) |
| 2026-01-28 | Same | Live shopping market about $22 billion across North America and Europe; Whatnot "nearly 60 percent" of it | Whatnot's estimate |
| 2026-01-28 | Same | Fastest-growing categories in 2025: beauty +791%, electronics +444%, jewelry +259%, women's fashion +223% | Whatnot |
| 2026-01-28 | Same | One in eight sellers is full time, up 20% in a year | Whatnot |
| 2026-01 | Report as quoted by Underpriced, Card Shop Finder, Tubefilter | US category ranking by sales: sports cards first, trading card games second, then women's fashion, toys and hobbies, beauty. Trading card games are the top category in the UK and Germany. | Whatnot's report, read secondhand |
| 2026-01-30 | Value Added Resource | 6.4 million sports cards bought per month in the US; over 20 million new accounts in 2025; 53% of sellers make most of their yearly sales live (up from 41%); sellers average 23 hours a week | Whatnot's report, secondhand |
| 2026-01-30 | New Consumer (sponsored by Whatnot) | Shoppers spend 95 minutes a day; US sellers who go live daily average $69,000 a month, about 20 times weekly sellers. Sports cards and trading card games "still lead in volume" | Whatnot |
| 2026-06-17 | Glossy | Fashion is now the biggest category, "an order of magnitude larger than sports"; 12 million fashion orders a month | Whatnot's product chief. **Conflicts with the January ranking.** |
| 2026-10-28 | ICv2, on Whatnot's 2027 Consumer Trends Report | Whatnot expects 2026 sales to more than double the $8 billion of 2025; fashion is the biggest category; toy and hobby sales up 140% so far in 2026 with card games "important contributors"; four Pokemon cards sold every second; Magic's Hobbit set sold 5 times the in-universe sets in August to September 2026 | Whatnot's report via ICv2. Yu-Gi-Oh not named. |
| 2026-04 | Apptopia | About 4.6 million US downloads in April 2026, Whatnot's record month, up about 57% on April 2025 | Apptopia's estimate |
| 2026-08-07 | Fortune | 20 million new users joined in 2026 so far; headline valuation $20 billion | Fortune |
| 2026 | Sacra (analyst) | Revenue about $1 billion in 2025; 62% of sellers sell only on Whatnot; breakers are 4% of sellers | Sacra's estimates and company claims |
| 2026-10-16 | Underpriced blog | Pokemon is "an estimated 20 to 25%" of Whatnot sales | The blog's guess as shown in a search summary. No source. **Do not rely on it.** |
| 2024-12-19 | Whatnot 2024 recap via Value Added Resource | Over $2 billion sold in 2024; buyers watch 80 minutes a day; graded Pokemon card searches +255% | Whatnot. (Sacra says $3 billion for 2024: the two disagree.) |
| 2026-09-11 | ChannelX | Whatnot added official live analytics for the seller's own show: sales per hour, orders per hour, average watch time, new against returning viewers and buyers, five-minute charts | News report of a Whatnot feature |

Fee facts seen along the way (Underpriced, checked by them 2026-10-01): US trading card commission 8% for sellers under $15,000 in the prior four weeks, plus 2.9% + $0.30 processing.

What these reports are good for: knowing that Whatnot as a whole is growing fast and that card games are its second-biggest US category. They say nothing about whether Yu-Gi-Oh was slow last Tuesday. They come out once or twice a year.

Station C may want the TCGplayer quarterly best-seller posts that surfaced in my searches (the Q2 2026 post says Yu-Gi-Oh grew that quarter on Rarity Collection V). That is TCGplayer data, not Whatnot.

---

## Plain-words summary

1. **Nobody sells what we want.** There is no service with a history of Yu-Gi-Oh show counts, viewers or sales on Whatnot that gets its data in an allowed way.
2. **The numbers do exist on Whatnot's own pages.** The category page shows viewers and live show counts for Yu-Gi-Oh. Every third-party source of those numbers gets them by scraping, which Whatnot's terms are reported to forbid.
3. **WhatTrack is the only packaged product** that shows a daily Yu-Gi-Oh row. It is a new beta, hides its method, wants a year's commitment at about $59 a month, and has no confirmed export.
4. **Tools for your own numbers are plentiful and not needed.** Whatnot's own Seller Hub analytics, its order CSV and its official Seller API already hold everything those tools show, and our viewer can read them for free.
5. **Sold prices on Whatnot are closed.** Since January 2026 Whatnot shows sold-item data only to logged-in users, and no price guide carries Whatnot sales.
6. **Public reports never mention Yu-Gi-Oh.** They give yearly, whole-platform figures.

## Recommendation: is any tool worth paying for?

**No. Do not pay for any of them.**

- For "is it my streams?": use the owner's own data from official doors (Seller Hub analytics, the weekly orders CSV, the Seller API). Free, allowed, and already partly wired up in the owner's other Whatnot projects.
- For "is the category slow?": no paid tool answers this safely. The honest options are (a) what Whatnot itself shows the owner, such as the category page and the Seller Leaderboards if the owner's account has them, within whatever Station A finds the rules allow, and (b) outside signals of Yu-Gi-Oh demand from Stations C and D (set releases, banlists, card prices elsewhere).
- Stay away from Whatnot Spy, Live Boost's "Spy Live" and the Apify scrapers. They act against Whatnot's rules, some of them with the owner's own login, and the account is the business.
- Look at WhatTrack again around mid-2027 if it is still alive. If it then says clearly how it gets its data and offers an export, it becomes a MAYBE.

## What I could not confirm

- Whatnot's own wording on scraping (all Whatnot terms pages refused the fetch). Station A should confirm.
- The text of both Whatnot report PDFs (no readable text; no PDF reader tool on this PC).
- Aftershows (domain for sale), Flyp (rate-limited), hobbyDB's pilot (payment wall), the Whatnot Spy store listing (loaded empty), the Apify seller-rankings actor (404), Sports Collectors Daily and cllct articles (403 and 404).
- How WhatTrack collects its market data, and whether its Yu-Gi-Oh row is live data.
- Reddit, YouTube and Product Hunt: searches returned no threads, reviews or launches about Whatnot analytics tools. That fits how small these tools are (the largest add-on has about 1,000 users, most have under 100), but the search tool may also have missed them.

## Sources

All read or searched on 2026-12-03.

Tools and services
- https://whatcopilot.com
- https://whatcopilot.com/pricing
- https://whatcopilot.com/en/whattrack
- https://similarlabs.com/p/whatcopilot
- https://trustmrr.com/startup/whatcopilot
- https://selldeck.io/
- https://aftershows.com (redirects to a domain-for-sale page)
- https://www.g2.com/products/aftershows/reviews (refused, 403)
- https://slashdot.org/software/p/WhatSales/
- https://brightdata.com/products/insights/sku-tracker/whatnot
- https://resellbot.com/
- https://help.vendoo.co/articles/9210620
- https://www.vendoo.co/pricing
- https://nifty.ai/post/whatnot-integration
- https://nifty.ai/pricing
- https://listperfectly.com/pricing/
- https://crosslist.com/pricing
- https://selleraider.com/crosslister/pricing/
- https://tools.oneshop.com/pricing
- https://tools.joinflyp.com (rate-limited, not read)
- https://apps.shopify.com/whatnot
- https://github.com/wxllow/whatnot/ (from search summary)

Chrome Web Store
- https://chromewebstore.google.com/detail/viewnot-for-whatnot/kcbfkdcniillinejblalaegbddfaoacf
- https://chromewebstore.google.com/detail/whatnot-live-boost-seller/hpdlkgmopfdjcilndpfggjjedahfgfkp
- https://chromewebstore.google.com/detail/nadffhcodnanhmkhmeiknmjhnfdhjdhe
- https://chromewebstore.google.com/detail/nlecehdinnbgikkecahohoebaconbfnf
- https://chromewebstore.google.com/detail/whatnot-live-show-insight/adhidpaofeialmjheieeohegoampafoo
- https://chromewebstore.google.com/detail/gpalhacppaamjllegpimcemednjjheep
- https://chromewebstore.google.com/detail/enfpmambloafokmgcamlckldoajcojbn
- https://chromewebstore.google.com/detail/whatnot-spy-resellbot/cmldgpnfifckadehdgjfjdcbdcapamaf (loaded empty)
- https://chromewebstore.google.com/detail/whatnot-double-check-rese/bbbfdppgacdhalgdfcnogdpdkbadhbom (loaded empty)
- https://www.extscope.org/extension/cmldgpnfifckadehdgjfjdcbdcapamaf

Scrapers (listed, not used)
- https://apify.com/maximedupre/whatnot
- https://apify.com/dami_studio/whatnot-scraper
- https://apify.com/getascraper/whatnot-scraper
- https://apify.com/jungle_synthesizer/whatnot-scraper
- https://apify.com/parseforge/whatnot-scraper
- https://apify.com/epicscrapers/whatnot-search-scraper
- https://apify.com/devcake/whatnot-seller-scraper
- https://apify.com/blackfalcondata/whatnot-scraper
- https://apify.com/xtracto/whatnot-live-scraper
- https://apify.com/automation-lab/whatnot-seller-rankings-scraper (404)

Whatnot's own pages
- https://developers.whatnot.com
- https://blog.teamwhatnot.com/unitedstates/2026livesellingreport
- https://static1.squarespace.com/static/657b3fad0a9a2455ae47b3c1/t/697a3dc42282e948f2b91579/1769618884728/Whatnot+Live+Selling+Report+US+1.28.pdf (downloaded, no readable text)
- https://static1.squarespace.com/static/657b3fad0a9a2455ae47b3c1/t/66fb49c279b8f42fc2e8171e/1727744457613/Whatnot_State_of_Livestream_Selling_Report.pdf (downloaded, no readable text)
- https://help.whatnot.com/hc/en-us/articles/44918704243469-Seller-Leaderboards-How-rankings-work (refused, 403; search summary used)
- https://help.whatnot.com/hc/en-us/articles/12231027226637-Understand-and-use-seller-analytics (search summary)
- https://www.whatnot.com/terms and https://www.whatnot.com/robots.txt (refused, 403)
- https://conductatlas.com/platform/whatnot/whatnot-legal-terms/prohibition-on-automated-use-or-scraping/ (third-party copy of the clause, search summary)

Reports and news
- https://www.tubefilter.com/2026/01/28/whatnot-state-of-live-selling-report-2026-shopping-ecommerce/
- https://www.valueaddedresource.net/whatnot-2026-live-selling-report/
- https://newconsumer.com/2026/01/introducing-the-live-shopping-update-in-partnership-with-whatnot/
- https://thecardshopfinder.com/blog/live-selling-card-market-data/
- https://www.underpriced.app/blog/selling-pokemon-cards-on-whatnot-guide-2026
- https://www.cardpulse.club/blog/how-whatnot-works-trading-cards-2026
- https://www.glossy.co/fashion/fashion-is-now-the-largest-category-on-whatnot-as-brands-flock-to-the-platform/
- https://icv2.com/articles/news/view/63736/
- https://sacra.com/c/whatnot/
- https://research.contrary.com/company/whatnot
- https://valueaddedresource.net/whatnot-2024-recap
- https://www.tubefilter.com/2025/12/09/whatnot-2026-live-shopping-trends-predictions/
- https://channelx.world/2026/09/new-whatnot-live-analytics-chat-badges/
- https://apptopia.com/en/insights/whatnot-hits-record-downloads-in-april-rivals-tiktok-engagement/ (search summary)
- https://fortune.com/2026/08/07/how-whatnots-founders-turned-100-investor-rejections-into-an-20-billion-live-shopping-rocket-ship/ (search summary)
- https://www.sportscollectorsdaily.com/whatnot-report-shows-sports-cards-remain-a-core-driver-as-live-commerce-expands-globally/ (refused, 403; search summary)
- https://streamscharts.com/games/yu-gi-oh-master-duel (search summary)
- https://seller.tcgplayer.com/blog/best-selling-trading-card-games-q2-2026 (search summary)
