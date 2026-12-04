"""Account replay of the live book with and without one held design (4 Dec 2026). Captures the served A+ frame the
recalibration replays (calibrate.run_backtest's `ap`) and saves it with the report's headline figures."""
import json, sys, pathlib, time, pickle
import pandas as pd
C_DIR, DATA, STATE, OUT, EXTRA = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
sys.path.insert(0, C_DIR)
from engine import calibrate as CAL, portfolio as PF, backtest as bt
cap = {}
_orig = bt.portfolio
def spy(trades, *a, **k):
    if len(trades) > len(cap.get("ap", [])):
        cap["ap"] = trades.copy()
    return _orig(trades, *a, **k)
CAL.bt.portfolio = spy
st = PF.load_state(STATE)
extra = [json.load(open(f))["spec"] for f in EXTRA]
t0 = time.time()
P, rep = CAL.run_backtest(DATA, st["params"], extra_specs=extra, probe=False)
g = rep.get("grading", rep)
out = pathlib.Path(OUT); out.mkdir(parents=True, exist_ok=True)
cap["ap"].to_pickle(out / "ap.pkl")
keep = {k: g.get(k) for k in ("account_replay", "honest_check", "honest_check_wide", "all_enabled")}
keep["breadth"] = {k: (P.get("breadth") or {}).get(k) for k in ("min_coins",)}
keep["extra_status"] = {s["id"]: {"strategy": P["strategies"].get(s["id"]), "grades": P["grade_table"].get(s["id"]), "grades_wide": P["grade_table_wide"].get(s["id"])} for s in extra}
keep["secs"] = round(time.time() - t0)
json.dump(keep, open(out / "summary.json", "w"), default=str, indent=1)
print(json.dumps({"secs": keep["secs"], "unseen": g["account_replay"]["unseen_only"], "full": g["account_replay"]["full_history"], "min_coins": keep["breadth"]}, default=str))
