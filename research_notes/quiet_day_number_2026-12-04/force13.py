"""Study only: a local recalibration with the quiet-day number forced to 13, to see on the local book what the live
book's number does (the top-up what-if at each least number of coins, the research test and the hunt against a book
that sends nothing on days with fewer than 13 coins). Never part of the engine: it patches the band test in memory.

  PYTHONPATH=. python3 research_notes/quiet_day_number_2026-12-04/force13.py --data DATA --state STATE --out OUT
"""
import sys
import engine.calibrate as C

_orig = C._band_row


def _forced(q, lo, hi):
    row, ex = _orig(q, lo, hi)
    if hi <= 13:
        row["quiet"] = True
    return row, ex


C._band_row = _forced
sys.argv = ["calibrate", "backtest"] + sys.argv[1:]
C.main()
