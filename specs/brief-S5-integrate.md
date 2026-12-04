STATION S5: Integration and test pass (starts when stations S1 to S4 have finished).
Your brief file: D:\ClaudeProjects\WhatnotAnalytics\specs\brief-S5-integrate.md
First read D:\ClaudeProjects\WhatnotAnalytics\specs\_build_common.md and follow it, except the file-ownership rule: you may edit any file in this project to make the parts fit together, and you must list every change you made to another station's file in your report.

1. Read specs\REPORT-S1.md to REPORT-S4.md and their Contract questions. Read CONTRACT.md.
2. Run the whole suite: python -m unittest discover -s tests. Fix what breaks between stations (wrong function names, JSON shapes that differ from CONTRACT.md section 3, imports, the importer registry calling trends_csv, run.py calling whatnot.sync, the server calling the analysis functions). Prefer fixing the code to match CONTRACT.md over changing the contract.
3. Write tests\e2e_check.py: builds a temp data folder from tests\fakedata.py (normal, slow, busy and empty cases), starts the real server on port 5595 with --data and --no-phone, calls every endpoint in CONTRACT.md section 4, does an import preview and commit of a Whatnot weekly fixture and a Google Trends fixture (and the same file again: all duplicates), adds and deletes a note, checks each answer has the contract envelope, checks no response contains the test token or a buyer name, then stops the server. It must say PASS or FAIL per step and exit non-zero on any FAIL.
4. Run the collectors once against saved fixture replies through wna.run with a fake fetcher (no network) to prove run.py, the lock and the runs table work together.
5. Headless Microsoft Edge screenshots of every tab at desktop width (1366) and phone width (390) on the normal fake data and on the empty database; look at each one yourself; fix layout bugs; save them in specs\shots\.
6. Write TEST_RESULTS.md in the project folder: date, commands, counts per test file, the e2e steps, what was fixed, anything still failing with the reason.

Report file: specs\REPORT-S5.md.
