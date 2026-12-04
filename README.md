# Whatnot Analytics

A tool on your own PC that helps answer one question: **is Yu-Gi-Oh on Whatnot slow right now, or is it my
streams?**

It reads your own Whatnot shows and orders, TCGplayer prices for Yu-Gi-Oh, Pokemon and One Piece, the release,
banlist and holiday calendar, the Google Trends files you download, and the quick notes you type. Then it puts
your streams next to the market. How to read each screen is in [HOW_TO_USE.md](HOW_TO_USE.md). Where each number
comes from, and what can't be known, is in [DATA_SOURCES.md](DATA_SOURCES.md).

Everything stays on this PC. Nothing is sent anywhere except the requests the app makes to Whatnot (your own
account, with your token) and to tcgcsv.com (public prices).

## What you need

- Windows 11 with Python 3.14 (python.org). No other Python packages, except:
- The `py7zr` add-on, which opens TCGplayer's history files: `python -m pip install py7zr`.
- For the phone page: Tailscale on the PC and on your phone.

## Install

From this folder, in PowerShell:

```
python tools\install.py
```

That does three things:

1. Copies the app to `%LOCALAPPDATA%\Programs\WhatnotAnalytics`.
2. Adds **Whatnot Analytics** and **Stop Whatnot Analytics** to the Desktop and the Start menu.
3. Adds a Windows scheduled task, **Whatnot Analytics**, that collects new data once a day at 3:30 PM. If the PC
   was off at 3:30, it runs when the PC is next on. It runs at low priority and usually takes about a minute.
   While the old price history is still downloading, each run spends up to 30 more minutes on it.

Check what's installed: `python tools\install.py --check`. Remove it all (your data stays):
`python tools\install.py --uninstall`.

Your data lives in `%LOCALAPPDATA%\WhatnotAnalytics\data`: the database `analytics.db`, price downloads still
being read, Google Trends files you imported, `collect.log`, your Whatnot token and the phone PIN. Don't share that folder.

## First run

1. Double-click **Whatnot Analytics** on the Desktop. The page opens at http://127.0.0.1:5590.
2. **Settings > Whatnot token**: make a token in Whatnot (the steps are on that page) with only read:shows,
   read:reports and read:orders ticked, paste it in, and press Save. Make a new token just for this app, even if
   another tool (a stream overlay) already has one.
3. **Settings > Collect and continue the price history**: pulls in everything Whatnot still has about your past
   shows, today's prices, and starts loading weekly prices back to February 2024 (about 150 files, a few MB
   each, deleted once read). The daily task carries on with it if you close the app.
4. Optional, once a month: download a Google Trends CSV and drop it on the **Import** tab (steps in
   HOW_TO_USE.md).

## Phone

The phone page only works over Tailscale and needs a 6-digit PIN (shown on Settings). Windows Firewall has to
let the phone in once. Print the one command with:

```
python tools\phone_firewall.py
```

and run what it prints in an administrator PowerShell. Then open the address shown on Settings on your phone.
The phone can read every page and add notes. It can't change settings or import files.

## Run it by hand

| What | Command |
|---|---|
| Start the page | `python -m wna.server --open` (or the Desktop shortcut) |
| Collect once now | `python -m wna.run` |
| Collect and continue the price history | `python -m wna.run --backfill` |
| Collect only some sources | `python -m wna.run --only calendar,newsbot,tcgcsv,whatnot` |

Ports: 5590 (the page on this PC), 5591 (phone, Tailscale only). Tests use 5592-5599.

## Update

After the code in this folder changes, run `python tools\install.py` again. It replaces the installed copy and
keeps your data. Then close the app (Stop Whatnot Analytics) and open it again.

## Tests

```
python -m unittest discover -s tests
python tests\e2e_check.py
```

The first runs every unit test (no internet needed). The second starts the real server on a test port with
made-up data and checks every page and button. Results from the last full run are in
[TEST_RESULTS.md](TEST_RESULTS.md).

## License

MIT, see [LICENSE](LICENSE). Not made by or affiliated with Whatnot, TCGplayer, TCGCSV, Google or Konami.

## Folder map

| Path | What |
|---|---|
| `wna/collect/` | Collectors: Whatnot Seller API, TCGCSV prices, Yugioh_NewsBot calendar (read only), calendar rules |
| `wna/importers/` | Whatnot CSV files and Google Trends CSV files, with preview and duplicate skipping |
| `wna/analysis/` | The verdict, me vs the category, best times, products, forecast |
| `wna/server.py`, `wna/phone.py`, `web/` | The page on this PC and the phone page |
| `wna/run.py` | The daily collection |
| `tools/` | Installer, phone firewall command, icon |
| `research/`, `DATA_SOURCES.md`, `PLAN.md`, `CONTRACT.md` | Why it's built this way |
