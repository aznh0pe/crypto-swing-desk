import sys, pickle
sys.path.insert(0, "/home/claude/crypto-swing-desk")
import pandas as pd
from engine import calibrate as C, backtest as bt, indicators as I
cap = pickle.load(open("/home/claude/pace/cap2.pkl", "rb"))
g, P, dist = cap["g"], cap["P"], cap["dist"]
print("rows", len(g), "last signal", g["signal_date"].max().date(), "cols", [c for c in g.columns if c in ("grade","tier","zone","reason","filled","ret","strategy","condition")])
ind = {"market": {"btc_dist200": dist}}
g2, z = C.apply_zones(g, ind, P)
print("blocked", z["blocked"], "exempt", {k: sorted(v) for k, v in z["exempt"].items()})
rec = g[(g["signal_date"] >= "2026-11-15")]
aplus = rec[rec["grade"] == "A+"]
kept = g2[(g2["signal_date"] >= "2026-11-15") & (g2["grade"] == "A+")]
print("\nA+ before zone block, by signal day (trades, mean ret, open marked):")
f = lambda y: f"{len(y)} trades, win {100*(y['ret']>0).mean():.0f}%, avg {100*y['ret'].mean():+.1f}%" if len(y) else "0"
for d, y in aplus.groupby("signal_date"):
    k = kept[kept["signal_date"] == d]
    print(d.date(), "| all A+:", f(y), "| after zone block:", f(k), "| strategies blocked:", sorted(set(y["strategy"]) - set(k["strategy"]))[:6])
blocked_only = aplus.merge(kept[["signal_date","ticker","strategy"]], how="left", indicator=True)
bo = blocked_only[blocked_only["_merge"] == "left_only"]
print("\nblocked by the zone since 15 Nov:", f(bo), "on", bo["signal_date"].nunique(), "days")
print(bo.groupby("strategy")["ret"].agg(["size", lambda r: round(100*(r>0).mean()), lambda r: round(100*r.mean(),1)]).to_string())
print("\nkept since 15 Nov:", f(kept))
print("reason mix blocked:", bo["reason"].value_counts().to_dict() if "reason" in bo else None)
