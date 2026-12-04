"""The miner: a systematic hunt for triggers that win in every market condition.

The nightly research designs a handful of ideas by hand. The miner looks at the whole space the rule language can
express: it simulates the desk's standard trade once for every core coin on every day, then scores every
combination of one or two coin states with (optionally) one market state, in each of the four market conditions,
training years and unseen data apart. A combination is kept only when it clears the bar in three or more
conditions in BOTH periods (or in the condition with the fewest A+ strategies), on enough separate days, and when
most of its trades are ones the live book does not already take.

  python -m engine.mine --data DATA [--state STATE] --out OUT [--top 25]

It is a screen, not a verdict: with thousands of combinations tried, some pass by luck. Every candidate it prints
is a ready spec for `engine.research test`, which re-judges it under the live-trading checks; the by-year table
and the "novel" record (trades the book does not take) are there to throw out the lucky ones first.
"""
from __future__ import annotations

import argparse
import itertools
import json
import pathlib

import numpy as np
import pandas as pd

from . import backtest as bt, calibrate as C, indicators as I, rules, strategies as S
from .portfolio import load_state

COIN = {  # name: rule text. One or two of these describe the coin on the signal day.
    "rsi2<5": "rsi2 < 5", "rsi2<10": "rsi2 < 10", "rsi2<20": "rsi2 < 20", "rsi14<30": "rsi14 < 30",
    "20d-10%": "dist20 <= -0.10", "20d-18%": "dist20 <= -0.18", "20d-25%": "dist20 <= -0.25", "above20d": "dist20 > 0",
    "3d-8%": "ret3 <= -0.08", "3d-15%": "ret3 <= -0.15", "7d-20%": "ret7 <= -0.20", "7d-30%": "ret7 <= -0.30",
    "1d-8%": "ret1 <= -0.08", "ibs<0.15": "ibs < 0.15", "below-band": "pctb < 0", "above50d": "close > sma50",
    "above200d": "close > sma200", "below200d": "close < sma200", "leader": "rs_pct >= 0.7", "laggard": "rs_pct <= 0.3",
    "month-strong": "rs30_pct > 0.5", "near-high": "dd90 > -0.20", "crushed": "dd90 <= -0.55", "vol-spike": "vol_ratio >= 2.5",
    "3-down": "streak >= 3", "trending": "adx14 >= 30", "long-wick": "lower_wick >= 0.5", "nr7": "nr7 > 0.5",
    "major": "is_major > 0.5", "heavy": "dv30 > 6000000", "ran-30%": "rmax(ret7, 5) >= 0.30", "7d-low": "close <= min7c",
    "weekend": "dow >= 5", "up-day": "ret1 > 0.02", "washed-3d": "rmin(rsi2, 3) < 10",
    # own designs, 2 Dec 2026, for quiet markets where nothing flushes (the desk's flush triggers find nothing there):
    # stretch against the coin's own volume-weighted value, re-entries and first turns after a washout (a higher win
    # rate than buying the falling bar), drops sized by the coin's own volatility, quiet dips on drying volume
    "vwap-2sd": "close < vwap20 - 2 * vstd20", "band-reentry": "pctb > 0 and pctb[1] < 0", "rsi2-hook": "rsi2 > 25 and rsi2[1] < 10",
    "reclaim": "close > high[1] and rmin(rsi2, 3) < 15", "3d-2atr": "close - close[3] <= -2 * atr10", "5-down": "streak >= 5",
    "quiet-dip": "rsi2 < 15 and vol_ratio < 0.7", "inside-washed": "inside > 0.5 and rmin(rsi2, 3) < 10", "50d-25%": "dist50 <= -0.25",
    "beats-btc-wk": "ret7 > btc_ret7 + 0.05", "hammer": "lower_wick >= 0.6 and ibs > 0.6",
    # long-horizon and absolute states (3 Dec 2026): the two-state grid of short-term dips had come to find only the
    # book's own trades (7 held leads, all 93-99% the book's); the one new strategy that day came from a coin's own
    # 90-day gain, a state the grid could not write.
    "doubled-90d": "ret90 >= 1.0", "up-50%-90d": "ret90 >= 0.5", "halved-90d": "ret90 <= -0.5", "up-30%-30d": "ret30 >= 0.30", "down-30%-30d": "ret30 <= -0.30",
    "200d+30%": "dist200 >= 0.30", "200d-40%": "dist200 <= -0.40", "14d-25%": "ret14 <= -0.25", "lively": "atr_pct >= 0.13",
}
MARKET = {  # at most one of these describes the market on the signal day
    "any": None, "btc-wk-10%": "btc_ret7 <= -0.10", "btc-wk-flat": "abs(btc_ret7) < 0.04", "btc-wk+8%": "btc_ret7 >= 0.08",
    "btc-mo+12%": "btc_ret30 >= 0.12", "btc-mo-15%": "btc_ret30 <= -0.15", "btc-50d-12%": "btc_dist50 <= -0.12",
    "btc-50d+10%": "btc_dist50 >= 0.10", "breadth<15%": "breadth50 < 0.15", "breadth>70%": "breadth50 > 0.70",
    "washout-50%": "washed >= 0.5", "flush-20%": "flush7 >= 0.20", "no-flush": "flush7 < 0.05", "surge-5d": "rmax(up7, 5) >= 0.4",
    "first-calm": "stress < 0.5 and stress[1] > 0.5", "late-stress": "rsum(stress, 7) >= 5", "fear<20": "fng < 20",
    "greed>70": "fng > 70", "eth-leads": "eth_btc_up > 0.5", "btc-washed": "btc_rsi2 < 10", "btc-quiet": "btc_vol_ratio < 0.8",
    "alts-wk-12%": "alt_ret7 <= -0.12", "alts-wk+8%": "alt_ret7 >= 0.08",
    # own designs, 2 Dec 2026: extreme fear, almost no coin above its 50-day, Bitcoin's first strong day, the slide zone
    "fear<15": "fng < 15", "breadth<5%": "breadth50 < 0.05", "btc-up-day": "btc_ret1 > 0.02", "btc-rsi14<35": "btc_rsi14 < 35",
    "slide-zone": "btc_dist200 <= -0.10 and btc_dist200 > -0.35",
}
# the trade plans tried on every candidate: the desk's standard plan, the same bought at the next open, a quick
# exit with a near target (a higher win rate for a smaller win), and a deeper bid
PLANS = {"standard": {"entry": {"kind": "limit_next", "price": "close"}, "exit": "sma5", "stop": {"atr": 2.5}, "target": {"atr": 2.5}, "max_hold": 6},
         "next open": {"entry": {"kind": "open_next"}, "exit": "sma5", "stop": {"atr": 2.5}, "target": {"atr": 2.5}, "max_hold": 6},
         "quick exit": {"entry": {"kind": "limit_next", "price": "close"}, "exit": "prev_high", "stop": {"atr": 3.0}, "target": {"atr": 1.5}, "max_hold": 5},
         "deep bid": {"entry": {"kind": "limit_next", "price": "close - 0.5*atr10"}, "exit": "sma5", "stop": {"atr": 2.5}, "target": {"atr": 2.5}, "max_hold": 6}}
BAR = {"train": dict(n=25, days=10, win=0.66, avg=0.004, day=0.55), "unseen": dict(n=15, days=8, win=0.62, avg=0.004, day=0.50)}


def _template(plan: dict, universe_cond: str = "is_core > 0.5") -> dict:
    return {"id": "MINE_T", "label": "miner template", "family": "Mean reversion", "universe": "all", "conditions": [universe_cond], "valid_days": 1, **plan}


def returns_matrix(ind, P, plan_: dict, universe_cond: str = "is_core > 0.5") -> np.ndarray:
    """After-fee return of a trade plan signalled on every coin of the universe on every day (NaN where it did not
    fill). The miner uses core coins; the hunter (engine/hunt.py) passes "close > 0" for every liquid coin."""
    plan = rules.build_plan(_template(plan_, universe_cond), ind, P, I.base_masks(ind), name="MINE_T")
    t = bt.done(bt.simulate(plan, ind, P["costs"], manage=P.get("manage")))
    R = np.full(ind["close"].shape, np.nan)
    if len(t):
        R[t["t"].values, t["j"].values] = t["ret"].values
    return R


def book_mask(ind, P) -> np.ndarray:
    """Every (day, coin) cell the live book already covers (see book_cover)."""
    return book_cover(ind, P)["wide"]


def book_cover(ind, P) -> dict:
    """Every (day, coin) cell the live book already covers, measured the way engine.research measures overlap: a live
    strategy sending a setup for the same coin within two days either side ("wide"). Also what the quiet-day rule
    counts with (4 Dec 2026): "aplus", every cell with an A+ setup before the quiet-day cut, and "day_coins", the coins
    with an A+ setup each day, so the hunt can tell which of a lead's signals the rule would let through.

    Since 3 Dec 2026 only setups the book would actually send count, as in research.served_trades: the strategy inside
    its market conditions, graded A+ for that day's condition on that coin list, outside a blocked danger zone unless
    it is exempt there, not on a calm coin, and not held back by the quiet-day rule. Until then any live signal counted,
    graded or not, although the research test had judged against sent trades since 2 Dec: the hunt called a lead 87%
    the book's own that the test measured at 56% and passed as a candidate, so leads that fill the book's real gaps
    (a zone where its strategies are benched, a condition where they are not A+) were ranked last. A book without
    grade tables counts every live signal, as before."""
    shape = ind["close"].shape
    table, tw = P.get("grade_table") or {}, P.get("grade_table_wide") or {}
    G = P.get("grading") or {}
    cond = np.asarray(I.condition_series(ind["market"]).reindex(ind["close"].index).values, dtype=object)
    core = np.asarray(ind["is_core"].values, dtype=float) > 0.5
    zs = P.get("zones") or {}
    blocked, zex = set(zs.get("blocked") or []), zs.get("exempt") or {}
    zone = np.array([I.zone_of(x) for x in ind["market"]["btc_dist200"].reindex(ind["close"].index).values], dtype=object)
    floor = float(G.get("min_atr_pct") or 0)
    lively = (np.asarray(ind["atr_pct"].values, dtype=float) >= floor) if floor and "atr_pct" in ind else np.ones(shape, dtype=bool)
    br = P.get("breadth") or {}
    kmin, own = int(br.get("min_coins") or 0), set(br.get("exempt") or {})
    kept, rest = np.zeros(shape, dtype=bool), np.zeros(shape, dtype=bool)      # with a quiet-day record of its own, and without
    for sid, plan in S.all_plans(ind, P).items():
        try:
            m = np.asarray(plan["mask"].values, dtype=bool)
        except Exception:
            continue
        mc = (P.get("strategies", {}).get(sid) or {}).get("market_conditions")
        if mc:
            m = m & np.isin(cond, list(mc))[:, None]
        for tier, tab, cells in (("core", table, core), ("wide", tw, ~core)):
            x = m & cells
            if table or tw:
                ok = np.array([((tab.get(sid) or {}).get(c) or {}).get("grade") == "A+" for c in cond], dtype=bool)
                x = x & ok[:, None]
            if blocked:
                free = np.array([(z not in blocked) or (f"{sid}|{tier}" in (zex.get(z) or {})) for z in zone], dtype=bool)
                x = x & free[:, None]
            x = x & lively
            if f"{sid}|{tier}" in own:
                kept |= x
            else:
                rest |= x
    aplus = kept | rest
    day_coins = aplus.sum(axis=1)                                # coins with an A+ setup that day, as the scanner counts them
    if kmin:
        rest = rest & ~(day_coins < kmin)[:, None]
    m = kept | rest
    wide = m.copy()
    for k in (1, 2):
        wide[k:] |= m[:-k]
        wide[:-k] |= m[k:]
    return {"wide": wide, "aplus": aplus, "day_coins": day_coins, "min_coins": kmin}


def mine(data_dir, state_dir=None, top: int = 25, thin: str | None = None) -> dict:
    st = load_state(state_dir)
    P = S.params_with_defaults(st.get("params")) if st.get("params") else S.load_params(None)
    ind, *_ = C.load_ind(data_dir, P)
    ev = rules.evaluator(ind)
    dates = ind["close"].index
    cond = I.condition_series(ind["market"]).reindex(dates)
    ci = cond.map({c: i for i, c in enumerate(I.CONDITIONS)}).fillna(-1).astype(int).values
    per = (dates >= pd.Timestamp(P["split"])).astype(int)
    key_day = np.where(ci >= 0, per * 4 + ci, -1)                       # 0..3 training, 4..7 unseen
    years = dates.year.values
    book = book_mask(ind, P)
    cm = {k: ev.mask(v).values for k, v in COIN.items()}
    mm = {k: (np.ones(ind["close"].shape, dtype=bool) if v is None else ev.mask(v).values) for k, v in MARKET.items()}
    counts = {c: int((cond == c).sum()) for c in I.CONDITIONS}
    if thin is None:
        gt = P.get("grade_table") or {}
        per_c = {c: sum(1 for s_ in gt.values() if (s_.get(c) or {}).get("grade") == "A+") for c in I.CONDITIONS}
        thin = min(per_c, key=per_c.get) if gt else "bull_calm"
    out, T = [], len(dates)
    day_of = np.repeat(np.arange(T)[:, None], ind["close"].shape[1], axis=1)
    for ename, entry in PLANS.items():
        R = returns_matrix(ind, P, entry)
        ok = np.isfinite(R) & (key_day[:, None] >= 0)
        for names in itertools.chain(((a,) for a in COIN), itertools.combinations(COIN, 2)):
            base = ok.copy()
            for n_ in names:
                base &= cm[n_]
            if base.sum() < 150:
                continue
            for mname, mk in mm.items():
                m = base & mk
                if m.sum() < 120:
                    continue
                r, d = R[m], day_of[m]
                k = key_day[d]
                n = np.bincount(k, minlength=8)
                w = np.bincount(k, weights=(r > 0), minlength=8)
                s = np.bincount(k, weights=r, minlength=8)
                dsum, dn = np.bincount(d, weights=r, minlength=T), np.bincount(d, minlength=T)
                has = dn > 0
                dk = key_day[has]
                days = np.bincount(dk, minlength=8)
                dwin = np.bincount(dk, weights=(dsum[has] / dn[has] > 0), minlength=8)
                cells, won = {}, []
                for i, c in enumerate(I.CONDITIONS):
                    row, passed = {}, True
                    for pi, pn in enumerate(("train", "unseen")):
                        q, B = pi * 4 + i, BAR[pn]
                        nn = int(n[q])
                        row[pn] = {"n": nn, "days": int(days[q]), "win": round(float(w[q] / nn), 3) if nn else None, "avg": round(float(s[q] / nn), 4) if nn else None,
                                   "day_win": round(float(dwin[q] / days[q]), 3) if days[q] else None}
                        passed &= bool(nn >= B["n"] and days[q] >= B["days"] and w[q] / nn >= B["win"] and s[q] / nn > B["avg"] and dwin[q] / days[q] >= B["day"])
                    cells[c] = row
                    if passed:
                        won.append(c)
                if len(won) < 3 and thin not in won:
                    continue
                nov = m & ~book
                rn, pn_ = R[nov], per[day_of[nov]]
                novel = {p_: {"n": int((pn_ == i_).sum()), "win": round(float((rn[pn_ == i_] > 0).mean()), 3) if (pn_ == i_).any() else None,
                              "avg": round(float(rn[pn_ == i_].mean()), 4) if (pn_ == i_).any() else None} for i_, p_ in enumerate(("train", "unseen"))}
                yr = years[d]
                by_year = {int(y): [int((yr == y).sum()), round(float((r[yr == y] > 0).mean()), 2)] for y in np.unique(yr) if (yr == y).sum() >= 15}
                conds = ["is_core > 0.5"] + [COIN[x] for x in names] + ([MARKET[mname]] if MARKET[mname] else [])
                out.append({"coin": list(names), "market": mname, "plan": ename, "conditions_won": won, "wins_thinnest": thin in won,
                            "overlap_with_book": round(1 - float(nov.sum()) / float(m.sum()), 2), "novel": novel,
                            "all": {"train": {"n": int(n[:4].sum()), "win": round(float(w[:4].sum() / max(1, n[:4].sum())), 3), "avg": round(float(s[:4].sum() / max(1, n[:4].sum())), 4)},
                                    "unseen": {"n": int(n[4:].sum()), "win": round(float(w[4:].sum() / max(1, n[4:].sum())), 3), "avg": round(float(s[4:].sum() / max(1, n[4:].sum())), 4)}},
                            "by_condition": cells, "by_year": by_year, "worst_year_win": min((v[1] for v in by_year.values()), default=None),
                            "spec_conditions": conds, "spec_plan": entry, "_mask": m})
    # rank: new trades first (a candidate the book already owns is worth nothing), then breadth, then the weaker period's win rate
    def score(x):
        nv = x["novel"]
        nw = min(nv["train"]["win"] or 0, nv["unseen"]["win"] or 0) if min(nv["train"]["n"], nv["unseen"]["n"]) >= 20 else 0
        return (x["overlap_with_book"] < 0.7 and nw >= 0.62, len(x["conditions_won"]), nw, min(x["all"]["train"]["win"], x["all"]["unseen"]["win"]))
    out.sort(key=score, reverse=True)
    kept = []
    for x in out:                                   # near-copies of a better candidate add nothing
        if all((x["_mask"] & y["_mask"]).sum() / max(1, min(x["_mask"].sum(), y["_mask"].sum())) < 0.7 for y in kept):
            kept.append(x)
        if len(kept) >= top:
            break
    for x in kept:
        x.pop("_mask")
        x["new_to_book"] = bool(score(x)[0])
    return {"bar_date": str(dates[-1].date()), "tried": len(COIN) + len(COIN) * (len(COIN) - 1) // 2, "market_states": len(MARKET), "passed": len(out),
            "thinnest_condition": thin, "days_per_condition": counts, "candidates": kept,
            "how_to_read": "Each candidate cleared the bar in conditions_won in the training years AND on unseen data. new_to_book = under 70% of its trades are already taken "
                           "by live strategies and the trades the book does not take won 62%+ in both periods. Thousands of combinations were tried, so distrust a candidate "
                           "with a weak year (worst_year_win), few separate days or a thin novel record. Test the best with engine.research test: spec conditions = spec_conditions, "
                           "and the entry, exit, stop, target and max_hold in spec_plan."}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--state", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--top", type=int, default=25)
    a = ap.parse_args()
    res = mine(a.data, a.state, a.top)
    o = pathlib.Path(a.out)
    o.mkdir(parents=True, exist_ok=True)
    (o / "mined.json").write_text(json.dumps(res, indent=1, default=str))
    brief = [{"coin": c["coin"], "market": c["market"], "plan": c["plan"], "won": c["conditions_won"], "new_to_book": c["new_to_book"], "overlap": c["overlap_with_book"],
              "train": c["all"]["train"], "unseen": c["all"]["unseen"], "novel": c["novel"], "worst_year_win": c["worst_year_win"]} for c in res["candidates"]]
    print(json.dumps({"file": str((o / "mined.json").resolve()), "passed": res["passed"], "thinnest_condition": res["thinnest_condition"], "candidates": brief}, default=str))
