# Station C: wider Yu-Gi-Oh demand signals and the event calendar

Checked on 2026-12-03. Research only: no logins, no accounts, no keys, no paid services, no data scraping.
Every claim is marked **confirmed** (read on the linked page on 2026-12-03) or **unconfirmed** (page refused
our reader, or the fact comes from a second-hand source or from memory).

## Short answer

- Nothing in this file measures buying on Whatnot itself. These are outside signals that tell us whether
  Yu-Gi-Oh as a whole is hot or cold, so a slow stream can be compared against the wider market.
- **Free and allowed today, no account needed:** TCGCSV prices (already used on this PC), YGOPRODeck set
  release dates, a calendar we build ourselves (holidays, paydays, tax season), and Google Trends charts the
  owner downloads by hand as CSV files.
- **Needs the owner to apply or sign up (MAYBE):** the official Google Trends API (still a closed test), an
  eBay developer account for active-listing counts, a Reddit app.
- **Not usable:** TCGplayer's own API (closed to new developers), eBay sold-items data (approved partners
  only; the old route was switched off 2025-02-05), PriceCharting (paid, $49 a month), Cardmarket (closed,
  Europe), YouTube and Twitch as stored history (their rules forbid it or limit it to 24 hours / 30 days),
  and any automated reading of Konami's sites (their terms forbid it).
- **The honest gap:** no free, allowed source gives the NUMBER of Yu-Gi-Oh items sold per day anywhere. The
  best stand-ins are price movement of sealed product (TCGCSV) and search interest (Google Trends).

Jargon used below: an **API** is an official door a website offers for programs to fetch data. A **key** or
**token** is the password for that door. **robots.txt** is a file where a site says which pages programs may
read. **OAuth** is the sign-in method that issues a token.

---

## 1. TCGplayer and TCGCSV

### 1a. TCGplayer official API

| Point | Finding |
|---|---|
| What it measures | Prices and product lists of the biggest US card marketplace |
| Open to new developers? | **No (confirmed).** "We are no longer granting new API access at this time." (https://docs.tcgplayer.com/docs/getting-started) |
| Terms | The API terms page refused our reader (HTTP 403): unconfirmed |
| Scraping the website instead | Not an option under our rules. robots.txt allows product pages with a 10 second crawl delay (confirmed, https://www.tcgplayer.com/robots.txt), but Yugioh_NewsBot's notes say TCGplayer's terms reportedly forbid scraping, and pages are a JavaScript app |
| Verdict | **NO.** Use TCGCSV instead |

### 1b. TCGCSV (tcgcsv.com)

| # | Point | Finding |
|---|---|---|
| 1 | What it measures | A daily copy of TCGplayer's own data: categories, sets ("groups"), products, prices. "The cached files and JSON responses are sourced directly from TCGplayer's API" (confirmed, https://tcgcsv.com/faq). Price fields: `productId, lowPrice, midPrice, highPrice, marketPrice, directLowPrice, subTypeName`, in US dollars (confirmed, https://tcgcsv.com/docs) |
| 1 | Sales volume or listing counts? | **None (confirmed).** "Can I look at individual listings or see sales for a specific product? Unfortunately no." (FAQ) |
| 1 | History | Daily archive files since **2024-02-08** (confirmed): `https://tcgcsv.com/archive/tcgplayer/prices-YYYY-MM-DD.ppmd.7z`, 2-4 MB a day, about 1 GB in total, needs 7-Zip to open. "Anything before 2024-02-08 doesn't exist." One archive holds ALL categories for that day |
| 2 | Freshness | Once a day: "All content updates everyday around 20:00:00 UTC" (confirmed) |
| 3 | Terms | No licence page. "How do I get permission to use TCGCSV? You don't. Permission is implicit." Rules (confirmed, /docs): custom User-Agent, 100 ms between requests, under 10,000 requests a day, check `last-updated.txt` first, "Save the responses to disk, store the results in a DB", never download the same archive twice ("Applications that repeatedly download price archives day-after-day may be banned") |
| 4 | How to get it | Plain web addresses returning JSON or CSV. No account, no key |
| 5 | Cost | Free; the maker asks for Patreon support. It is "a hobby and a one-man show": it could stop one day, so keep every download |
| 6 | Tracks Whatnot buying? | **Partial.** `marketPrice` is built from recent TCGplayer sales (second-hand quote on tcgcsv.com/docs; TCGplayer's own help page refused our reader: unconfirmed). Rising sealed-box prices mean buyers are chasing product; falling prices mean cooling. It gives price, not how many sold. Useful derived numbers: a price index of sealed boxes and packs (what the owner sells), a price index of the top chase cards, and the share of products whose price rose this week |
| 7 | Verdict | **USE.** Top free signal |

Categories (confirmed at https://tcgcsv.com/tcgplayer/categories): Yu-Gi-Oh = **2**, Pokemon = **3**,
Magic = **1**, One Piece Card Game = **68**. Pokemon Japan = 85 and Disney Lorcana = 71 are unconfirmed (seen
only in a shortened view). **Sports cards: none.** TCGplayer does not sell them, so TCGCSV cannot compare
sports.

Already on this PC (noted, not changed): Yugioh_NewsBot syncs TCGCSV every day into `newsbot.db` (single-card
printings only, sealed products are skipped), and YGOMath fetches sealed and single prices per set. NewsBot
lists a one-time 7-Zip price-history backfill as an open, optional item. WhatnotAnalytics would need its own
sealed-product history: one polite one-time download of the archive since 2024-02-08, then one small fetch a
day. 7-Zip is not in the Python standard library, so the backfill needs the 7-Zip program installed (owner's OK).

Each set ("group") also carries a `publishedOn` release date (confirmed in YGOMath's research file,
`YGOMath\research\prices.md`), so TCGCSV is also a release-date list for Yu-Gi-Oh, Pokemon and One Piece alike.

---

## 2. eBay

| API | What it gives | Status |
|---|---|---|
| **Marketplace Insights API** | Items SOLD in the last 90 days, by category and keyword. This would be the best demand number of all | **NO.** Limited release, only for developers eBay's business units approve (second-hand: the eBay doc pages returned no readable content to us; search summaries of developer.ebay.com say this). Developers on eBay's forum report being denied |
| **Finding API** (`findCompletedItems`, the old sold-items route) | Sold and ended listings | **Gone.** eBay's own call reference says the call is deprecated and "all calls in the Finding API will be decommissioned on February 5, 2025" (via search result of developer.ebay.com/DevZone/finding/CallRef/findCompletedItems.html; the status page itself refused our reader). Forum replies from eBay support say it is now switched off |
| **Browse API** | ACTIVE listings only (eBay support on the forum: it does not give sold listings). Search by keyword and category | **MAYBE**, see below |

What a developer account needs:

- Joining the eBay Developers Program is free: "Membership is free!" and a free tier of "5,000 API calls per
  day" (confirmed, https://developer.ebay.com/join). Search summaries of eBay's limits page give 5,000 calls a
  day for the Browse API (unconfirmed directly, the page returned 403).
- Before the first real call, every developer must subscribe to, or opt out of, eBay's "marketplace account
  deletion" notices (confirmed, https://developer.ebay.com/develop/guides-v2/marketplace-user-account-deletion).
  The opt-out is only for an app "that is not persisting any eBay data". Storing daily listing counts in our
  database may or may not count as persisting eBay data: unclear, would need eBay's answer.
- eBay's Buy APIs requirements page says: "The use of eBay's Buy APIs in production is intended for eBay
  partners only" and "You must apply for production access through the eBay Partner Network", with "no
  guarantee" of approval (confirmed, https://developer.ebay.com/api-docs/buy/static/buy-requirements.html).
  So even Browse API use on live data may need an application.
- The eBay API License Agreement (rules on storing data and on market research use) returned 403: **unconfirmed**.
  This must be read by the owner before any eBay data is stored.

Is a listing count a usable signal? The number of ACTIVE Yu-Gi-Oh listings measures supply (how much sellers
have listed), not buying. It rises when a set releases and when sellers dump stock. On its own it is a **weak**
stand-in; sold counts would be **good**, but they are locked.

Manual route (unconfirmed, from memory, not checked today): eBay sellers get a free research tool in Seller
Hub called Terapeak Product Research that shows sold counts for a keyword over up to three years. If the owner
has an eBay seller account, a monthly look-up typed in by hand would be allowed and is the only route to real
sold counts. Worth the owner checking.

Other categories: eBay covers Pokemon, One Piece and sports cards the same way. It is the only source here
where sports cards sit beside card games on the same scale. Category numbers were not confirmed today.

Verdict: Marketplace Insights **NO**; Finding API **NO** (switched off); Browse API **MAYBE** (owner account,
application, licence to read, weak signal); Terapeak by hand **MAYBE** (owner checks).

---

## 3. Google Trends

| # | Point | Finding |
|---|---|---|
| 1 | What it measures | How often people search a term, as an index from 0 to 100, not a count: "scaled on a range of 0 to 100 based on a topic's proportion to all searches" (confirmed, https://support.google.com/trends/answer/4365533). A sample with some random noise added; small terms show 0 |
| 1 | History | The website goes back to 2004 (widely known; the help page we read does not state it: unconfirmed today). From memory, unconfirmed: weekly points for ranges up to 5 years, monthly points for longer ranges, so "weekly back to 2004" needs stitching several downloads together |
| 2 | Freshness | Website: near real time. Official API: "up to just 2 days ago" |
| 3 | Terms | Manual download is allowed: "you can export charts as CSV files" and "You can use any information from Google Trends, subject to the Google Terms of Service" (confirmed, https://support.google.com/trends/answer/4365538). Google's terms forbid "using automated means to access content from any of our services in violation of the machine-readable instructions" (confirmed, https://policies.google.com/terms). trends.google.com/robots.txt disallows `/explore?` and `/trends/explore?` (confirmed) |
| 4 | Official API | **Still alpha (confirmed).** "The API will be available only to a very limited number of testers." Apply with a form at https://developers.google.com/search/apis/trends; Google prioritises "developers that know what they want to do". It offers a rolling 1800 days (about 5 years), daily / weekly / monthly / yearly points, scaling that stays the same between requests, and regions. Needs a Google account and approval |
| 4 | pytrends (unofficial) | **Dead and grey.** The repository "was archived by the owner on Apr 17, 2025. It is now read-only." Its own README: "Unofficial API for Google Trends", "This is not an official or supported API", "Only good until Google changes their backend again". It imitates a browser on Google's internal pages; Google blocks it often. Not a route we should build on |
| 5 | Cost | Website free. API pricing not stated (unconfirmed) |
| 6 | Tracks Whatnot buying? | **Partial.** Searches follow interest (new sets, banlists, anime news, nostalgia waves), and interest leads buying, but a search is not a purchase. Its big strengths: long history for learning the yearly pattern, and the same scale for every category |
| 7 | Verdict | **USE** by hand (owner downloads a CSV once a month, the app imports it). **MAYBE** the official API: applying costs nothing, the owner decides. **NO** to pytrends |

Comparison terms, all in one chart (the website compares up to 5 terms per Google's blog; another Google page
says 8): `Yu-Gi-Oh` as the topic "Yu-Gi-Oh! Trading Card Game", `Pokemon cards` (topic "Pokemon Trading Card
Game"), `One Piece Card Game`, `sports cards`, and `Whatnot` itself as a fifth line, which shows whether the
app as a whole is growing or shrinking. Use United States only, and prefer "topics" over plain words so
spelling variants are counted together. Because every chart is rescaled to its own peak, always download the
same five terms together so the lines stay comparable.

Other categories: identical signal for Pokemon, One Piece and sports cards. This is the best source for
comparing categories.

---

## 4. Reddit (r/yugioh, r/YuGiOhMarket and others)

Our reader could not open any Reddit page today (reddit.com, redditinc.com and Reddit's help centre all
refused), so nothing here is confirmed first-hand on 2026-12-03.

| # | Point | Finding |
|---|---|---|
| 1 | What it could measure | Posts and comments per day in a subreddit, subscriber count. No history: we could only count from the day we start (old posts are reachable only in small slices) |
| 2 | Freshness | Real time |
| 3 | robots.txt | **Not re-checked today** (refused). Yugioh_NewsBot read it on 2026-11-02 and recorded `User-agent: *` / `Disallow: /`, which covers `.rss` and `.json` pages too (`Yugioh_NewsBot\research\SOURCES.md`). Nothing suggests it has changed. So no feeds, only the official API |
| 3 | API rules | Unconfirmed, second-hand guides only: free tier of 100 requests a minute per registered OAuth app, for non-commercial use; since late 2025 a "Responsible Builder Policy" reportedly requires Reddit's approval before any new app gets data, including personal projects, with waits of weeks and refusals reported. Commercial use needs a paid contract. Our use supports a selling business, so Reddit could call it commercial. Data terms on storage were not readable |
| 4 | How to get it | Reddit account, registered app, approval form, token |
| 5 | Cost | Free tier if approved (unconfirmed) |
| 6 | Tracks Whatnot buying? | **Weak.** Posts measure chatter by players. r/yugioh is busy at banlists and reveals whether or not people are buying sealed product |
| 7 | Verdict | **NO for now.** High effort (account, approval, unclear terms), weak signal. Revisit only if the owner wants it and reads Reddit's Data API Terms first |

Other categories: the same counts exist for r/PokemonTCG, r/OnePieceTCG, r/sportscards and r/baseballcards.

---

## 5. YouTube Data API v3

| # | Point | Finding |
|---|---|---|
| 1 | What it could measure | New videos matching "yugioh opening" per day; view counts on opening videos; uploads by named channels |
| 2 | Freshness | Real time |
| 3 | robots.txt (feeds) | **Confirmed today:** `Disallow: /feeds/videos.xml` under `User-agent: *` (https://www.youtube.com/robots.txt). Yugioh_NewsBot's finding stands: no RSS feeds, only the API |
| 3 | Terms: the blocker | YouTube's developer policies (confirmed, https://developers.google.com/youtube/terms/developer-policies): III.E.2.b "Do not aggregate API Data or otherwise use API Data or YouTube API Services to gain insights into YouTube's usage"; "The API Client must not combine API Data from the different content owners"; III.E.4.b "must not store statistics retrieved as Non-Authorized Data for more than 30 days"; III.E.4.h must not use API data "to create new or derived data or metrics". A stored, cross-channel history of Yu-Gi-Oh video counts and views is what these clauses forbid |
| 4 | How to get it | Google account, a Google Cloud project, an API key. Public searches need no user sign-in |
| 4 | Quota | Confirmed (https://developers.google.com/youtube/v3/determine_quota_cost): "a default quota allocation of 100 search.list calls ... and 10,000 units per day combined for all other endpoints"; videos.list, channels.list and playlistItems.list cost 1 unit each. So 100 searches a day, plenty of everything else. (Older guides say a search costs 100 units; the page today says otherwise.) Whether the search result count is exact is not stated |
| 5 | Cost | No price is stated on the pages read (unconfirmed; it has been free within quota) |
| 6 | Tracks Whatnot buying? | **Weak.** Video uploads follow creators' schedules and set releases, not buyers' wallets |
| 7 | Verdict | **NO** as a stored signal: the 30-day limit and the aggregation rule defeat the purpose. A key would only make sense for Yugioh_NewsBot's news use, which is that project's decision |

Other categories: same API, same limits, for Pokemon, One Piece and sports cards.

---

## 6. Other signals, a line or two each

| Source | Finding | Verdict |
|---|---|---|
| **PriceCharting** | Paid only: "You must have a paid subscription to access the API"; API comes with the "Legendary" plan at **$49 a month**; data "licensed for internal use only"; one call a second. Has a `sales-volume` field ("The yearly units sold") but "Historic prices and historic sales are not supported". Lists YuGiOh, Pokemon and One Piece cards; sports are on its sister site SportsCardsPro (API cover for sports unconfirmed). All confirmed at pricecharting.com/api-documentation and /pricecharting-pro | **NO** (cost). Only source with any units-sold number, but yearly, eBay-based, and paid |
| **Cardmarket** (Europe) | "Currently, we are not accepting applications for access to the Cardmarket API" (confirmed, https://help.cardmarket.com/en/cardmarket-api). Its data page refused our reader (403). Free price-guide files: unconfirmed. European marketplace in euros, so a poor match for US Whatnot buyers anyway | **NO** |
| **Twitch** (official API) | "Get Streams" lists live streams for a category with `viewer_count`; needs a Twitch account and a registered app (confirmed, dev.twitch.tv). Live snapshot only: Twitch staff say the API has no history. An older developer agreement limited storing such data to 24 hours (current text unreadable today: unconfirmed). Twitch's Yu-Gi-Oh categories are mostly the video games (Master Duel), not card openings | **NO** (weak signal, storage limit) |
| **Konami event calendar** | The page https://www.yugioh-card.com/en/events/ lists YCS, regional and national qualifier dates (confirmed by one look). But Konami's Terms of Use (effective 2024-06-01) prohibit: "Use any robot, spider or other automatic device, process or means to access the Websites for any purpose" and even "any manual process to monitor or copy any of the material" (confirmed, https://legal.konami.com/kdeus/btob/terms/tou/en/). This matches the YGO_Website rule: do not scrape Konami, type dates in by hand | **NO automation.** Big events typed in by hand a few times a year |
| **YGOPRODeck sets endpoint** | `https://db.ygoprodeck.com/api/v7/cardsets.php` gives "Set Name, Set Code, Number of Cards and TCG Date (Release Date)". Free "and always will be"; limit "20 requests per 1 second"; "Please download and store all data pulled from this API locally" (confirmed, https://ygoprodeck.com/api-guide/). One call a day is plenty | **USE** for Yu-Gi-Oh release dates (past and announced) |

Heads-up for the owner, outside this project: Yugioh_NewsBot reads some Konami pages automatically, on the
strength of robots.txt alone (its `research\SOURCES.md`). The Konami Terms of Use quoted above forbid any
automatic access. I changed nothing there; it is worth a look in that project.

Release dates for the other categories: TCGCSV's `publishedOn` covers Pokemon and One Piece (allowed, free).
The free Pokemon TCG API is being retired ("deprecated", keys work "through March 1, 2027", confirmed at
https://docs.pokemontcg.io/), so do not build on it. The official One Piece site lists release dates
(confirmed by one look), but TCGCSV is the simpler allowed route. Sports card releases: no free feed found.

---

## 7. Calendar inputs

None of these need a website at run time: they are rules, so the app can work them out itself, offline.

| Input | Source and rule | Verdict |
|---|---|---|
| **US federal holidays** | 11 a year, all fixed dates or simple rules (third Monday of January, last Monday of May, fourth Thursday of November and so on). 2026 and 2027 dates are on https://www.opm.gov/policy-data-oversight/pay-leave/federal-holidays/ (read today; the date table came through a shortened view, so check it once against the page when coding). Hand-coded rules in plain Python fit the project's "standard library preferred" rule and need no install | **USE**, hand-coded |
| Python `holidays` package | Version 0.110 on https://pypi.org/project/holidays/; makes holiday lists "on the fly" with `holidays.US()`; MIT licence (seen in a shortened view: check the licence file before use). Free. Needs `pip install`, so it is the fallback, not the first choice | **MAYBE** (only if hand-coding proves fiddly) |
| **Shopping days** | Hand-coded: Black Friday (day after Thanksgiving), Cyber Monday, the run-up to Christmas (December 1-24), December 26-31 (gift-card spending), Prime Day (Amazon picks the date each year: type in), Super Bowl Sunday and other big TV nights (compete for evening viewers: type in) | **USE** |
| **Tax refund season** | IRS: an e-filed refund takes about "3 weeks from the date you e-filed"; refunds with the Earned Income Tax Credit "are held until mid-February" (confirmed, https://www.irs.gov/refunds). So refund money lands from mid-February through April, with a bump in late February to early March. The 2027 filing start date was not found (IRS usually announces it in January): type in | **USE**, as a flagged season |
| **Paydays** | No source needed: every Friday, every other Friday, the 1st and 15th (moved to the previous working day when on a weekend or holiday), month end. Which Fridays are "the" biweekly Fridays differs by employer, so treat all Fridays alike | **USE** |
| **Social Security dates** | Rule (second-hand; ssa.gov refused our reader, the official calendar is https://www.ssa.gov/pubs/EN-05-10031-2027.pdf): birthday on the 1st-10th is paid the second Wednesday, 11th-20th the third Wednesday, 21st-31st the fourth Wednesday; SSI on the 1st; people on benefits since before May 1997 on the 3rd; moved earlier when the date is a weekend or holiday. Unconfirmed first-hand, but stable for decades | **USE**, low weight |
| SNAP (food benefits) | Days differ by state; the USDA page refused our reader. Not confirmed | Skip |
| **Set releases** | Yugioh_NewsBot already collects them; YGOPRODeck `cardsets.php` and TCGCSV `publishedOn` are the direct sources | **USE** (read-only from NewsBot, or fetch directly) |
| **Banlists** | Yugioh_NewsBot already collects them (dates of announcement and effect). No fixed schedule, so future dates are unknown until announced | **USE**, from NewsBot |
| **Regionals and YCS** | Yugioh_NewsBot already collects tournaments (from YGOPRODeck's tournament data). Official Konami dates: type in by hand, see section 6 | **USE**, from NewsBot plus hand entry |

For the model later: use the real holiday date for buying behaviour (Saturday July 4), not the "observed"
day off (Friday July 3) that the federal list shows.

Other categories: holidays, paydays and tax season are the same for every category, which is useful. If
Yu-Gi-Oh AND Pokemon both dip in a week, it is the calendar or Whatnot; if only Yu-Gi-Oh dips, it is the game.

---

## 8. Does the same signal exist for the other categories?

| Signal | Yu-Gi-Oh | Pokemon | One Piece | Sports cards |
|---|---|---|---|---|
| TCGCSV prices and release dates | yes (2) | yes (3) | yes (68) | **no** |
| Google Trends | yes | yes | yes | yes |
| eBay (if ever approved) | yes | yes | yes | yes |
| Reddit / YouTube / Twitch | yes | yes | yes | yes (Twitch: hardly) |
| PriceCharting (paid) | yes | yes | yes | sister site, unconfirmed |
| Set release list (free) | YGOPRODeck, TCGCSV | TCGCSV | TCGCSV | none found |
| Calendar (holidays, paydays) | same for all | same | same | same |

---

## 9. Ranking: which signals best track people actually buying Yu-Gi-Oh

Best first. "Obtainable" means free and allowed without anyone's approval.

| Rank | Signal | Tracks buying | Obtainable | Use it? |
|---|---|---|---|---|
| 1 | eBay SOLD counts (Marketplace Insights) | Good: real purchases, every category | No, approved partners only | NO. By hand through Terapeak, if the owner has seller access (unconfirmed) |
| 2 | **TCGCSV sealed and chase-card market prices** | Partial: built from real sales, shows heat, no volume | Yes | **USE** |
| 3 | **Google Trends, five terms, US** | Partial: interest leads buying; best for seasons and for comparing categories | Yes by hand; API by application | **USE** (manual CSV), apply for the API if the owner agrees |
| 4 | **Calendar: releases, banlists, holidays, paydays, tax season** | Not a measurement, but it explains a large share of the ups and downs and is the only input known in advance, so the forecast rests on it | Yes | **USE** |
| 5 | PriceCharting yearly units sold | Partial, but yearly only | Paid, $49 a month | NO |
| 6 | eBay ACTIVE listing counts (Browse API) | Weak: measures sellers, not buyers | Needs account and likely approval | MAYBE, low priority |
| 7 | Reddit posts per day | Weak: player chatter | Needs approval | NO for now |
| 8 | YouTube video and view counts | Weak, and storing it is against the rules | Key needed, terms block | NO |
| 9 | Twitch viewers | Weak: mostly the video games | 24-hour storage limit (unconfirmed) | NO |
| 10 | Cardmarket | Europe, euros | Closed | NO |

Plan that follows from this: TCGCSV price indexes (Yu-Gi-Oh, Pokemon, One Piece), a monthly Google Trends
CSV, YGOPRODeck release dates, NewsBot's banlists and tournaments, and a hand-coded calendar. All free, all
allowed, all in plain Python with SQLite. The real "is Whatnot slow or is it me" answer still has to come from
Whatnot's own numbers (Stations A and B); these signals are the background it is judged against.

## 10. What could not be confirmed today

- Reddit: every page refused our reader. API rules are second-hand; robots.txt rests on NewsBot's 2026-11-02 reading.
- eBay: the Marketplace Insights, Browse, call-limit, deprecation-status and licence pages returned 403 or an empty shell. Facts on those rest on search summaries and eBay forum posts.
- TCGplayer's API terms and Market Price help article (403).
- Twitch developer agreement text; whether the Twitch and YouTube APIs state they are free.
- ssa.gov and the USDA SNAP page (403).
- Cardmarket's data download page (403).
- Google Trends "back to 2004" and its weekly / monthly rule; eBay Terapeak details: from memory.
- The `holidays` package licence and the OPM date table: seen through a shortened view.

## Sources

All read or attempted on 2026-12-03.

TCGplayer and TCGCSV
- https://docs.tcgplayer.com/docs/getting-started
- https://help.tcgplayer.com/hc/en-us/articles/360061115874-TCGplayer-API-Terms-Conditions (403)
- https://help.tcgplayer.com/hc/en-us/articles/213588017-TCGplayer-Market-Price (403)
- https://www.tcgplayer.com/robots.txt
- https://tcgcsv.com/ , https://tcgcsv.com/faq , https://tcgcsv.com/docs , https://tcgcsv.com/tcgplayer/categories
- Local, read-only: `D:\ClaudeProjects\YGOMath\research\prices.md`, `D:\ClaudeProjects\Yugioh_NewsBot\research\SOURCES.md`

eBay
- https://developer.ebay.com/join
- https://developer.ebay.com/api-docs/buy/static/buy-requirements.html
- https://developer.ebay.com/develop/guides-v2/marketplace-user-account-deletion
- https://developer.ebay.com/api-docs/buy/marketplace-insights/overview.html (no readable content)
- https://developer.ebay.com/api-docs/buy/marketplace-insights/resources/item_sales/methods/search (no readable content)
- https://developer.ebay.com/api-docs/buy/browse/overview.html (403)
- https://developer.ebay.com/develop/get-started/api-call-limits (403)
- https://developer.ebay.com/develop/apis/api-deprecation-status (403)
- https://developer.ebay.com/join/api-license-agreement (403)
- https://developer.ebay.com/DevZone/finding/CallRef/findCompletedItems.html (via search result)
- https://community.ebay.com/t5/Traditional-APIs-Search/Alert-Finding-API-and-Shopping-API-to-be-decommissioned-in-2025/m-p/34517184 (via search result)
- https://community.ebay.com/forum/ebay-developers-program-57950/topic/how-can-i-request-official-access-to-historical-sold-data-and-marketplace-insights-api-487119/ (via search result)

Google Trends
- https://developers.google.com/search/apis/trends
- https://developers.google.com/search/blog/2025/07/trends-api
- https://support.google.com/trends/answer/4365533
- https://support.google.com/trends/answer/4365538
- https://policies.google.com/terms
- https://trends.google.com/robots.txt
- https://github.com/GeneralMills/pytrends

Reddit (all refused; second-hand guides found by search)
- https://www.reddit.com/robots.txt , https://redditinc.com/policies/data-api-terms , https://support.reddithelp.com/hc/en-us/articles/16160319875092-Reddit-Data-API-Wiki , https://support.reddithelp.com/hc/en-us/articles/42728983564564-Responsible-Builder-Policy (refused)
- https://www.redditapis.com/blogs/how-to-get-reddit-api-key-2026 , https://prowlo.com/blog/reddit-data-api , https://data365.co/blog/reddit-api-pricing (second-hand)

YouTube
- https://developers.google.com/youtube/v3/getting-started
- https://developers.google.com/youtube/v3/determine_quota_cost
- https://developers.google.com/youtube/v3/docs/search/list
- https://developers.google.com/youtube/terms/developer-policies
- https://www.youtube.com/robots.txt

Other signals
- https://www.pricecharting.com/api-documentation , https://www.pricecharting.com/pricecharting-pro , https://www.pricecharting.com/page/terms-of-service , https://www.pricecharting.com/robots.txt
- https://help.cardmarket.com/en/cardmarket-api , https://apiv2.cardmarket.com/ws/documentation , https://www.cardmarket.com/en/YuGiOh/Data (403)
- https://dev.twitch.tv/docs/api/reference/streams , https://dev.twitch.tv/docs/api/guide/ , https://dev.twitch.tv/docs/api/get-started , https://legal.twitch.com/legal/developer-agreement/ (no readable text) , https://discuss.dev.twitch.com/t/storage-of-data-from-twitch-api/63884 (via search result)
- https://www.yugioh-card.com/en/events/ , https://legal.konami.com/kdeus/btob/terms/tou/en/
- https://ygoprodeck.com/api-guide/
- https://docs.pokemontcg.io/ , https://en.onepiece-cardgame.com/products/

Calendar
- https://pypi.org/project/holidays/
- https://www.opm.gov/policy-data-oversight/pay-leave/federal-holidays/
- https://www.irs.gov/refunds , https://www.irs.gov/refunds/about-refunds
- https://www.ssa.gov/pubs/EN-05-10031-2027.pdf (403; rule from https://www.kiplinger.com/retirement/social-security/social-security-payment-schedule-2027, second-hand)
- https://www.fns.usda.gov/snap/monthly-issuance-schedule (403)
