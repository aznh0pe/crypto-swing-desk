# Crypto Swing Desk - Long-Term Operating Plan

How the desk runs, learns and keeps its records with no end date. Written 29 Nov 2026. This is the first document a new session should read, followed by "Mistakes and Standing Rules". The Playbook's rules for trading still hold; its sections "The nightly order", "Standing research priorities" and "The book" date from 22 Nov 2026 and are replaced by this plan (schedule, research order) and by the dashboard's Strategy lab (the live book) until the Playbook is rewritten (roadmap item 0).

## 1. What the desk is for

- Spot, long only, the user places every order on Coinbase.
- Win rate first, strong profits second. Only A+ setups are sent.
- Every A+ setup is served, every scan is emailed, and nothing learned is ever lost.
- The desk gets better every day: it grades its own alerts, researches and tests new strategies, and promotes only what passes.

## 2. The daily cycle

Every run is fixed to UTC because the daily bar closes at 00:00 UTC. Pacific times are worked out from the UTC schedule wherever they are shown (dashboard, emails), so they follow the clock changes by themselves.

| UTC | Pacific, winter | Pacific, summer | Run | What it does |
|---|---|---|---|---|
| 23:08 | 3:08 PM | 4:08 PM | Pre-close scan | A+ setups from the forming bar, to place before the close; early sell calls |
| 00:08 | 4:08 PM | 5:08 PM | Daily-close scan | Anything that only showed at the close; exit signals |
| 00:15 | 4:15 PM | 5:15 PM | Review and research | Grades every alert, checks every run, tests new ideas, promotes what passes |
| 00:32 | 4:32 PM | 5:32 PM | Desk check-in (this chat) | Reads the review, makes engine changes, works the roadmap |
| 00:40 | 4:40 PM | 5:40 PM | Recalibration | Re-tunes and re-grades the whole book on the newest data |
| 03:08, 13:08, 19:08 | 7:08 PM, 5:08 AM, 11:08 AM | 8:08 PM, 6:08 AM, 12:08 PM | Position checks | Fills, expired orders, stops and targets |
| 09:40 | 1:40 AM | 2:40 AM | Research run | Miner, backlog, own designs; no review |
| Sunday 12:20 | 4:20 AM | 5:20 AM | Weekly maintenance | Archives, database runway, lessons into principles |
| 1st of the month, 11:40 | 3:40 AM | 4:40 AM | Monthly report | Report for the month just ended, emailed |

Task ids and prompts: `ops/schedule.json` and `ops/build_prompts.py` (generated text in `ops/generated/`). After changing a prompt, regenerate and update the live task in the same sitting.

## 3. How learning is kept for years

The record grows every day. Three layers keep it usable without ever dropping anything.

**Lessons.** Every lasting conclusion goes into the lessons registry (`learning/lessons`), which is never trimmed. When 25 lessons have gathered, or at the start of a month, the maintenance run consolidates them into principles (`learning/principles`): one or two sentences each, naming the lessons they stand on. The engine refuses a consolidation that leaves any lesson out. A research run reads all principles, every lesson not yet consolidated, and the last 30 days of lessons. The full registry with its evidence is written beside it to search.

**Research.** Every idea tested gets a document. Rejected and redundant ideas are packed into a monthly archive document 14 days after their test (watch ideas after 90 days; candidates and live strategies never). An archived idea keeps its id, label, family, verdict, summary, date and rule signature, so the duplicate check and the digest still know it. A research run sees every open idea, the last 21 days one by one, and counts by family for everything older, with the full list on file.

**Performance.** Three records, each kept for good:

1. Real trades on the dashboard (monthly table, by strategy, capital over time).
2. The paper record: every A+ alert graded against what the market did, taken or not.
3. The monthly report, emailed on the 1st (`journal/<YYYY-MM>-month` and the project doc "Performance"): real trades, paper record, win odds promised against delivered, research output, the strategy book, and Bitcoin as the yardstick.

"Promised against delivered" is the number that says whether the grading can be trusted. If delivered falls well under promised for two months running, promotions stop until the cause is found.

## 4. Storage and memory: no cap on what the desk can learn

Every store has a limit somewhere. Each one below has a control that is already running and a next tier that is planned, with the measurement that triggers it. The weekly maintenance run logs the whole database every week (`learning/capacity_log`) and works out the months left at the present rate of growth, so each trigger arrives as a phone alert long before a limit.

Measured on 29 Nov 2026, two weeks in: 287 of 25,000 documents (1.1%) and 1.6 MB of 100 MB (1.6%).

| Store | How it grows | Limit | Running now | Next tier and its trigger |
|---|---|---|---|---|
| Research ideas | 10 to 16 documents a day | 1,000 documents per run export | Rejected ideas packed into one archive document a month after 14 days; runs read a digest | Paging in the review and recalibration exports if a collection reaches 800 |
| Lessons | Up to 3 a day, in one document | Size of one document | Monthly consolidation into principles; runs read principles plus recent lessons | Split the registry into parts of 200 lessons when it passes 250 KB |
| Daily journals | 3 documents a day | Database storage | Packed after 90 days into monthly archives that keep every decision, lesson and research verdict; monthly reports kept whole | None needed |
| Scans | 5 a day | Database storage | Newest 200 kept | None needed |
| Alerts and their graded record | One per A+ alert | Database documents; size of the graded record | Nothing needed yet | Fold graded alerts older than 12 months into counts when the record passes 400 KB; pack alert tickets older than 12 months when the database passes 30% |
| The whole database | Logged weekly | 25,000 documents, 100 MB | Phone alert at 50% full or under 12 months of runway | A second database as cold storage for yearly archives, filled by the maintenance run; built when the database passes 30% or the runway falls under 24 months |
| What one run can read | Fixed | The run's working memory | Digests of fixed size; exports capped; journal by month | Reviewed each quarter |
| Project documents | One journal file a month, one performance file | Project knowledge | Monthly files; the old Learning Journal is never loaded | Each January, fold journal months older than 12 into one yearly summary |
| This chat | One long conversation | Conversation memory | The plan, the standing rules and the roadmap live in the project and the repo; heartbeat alarm | Any new chat in the project can take over by reading this plan |
| GitHub repo | Prices are one replaced commit; code is small | GitHub's size guidance (about 1 GB; 36 MB now) | Nothing needed | Checked each quarter |

With these controls the database should take in roughly 1,500 to 2,500 documents and 6 to 9 MB a year, which is many years of room. That is an estimate from two weeks of data; the weekly log replaces it with measurement.

## 5. What watches the desk

| Risk | Watch | Where |
|---|---|---|
| A scan does not run | Each scheduled scan needs its own run inside its window | Nightly review, `learn.run_health` |
| A scan email does not arrive | Every email names the next one and its time | Scan prompt |
| The price feed stalls | Watchdog restarts it; scans refuse stale bars | GitHub Actions, `data.health` |
| Records outgrow a limit (25,000 documents, 100 MB, 1,000 per export) | Size per collection and largest documents every night; whole database and months of runway every week | `learn.capacity`, `maintain.database` |
| The desk check-in chain stops | Heartbeat stamp; the review alerts the user after 50 hours | `learn.desk_checkin` |
| A strategy stops working live | Paper grading pauses it; recalibration switches it off | Review, recalibration |
| A code change breaks a rule | Regression test for every past fault | `tests/test_regressions.py` |

Every watch that fires goes to the user's phone as a run problem.

If the check-in chain stops, open the Crypto Swing Desk chat and say "restart the daily check-in". Scans, reviews, research and maintenance are separate scheduled tasks and keep running meanwhile.

## 6. Cadences

- **Daily:** the cycle above. The check-in works the next roadmap item when nothing urgent is open.
- **Weekly (Sunday):** maintenance run; Monday's check-in verifies it.
- **Monthly (the 1st):** emailed report for the month just ended; lessons consolidated at the first maintenance run of the month; review of promised against delivered odds.
- **Quarterly (January, April, July, October):** storage review against section 4, walk-forward audit of the promotion process, strategy book review (retire what has been off for 90 days, merge strategies that take the same trades), coin list thresholds, fee assumptions.
- **Yearly (January):** move the training and unseen split forward one year and re-measure everything; review of this plan.

## 7. Rules for changing the desk

1. Read the trades collection and the standing rules before acting.
2. Any change to what is alerted or when to sell ships with a past-trade test and a regression test.
3. Run both test suites and read the exit code before committing. Never publish between 23:00 and 01:10 UTC.
4. Issued tickets and sell calls stand as issued.
5. Never lower the A+ bar to fill a quiet week.
6. Record every lesson in `learning/desk_lessons`; the next review folds it into the registry.
7. The stocks desk is off limits.

## 8. Where everything lives

- **Code:** GitHub `aznh0pe/crypto-swing-desk` (branch `main`); prices on `data`, hourly history on `data-hourly`.
- **Engine the runs use:** published with the dashboard (`engine/*.py.txt`, fingerprint in every scan).
- **Records:** dashboard database: `trades`, `ledger`, `alerts`, `scans` (newest 200), `journal` and `research` (each with `_archive-YYYY-MM` documents), `research_results`, `learning` (`lessons`, `principles`, `stats`, `adjust`, `capacity_log`, `desk_lessons`, `desk_checkin`), `strategy` (`params`, `backtest`).
- **Project docs:** this plan, Mistakes and Standing Rules, Journal by month, Performance by month, Playbook.

## 9. Roadmap

The working list is `docs/ROADMAP.md` in the repo. In order:

1. Walk-forward audit: replay past promotion decisions and measure what the promoted strategies did afterwards, so the win odds can be corrected for ideas that passed by luck.
2. Paper grading and backtests count a fill only from the moment the alert existed.
3. Strategy book limits: a retirement rule and an overlap budget, so the book and the recalibration time stay bounded.
4. Dashboard: promised against delivered odds, results by year, Bitcoin comparison.
5. The next storage tiers of section 4, each built when its trigger fires.
6. First quarterly audit in January 2027; first split move in January 2027.
