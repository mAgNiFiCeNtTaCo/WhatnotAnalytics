COMMON RULES FOR EVERY BUILD STATION (WhatnotAnalytics, 2026-12-03)

Project folder: D:\ClaudeProjects\WhatnotAnalytics. Several stations work in this SAME folder at the same time (no git worktrees). Edit only the files your station owns (CONTRACT.md section 1). Do not run git commands that change history or the index (no commit, reset, checkout, stash); the orchestrator commits.

Read, in this order, before writing code:
1. D:\ClaudeProjects\CLAUDE.md (shared rules; secrets rule).
2. D:\ClaudeProjects\WhatnotAnalytics\CLAUDE.md, PLAN.md, DATA_SOURCES.md, CONTRACT.md (the rulebook: follow it exactly).
3. The shared foundation already written: wna\paths.py, wna\timeutil.py, wna\schema.sql, wna\db.py, wna\fetch.py. Use them; change them only additively and say so in your report.
4. The research file that matters for your part in research\.

Rules:
- Python 3.14 standard library only (plus py7zr, already installed). No pip installs.
- Other projects in D:\ClaudeProjects are READ ONLY. Copy code you reuse into this project. Never open another project's secrets (Whatnot_Borders data\whatnot-token.txt, any phone.json, remote.json, webhook file, .env).
- Never call the real Whatnot API (there is no token yet, and it would be the owner's account). Never scrape whatnot.com, Konami, Reddit, YouTube or Google.
- Tests: standard library unittest, no network, saved sample replies in tests\fixtures\, temp data folder through the WNA_DATA environment variable, test ports 5592-5599 only. Cover the good path AND empty, changed-shape and failed responses. Run: python -m unittest discover -s tests (from the project folder). Other stations add tests at the same time: if a test that is not yours fails, note it in your report, do not edit it.
- Plain words in every text the owner can see. No invented numbers anywhere.
- Never start, stop or restart anything you did not start yourself. Never touch the live data folder %LOCALAPPDATA%\WhatnotAnalytics.
- Keep double quotes out of nodeterm command lines.

When done: write specs\REPORT-<your station>.md (what you built, test command and results with counts, what is not done, contract questions), then run:
sh C:\Users\<you>/AppData/Roaming/node-terminal/canvas-control/nodeterm.sh report-outcome --outcome succeeded --note <one line>
or --outcome failed --note <why> if your part does not work. Then stop.
