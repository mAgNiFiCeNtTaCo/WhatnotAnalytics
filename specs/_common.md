COMMON RULES FOR EVERY RESEARCH STATION (WhatnotAnalytics, 2026-12-03)

Project: D:\ClaudeProjects\WhatnotAnalytics (new, empty). The owner sells Yu-Gi-Oh! TCG on Whatnot live streams (box breaks, packs). Some streams get 0 sales. We will build a local analytics viewer that answers: is Yu-Gi-Oh on Whatnot slow right now, or is it my streams? Past data, live if allowed, and a look ahead (set releases, banlists, holidays, a forecast). Runs on a Windows 11 PC, Python 3.14 stdlib preferred (SQLite). The owner is not a programmer.

This is RESEARCH ONLY. Write no app code.

Rules:
- Read D:\ClaudeProjects\CLAUDE.md first. Other projects in D:\ClaudeProjects are READ ONLY: never change them.
- Never open, copy or print secrets: token, session, cookie, key, .env, password, phone.json, remote.json files. In particular never open Whatnot_Borders\data\whatnot-token.txt. Reading code that LOADS a token is fine; the token itself never.
- Do not log in anywhere, create accounts, pay for anything, or call any API that needs a key or token. Reading public documentation pages, help articles, terms of service, pricing pages and robots.txt files is fine. Do not scrape data pages; a single look at a public page to see what it shows is fine, at a polite pace.
- Never get around logins, rate limits, captchas or blocks. If a site refuses automated fetches, note it and use other sources.
- Be honest: if something does not exist or you could not confirm it, say so. Mark each claim confirmed (with URL) or unconfirmed. Give the date you checked (2026-12-03). Never invent numbers.
- Plain words for a non-programmer. Explain any jargon in one line.
- Keep double quotes out of anything you pass on a command line.

For EACH source you cover, record in a table or block:
1. What it measures, and how far back its history goes.
2. How fresh it is (real time, hourly, daily, weekly).
3. Whether its terms allow our use (personal analytics, automated collection, storing history locally). Quote or link the clause.
4. How to get it (API, export, page, file) and what it needs (account, key, approval).
5. Cost.
6. How well it tracks real buying on Whatnot Yu-Gi-Oh (good / partial / weak stand-in) and why.
7. Verdict: USE, MAYBE (needs owner OK, account or money), or NO (and why).

Write your result file in Markdown with a Sources section listing every URL. When the file is written, run:
sh C:\Users\<you>/AppData/Roaming/node-terminal/canvas-control/nodeterm.sh report-outcome --outcome succeeded --note <one line summary>
(or --outcome failed --note <why> if you could not finish). Then stop.
