"""Fair test of grade-A top-ups (3 Dec 2026): cells graded on the training years only, measured on unseen data.
The nightly top-up test grades cells with the unseen years in view, so a cell that is grade A there has often just
failed on unseen data; this script removes that bias. Core list only."""
import json, sys, pandas as pd, numpy as np
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import calibrate as C, strategies as S, backtest as bt
P = S.load_params(json.load(open(sys.argv[1] if len(sys.argv) > 1 else '/tmp/calD/params.json')))
ind, *_ = C.load_ind('/home/claude/cdata', P)
G, cut = P["grading"], pd.Timestamp(P["split"])
frames = []
for sid, plan in S.all_plans(ind, P).items():
    tr = bt.simulate(plan, ind, P["costs"], manage=P.get("manage"))
    mc = (P["strategies"].get(sid) or {}).get("market_conditions")
    frames.append(tr[tr["condition"].isin(mc)] if mc else tr)
allt = pd.concat(frames, ignore_index=True)
core = C.tier_of(allt, "core")
tab = C.payoff_grades(C.grade_table(core, P["split"], G, train_only=True))
h = C.apply_grades(core, tab)
was = h["grade"] == "A+"
h.loc[was & C.calm_coin(h, G), "grade"] = "A"
h.loc[(h["grade"] == "A+") & ~C.unblocked(h, ind, P.get("zones") or {}), "grade"] = "A"
K = int((P.get("breadth") or {}).get("min_coins") or 0)
if K:
    nd = h["signal_date"].map(C.day_coins(h)).fillna(0)
    own = pd.Series([f"{s}|{t}" in ((P.get("breadth") or {}).get("exempt") or {}) for s, t in zip(h["strategy"], h["tier"])], index=h.index)
    h.loc[(h["grade"] == "A+") & (nd < K) & ~own, "grade"] = "A"
h["held_back"] = was & (h["grade"] != "A+")
u = bt.done(h[h["signal_date"] >= cut])
pd.set_option("display.width", 200)
print("unseen data, core list, cells graded on the training years only")
ap = u[u["grade"] == "A+"]; print("A+ sent:", len(ap), "win", round((ap.ret > 0).mean(), 3), "avg%", round(100 * ap.ret.mean(), 2))
a = u[(u["grade"] == "A") & ~u["held_back"]]
ok = C.topup_ok(a, 0.0, G)
print("grade A on its own record:", len(a), "win", round((a.ret > 0).mean(), 3), "avg%", round(100 * a.ret.mean(), 2), "| passing payoff and range:", int(ok.sum()), "win", round((a[ok].ret > 0).mean(), 3), "avg%", round(100 * a[ok].ret.mean(), 2))
a = a[ok].copy(); a["band"] = pd.cut(a["p"], [0, 0.58, 0.60, 0.62, 0.64, 0.66, 0.70, 1.0])
print(a.groupby("band", observed=True).agg(n=("ret", "size"), days=("signal_date", "nunique"), win=("ret", lambda x: round((x > 0).mean(), 3)), avg=("ret", lambda x: round(100 * x.mean(), 2))).to_string())
nd_all = u["signal_date"].map(u[u["grade"] == "A+"].groupby("signal_date")["ticker"].nunique()).fillna(0)
a2 = u[(u["grade"] == "A") & ~u["held_back"] & C.topup_ok(u, 0.0, G)]
for lab, m in (("days with no A+ setup", nd_all.loc[a2.index] == 0), ("days with 1-3 A+ coins", nd_all.loc[a2.index].between(1, 3)), ("days with 4+ A+ coins", nd_all.loc[a2.index] >= 4)):
    x = a2[m]; print(f"  grade A on {lab}: n {len(x)} days {x.signal_date.nunique()} win {round((x.ret > 0).mean(), 3) if len(x) else None} avg% {round(100 * x.ret.mean(), 2) if len(x) else None}")
rows = []
for floor in C.TOPUP["floors"]:
    tu, wk = C.simulate_topups(h, floor, int(P.get("min_week") or 5), P["split"], G)
    st = bt.stats(tu) if len(tu) else {"trades": 0}
    rows.append({"floor": floor, "top-ups": st.get("trades", 0), "win": st.get("win_rate"), "avg%": None if st.get("avg_ret") is None else round(100 * st["avg_ret"], 2), "pf": st.get("profit_factor"), "day_win": st.get("day_win_rate"), "weeks_at_min": round(float((wk >= 5).mean()), 3)})
print("top-ups in weeks behind their pace, as the scanner would send them:"); print(pd.DataFrame(rows).to_string(index=False))
