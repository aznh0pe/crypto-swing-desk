import sys, pickle
sys.path.insert(0, "/home/claude/crypto-swing-desk")
import pandas as pd, numpy as np
from engine import calibrate as C, backtest as bt
cap = pickle.load(open("/home/claude/pace/cap2.pkl", "rb"))
g, P = cap["g"], cap["P"]
G, split = P["grading"], P["split"]
t = bt.done(g)
core = t[t["tier"] == "core"]
cut = pd.Timestamp(split)
tab = C.grade_table(core, split, G, train_only=True)
rows = []
for sid, cells in tab.items():
    for c, cell in cells.items():
        if cell["grade"] != "A+":
            continue
        o = core[(core["strategy"] == sid) & (core["condition"] == c) & (core["signal_date"] >= cut)]
        if not len(o):
            continue
        dm = o.groupby("signal_date")["ret"].mean()
        a = core[(core["strategy"] == sid) & (core["condition"] == c) & (core["signal_date"] < cut)]
        rows.append({"sid": sid, "c": c, "pred": cell["p"], "train_day_win": cell["day_win"], "n_o": len(o), "win_o": (o["ret"] > 0).mean(), "days_o": len(dm), "daywin_o": (dm > 0).mean(), "train_n": len(a)})
r = pd.DataFrame(rows)
wt = r["n_o"]
print("A+ cells graded on training only:", len(r), "unseen trades", int(wt.sum()))
print("predicted (trade-weighted over unseen trades): %.3f  delivered: %.3f" % (np.average(r.pred, weights=wt), np.average(r.win_o, weights=wt)))
print("predicted (cell average): %.3f  delivered (cell avg): %.3f  delivered by day (cell avg): %.3f  training day-win (cell avg): %.3f" % (r.pred.mean(), r.win_o.mean(), r.daywin_o.mean(), r.train_day_win.mean()))
# fit delivered = 0.5 + k*(pred-0.5)
k = np.average((r.win_o - 0.5) / (r.pred - 0.5).clip(lower=0.01), weights=wt)
x = r.pred - 0.5; y = r.win_o - 0.5
k_ls = float((wt * x * y).sum() / (wt * x * x).sum())
print("shrink k (weighted ratio) %.3f, least squares through 0.5: %.3f" % (k, k_ls))
for lo, hi in [(0.66, 0.75), (0.75, 0.85), (0.85, 1.0)]:
    m = (r.pred >= lo) & (r.pred < hi)
    if m.any():
        print(f"pred {lo:.2f}-{hi:.2f}: cells {int(m.sum())}, pred {np.average(r.pred[m], weights=wt[m]):.3f}, delivered {np.average(r.win_o[m], weights=wt[m]):.3f}, trades {int(wt[m].sum())}")
# what the live shown p looks like now: all-history table
full = C.grade_table(core, split, G)
ap = [(sid, c, cell) for sid, cs in full.items() for c, cell in cs.items() if cell["grade"] == "A+"]
print("full-history A+ cells:", len(ap), "mean shown p %.3f" % np.mean([c["p"] for _, _, c in ap]), "mean unseen win %.3f" % np.nanmean([c["oos"] or np.nan for _, _, c in ap]))
r.to_csv("/home/claude/pace/odds_cells.csv", index=False)
