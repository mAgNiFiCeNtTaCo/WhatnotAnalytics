STATION S3: The analysis (verdict, me vs category, best times, products, forecast, live, export).
Your brief file: D:\ClaudeProjects\WhatnotAnalytics\specs\brief-S3-analysis.md
First read D:\ClaudeProjects\WhatnotAnalytics\specs\_build_common.md and follow it.

You own (CONTRACT.md section 1, row S3): everything in wna\analysis\, tests\test_analysis_*.py and tests\fakedata.py.

Build exactly what CONTRACT.md section 3 says, with the rules listed there and in PLAN.md section 4 and 5: modules verdict, category, me, besttimes, products, forecast, future, live, export, plus a stats helper module (median, mean, MAD, modified z-score, percentiles, shrinkage). You only READ the database (tables in wna\schema.sql). Every top-level result uses the envelope in CONTRACT.md section 3 (status, need_days, message, estimate, sources with last_updated and stale_since from db.source_status, generated_at). The headline sentence on the overview should read like the example in PLAN.md and the owner's request: for example This week Yu-Gi-Oh on Whatnot looks NORMAL (estimate, medium confidence)... Your last 3 streams were below your usual... Best time this week... Next demand bump: <set> releases on <date>. Plain words, real numbers, never invented ones.

tests\fakedata.py: functions that build hand-made databases in a temp folder for the other stations too: slow, normal and busy categories (prices, trends, notes, impressions), the owner's streams below / at / above their usual, zero-sale streams, gaps (weeks with no data, PC off), outliers (one huge sale, a release day), DST weeks, too little data, and an empty database. Seed a fixed random generator so results repeat.

Tests (the most important part of this station): the verdict with hand-made slow, normal and busy data must say slower / normal / busier; too little data must say not enough data with a sensible need_days; gaps must not count as zeros and must not drag medians; a 0-sale stream must count as 0; an outlier must be flagged and left out of the usual; who-is-it answers for all four combinations; best-times shrinkage (one lucky show must not top the map); forecast ranges contain the mid and widen when calendar examples are missing; export never contains buyer data. Write the expected numbers by hand in comments, like YGOMath tests\test_calc.py (read only) does.

The Whatnot and market collectors are written by S1 and S2 at the same time; you do not need them: build your test databases directly with SQL against wna\schema.sql.

Report file: specs\REPORT-S3.md.
