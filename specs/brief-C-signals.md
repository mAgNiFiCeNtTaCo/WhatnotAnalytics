STATION C: Wider Yu-Gi-Oh demand signals and the event calendar.
Your brief file: D:\ClaudeProjects\WhatnotAnalytics\specs\brief-C-signals.md
First read D:\ClaudeProjects\WhatnotAnalytics\specs\_common.md and follow every rule in it.

Research and write D:\ClaudeProjects\WhatnotAnalytics\research\C-signals.md covering each of these, using only allowed routes:

1. TCGplayer: the official API (is it open to new developers in 2026?), TCGCSV (tcgcsv.com daily dumps of TCGplayer prices: what fields, categories for Yu-Gi-Oh, Pokemon, One Piece, sports? any sales volume or listing counts? history archives and how far back?), TCGplayer market price and any sales-volume or listing-count signal. Note that Yugioh_NewsBot and YGOMath already use TCGCSV.
2. eBay: the official APIs for sold or completed listings (Marketplace Insights API access rules, Browse API for active listings, the old Finding API findCompletedItems status), what a developer account needs, rate limits, cost, and whether item counts per category or keyword over time are a usable demand signal.
3. Google Trends: the official Google Trends API (alpha announced 2025: who can get access now?), the unofficial pytrends route and whether Google's terms allow it, history depth (weekly back to 2004?), and comparison terms (Yu-Gi-Oh vs Pokemon cards vs One Piece card game vs sports cards).
4. Reddit (r/yugioh, r/YuGiOhMarket etc.): the official Reddit API rules in 2026 (free tier, OAuth app, rate limits, data terms), what activity counts we could take (posts per day, subscribers). Note Yugioh_NewsBot found Reddit and YouTube RSS blocked by robots.txt: confirm.
5. YouTube Data API v3: quota, key needed, what activity signal is possible (new Yu-Gi-Oh videos per day, views on opening videos), cost.
6. Other possible signals worth a line each: PriceCharting, Cardmarket (Europe), Twitch category viewers (official API) for Yu-Gi-Oh, Konami official event calendar (do its terms allow automated reading? YGO_Website notes say do not scrape Konami sites), YGOPRODeck sets endpoint (release dates).
7. Calendar inputs: US federal holidays and shopping days (Black Friday, Christmas, tax refund season), common paydays (Fridays, 1st and 15th, Social Security dates), set releases, banlists, regionals and YCS events (Yugioh_NewsBot already collects sets, banlists and tournaments: just note it). Is there a free, allowed source for US holidays (Python holidays package, or hand-coded rules)?

For each: also say whether the SAME signal exists for Pokemon, One Piece and sports cards, so we can compare categories.
End with a ranked list: which signals best track people actually buying Yu-Gi-Oh, and which are weak.
