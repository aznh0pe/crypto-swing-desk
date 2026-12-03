# Quiet days, slot ranking and sizing: study of 3 Dec 2026

Why: the request of 3 Dec (11:24 PT) to close gaps and find what has not been used yet. The nightly figures judge the
book by the win rate of all its A+ setups; the account can only take eight positions. This study asks what the account
actually gets.

Local book: the 25 enabled strategies of the local copy plus the seeded hunt, own and tuned designs that pass, prices
through 1 Dec 2026, after the danger zones, the payoff rule and the calm-coin rule. Training years are before 2023,
unseen data is 2023 to now. The trade files (`ap_cap_None.pkl`, `ap5.pkl`, `ap6.pkl`) are not in the repo: they are the
A+ trades of a local recalibration (`engine.calibrate backtest`), saved by `research_notes/payoff_2026-12-03/study3.py`
and by `study5.py` and `an6.py` here.

Findings

1. `study5.py`: 92% of unseen A+ setups come on days with more than 8 setups, and an 8-slot account takes about 780 of
   them. The account replay won 64.6% where the setups won 77.6%. Ranking the day's setups by the current score beats a
   random pick by about 20% of end capital in both periods; ranking by the cell's payoff, its win odds, liquidity or
   daily range alone does not beat the score in both periods. No change to slot priority (roadmap 14 closed).
2. `an5.py`: A+ trades by the number of coins with an A+ setup on the same signal day, win rate in training and on
   unseen data: 1 coin 76.0% and 60.2%; 2 to 3 coins 63.5% and 56.4%; 4 to 8 coins 64.4% and 72.4%; 9 to 20 coins 76.1%
   and 67.3%; 21 to 60 coins 85.2% and 77.9%; 61 or more 85.8% and 79.7%. On lone days the wider-list coins won 47.7%
   on unseen data.
3. `an8.py`: days with fewer than 4 coins: 401 training trades at 69.8% and 349 unseen trades at 57.6%, losing 1.26% and
   0.99% a trade without their best tenth of days. By year, 2022 to 2026: 59, 61, 60, 56 and 49% wins. Days with 4 or
   more coins: 83.1% and 78.4%.
4. `an7.py`: gates on the account replay (same slots and risk; this script's own replay, a little under the engine's).
   Unseen: no gate 779 trades, 64.6% wins, $4,234; 4+ coins 644 trades, 68.2%, $4,696; 6+ coins 580 trades, 69.7%,
   $4,805; 9+ coins 492 trades, 69.9%, $4,519; 15+ coins 432 trades, 72.2%, $4,940. Training: 76.4%, 76.7%, 81.2%,
   82.7% and 86.2% wins with $4,866, $4,198, $4,200, $4,118 and $4,312. The win rate rises with the gate in both
   periods while the profit stays about level and the weeks with five or more setups fall (unseen 41%, 37%, 36%, 30%,
   27%). A gate on the share of core coins flushing over the week helps on unseen data and not in training.
5. `an9.py`: adding the coin's daily range to the slot score lifts the unseen end capital by 4 to 18% and the training
   one by 2 to 7%, and costs 0.3 to 1.6 points of win rate in training. Win rate comes first on this desk: not adopted.
6. `an10.py`, `an10.csv`: risking 1.5 or 2 times more on days with 9+ or 21+ coins. At an equal worst drop the tilt
   earns more in training ($8,392 against $4,339 at a 20% drop) and nothing more on unseen data ($6,451 against $6,471).
   Not adopted, for the same reason the stop cap and a higher risk were not: it is more exposure, not more edge.
7. `an11.py`: lists (strategy and coin list) that lose without their best tenth of days, after the serve rules: 1 of
   27 (Strong-Bull Dip on the wider list, 770 trades, -0.2% a trade without its best days). Taking it out lowers the
   unseen account ($4,696 to $4,013). No action (roadmap 15 closed).

What was built from it: the quiet-day rule (`calibrate.apply_breadth`, `scan.quiet_day`). It is not a fixed number:
each recalibration judges the bands of days with 1 to 3, 4 to 5, 6 to 8 and 9 to 12 coins in order by the danger-zone
standard (no real edge in training, on unseen data and overall; on all trades, settled trades, or settled trades
without their best tenth of days; 150+ trades on 30+ days) and stops at the first band that holds up. A strategy keeps
its A+ on quiet days on a coin list where its own quiet-day record clears the full A+ bar.

Rehearsal on the local book (`/tmp/calP2` before, `/tmp/calC` after): the number came out at 4 coins, one exemption
(Strong-Bull Dip on core coins), 716 setups moved to the watchlist. A+ setups 10,847 at 78.8% and +7.2% a trade, after
10,361 at 79.6% and +7.4%. Account replay on unseen data: $5,241 with 712 trades at 66.0% wins, after $5,250 with 645
trades at 68.1%; worst drop 15.4% both. Full history: $12,562 at 69.4% wins, after $11,947 at 71.3%. Honest check
(cells chosen from the earlier years only): headline unchanged, 80.8% on 1,844 core trades and 70.7% on 1,504
wider-list trades; as the book would have sent them, 82.3% on 1,716 and 71.5% on 1,471. Weeks with five or more
setups over the last 52 weeks: 35.8% before, 26.4% after. Danger zones unchanged.

The cost is the weekly pace: the setups moved off the list are the ones that came on quiet days. The way back to five
a week is designs with a quiet-day record of their own, which is why the research test now reports that record
(`research.quiet_report`) and the hunt lists leads the book does not already trade first (`hunt` output "novel").

## Added the same day: top-ups, and what is kept

8. `topup1.py`: a fair test of grade-A top-ups (cells graded on the training years only, measured on unseen data, core
   list). Grade-A setups on their own record that pass the payoff and range tests won 67.6% of 667 unseen trades at
   +4.7% a trade: 83.4% of 229 on days with four or more A+ coins, 59.3% of 437 on days with no A+ setup. Sent as
   top-ups in weeks behind their pace they won 52 to 57% of 46 to 111 at about break-even. The engine's nightly test,
   made fair the same day and run on both coin lists (`data/rehearsal_topups_fair`): 44 to 47% of 87 to 100 top-ups at
   -0.9 to -1.4% a trade. Top-ups stay off. Before the fix the nightly test read 23 to 38% (it graded cells with the
   unseen years in view) and, earlier still, 46 to 50% (it counted held-back A+ setups as top-ups).

`data/` holds what the study ran on and produced, so nothing depends on this session's files: both hunts
(`hunt_*_overlap_measure.json.gz`), the seven research tests with their specs (`tests/`), the rehearsal books and
backtest reports before the quiet-day rule, after it and with the fair top-up test (`rehearsal_*`), and the A+ trades
the breadth studies read (`aplus_trades_before_quiet_rule.csv.gz`, one row a trade with the coins qualifying that day).
