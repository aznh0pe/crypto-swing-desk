# Standing-order designs and today's promotions, judged on the account (4 Dec 2026)

The owner asked the desk to decide the five standing-order designs the 09:40 UTC research run had held back, on the data.
Each design was added to the live book (as it stood at 14:16 UTC, with the morning's three promotions) and the whole
recalibration was run locally (`run.py`, calibrate.run_backtest, 85 s each); the served A+ frame it replays was saved
and replayed by period (`periods.json`: $1,500, 8 slots, 2% risk, 30% cap; training before 2023, unseen from 2023,
holdout from 4 Mar 2026). `real.py` replays the same frame with every unfilled A+ bid of the design holding a slot and its
cash from the signal day until it fills or expires, as a resting buy does on Coinbase. `fills.py` measured how often
each live strategy's A+ bids fill (lowest live: about 30%).

| Book | Training | Unseen | Holdout |
|---|---|---|---|
| Live book (base) | 77.14%, $8,144 | 70.78%, $9,806 | 70.59%, $1,769 |
| + trending-coin bid | 73.85%, $10,244 | 66.07%, $14,164 | 62.84%, $1,725 |
| + danger-zone cascade bid | 75.71%, $8,490 | 69.63%, $8,784 | 66.36%, $1,685 |
| + upper-band cascade bid | 77.14%, $8,138 | 70.65%, $9,747 | 69.61%, $1,755 |
| + hot-Bitcoin bid | 79.05%, $8,341 | 71.30%, $12,895 | 68.57%, $1,731 |
| + hot-Bitcoin bid, cash held by its bids | 77.8%, $6,989 | 70.0%, $9,752 | 68.0%, $1,712 |
| + long-run-winner bid | 74.35%, $7,408 | 66.10%, $7,280 | 63.64%, $1,714 |
| without the hunt lead | 77.87%, $8,640 | 70.78%, $9,826 | 70.59%, $1,769 |
| without the parabolic-runner bid | 77.21%, $8,017 | 70.59%, $9,540 | 70.59%, $1,769 |
| without the vertical-week bid | 76.91%, $5,774 | 70.76%, $8,497 | 70.30%, $1,749 |

Decided: the five designs and the hunt lead are retired (strategy/params `retired`, with these figures); the two
runner bids stay (the account is better or equal in every period, and still ahead on money with their unfilled bids
holding cash: `cash_held_RUNNERS.json`). Engine: promotion now holds back a candidate whose A+ bids fill under 20% and
one the account replay does not bear out (`research.fill_report`, `account_verdict`; regression test 38). Rehearsed on
the live book with the six as candidates: all six held back (`rehearsal_promote_report.json`).
