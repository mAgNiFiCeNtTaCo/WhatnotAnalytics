# Review R2: security and privacy

Reviewer R2, 2026-12-03. I changed no project file except this one. All proofs ran against a throwaway server
(temp `WNA_DATA` folder, ports 5596 PC / 5597 phone on 127.0.0.1 standing in for Tailscale), with a made-up
token and made-up buyer. No real token, no live data, no call to Whatnot or TCGCSV. Proof scripts:
`probe_server.py` and `probe2.py` in my session scratchpad (not in the project).

Result: **1 high, 1 medium, 3 low.** The web-facing parts (Host/Origin checks, token handling, phone PIN, CSV
formula guard, CSP) held up to everything I tried. The project's own tests pass as they stand:
`python -m unittest discover -s tests` -> `Ran 341 tests in 52.674s OK`.

## Findings

### HIGH 1. Imported files are kept whole, so buyer names and addresses ARE stored (hard rule broken)
- Where: `wna/importers/whatnot_csv.py` lines 725-729 (`raw_path ... tmp.write_bytes(bytes(data))`), same idea in
  `wna/importers/trends_csv.py` 302-305 (harmless there).
- What goes wrong: the importer reads only safe columns into the database, but then saves an exact copy of the
  uploaded file as `data\raw\imports\<sha256>.csv`. The Weekly Orders Report has a `Buyer Name` column; a Show
  Report can hold buyer usernames and shipping addresses. All of it stays on disk for good. CLAUDE.md says "No
  buyer names stored"; CONTRACT.md section 0 says never store names, usernames or addresses. (CONTRACT section 2
  also asks for the raw copy, so the contract contradicts itself; the privacy rule should win.)
- Proof 1 (`probe_server.py`): uploaded and committed a weekly file with `Buyer Name = Jane Realbuyer` through
  `/api/import/preview` + `/api/import/commit`. Then searched every file in the data folder:
  `raw\imports\a02f890b...cbd2.csv  1383 bytes  HOLDS THE BUYER NAME`. `analytics.db`: clean.
- Proof 2 (`probe2.py showreport`): a show report with buyer, username, shipping address, postal code:
  `raw\imports\f0a94323...e9bb.csv ['Jane Realbuyer', 'janer99', '12 Elm St', '78701']`. Database: clean.
- Fix idea: do not keep the raw file (the sha256 in `imports` is enough to spot a repeat), or keep a copy with
  only the columns the importer reads. TEST_RESULTS.md says "no buyer name anywhere in the database", which is
  true, but nobody searched the raw folder.
- Exposure in practice is small (same Windows user's folder, never served by the app, not in any export), but it
  is exactly what the rule forbids, and backups or a copied data folder would carry it.

### MEDIUM 2. A 20 MB import file can use about 3 GB of memory and freeze the app for a minute
- Where: `wna/importers/whatnot_csv.py` `read_table` (lines 61-75): the whole file becomes Python lists, and it
  is parsed three times per preview (`server.post_import_preview` calls `detect`, then `preview` calls `detect`
  again, then `_make_plan`), plus one database lookup per row.
- Example input: the weekly header line followed by 10 million lines of `x` (20.0 MB, inside the size cap).
- Proof (`probe2.py bigimport 20`):
  `detect -> whatnot_weekly in 10.9 s, peak MB 3139` / `preview -> rows_total 10485721 rows_bad 10485721 in 43.9 s`.
- Only the owner at the PC can upload (the phone is refused, other sites are refused: proven below), so this is
  a self-inflicted freeze, not an attack. But it would hit a live stream on the same PC. Fix idea: cap rows
  (for example 200,000) and line count before parsing, and parse once.

### LOW 3. TCGCSV archives are extracted with no size limit
- Where: `wna/collect/tcgcsv.py` `read_archive` (lines 513-550): download is capped at 60 MB, the unpacked size
  is not, and each price file is then read whole into memory.
- Proof (`probe2.py bomb 300`): a 45 KB archive holding one `2026-11-25/2/1/prices` file:
  `written to disk: 300 MB, peak MB after: 651` (from 252). A 60 MB archive could unpack to hundreds of GB.
- Needs tcgcsv.com itself (HTTPS only, host pinned) to send a bad file, so unlikely. Fix idea: check the
  archive's listed unpacked sizes before `extract` and refuse entries over a few MB.

### LOW 4. The PIN lock slows guessing but never gets stricter, and any Tailscale device can keep the phone locked out
- Where: `wna/phone.py` `Phone.login` (lines 110-128).
- The lock itself holds. Proof (`probe_server.py` part 7): wrong PIN x4 -> 401, 5th -> 429, right PIN while
  locked -> 429, `842 more tries with the right PIN during 3 s of lock, 0 let in`.
- But it resets to 5 fresh tries every 5 minutes for ever: 1,440 guesses a day against 1,000,000 PINs, so a
  device on the tailnet that keeps trying has an even chance in about 347 days, and nothing tells the owner
  (the "locked" badge only shows while locked). The same device can also keep the login locked so the owner's
  phone can't get in (already logged-in phones keep working). Only matters if someone else's device is on the
  tailnet. Fix idea: double the lock time after each lock, and show "N wrong PIN tries since ..." in Settings.

### LOW 5. `phone_firewall.py --check` can run a planted `powershell.exe` from the current folder
- Where: `tools/phone_firewall.py` line 34 (`subprocess.run(["powershell", ...])`, bare name). `install.py`
  deliberately uses the full System32 path "so a same-named file in the current folder is never run"; this
  tool does not. It is also copied into the installed app.
- Proof (`plant_test.py`): in a temp folder holding a harmless program renamed `powershell.exe` (a copy of
  `whoami.exe`), the same call asking for `Write-Output REAL-POWERSHELL` printed nothing: the planted file ran
  instead. After removing it: `stdout: REAL-POWERSHELL`. This is with Windows' normal settings; in my own shell
  the variable `NoDefaultCurrentDirectoryInExePath` happens to be set, and with it the real one ran both times.
- Matters only when the tool is run from a folder someone else can write to. The project folder is such a folder
  (next item). Fix: build the path the way `install.py` `powershell()` does.

## Maybe (not proven)
- The project folder `D:\ClaudeProjects\WhatnotAnalytics` is writable by every signed-in account
  (`icacls`: `Authenticated Users:(I)(M)`). The installed copy and the scheduled task are safe from this (see
  below), but `python tools\install.py` itself, and any run straight from the project folder, executes code
  another account on this PC could have changed. Only matters if the PC has other accounts.
- Any program or other Windows account on this PC can call `127.0.0.1:5590` with the right headers (there is no
  password on the PC page): read the PIN, replace or remove the token, stop the app. Normal for a local app.
- Each waiting connection takes a thread for up to 30 s, with no cap; a tailnet device could open thousands on
  the phone port before logging in. Not tested.
- Python's own crash output from a background thread goes to `logs\server.log` without the token scrubber. I
  found no path that puts the token in an exception text.
- If Windows asks "allow pythonw through the firewall?" and the owner clicks Allow, that rule is broader than
  the one `phone_firewall.py` prints. The listener is still bound to the Tailscale address only.

## Checked and found fine (with proof)
- **Token never leaks.** Saved a made-up token, then searched all 77 answers (bodies and headers: pages, JSON,
  all 9 CSV exports, PC and phone) and the log: `token in any answer or header: False`, `token in server log
  lines: False`. A wrong-shaped paste and broken JSON holding the token are not echoed. On disk only
  `whatnot-token.txt` holds it (`analytics.db`: no). Collector error paths (`probe2.py collect`): a fake Whatnot
  that repeats the token in its error body and in `required_scopes`, and a crash whose text holds the token:
  `collect.log token inside: False`, `analytics.db token inside: False`, runs table shows fixed messages only.
  Code read: only `wna/collect/whatnot.py` touches the file; sent only to `api.whatnot.com` over https, host
  checked twice, redirects refused.
- **Installed copy holds no secrets**: `install.py --dry-run` copies 42 files (`wna`, `web`, `launch.pyw`,
  `tools/phone_firewall.py`, README); data folder untouched; refuses a destination inside the data folder.
- **Other web sites cannot read or change anything** (DNS rebinding, CSRF): wrong Host (3 kinds) -> 403; POST
  with a foreign Origin, no Origin, `null` Origin, or no `X-WNA` -> 403; OPTIONS -> 405; no
  `Access-Control-*` header anywhere; `Cross-Origin-Resource-Policy: same-origin`, `nosniff`, `X-Frame-Options:
  DENY`. `GET /api/settings` (the PIN) without `X-WNA` -> 403. No GET changes data.
- **Other devices on the home Wi-Fi**: PC page binds 127.0.0.1 only, with an exclusive bind.
- **Phone listener is Tailscale only**: the address comes only from `C:\Program Files\Tailscale\tailscale.exe ip
  -4` and must be in 100.64.0.0/10 (`is_tailscale` table checked); `--phone-host 192.168.1.10` and `0.0.0.0` ->
  "must be a Tailscale address". The firewall command printed is port 5591, 100.64.0.0/10, Tailscale adapter.
- **Phone limits**: before login only the PIN page, `login.js`, `style.css`, icon are served (`/app.js` -> 404,
  every `/api/` -> 401). Logged in: 7 spellings of `/api/settings` -> 404, no PIN in `/api/status`; token set
  and remove, settings, New PIN, collect, quit, events, import preview and commit, delete note -> all 403; add
  note -> 200. New PIN on the PC logs the phone out (old cookie -> 401). Cookie: `HttpOnly; SameSite=Strict`.
- **Uploads stay inside the data folder**: file name `..%2F..%2F..%2Fevil%5C..%5Cweekly.csv` became `weekly.csv`
  and the copy is named by its sha256. Size caps: 21 MB announced -> 413 before reading; 17 KB JSON -> 413;
  chunked body -> 400. Static files: 6 path tricks (`..`, `%2f`, `con.html`, `%00`) -> 404.
- **CSV formula injection**: imported titles and notes starting with `=`, `+`, `@`, `-2+3+cmd...`, tab; all 9
  exports scanned cell by cell: `runnable=[]` everywhere (10 cells got the leading apostrophe).
- **Buyer data in the database and exports**: none. Only a salted hash (`buyer_key`) and `Buyer State`; neither
  is in any export or JSON answer. Fuzzy show-report matching skips any column with "buyer" in its name.
  (The salt sits in the same database, as the contract allows.)
- **Installer and scheduled task**: the task runs `pythonw -m wna.run` from
  `%LOCALAPPDATA%\Programs\WhatnotAnalytics`; that folder and the Python folder are writable only by the owner,
  SYSTEM and Administrators (`icacls`). Least privilege, no admin. Windows tools called by full System32 path.
- **Archive paths** (`probe2.py traversal`): an archive with `../escaped.txt`, `.../../../escaped2/prices` and
  `prices/../../../../escaped3` entries: only `work\x\2026-11-25\2\1\prices` was written.
- **Page**: no `innerHTML`, `eval` or outside address in `web/` (only the SVG namespace); everything is built
  with text nodes. CSP sent on pages: `default-src 'self'; script-src 'self'; style-src 'self'; font-src
  'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'`. Token box is a password field,
  autocomplete off.
