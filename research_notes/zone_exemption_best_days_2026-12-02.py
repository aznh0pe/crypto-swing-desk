import sys, pickle
sys.path.insert(0, "/home/claude/crypto-swing-desk")
import pandas as pd
from engine import calibrate as NEW, _calib_prev as OLD, backtest as bt
cap = pickle.load(open("/home/claude/pace/cap2.pkl", "rb"))
g, P, dist = cap["g"], cap["P"], cap["dist"]
ind = {"market": {"btc_dist200": dist}}
go, zo = OLD.apply_zones(g, ind, P); gn, zn = NEW.apply_zones(g, ind, P)
cut = pd.Timestamp(P["split"])
f = lambda q: f"{len(q)} @ {100*(q.ret>0).mean():.1f}% {100*q.ret.mean():+.2f}%"
for lab, gg in (("old", go), ("new", gn)):
    a = NEW.one_per_coin(bt.done(gg[gg["grade"] == "A+"]))
    print(lab, "all", f(a), "| unseen", f(a[a.signal_date >= cut]), "| last 12m", f(a[a.signal_date >= "2025-12-01"]))
oa = NEW.one_per_coin(bt.done(go[go["grade"] == "A+"])); na = NEW.one_per_coin(bt.done(gn[gn["grade"] == "A+"]))
k = ["signal_date", "ticker", "strategy"]
dropped = oa.merge(na[k], on=k, how="left", indicator=True); dropped = dropped[dropped["_merge"] == "left_only"]
print("A+ trades the new rule removes:", f(dropped), "on", dropped.signal_date.nunique(), "days;", dropped.strategy.value_counts().to_dict())
d = dropped[dropped.signal_date >= cut]; print("  of which unseen:", f(d))
