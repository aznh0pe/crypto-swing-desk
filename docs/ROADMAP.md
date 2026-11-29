# Crypto Swing Desk - Roadmap

The desk's working list of long-term builds. The daily check-in takes the first unfinished item when nothing urgent is open, moves it forward (build, test, publish) and ticks it off here with the date and the commit. Items are ordered by what protects the win rate first.

## Open

- [ ] **0. Rewrite the Playbook project doc.** Its nightly order (still the 01:20 scan after the review), research priorities (current market first) and book list (22 Nov) are out of date. Bring them in line with docs/OPERATING_PLAN.md; keep the trading rules unchanged.
- [ ] **1. Walk-forward audit of the promotion process.** Why: every idea is judged on the same unseen data (2023 to now), about ten ideas a day, so some pass by luck and the win odds drift high. Build `engine/audit.py`: for a set of past dates, rebuild the book using only what was known then, promote as the desk would have, and measure those strategies on the days after. Output: the gap between promised and delivered win rate by months since promotion. Use: shrink the odds by the measured gap; if the gap is large, add a holdout window that research never sees and that a candidate must pass once before promotion. Ships with a regression test and a lesson.
- [ ] **2. Fills counted only from when the alert existed.** Paper grading and the backtest count fills from 00:00 UTC; for bids under the close on flush days that overstates what can be traded when an order is placed late (28 Nov study). With the pre-close scan the order can rest at the close, so: grade pre-close tickets from 00:00 UTC, grade close-scan tickets from their creation time, and report both.
- [ ] **3. Strategy book limits.** Retire a strategy that has been switched off for 90 days in a row (keep its record); measure overlap between live strategies and merge or bench pairs that take over 80% the same trades; report recalibration run time in its journal and warn above 15 minutes.
- [ ] **4. Dashboard, long-term views.** Win odds promised against delivered (all time and by quarter), results by year, account against holding Bitcoin, principles list above the lessons.
- [ ] **5. Compaction of `learning/stats`.** When the graded-alert record passes 400 KB (the nightly capacity check reports it), fold closed alerts older than 12 months into counts by strategy, condition and month.
- [ ] **6. Quarterly audit, January 2027.** Walk-forward audit, book review, coin list thresholds ($150K floor, $2M core line, 60-day age), fee assumptions against the user's real fills.
- [ ] **7. Yearly split move, January 2027.** Move the training and unseen split forward one year, re-measure every strategy, record what changed.
- [ ] **8. Review and calibration exports past 1,000 documents.** The weekly archive keeps `research` far below the limit; if the capacity check ever reports 800 or more in a collection, add paging to those two prompts.

## Done

- [x] 2026-11-29. Research digest, monthly research archive, lessons into principles, nightly capacity check, check-in heartbeat, weekly maintenance task with the monthly report, all tasks fixed to UTC with Pacific times worked out for display (commit 582b190).
- [x] 2026-11-28. Pre-close scan, every-condition research order, miner, second research run, 60-day coin age, scan emails after every run.
