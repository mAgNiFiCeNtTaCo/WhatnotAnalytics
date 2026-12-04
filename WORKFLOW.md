# WhatnotAnalytics: who did what

Transcripts live in `~/.claude/projects/D--ClaudeProjects-WhatnotAnalytics/<id>*.jsonl` (the session id prefix
is in each row). The picture is `WORKFLOW.html`, drawn from `workflow.json`.

## 2026-12-03: First build (research, plan, build, review, fix)

### At a glance
16 Claude sessions, all on the nodeterm canvas, all `claude-fable-5-2` except the orchestrator (Opus 5.5).

```
orchestrator 2f112162
  -> research A, B, C, D (parallel) -> DATA_SOURCES.md -> PLAN.md (owner OK) -> CONTRACT.md + foundation
  -> builders S1, S2, S3, S4 (parallel) -> S5 integration
  -> review panel R1 maths, R2 security, R3 collection (parallel)
  -> fixers F1 (R2 + R3), F2 (R1) (parallel) -> orchestrator: slop check, install, backfill
```

### Timeline (Central time)
| Time | What happened |
|---|---|
| 18:40 | Owner asks for the analytics viewer with Nodeterm orchestration (no worktrees). |
| 18:42-19:45 | Research stations A-D. spawn-team refused (project off-screen); opened one by one with open-agent. |
| ~19:00-19:30 | Plan shown; owner picks PC + phone, new token, daily run + backfill, hand notes. |
| 19:34-20:25 | Builders S1-S4, then S5 (armed with --after; needed a manual `run`). 341 tests, e2e 186/186. |
| 20:23 | Review panel opened (verify verb refused off-screen, so own reviewer stations). |
| ~20:40-22:40 | Usage limit: reviewers paused. R1 and R3 showed LAST TURN ERRORED but finished after the reset. |
| 22:42-23:14 | F1 and F2 fix every finding; 462 tests, e2e 186/186. |
| 23:14-23:40 | Orchestrator: guide fixes, slop check, install (task daily 15:30), backfill (97 weeks, then 429), classify fix (463 tests). |

### Every session
| Stage | Session | Role (node) | Time | Files | What it did / found | Outcome |
|---|---|---|---|---|---|---|
| Lead | 2f112162 | Orchestrator | 18:40-23:40 | 12 | Briefs, plan, contract, wna/paths, timeutil, db, fetch, README, HOW_TO_USE, install, backfill, classify exception | done |
| Research | 2b5e8ade | A Whatnot official (term-mx89e108-d2e46eac) | 18:42-18:51 | 1 | Seller API v2 has own shows/orders only; no category numbers; Terms 13 forbid scraping | done |
| Research | c988f1a6 | B Third-party tools | 18:42-18:51 | 1 | Every tool with category numbers scrapes Whatnot; none allowed | done |
| Research | ce0cf54d | C Signals + calendar | 18:42-18:51 | 1 | TCGCSV daily + archives since 2024-02-08, Trends by hand, Konami not automatable | done |
| Research | a03caf08 | D Local projects | 18:42-19:45 | 1 | No show list on the PC: 0-sale streams need the API | done |
| Build | dbbfc1d6 | S1 Whatnot (term-mx8af7sd-d4c73896) | 19:34-19:54 | 15 | Seller API collector, Whatnot CSV importers | done |
| Build | 0d2fa0da | S2 Prices + calendar (term-mx8afap9-b590c25f) | 19:34-20:00 | 13 | TCGCSV daily/backfill, NewsBot read-only, calendar rules, Trends importer | done |
| Build | d49d404d | S3 Analysis (term-mx8afdmg-037a2c1f) | 19:34-20:07 | 20 | Verdict, me, best times, products, forecast, exports | done |
| Build | 051f5620 | S4 App (term-mx8afgjr-55da38cc) | 19:34-20:55 | 16 | Server, pages, charts, phone page + PIN, installer | done |
| Build | 9c9e0c54 | S5 Integration (term-mx8afnwu-e5678ad6) | 20:04-20:25 | 13 | Wiring, 341 tests, e2e 186/186, screenshots | done |
| Review | d7c46b56 | R1 Maths (term-mx8d08pe-84f1c17f) | 20:23-22:45 | 1 | 1 high: own impressions decided the category verdict; 7 medium, 8 low | done |
| Review | a6945766 | R2 Security (term-mx8d0bnt-8dd33235) | 20:23-22:45 | 1 | 1 high: raw import copies kept buyer names; 1 medium, 3 low | done |
| Review | 2fb8da35 | R3 Collection (term-mx8d0elq-8df68007) | 20:23-22:45 | 1 | 1 high: orders lost after an interrupted catch-up; 5 medium, 8 low | done |
| Review | a4491d73 | R1b Maths retry | 22:42-22:43 | 0 | Opened by mistake (R1 had finished); closed | superseded |
| Fix | 7c760dde | F1 Security + collection (term-mx8hz0hm-3da0826c) | 22:42-23:14 | 24 | All R2/R3 findings incl. late R3 L7/L8, tests for each | done |
| Fix | b2b61eb6 | F2 Analysis (term-mx8i0wjc-5f1691c5) | 22:43-23:12 | 8 | All R1 findings; 18 old tests changed on purpose | done |

### What went wrong, and the lesson
- spawn-team and verify refused because the project was not on screen: open-agent per station with
  `--run-now`, then rename and group. An `--after` station showed LAUNCH FAILED and needed `run --node`.
- Agent messaging (`send`) is switched off for this project, so an errored station can't be nudged.
- R1 showed LAST TURN ERRORED (usage limit) but finished later; a replacement was opened and closed at once.
  Check the station's output file before opening a replacement.
- R2 and R3 added findings after the fix briefs were written; F1 read the files and fixed them anyway.
- F1's accessory fix (R3 L8) refiled 5 real sealed products as accessories ("Battle Deck Case", "Field Center
  Card Box"); found by checking the classifier against the live database, fixed with an exception list.
