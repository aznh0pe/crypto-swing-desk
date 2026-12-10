# Crypto Swing Desk - Long-Term Operating Plan

How the desk runs, learns and keeps its records with no end date. Written 29 Nov 2026; storage plan rewritten on measured growth 2 Dec 2026. This is the first document a new session should read, followed by "Mistakes and Standing Rules" (every volume, the newest first). The Playbook holds the trading rules and was rewritten on 1 Dec 2026 to match this plan.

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
| 23:20 | 3:20 PM | 4:20 PM | Orders check (the owner's chat) | Anything to place or sell before the close, posted in the chat; one line on a quiet day |
| 00:40 | 4:40 PM | 5:40 PM | Recalibration | Re-tunes and re-grades the whole book on the newest data: danger zones, payoff rule, calm-coin rule, the quiet-day number and its check on the account; writes the night's figures as a journal document of their own |
| 01:25 | 5:25 PM | 6:25 PM | Daily check-in and summary (the owner's chat) | Reads every run and the inbox, acts on what needs the desk, posts the day's summary: needs you, done by the desk, follow-ups, numbers |
| 03:08, 13:08, 19:08 | 7:08 PM, 5:08 AM, 11:08 AM | 8:08 PM, 6:08 AM, 12:08 PM | Position checks | Fills, expired orders, stops and targets |
| 09:40 | 1:40 AM | 2:40 AM | Research run | Hunt with a holdout, tuning near misses to A+, backlog, own designs; no review |
| Sunday 12:20 | 4:20 AM | 5:20 AM | Weekly maintenance | Archives, database runway, lessons into principles |
| 1st of the month, 11:40 | 3:40 AM | 4:40 AM | Monthly report | Report for the month just ended, emailed |

Task ids and prompts: `ops/schedule.json` and `ops/build_prompts.py` (generated text in `ops/generated/`). After changing a prompt, regenerate and update the live task in the same sitting.

## 2b. How the owner hears from the desk (since 4 Dec 2026)

The owner reads one place: the Crypto Swing Desk chat. In the owner's words (4 Dec, 8:39 AM PT): "if there's anything that needs my attention or feedback for any given day, make sure to summarize and put the details here in this chat. it doesn't make sense for me to check every scheduled task."

- Every scheduled task files whatever needs the owner or a decision as one document in the dashboard collection `inbox` (for "owner" or "desk", urgent, title, details, ask, due, status open / told / done / dropped). No task asks the owner anything inside its own session. Inbox documents are kept for good: they are the record of every ask and how it was settled.
- "Owner" items are only what the owner alone can do: orders and sales on Coinbase, fills, facts only the owner has, money. Everything else is a "desk" item, decided by the desk's chat on the evidence under the owner's standing delegation.
- The chat reads the inbox twice a day: the orders check at 23:20 UTC (3:20 PM PT) posts what must be placed or sold before the close; the daily check-in at 01:25 UTC (5:25 PM PT) posts the summary. Both are send_later chains whose text lives in `ops/checkin/` (orders.md, daily.md), so changing them is a commit, not a task change.
- An owner item stays in every daily summary until it is done or dropped with a reason. Scan emails go out as before.
- The platform lets a chat change a scheduled task only in a reply to a message from the owner. When a change is waiting on that, the summary says "Reply with anything, even ok, and I'll apply <what>"; it never needs a decision from the owner.

## 3. How learning is kept for years

The record grows every day. Three layers keep it usable without ever dropping anything.

**Lessons.** Every lasting conclusion goes into the lessons registry (`learning/lessons`), which is never trimmed. When 25 lessons have gathered, or at the start of a month, the maintenance run consolidates them into principles (`learning/principles`): one or two sentences each, naming the lessons they stand on. The engine refuses a consolidation that leaves any lesson out. A research run reads all principles, every lesson not yet consolidated, and the last 30 days of lessons. The full registry with its evidence is written beside it to search.

**Research.** Every idea tested gets a document. Rejected and redundant ideas are packed into a monthly archive document 14 days after their test (watch ideas after 90 days; candidates and live strategies never). An archived idea keeps its id, label, family, verdict, summary, date and rule signature, so the duplicate check and the digest still know it. The complete original (the idea's whole document with its rule and every result) goes into the vault first (`engine/vault.py`, since 4 Dec 2026), so nothing about an old idea is ever lost. A research run sees every open idea, the last 21 days one by one, and counts by family for everything older, with the full list on file.

**Performance.** Four records, each kept for good:

1. Real trades on the dashboard (monthly table, by strategy, capital over time).
2. The paper record: every A+ alert graded against what the market did, taken or not.
3. The monthly report, emailed on the 1st (`journal/<YYYY-MM>-month` and the project doc "Performance"): real trades, paper record, win odds promised against delivered, research output, the strategy book, and Bitcoin as the yardstick.
4. The nightly figures (`journal/<date>-figures-<time>`, since 4 Dec 2026, written by the engine at each recalibration): the A+ record, the honest checks, the quiet-day bands and what the account gets at every quiet-day number, the account replay, the weekly pace, the top-up test, the zones and the coin list, as numbers. The backtest report itself is replaced every night (a weekly copy goes to the vault), so this is what lets any night be compared with any other.

"Promised against delivered" is the number that says whether the grading can be trusted. If delivered falls well under promised for two months running, promotions stop until the cause is found.

## 4. Storage and memory: no cap on what the desk can learn

Every store has a limit somewhere. The rule is the same for all of them: nothing is ever deleted until its complete original (never only a summary) is saved somewhere else and read back, and the daily runs read fixed-size layers (principles, digests, indexes, monthly summaries) rather than raw history, so the desk keeps using everything it has learned however large the history grows.

**Measured growth (2 Dec 2026).** 29 Nov: 309 of 25,000 documents, 1.72 MB of 100 MB. 2 Dec: 425 documents, 2.34 MB. About 41 documents and 0.22 MB a day since research went to two runs a day with up to 12 ideas each. My first estimate (6 to 9 MB a year) was about ten times too low. At this pace, with no further steps, storage reaches 100 MB in about 15 months and documents reach 25,000 in about 20 months. The steps below keep the live database small for good; the weekly maintenance run logs the whole database (`learning/capacity_log`), works out the months left, and alerts the phone at 50% full or under 12 months of runway.

**No single document can be outgrown (since 3 Dec).** The records that grow without end are stored in parts (`engine/book.py`): the strategy book (`strategy/params`, 138 KB stored on 3 Dec), the backtest report (`strategy/backtest`, 143 KB) and the lessons registry (`learning/lessons`, 93 KB) are each a small main document plus part documents. The book's per-strategy maps are spread over buckets by a hash of the strategy id, and the number of buckets doubles whenever one would pass 96 KB, so the book holds any number of strategies; the registry keeps its newest lessons in the main document and moves older ones into parts of about 90 KB that never change again. Every write creates its parts under new ids before the main document that names them, so a half-finished write can never leave a broken book; every reader (the engine's loader, the dashboard) merges the parts and refuses a record with a part missing; the nightly review deletes parts no record names any more, six hours after they were made. On 3 Dec the book's largest document went from 138 KB to 26 KB. The 220 KB brake (`research.BOOK_MAX_KB`) now only guards a main document, and the nightly size check measures documents as stored (compact), not as exported (pretty-printed, about 60% larger).

| When | Step | What it does |
|---|---|---|
| Done 2 Dec | Size brake and earlier warnings | Promotion stops before one document of the book passes 220 KB; any document over 200 KB raises a warning in the nightly review |
| Done 4 Dec | Records in parts | `strategy/params`, `strategy/backtest` and `learning/lessons` stored as a main document plus parts (`engine/book.py`, regression tests 26 and 37). Moved on the live database on 4 Dec 14:16 UTC from the owner's chat (book check ok, records identical before and after; largest document 90 KB, a lessons part that never changes). Since engine 4b0a0545ba5d no record waits for a migration: any record with a layout goes into parts by itself on the first write over 100 KB and stays there, and the nightly size check raises a red alarm for a record left whole over 100 KB, a main document or part over 150 KB, or a part missing (before, the book and the report sat whole at 160 KB of 256 for a day while only a research run's book check said so) |
| Done 3 Dec | No export cap, no scan deletes | Every export pages with its cursor past 1,000 documents (alerts included, so every alert ever sent is graded); scans are kept, never deleted; nightly clean-up of parts no record names |
| By 16 Dec | Index of every idea ever tested | Compact parts of about 1,000 entries (id, rule signature, verdict, family, key numbers). The duplicate check, the research digest and the tuner read it, so no idea is ever re-tested by accident and every verdict keeps steering research after its full record moves to cold storage |
| By 31 Dec | Cold storage, as files | Monthly JSON bundle files of the artifact (archive/<collection>-<YYYY-MM>.json), written from disk with publish_files and read back to disk with read_file, each named with its sha256 in a catalogue document; the database copy is deleted only after the bundle is read back and its checksum matches. Changed 9 Dec 2026 from a second database: filling a database needs bulk writes, which the platform's newer tools cannot do without passing every document through the conversation, while files move whole either way (proved byte-exact for 1.2 MB). Measured 9 Dec: 7.1 MB and 919 documents, 0.68 MB a day, 70% full in about 92 days, so it must land before February 2027 |
| Running | Lessons into principles | Monthly consolidation (at most 120 principles); every run reads all principles plus the lessons since. The registry is stored in parts (since 3 Dec), so it is never trimmed to fit |
| Since 4 Dec | The vault | Before any document is packed away, its complete original is written, compressed and checksummed, into a vault document (`engine/vault.py`, collection `vault`, written once, never changed). The maintenance task deletes nothing unless the engine reports that every document on the delete list is whole in the vault and those vault documents are confirmed saved. Until 4 Dec the archive line would have been the only copy; nothing had been archived yet |
| Running | Research archive | Rejected and redundant ideas packed into monthly archive documents after 14 days, watch-list ideas after 90; complete originals in the vault first |
| Running | Journals and scans | Daily journals packed after 90 days into monthly archives that keep every decision, lesson and verdict, the complete journal in the vault first; monthly reports kept whole; every scan kept since the 3 Dec task update (before it, the newest 200) |
| When the graded record passes 200 KB | Graded alerts | Alerts older than 12 months folded into counts by strategy, condition and grade (the record of every alert's result is kept in the counts and in the archive) |
| Each January | Project documents | Journal months older than 12 folded into one yearly summary; the Performance document keeps every month |

**What every run still reads, however big the history gets:** today's market, the principles and recent lessons, the research digest and the index of every idea tested, the strategy book, the graded record by strategy and condition, and the monthly performance record. These grow by summary, not by raw data, so they stay readable in one run for years.

| Store | Limit | Control |
|---|---|---|
| What one run can read | The run's working memory | Digests of fixed size, journals by month, big documents read from files, never into the conversation; reviewed each quarter |
| This chat | Conversation memory | The plan, the standing rules and the roadmap live in the project and the repo; any new chat in the project can take over by reading this plan |
| GitHub repo | About 1 GB guidance (36 MB now) | Prices are one replaced commit; checked each quarter |

## 5. What watches the desk

| Risk | Watch | Where |
|---|---|---|
| A scan does not run | Each scheduled scan needs its own run inside its window | Nightly review, `learn.run_health` |
| A scan email does not arrive | Every email names the next one and its time | Scan prompt |
| The price feed stalls | Watchdog restarts it; scans refuse stale bars | GitHub Actions, `data.health` |
| Records outgrow a limit (25,000 documents, 100 MB, 256 KB a document) | Size per collection and largest documents (as stored) every night, exports that stop at a page boundary, records with a part missing; whole database and months of runway every week | `learn.capacity`, `book.gc`, `maintain.database` |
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
8. A rule that decides what is served (a zone, the payoff rule, the calm-coin rule, the quiet-day rule) is rehearsed with a full local recalibration before and after, on the book as it stands, and its cost in weekly pace is reported beside its gain.
9. Results are reported as the account would have had them: the account replay's win rate beside the win rate of all A+ setups, and what an A+ trade earns for each unit risked.
10. A tool that searches for ideas measures against the same book as the test that judges them (setups the book actually sends).
11. Two sessions change the desk: `git fetch`, read `docs/ROADMAP.md` and `learning/desk_checkin` before building; push before publishing. Task prompts can only be changed in a turn that answers the user, so they are synced in that turn, all of them.
12. Nothing is deleted from any store unless its complete original is in the vault and confirmed saved; a summary is never the only copy. Study data, test results and rehearsal books are committed to `research_notes/` in the same sitting as the study. A limit found anywhere gets a roadmap item with a date before it can bind (roadmap item 22 lists the ones that remain).
13. Win rate first, profits second, for A+ setups and grade-A top-ups alike. Top-ups are sent only if the nightly fair test (cells graded on the earlier years only, measured on the later ones, exactly what the scanner would send) finds a rule that wins 62%+ with a profit; the passing rule with the highest win rate is taken.
14. Every check-in follows the checklist at the top of `docs/ROADMAP.md`: read the day, act on what did not work, lean on what worked, check the stores, record.
15. A rule worked out from the book's own record is rehearsed on a book the size of the live one, or ships with a report that lets its first live night be judged (the quiet-day number: 4 on the rehearsal book, 13 on the live one, with its band records out of reach). A number at the top of the range it was searched in is a limit of the search, not a finding: measure above it before widening.
16. A rule that holds setups back is judged on the account, not on setups alone: it stands only while the account replay wins more often with it than without it, in the training years and on unseen data alike, and not with less end capital in both. The nightly figures show the account at every setting, with the weekly pace each one costs.
17. An idea is new only by the trades the book would let it send: overlap is counted inside its market conditions and on days the quiet-day rule lets through, unless it has a quiet-day record of its own by the calibration's own test. A record found by search counts once it holds on days the search never saw.
18. "Can alert today" means the strategy's cell is A+, its zone is open or it is exempt, and its own market-wide conditions hold on the newest bar.
19. Before the cause of a change in a number is named, every change the run carried is listed. A rule's own effect is read from a run that changes that rule alone (4 Dec: the first live night of the quiet-day number was also the first of the payoff and calm-coin rules, and the account's jump from 64.7% to 70.8% wins belongs to the three together). A reason given for a rule is checked against the whole record the rule acts on, not only the part its test looked at.
20. A strategy joins the book only if the account is better for it (4 Dec 2026): promotion runs the recalibration's account replay with and without the candidate and holds it back if it costs more than 0.25 points of win rate in the training years or on unseen data, or is no better in either (a higher win rate in both, or no less end capital in both); and a candidate whose A+ bids fill under 20% of the time is held back, because every unfilled ticket holds cash on Coinbase while the backtest sees filled trades only. The account replay is the third test after the live-trading checks and the zone audit; the five standing-order designs of 4 Dec and that morning's hunt lead failed it and are retired (research_notes/standing_orders_2026-12-04).
21. An order holds its slot and its cash from the moment it is sent (5 Dec 2026). When new tickets are funded, every earlier ticket that is funded or marked placed, not withdrawn, not yet a trade, and whose window runs past the new tickets' start counts against the account's slots and cash; the daily-close scan of 5 Dec had funded six new tickets on top of six resting pre-close orders (fourteen orders for eight slots). Only the owner's orders (funded when sent, or marked placed) are reported as orders; the extra A+ tickets sent with no free slot get one line.
22. A serve rule's search widens one band at a time, on a test written down before the figures are read (5 Dec 2026): the account replay at the next band's number has to win more often than at the number in force, in the training years and on unseen data alike, with no less money at the end in both. The quiet-day search covers 1 to 16 coins since 5 Dec (roadmap items 23 and 26).
23. A record is evidence only on prices no design choice has seen (8 Dec 2026). A parameter picked after its unseen results were read voids that unseen record: the strategy is held back (the eight-close slide of 7 Dec won 91% unseen against 71% for the seven-close form picked on the training years, and was retired). A tie in the account replay earns no place: promotion needs a higher win rate in both periods, or no less money in both and at least 1% more in one (9 Dec 2026: +0.25% on unseen data alone, with the training years identical, is a tie). An idea born from a screen read with both periods in view (`research states`, standouts that win in both) is a design choice that has seen the unseen data; so is a specialist condition or a cell picked because it passes in both. Until roadmap 27 gives own designs a fresh holdout, the daily check-in judges every new promotion by this rule and retires through engine/params.json the ones whose clean record misses the bar (9 Dec: four of 8 Dec's five).
24. No run ever copies a document out of a tool result by hand (9 Dec 2026). Bulk data moves only as whole files (ArtifactData out_dir and file_path today; artifact files with publish_files and read_file paths when the tools change, roadmap 31). A run without ArtifactData is in safe mode: it changes nothing, checks open positions by hand and raises an owner item and a phone alert. Storage figures in the capacity log are measured (db_usage), never estimated.
25. A rule the desk relies on lives in the engine with a regression test (10 Dec 2026). A lesson a run must remember, or a hold a run makes by hand, is a stopgap that gets an engine fix within a day. Retiring a strategy retires its signal: promotion refuses a candidate holding 90%+ of a retired strategy's signals (research.revives_retired), and the states screen shows the training years only.

## 8. Where everything lives

- **Code:** GitHub `aznh0pe/crypto-swing-desk` (branch `main`); prices on `data`, hourly history on `data-hourly`.
- **Engine the runs use:** published with the dashboard (`engine/*.py.txt`, fingerprint in every scan).
- **Records:** dashboard database: `trades`, `ledger`, `alerts`, `scans` (all kept), `inbox` (every ask for the owner or the desk and how it was settled, kept), `journal` and `research` (each with `_archive-YYYY-MM` documents), `research_results`, `learning` (`lessons`, `principles`, `stats`, `adjust`, `capacity_log`, `desk_lessons`, `desk_checkin`), `strategy` (`params`, `backtest`; with `learning/lessons` each stored as a main document plus `~` part documents, `engine/book.py`), `vault` (complete originals of everything packed away, `engine/vault.py`). Study data: `research_notes/` in the repo. Hourly prices: each refresh of `data-hourly` is first pinned as a branch `archive/hourly-YYYY-MM-DD`.
- **Project docs:** this plan, Mistakes and Standing Rules (in volumes: the first runs to 3 Dec 2026, volume 2 from 4 Dec 2026, volume 3 from 9 Dec 2026; a project document can only be replaced whole, so a new volume starts at about 25 KB and none is ever rewritten in full to add an entry), Journal by month, Performance by month, Playbook.

## 9. Roadmap

The working list is `docs/ROADMAP.md` in the repo. In order:

0. The danger zones by the same account check as the quiet-day number, the deep zone's thin unseen record included (roadmap item 25: since 9 Dec every zone goes through the account replay in the nightly figures, first read 10 Dec; the early exit re-tested by entry zone is due 12 Dec). Own designs judged on a fresh holdout (item 27, due 15 Dec), and until then every new promotion read by the daily check-in on rule 23. The quiet-day search was widened to 16 coins on 5 Dec on the first live figures (item 23); it widens again only on the account's evidence (item 26).
1. The index of every idea tested (due 16 Dec) and cold storage (due 31 Dec): section 4. (The strategy book and lessons in parts, exports past 1,000 and keeping every scan were done on 3 Dec.)
2. Exit upgrades for A+ strategies found by the tuner, and the weekly-pace figure for every promotion.
3. Walk-forward audit: replay past promotion decisions and measure what the promoted strategies did afterwards, so the win odds can be corrected for ideas that passed by luck.
4. Paper grading and backtests count a fill only from the moment the alert existed.
5. Strategy book review: a retirement rule and an overlap budget, so the recalibration time stays bounded.
6. Dashboard: promised against delivered odds, results by year, Bitcoin comparison.
7. First quarterly audit in January 2027; first split move in January 2027.
