# Station S4 report: the app (web server, phone page, pages, notes, installer)

Written 2026-12-03. Everything in CONTRACT.md section 4 is built and tested. Nothing was installed, no
scheduled task or shortcut was made, the live data folder was never touched, and no outside site was contacted.

## What was built

| File | What it is |
|---|---|
| `wna/server.py` | The PC page on `127.0.0.1:5590` and every JSON endpoint. `python -m wna.server [--port] [--data DIR] [--no-phone] [--open]` (plus `--no-background` for test copies). |
| `wna/phone.py` | The phone listener: Tailscale address only (port 5591), 6-digit PIN in `paths.phone_path()`, 30-day cookie, 5 wrong tries = 5 minute lock, read-only except posting notes. |
| `wna/notes.py` | `add_note`, `list_notes`, `delete_note` with value checks (0-100000, NULL = didn't count). |
| `web/index.html`, `app.js`, `charts.js`, `style.css` | The one-page app, 10 tabs. `login.html` + `login.js` are the phone's PIN page. `wna.ico`, `wna-stop.ico` drawn by `tools/make_icon.py`. |
| `launch.pyw` | Starts the server hidden, opens the browser, single instance; `--stop`, `--restart`, `--quiet`. |
| `tools/install.py` | Copy to `%LOCALAPPDATA%\Programs\WhatnotAnalytics`, shortcuts, the daily 15:30 task; `--check`, `--uninstall` (keeps data), `--no-task`, `--no-shortcuts`, `--dry-run`, `--dest`. |
| `tools/phone_firewall.py` | Prints the one admin command (100.64.0.0/10, port 5591, Tailscale adapter). Runs nothing as admin. `--check` only reads. |
| `tools/make_icon.py` | Draws the two `.ico` files in plain Python. |
| `tests/test_server.py`, `tests/test_notes.py` | 62 tests. `tests/fixtures/app/` holds the sample answers (and `make_fixtures.py`, which wrote them). |

### Server
- Each URL maps to the function CONTRACT.md section 3 names. Those modules are loaded per request. A part that is
  missing, half written, raises, or answers with the wrong type gives a 503 with a plain-words message for that
  one request; the server keeps running (tested for all four cases).
- Endpoints: GET `/api/overview`, `/api/category?weeks=`, `/api/me?weeks=`, `/api/besttimes`, `/api/products`,
  `/api/future?days=`, `/api/live`, `/api/export/<name>.csv`, `/api/status`, `/api/notes`, `/api/collect`;
  POST `/api/notes`, `/api/events`, `/api/import/preview`, `/api/import/commit`, `/api/settings/token`,
  `/api/settings`, `/api/collect`; DELETE `/api/notes/<id>`, `/api/events/<id>`, `/api/settings/token`.
- Security (pattern copied from NewsBot's server): Host check on every request; POST/DELETE need `X-WNA: 1` AND
  our own Origin (a missing Origin is refused too, which is stricter than NewsBot); strict CSP with no inline
  script or style; nosniff, no framing; 16 KB cap on JSON, 20 MB on import files (refused before the body is
  read); exclusive port bind; 30 s socket timeout.
- The token: the server never opens the token file (only calls `wna.collect.whatnot`). As a second guard,
  anything shaped like a Whatnot token is blanked out of every JSON answer, CSV export and log line. A failed
  save never repeats the collector's error text.
- CSV exports carry a UTF-8 mark for Excel, and text cells that a spreadsheet would run as a formula get a
  leading apostrophe.
- Runs `LivePoller` while it runs, and the safety net: when nothing was collected for 30 hours it calls
  `collect_all` in a background thread at below-normal thread priority (checked every 15 minutes, first look
  60 s after start, at most one try every 6 hours).

### Pages
- Overview opens with the headline sentence, big, then four tiles (category, how sure, your streams, me or the
  category), your numbers against your usual (median and average), and the table of signals behind the estimate.
- Charts are inline SVG drawn by `charts.js`: line charts whose line breaks where a value is missing, a shaded
  range band and dashed line for estimates, a 7 x 24 heat map (turned on its side at phone width), ranked bars.
  Every chart card has a title, a plain caption, "Source: ... - updated <local time>", a "Stale since" warning
  when the source is stale, an Estimate badge where estimated, "Show as a table" and "Export CSV". Hovering (or
  arrow keys) shows one tooltip with every line's value.
- Colours: the dataviz skill's reference palette. One fixed colour per card game (Yu-Gi-Oh blue, Pokemon orange,
  One Piece aqua, sports yellow, Whatnot pink). The skill's checker passed for light and dark; light mode has a
  contrast warning for four of the colours, which the skill answers with a legend plus a table view (both there).
- No outside fonts or scripts. Light and dark follow the system setting. Times use the app's time zone setting.
- Everything is built with DOM nodes and `textContent`, never as HTML text, so a show title or file content can
  not run as code.

## Tests

Command: `python -m unittest discover -s tests`

- My files: `python -m unittest tests.test_notes tests.test_server` -> **62 tests, all pass** (about 11 s).
  Ports 5592 (PC) and 5593 (phone, on 127.0.0.1 in place of Tailscale), temp data folder, no network.
- Whole project at the time of writing: **338 tests, 337 pass**. The one failure was not mine:
  `test_analysis_besttimes.Heatmap.test_a_long_show_counts_for_every_hour` (cells (6, hour) had 0 shows where 1
  was expected). Run alone a few minutes later, `tests.test_analysis_besttimes` passed (14 of 14). So it is
  either a file S3 was still editing or a test that depends on the time of day; S3 or S5 should look. I did not
  edit it.

What my tests cover:
- Every endpoint, with stand-ins for the other stations' modules that answer from `tests/fixtures/app/`, so the
  server is tested on its own. One more class runs the real modules on an empty database and checks every page
  answers with JSON (200 or a plain 503).
- Security: bad Host (5 kinds), bad / missing / "null" Origin, missing `X-WNA`, PUT/PATCH/OPTIONS, oversized
  JSON, oversized file refused before reading, broken JSON, path tricks, the GET that holds the PIN.
- Token: never in any answer, header or log after it is set; a bad token gets a plain message; a save that
  raises with the token in its error does not leak it; token-shaped text in another part's answer is blanked.
- Phone: PIN page until logged in, wrong PIN, lock on the 5th wrong try (right PIN refused while locked), New PIN
  on the PC unlocks and logs every phone out, cookie flags, phone can read all pages and post notes, and is
  refused (403) for settings, new PIN, token set and clear, collect, import preview and commit, events, deleting
  notes, quit.
- Import: preview writes nothing, commit once, same file again = all duplicates, expired and unknown preview
  ids, unrecognised and empty files, file-name cleaning, at most 3 previews kept.
- Notes: add / list / delete, 16 kinds of bad values over the API and 20 in the unit tests, NULL stays NULL, 0
  stays 0, local time across the daylight-saving change.
- Settings, owner events, Collect now (one at a time, results listed), price-history progress.

Installer: `python tools\install.py --dry-run` (also with `--uninstall`, `--no-task --no-shortcuts`, and two
refused `--dest` values). Checked afterwards: no installed copy, no scheduled task. `tools\phone_firewall.py`
printed its command and changed nothing.

Screenshots (headless Edge, looked at by me), in `specs/shots/` (gitignored):
- 27 pictures with the sample data: all 10 tabs at 1280 px and at a true 390 px phone viewport, dark mode,
  a hover tooltip, a table view, the phone PIN page.
- 14 pictures in `specs/shots/real-slow/` with S3's real analysis code on `tests/fakedata.py`
  (`build(category="slow", me="below")`).
- For each picture the script also checked: no JavaScript errors, no sideways overflow, no error box.
  It found two things, both fixed: the Settings tab overflowed at phone width (a long folder path), and the
  icon file was missing.
- Note: `msedge --headless --screenshot --window-size=390,...` does not give a 390 px page (Edge keeps a wider
  minimum window and crops the picture), so the final pictures were taken through Edge's DevTools port with
  device emulation. The scripts are in the session scratchpad, not in the project.

## Not done / to know

- **Not run for real**: `tools/install.py` without `--dry-run`, `launch.pyw`, the firewall command, the phone
  page on a real Tailscale address, and anything against the real Whatnot API. The orchestrator runs the install.
- **`/slop-check` not run** on the page text. D:\ClaudeProjects\CLAUDE.md asks for it before user-facing text
  ships; S5 or the orchestrator should run `/slop-check WhatnotAnalytics diff` before release.
- The Live tab was only seen with sample data and with "no token". The real `LivePoller` was never started here
  (tests and demos use `background=False`).
- The phone cannot delete notes (the contract says GET everything and POST notes only). The Delete button is
  hidden there.
- On a phone, wide tables scroll sideways inside their card; the "Every stream" table has 12 columns.
- README.md does not exist yet; `tools/install.py` copies it when it does.

## Additions beyond the contract (all additive)

- `GET /api/settings` (PC only, needs `X-WNA: 1`): time zone, the zone list, baseline weeks, phone address and
  PIN, token status, data folder. The Settings tab needs somewhere to read the PIN.
- `POST /api/settings` also takes `{"new_pin": true}`.
- `POST /api/collect` also takes `{"stop": true}` to stop a long price-history download.
- `POST /api/quit` (PC only) for `launch.pyw --stop`.
- `/api/status` also carries `client` (pc / phone), `timezone`, `baseline_weeks`, `collect`, `last_collection`.
- `add_note` records a run for the `notes` source so pages can say when the notes were last added to.
- `tools/install.py`: `--dry-run`, `--no-shortcuts`, `--dest`. It refuses a destination inside the project
  folder or one that is, holds, or sits inside the data folder.
- Shared foundation files: **not changed**.

## Contract questions

1. Section 3 says a non-ok result carries `message`; S3's answers also add fields the contract does not list
   (`category.market_note`, `category.other_games`, `me.metrics.impressions.unit`, `usual.outliers_left_out`,
   `calendar_effects[].label` and `.learned`, forecast points' `events`). The page uses `market_note`, `unit`,
   `outliers_left_out`, `label` and `learned` when present and works without them. Should the contract list them?
2. S3's units are `percent`, `index`, `index 0-100`, `count`, `impressions per hour`. The page formats
   `percent`/`pct` with a % sign and `cents` as money; everything else is a plain number. A fixed list in the
   contract would stop this drifting.
3. S3's headline is five sentences long. The contract asks for "one plain sentence". The page shows it in a
   smaller size when it is over 220 letters; a short first sentence plus a detail field would read better.
4. Price-history progress: the contract only says progress lives in `meta`. I use S2's
   `tcgcsv.backfill_status(conn)` (total / remaining / missing / bad / complete) when it is there and fall back
   to reading `tcgcsv_archive.done_days`. Worth naming that function in the contract.
5. "Every changing request needs ... a same-origin Origin": I refuse a missing Origin as well. `launch.pyw`
   sends one. Any other script that posts to the server must do the same.
6. The safety net also runs when no collection has ever run (a brand-new install with the app open), not only
   after 30 hours. Say if a first run should wait for the owner to press Collect now instead.
