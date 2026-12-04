"""Realistic account replay for a standing-order design (4 Dec 2026). On Coinbase a resting limit buy holds its cash
until it fills or is cancelled, and every coin the design flags is an A+ ticket the owner would place. The engine's
replay (backtest.portfolio) only sees filled trades, so it lets a design that flags 20 coins and fills one use cash it
could never have had free. Here every served signal of the design, filled or not, holds a slot and its cash from the
signal day until it fills (then it is a position until its exit) or expires; the book's own setups are replayed as the
engine does and take cash first on their day."""
import json, sys
import numpy as np, pandas as pd
C_DIR, DATA, VAR, SPECS = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
sys.path.insert(0, C_DIR)
from engine import calibrate as CAL, rules, backtest as bt, indicators as I, strategies as S
P0 = S.load_params(None)
ind, *_ = CAL.load_ind(DATA, P0)
summ = json.load(open(f"{VAR}/summary.json"))
from engine import portfolio as PF
live = PF.load_state("/tmp/csd/acct/state")["params"]
ap = pd.read_pickle(f"{VAR}/ap.pkl")
sids, ufs = [], []
zone = pd.Series([I.zone_of(x) for x in ind["market"]["btc_dist200"].values], index=ind["close"].index)
for SPEC in SPECS:
    spec = json.load(open(SPEC))["spec"]
    sid = spec["id"]; sids.append(sid)
    st = summ["extra_status"].get(sid) or {"strategy": live["strategies"][sid], "grades": live["grade_table"].get(sid), "grades_wide": live["grade_table_wide"].get(sid)}
    mine1 = ap[ap["strategy"] == sid]
    sp = {**spec, "params": {**(spec.get("params") or {}), **(st["strategy"]["params"] or {})}, "grid": {}}
    plan = rules.build_plan(sp, ind, P0, I.base_masks(ind), name=sid)
    allsig = bt.simulate(plan, ind, P0["costs"], include_unfilled=True)
    mc = st["strategy"].get("market_conditions") or []
    if mc:
        allsig = allsig[allsig["condition"].isin(mc)]
    cells = {("core", c): (v or {}).get("grade") for c, v in (st["grades"] or {}).items()}
    cells.update({("wide", c): (v or {}).get("grade") for c, v in (st["grades_wide"] or {}).items()})
    allsig = allsig[[cells.get((t, c)) == "A+" for t, c in zip(allsig["tier"], allsig["condition"])]]
    zones_ok = set(zip(mine1["tier"], mine1["zone"])) if len(mine1) else set()
    allsig = allsig[[(t, z) in zones_ok for t, z in zip(allsig["tier"], zone.reindex(allsig["signal_date"]).values)]]
    allsig = allsig[allsig["atr_pct"] >= 0.08]
    a1 = allsig[~allsig["filled"]].copy()
    a1["expire"] = a1["signal_date"] + pd.Timedelta(days=int(spec.get("valid_days", 1)))
    ufs.append(a1)
sid = "+".join(sids)
book = ap[~ap["strategy"].isin(sids)].copy()
mine = ap[ap["strategy"].isin(sids)].copy()
uf = pd.concat(ufs, ignore_index=True)
K = int((summ.get("breadth") or {}).get("min_coins") or 0)
if K:
    day_n = ap.groupby("signal_date")["ticker"].nunique().add(uf.groupby("signal_date")["ticker"].nunique(), fill_value=0)
    uf = uf[uf["signal_date"].map(day_n).fillna(0) >= K]
# filled design rows: keep exactly the served ones the engine replays (same fills, exits, returns)
atr = ind["atr10"].values
uf["risk_frac"] = 1.5 * atr[uf["t"].values, uf["j"].values] / uf["limit"].values
dv = ind["dv30"].values
uf["dv"] = dv[uf["t"].values, uf["j"].values]
mine = mine.assign(dv=dv[mine["t"].values, mine["j"].values])

def replay(book, mine, uf, start, end, rk=P0["risk"]):
    slots, rp, capp = rk["max_open_positions"], rk["risk_pct"] / 100, rk["max_position_pct"] / 100
    b = book[(book["signal_date"] >= start) & (book["signal_date"] < end)].sort_values(["signal_date", "score"], ascending=[True, False])
    m = mine[(mine["signal_date"] >= start) & (mine["signal_date"] < end)]
    u = uf[(uf["signal_date"] >= start) & (uf["signal_date"] < end)]
    ev = {}
    for r in b.itertuples(): ev.setdefault(r.signal_date, {"b": [], "d": []})["b"].append(("b", r.ticker, 1 - r.stop / r.fill, r.exit_date, r.ret, None))
    for r in m.itertuples(): ev.setdefault(r.signal_date, {"b": [], "d": []})["d"].append(("f", r.ticker, 1 - r.stop / r.fill, r.exit_date, r.ret, r.dv))
    for r in u.itertuples(): ev.setdefault(r.signal_date, {"b": [], "d": []})["d"].append(("u", r.ticker, r.risk_frac, r.expire, 0.0, r.dv))
    cap, peak, mdd, held, taken, bids_placed, bids_filled, b_taken, b_offered = 1500.0, 1500.0, 0.0, [], [], 0, 0, 0, len(b)
    for day in sorted(ev):
        keep = []
        for h in held:                      # (kind, ticker, cost, until, pnl)
            if h[3] <= day:
                cap += h[4]
            else:
                keep.append(h)
        held = keep
        peak = max(peak, cap); mdd = max(mdd, 1 - cap / peak)
        tick = {h[1] for h in held}
        used = sum(h[2] for h in held)
        for kind, tk, rf, until, ret, _ in ev[day]["b"] + sorted(ev[day]["d"], key=lambda x: -(x[5] or 0)):
            if len(held) >= slots or tk in tick:
                continue
            cost = min(cap * rp / max(rf, 1e-6), cap * capp, max(0.0, cap - used))
            if cost < 10:
                continue
            held.append((kind, tk, cost, until, cost * ret))
            tick.add(tk); used += cost
            if kind == "b":
                b_taken += 1; taken.append(ret)
            else:
                bids_placed += 1
                if kind == "f":
                    bids_filled += 1; taken.append(ret)
    cap += sum(h[4] for h in held)
    peak = max(peak, cap); mdd = max(mdd, 1 - cap / peak)
    tk = np.array(taken) if taken else np.array([0.0])
    yrs = max((end - start).days / 365.25, 0.25)
    return {"trades": len(taken), "win_rate": round(float((tk > 0).mean()), 4), "end_capital": round(cap, 2), "cagr": round(float((cap / 1500) ** (1 / yrs) - 1), 4),
            "max_dd": round(mdd, 4), "book_trades": b_taken, "book_offered": b_offered, "bids_placed": bids_placed, "bids_filled": bids_filled}

split, hold, last = pd.Timestamp(P0["split"]), pd.Timestamp("2026-03-04"), ap["signal_date"].max() + pd.Timedelta(days=1)
first = ap["signal_date"].min()
out = {"design": sid, "served_filled": int(len(mine)), "served_unfilled": int(len(uf)), "fill_rate_served": round(len(mine) / max(1, len(mine) + len(uf)), 3),
       "flagged_per_signal_day_median": float(pd.concat([mine["signal_date"], uf["signal_date"]]).value_counts().median()) if len(mine) + len(uf) else 0}
for name, (a, z) in {"training": (first, split), "unseen": (split, last), "holdout": (hold, last)}.items():
    out[name] = {"book_alone_engine": {k: v for k, v in bt.portfolio(book[(book.signal_date >= a) & (book.signal_date < z)], 1500.0, 8, 2.0, 30.0).items()},
                 "with_design_engine": {k: v for k, v in bt.portfolio(ap[(ap.signal_date >= a) & (ap.signal_date < z)], 1500.0, 8, 2.0, 30.0).items()},
                 "with_design_cash_held": replay(book, mine, uf, a, z),
                 "book_alone_check": replay(book, mine.iloc[0:0], uf.iloc[0:0], a, z)}
print(json.dumps(out, default=str, indent=1))
