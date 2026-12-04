import sys, json, numpy as np, pandas as pd
sys.path.insert(0,'/tmp/csd/repo')
from engine import calibrate as C, rules, backtest as bt, indicators as I, strategies as S, portfolio as PF
P = PF.load_state('/tmp/csd/ret/sim')['params']
P0 = S.load_params(P)
ind, *_ = C.load_ind('/tmp/csd/data' if False else sys.argv[1], P0)
b = I.base_masks(ind)
rows = []
for sid, spec in S.all_specs(P0).items():
    stt = P0["strategies"].get(sid) or {}
    if not stt.get("enabled"): continue
    sp = {**spec, "params": {**(spec.get("params") or {}), **(stt.get("params") or {})}, "grid": {}}
    try:
        plan = rules.build_plan(sp, ind, P0, b, name=sid)
        t = bt.simulate(plan, ind, P0["costs"], include_unfilled=True)
    except Exception as e:
        print(sid, "ERR", str(e)[:80]); continue
    if not len(t): continue
    mc = stt.get("market_conditions") or []
    if mc: t = t[t["condition"].isin(mc)]
    cells = {("core", c): (v or {}).get("grade") for c, v in ((P0.get("grade_table") or {}).get(sid) or {}).items()}
    cells.update({("wide", c): (v or {}).get("grade") for c, v in ((P0.get("grade_table_wide") or {}).get(sid) or {}).items()})
    a = t[[cells.get((x, c)) == "A+" for x, c in zip(t["tier"], t["condition"])]]
    if not len(a): continue
    per_day = a.groupby("signal_date")["ticker"].nunique()
    rows.append((sid, len(a), round(a["filled"].mean(), 3), float(per_day.median()), int(spec.get("valid_days", 1)), spec["entry"].get("price", spec["entry"].get("kind"))))
rows.sort(key=lambda r: r[2])
for r in rows[:25]: print(r)
print("n", len(rows))
