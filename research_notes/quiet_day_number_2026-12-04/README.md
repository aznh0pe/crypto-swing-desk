# The quiet-day number came out at 13 on the live book: check of 4 Dec 2026

Why: the quiet-day rule (3 Dec) was rehearsed on the local copy of the book and gave 4 coins. Its first night on the
live book (recalibration of 4 Dec 00:40 UTC, engine ce7bc67a2f44) gave 13. The check that fired at 01:25 UTC had to
say, before the 23:08 UTC pre-close scan used the number, whether that was a fault.

## What the live run reported (journal/2026-12-04-calibration)

- Quiet-day number 13 (none before), 4 strategy lists exempt (R_HUNT_HEAVY_COIN_WEEK_CRASH_WASHOUT,
  R_QUIET_BEAR_BTC_MONTH_DROP, R_RUNNER_WEAK_CLOSE_HOT_BTC, R_STRONG_BULL_DIP). 3,846 setups moved to the watchlist;
  A+ record 79.0% of 23,230 to 80.9% of 19,384, so the moved setups won about 69% over the whole record.
- Account replay on unseen data: $8,538, 56.8% a year, worst drop 12.7%, 70.8% wins over 795 trades (the night
  before: $4,851, 25.9% a year, 64.7%). Full history $34,105, worst drop 17.5%, 73.8% wins.
- Weeks with five or more A+ setups: since 2023 45% (was 78%); last 52 weeks 25% (was 73%); 16.7 setups a week on
  average, which come in bursts on washout days.
- **The night before had none of the three serve rules.** The payoff rule and the calm-coin rule were published on
  3 Dec at 03:33 UTC, after that day's recalibration, so 4 Dec was the first live night for all three (the run's own
  chain: A+ 77.3% of 29,355, after the payoff and calm-coin rules 79.0% of 23,230, after the quiet-day rule 80.9% of
  19,384). The replay and pace figures "before" above therefore measure the three rules together. What the
  quiet-day number alone does to the live account is not known until the first nightly figures (5 Dec), which
  replay the account with the other two rules and no quiet-day rule.
- Live book: 66 of 74 strategies on. The rehearsal book is the copy shipped with the engine: 31 strategies, 25 on.

The live band records were out of reach: they sit in strategy/backtest (145 KB), which this chat can only load
inline. That is fixed below (the engine now writes the night's figures as a small document of its own).

## Findings (local book, prices through 1 Dec 2026; `data/`)

1. **Not a calculation fault.** On the local book the 4-to-5 band holds 148 tested trades on 46 days, two short of
   the 150 a band needs to be judged, so the search stopped at 4. The live book has about 2.5 times the A+ setups:
   every band to 12 coins was large enough to be judged, and all four failed.
2. **13 is the top of the range the band test searches** (1-3, 4-5, 6-8, 9-12 coins). The engine could not say what
   the days above it look like. A number at the top of its search is a limit of the search, not a finding.
3. **The band test judges the leftovers, then holds back the whole band.** Strategies with a quiet-day record of
   their own (exempt, or winning there but short of the bar and "set aside") are taken out before a band is tested.
   Rehearsal book, tested part against the whole band:

   | coins that day | tested part | whole band | lists left out |
   |---|---|---|---|
   | 1 to 3 | 60.5% of 466, +1.9% (without best tenth of days 51.1%, -2.7%) | 62.8% of 556, +2.2% | 1 exempt, 1 set aside |
   | 4 to 5 | 58.1% of 148, +1.2% (unseen 39% of 56) | 65.4% of 315, +2.6% | 1 and 9 |
   | 6 to 8 | 50.7% of 71, -1.0% | 67.0% of 261, +2.8% | 3 and 10 |
   | 9 to 12 | 71.0% of 31, +5.8% | 70.3% of 300, +4.2% | 5 and 13 |
   | 13 to 16 | 31.6% of 19 | 80.2% of 252, +6.6% | 5 and 15 |
   | 17 to 20 | 40.9% of 22 | 82.4% of 256, +4.0% | 7 and 14 |
   | 21 to 30 | 65.7% of 67 | 86.9% of 685, +8.6% | 9 and 14 |

   So "such days show no real edge" was true of the tested part only. The whole bands of 4 to 12 coins win 65 to 70%
   with a profit. That agrees with the live figure above (the setups the quiet-day rule moved won about 69%).
4. **The account still gains, in both periods, and that is the real reason for the rule.** Account replay ($1,500,
   8 slots, 2% risk) at each number, with the exemptions that number brings (`breadth_sweep`):

   | number | unseen: wins, end capital | training: wins, end capital, worst drop | weeks with 5+ (last 52) |
   |---|---|---|---|
   | no rule | 66.0% of 712, $5,241 | 74.1% of 517, $3,596, 22.0% | 36% |
   | 4 | 68.1% of 645, $5,250 | 76.1% of 436, $3,413, 22.0% | 26% |
   | 6 | 70.4% of 615, $6,101 | 79.1% of 388, $3,741, 19.3% | 23% |
   | 9 | 71.9% of 577, $5,953 | 80.5% of 374, $4,393, 20.2% | 21% |
   | 13 | 72.8% of 547, $5,572 | 80.6% of 382, $4,530, 18.8% | 21% |
   | 17 | 73.6% of 535, $5,960 | 82.2% of 360, $5,118, 7.1% | 21% |
   | 21 | 74.0% of 531, $6,615 | 79.3% of 376, $4,651, 9.8% | 21% |
   | 31 | 73.9% of 533, $7,327 | 76.8% of 371, $3,890, 9.5% | 24% |

   The worst drop on unseen data is 15.4% at every number. Trades taken on thin days hold slots and capital that the
   broad days' setups (80 to 87% winners at +4 to +9%) would have used, and washouts build over several days, so a
   thin day often comes just before a broad one. (The live replay's jump from $4,851 at 64.7% to $8,538 at 70.8%
   is the three serve rules together, see above; it does not measure the number.)
5. **Decision for 4 Dec: 13 stays in force.** By the measure the desk is judged on (the account's win rate first,
   then its profit) 13 is better than 4 and than no rule on the local book in both periods. On the live book that is
   not yet measured: the account check built today (below) measures it at the 5 Dec 00:40 UTC recalibration and
   lowers the number by itself if the live account does not bear it out. Two scans use 13 before that (4 Dec 23:08
   and 5 Dec 00:08 UTC); if 13 were too high for the live book, the cost on those two scans is setups watched
   instead of sent on a day when fewer than 13 coins qualify, never a bad trade. The cost of the three rules together
   is the weekly pace, and it is real: three weeks in four over the last year now have fewer than five A+ setups.
6. **The watchlisted setups are not top-ups in waiting** (`force13.py`: the local book with the number forced to 13;
   cells graded on the earlier years, measured on unseen data, sent only in weeks behind pace):

   | fewest coins the day must have | top-ups | account with them |
   |---|---|---|
   | 1 | 52.8% of 108, -0.9% a trade, profit factor 0.84 | 68.8% wins, $3,886 |
   | 4 | 32.4% of 34, -5.2% | 69.5%, $3,768 |
   | 6 | 22% of 18 | 70.0%, $3,734 |
   | 9 | 18% of 11 | 70.8%, $3,735 |
   | none sent | | 72.2% wins, $3,954 |

   The weeks short of five setups are quiet weeks, and what qualifies in them is the part of the book that does not
   hold up on unseen data. The ordinary grade-A top-up test reads 44 to 47% as on 3 Dec.
7. **Research would have gone wrong the same night.** The research test called an idea redundant when 70% of its
   trades were ones the book sends. At 13 the book sends nothing on most days, so an idea's quiet-day trades all
   looked new: nearly any idea would have come back a candidate, been promoted (three a night) and alerted no more
   often, while the strategy book grew toward its size limit. With overlap counted on the trades the rule would let
   the idea send, the three backlog ideas of 3 Dec measure 63 to 66% on the forced-13 book against 49 to 59% over
   all their trades (`data/forced13_tests/`); their quiet-day setups won 63, 51 and 65% in training and 44, 67 and
   53% on unseen data, so none has a quiet-day record of its own.
8. **A quiet-day record found by search is not yet evidence.** A fast-plan hunt against the forced-13 book
   (`data/forced13_hunt_fast_plans.json.gz`; 515,204 combinations, 3,578 found) lists 34 leads whose record on quiet
   days clears the bar in both periods and without its best tenth of days. Not one held on the nine-month holdout
   the search never saw: of the 22 with 15 or more trades there the wins ran from 26% to 73% and 21 lost money on
   average; the other 12 had too few holdout trades to say. (Of all 143 leads the hunt listed, 25 held; one of
   them is novel, and it has no quiet-day record.) The hunt already ranks held leads first; a lead with a quiet-day
   record now comes next, and the research test judges that record by the calibration's own exemption test.

## What was built from it (4 Dec, fifth pass)

- `calibrate.account_check`: the number from the band test stands only while the account replay wins more often
  with it than with no rule, in the training years and on unseen data alike, and not with less end capital in both.
  Otherwise the highest lower number that passes is used, or none. It can only lower the number.
- `calibrate.breadth_sweep`, `BREADTH_BEYOND`: every night the report carries the account at each number from none
  to 31 in both periods with the weekly pace, the bands above the search (measured, never applied), and for every
  band the whole band beside the tested part, which reading failed and how many lists were left out. The Strategy
  lab shows the account table.
- `calibrate.topup_what_if`: the table of finding 6, measured nightly on the live book, never in force.
- `calibrate.figures_doc`: the night's figures as a journal document written by the engine
  (`journal/<date>-figures-<time>`, about 17 KB), kept like every journal, readable by the daily check-in.
- `research.sendable_overlap`, `quiet_report` (the calibration's own `quiet_record`), `hunt` (`sendable`,
  `quiet_days`, `overlap_all_signals`), `mine.book_cover`: overlap on the trades the book would let an idea send; a
  specialist is measured inside its market conditions only.
- `strategies.waiting_on_market`: the cover of today's market lists a strategy as able to alert only when its own
  market-wide conditions hold on the newest bar (the 3 Dec review found 8 of 12 listed could not fire).
- Regression tests 35, 36 and 10i-b; the smoke test covers the figures document and the research test with a
  number in force. The rehearsal on the final code equals the 3 Dec rehearsal in every figure (number 4, 716 setups,
  same A+ record, replay, zones, pace and top-up table): `data/rehearsal_book_report.json.gz`.

## Open (roadmap items 23 to 25)

- With the first live figures (5 Dec): whether the account keeps gaining above 13 on the live book, and only then
  widen the search; whether the band test should give way to the account check alone.
- The same two tests for the danger zones, which also leave strategies out of a zone's record and then block it.
- Overlap counted on an idea's A+ setups only; re-judging ideas when the number falls.

`data/` holds the rehearsal report and figures on the final code, the forced-13 book, report and figures, the hunt
against it and the three research tests. `force13.py` is the study script (it patches the band test in memory and
is never part of the engine).
