import sys, pickle, importlib.util
sys.path.insert(0, "/home/claude/crypto-swing-desk")
import pandas as pd
from engine import calibrate as NEW, backtest as bt
spec = importlib.util.spec_from_file_location("engine.calibrate_old", "/home/claude/zr/calibrate_old.py", submodule_search_locations=None)
OLD = importlib.util.module_from_spec(spec); OLD.__package__ = "engine"; spec.loader.exec_module(OLD)
cap = pickle.load(open("/home/claude/zr/cap.pkl", "rb"))
g, P, dist = cap["g"], cap["P"], cap["dist"]
ind = {"market": {"btc_dist200": dist}}
def ap_stats(gg):
    a = bt.done(gg[gg["grade"] == "A+"]); a = NEW.one_per_coin(a)
    return f"{len(a)} A+ trades, win {100*(a['ret']>0).mean():.1f}%, avg {100*a['ret'].mean():+.2f}%"
print("as of      | old rule blocked | new rule blocked | new: slide robust unseen")
for D in ["2026-11-21", "2026-11-23", "2026-11-25", "2026-11-27", "2026-11-28", "2026-11-29"]:
    gx = g[g["signal_date"] <= pd.Timestamp(D)]
    _, zo = OLD.apply_zones(gx, ind, P); _, zn = NEW.apply_zones(gx, ind, P)
    r = zn["table"]["slide"]
    print(D, "|", zo["blocked"], "|", zn["blocked"], "|", r["robust_unseen"], "| exempt", len(zn["exempt"].get("slide", {})))
go, zo = OLD.apply_zones(g, ind, P); gn, zn = NEW.apply_zones(g, ind, P)
print("book today, zone open (old rule):", ap_stats(go)); print("book today, zone blocked (new rule):", ap_stats(gn))
cut = pd.Timestamp(P["split"])
for name, gg in (("old", go), ("new", gn)):
    a = NEW.one_per_coin(bt.done(gg[gg["grade"] == "A+"])); u = a[a["signal_date"] >= cut]; y = a[a["signal_date"] >= pd.Timestamp("2025-12-01")]
    print(name, "unseen:", f"{len(u)} @ {100*(u['ret']>0).mean():.1f}% {100*u['ret'].mean():+.2f}%", "| last 12 months:", f"{len(y)} @ {100*(y['ret']>0).mean():.1f}% {100*y['ret'].mean():+.2f}%")
only = go[(go["grade"] == "A+") & (gn["grade"] != "A+")]; only = NEW.one_per_coin(bt.done(only))
print("trades the reopening adds:", f"{len(only)} on {only['signal_date'].nunique()} days, win {100*(only['ret']>0).mean():.1f}%, avg {100*only['ret'].mean():+.2f}%")
for nm, r in zn["table"].items(): print(nm, "blocked", r["blocked"], "robust all", r["robust_all"])
print("exempt slide:", sorted(zn["exempt"].get("slide", {})))
