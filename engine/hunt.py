"""The hunter: a wide, systematic search for A+ strategies, every market condition first, today's market second.

The miner (engine/mine.py) screens one or two coin states with one market state, on core coins only, under four
trade plans. The hunter widens all three:

* every coin the desk scans (core and wider list), scored per tier, because each tier is graded on its own record;
* a grid of trade plans built for win rate first: near profit targets (0.5 to 1.5 ATR) with a time limit and a wide
  stop, beside the desk's standard exit, the quick exit and deeper bids;
* three goals, in the user's order: (1) all-weather: clears the A+ screen in three or more of the four market
  conditions in the training years AND on unseen data; (2) today's market: clears it in today's condition and Bitcoin
  zone, both periods, and still wins without its best tenth of signal days (the test a zone exemption must pass, so
  a strategy found here can alert while the zone is blocked); (3) near misses (grade A territory) worth a variant.

  python -m engine.hunt --data DATA [--state STATE] --out OUT [--top 30] [--plans all|fast]

It is a screen: with hundreds of thousands of combinations tried, some pass by luck. Every candidate is printed as a
ready spec for `engine.research test`, which re-judges it under the live-trading checks; candidates are ranked on the
weaker of the two periods and thinned so near-copies of a better one are dropped.
"""
from __future__ import annotations

import argparse
import itertools
import json
import pathlib
import time

import numpy as np
import pandas as pd

from . import calibrate as C, indicators as I, rules, strategies as S
from .mine import COIN, MARKET, book_cover, returns_matrix
from .portfolio import load_state

ENTRIES = {"close": {"kind": "limit_next", "price": "close"}, "deep": {"kind": "limit_next", "price": "close - 0.3*atr10"},
           "open": {"kind": "open_next"}}
EXITS_ = {  # name: (dynamic exit, target ATR, stop ATR, max hold days)
    # Since 3 Dec 2026 every plan must be able to pay for its own stop (the payoff rule): a target of 0.5 or 0.75 ATR
    # against a stop 3 ATR away needs 84-89% wins to break even after fees and can never grade A+, so those two plans
    # are gone and near targets come with stops close enough to make sense (breakeven 61-78% on a coin moving 8% a day).
    "t0.5/s1/3d": ("none", 0.5, 1.0, 3), "t0.75/s1.5/4d": ("none", 0.75, 1.5, 4), "t1/s1.5/5d": ("none", 1.0, 1.5, 5), "t1/s2/3d": ("none", 1.0, 2.0, 3),
    "t1.5/s2/6d": ("none", 1.5, 2.0, 6), "t1/s3/5d": ("none", 1.0, 3.0, 5), "t1.5/s3/6d": ("none", 1.5, 3.0, 6),
    "sma5": ("sma5", 2.5, 2.5, 6), "prev-high": ("prev_high", 1.5, 3.0, 5)}
FAST = {"close": ["t0.75/s1.5/4d", "t1/s1.5/5d", "t1.5/s2/6d", "sma5", "prev-high"], "deep": ["t0.75/s1.5/4d", "sma5"], "open": ["t0.75/s1.5/4d", "sma5"]}
P_CAP = 0.83             # win odds above this were not delivered on unseen data (calibrate.payoff_fields)
BAR = {"train": dict(n=25, days=10, win=0.66, avg=0.004, day=0.55), "unseen": dict(n=15, days=8, win=0.64, avg=0.004, day=0.52)}
NEAR = {"train": dict(n=25, days=10, win=0.60, avg=0.002, day=0.50), "unseen": dict(n=15, days=8, win=0.58, avg=0.002, day=0.48)}
ROBUST = dict(drop=0.10, win=0.62)


def plans(which: str = "all") -> dict:
    out = {}
    for en, entry in ENTRIES.items():
        for xn, (dyn, tg, sp, hold) in EXITS_.items():
            if which == "fast" and xn not in FAST[en]:
                continue
            out[f"{en}|{xn}"] = {"entry": entry, "exit": dyn, "target": {"atr": tg}, "stop": {"atr": sp}, "max_hold": hold}
    return out


def plan_breakeven(plan: dict, atr_pct: float = 0.08, maker: float = 0.005, taker: float = 0.009) -> float:
    """The win rate a plan's ticket needs to break even after fees if every loser ran to the stop, on a coin with a
    typical daily range. A plan with a signal exit is read at its target too, which is generous to it."""
    from .backtest import breakeven
    fee_in = taker if (plan.get("entry") or {}).get("kind") == "open_next" else maker
    return breakeven(1.0, 1 - float(plan["stop"]["atr"]) * atr_pct, 1 + float(plan["target"]["atr"]) * atr_pct, fee_in, maker, taker)


def _passes(nn, days, w, s, dw, B) -> bool:
    return bool(nn >= B["n"] and days >= B["days"] and w / nn >= B["win"] and s / nn > B["avg"] and dw / max(days, 1) >= B["day"]) if nn else False


def hunt(data_dir, state_dir=None, top: int = 30, which: str = "all", log=print, holdout: str | None = None) -> dict:
    st = load_state(state_dir)
    P = S.params_with_defaults(st.get("params")) if st.get("params") else S.load_params(None)
    ind, *_ = C.load_ind(data_dir, P)
    ev = rules.evaluator(ind)

    def _holdout(R, okh, names, mname):
        """The candidate's record on the held-out days, overall and in today's market (never used to choose it)."""
        if not holdout:
            return None
        m = okh.copy()
        for n_ in names:
            m &= cm[n_]
        if mm[mname] is not None:
            m &= mm[mname].reshape(m.shape)
        out = {}
        for lab, dm in (("all", np.ones(T, dtype=bool)), ("today_market", now_all)):
            mm_ = m & dm[:, None]
            r = R[mm_]
            dd = np.nonzero(mm_)[0]
            out[lab] = {"n": int(r.size), "days": int(np.unique(dd).size), "win": round(float((r > 0).mean()), 3) if r.size else None,
                        "avg": round(float(r.mean()), 4) if r.size else None}
        return out
    dates = ind["close"].index
    T, N = ind["close"].shape
    cond = I.condition_series(ind["market"]).reindex(dates)
    ci = cond.map({c: i for i, c in enumerate(I.CONDITIONS)}).fillna(-1).astype(int).values
    zone = np.array([I.zone_of(x) for x in ind["market"]["btc_dist200"].reindex(dates).values], dtype=object)
    now_c, now_z = str(cond.iloc[-1]), str(zone[-1])
    per = (dates >= pd.Timestamp(P["split"])).astype(int)
    hold = np.zeros(T, dtype=bool) if not holdout else (dates >= pd.Timestamp(holdout))
    # with a holdout, the screen never sees those days: candidates are chosen on the rest and then judged on the holdout
    key_day = np.where((ci >= 0) & ~hold, per * 4 + ci, -1)                 # 0..3 training, 4..7 unseen
    now_all = (cond.values == now_c) & (zone == now_z)
    now_day = now_all & ~hold
    core = np.asarray(ind["is_core"].values, dtype=bool)
    liquid = np.asarray(ind["liquid"].values, dtype=bool)
    floor = float((P.get("grading") or {}).get("min_atr_pct") or 0)
    if floor and "atr_pct" in ind:                       # hunt where setups are served: calm coins cannot be A+ (calibrate.calm_coin)
        liquid = liquid & (np.nan_to_num(np.asarray(ind["atr_pct"].values, dtype=float), nan=0.0) >= floor)
    cover = book_cover(ind, P)
    book = cover["wide"]
    # The quiet-day rule (4 Dec 2026): with a number in force, a lead's signals on days when fewer coins qualify would go
    # to the watchlist unless the lead has a quiet-day record of its own, so they are not new setups. The hunt counts
    # overlap on the signals the rule would let through, the way the research test does (research.sendable_overlap).
    kq = int(cover.get("min_coins") or 0)
    day_coins = np.asarray(cover["day_coins"], dtype=float)
    pre_f = cover["aplus"].ravel()
    Gq = P.get("grading") or {}
    q_win, q_watch = float(Gq.get("aplus_win", 0.66)), float(Gq.get("watch_win", 0.58))
    cm = {k: np.asarray(ev.mask(v).values, dtype=bool) for k, v in COIN.items()}
    mm = {k: (None if v is None else np.asarray(ev.mask(v).values, dtype=bool).ravel()) for k, v in MARKET.items()}
    book_f = book.ravel()
    years = dates.year.values
    found, near, tried = [], [], 0
    for pname, plan in plans(which).items():
        t0 = time.time()
        be_plan = plan_breakeven(plan)
        if be_plan > P_CAP:                       # no record can make such a plan A+
            log(f"{pname}: skipped, it needs {100 * be_plan:.0f}% wins to break even")
            continue
        BP = {pn: {**BAR[pn], "win": max(BAR[pn]["win"], be_plan)} for pn in BAR}      # the win bar is never under the plan's breakeven
        R = returns_matrix(ind, P, plan, universe_cond="close > 0")
        Rf = R.ravel()
        ok_h = np.isfinite(R) & liquid & hold[:, None]
        ok = np.isfinite(R) & liquid & (key_day[:, None] >= 0)
        for tier_name, tier_m in (("core", core), ("wide", ~core)):
            okt = ok & tier_m
            for names in itertools.chain(((a,) for a in COIN), itertools.combinations(COIN, 2)):
                base = okt & cm[names[0]] if len(names) == 1 else okt & cm[names[0]] & cm[names[1]]
                idx0 = np.flatnonzero(base)
                if idx0.size < 120:
                    continue
                r0, d0 = Rf[idx0], idx0 // N
                for mname, mk in mm.items():
                    sel = None if mk is None else mk[idx0]
                    idx = idx0 if sel is None else idx0[sel]
                    tot = int(idx.size)
                    if tot < 100:
                        continue
                    tried += 1
                    r, d = (r0, d0) if sel is None else (r0[sel], d0[sel])
                    k = key_day[d]
                    n = np.bincount(k, minlength=8)
                    w = np.bincount(k, weights=(r > 0), minlength=8)
                    s = np.bincount(k, weights=r, minlength=8)
                    dsum, dn = np.bincount(d, weights=r, minlength=T), np.bincount(d, minlength=T)
                    has = dn > 0
                    dk = key_day[has]
                    days = np.bincount(dk, minlength=8)
                    dwin = np.bincount(dk, weights=(dsum[has] / dn[has] > 0), minlength=8)
                    won, near_won = [], []
                    for i, c in enumerate(I.CONDITIONS):
                        a = [_passes(int(n[q]), int(days[q]), w[q], s[q], dwin[q], BP[pn]) for pn, q in (("train", i), ("unseen", 4 + i))]
                        b = [_passes(int(n[q]), int(days[q]), w[q], s[q], dwin[q], NEAR[pn]) for pn, q in (("train", i), ("unseen", 4 + i))]
                        if all(a):
                            won.append(c)
                        elif all(b):
                            near_won.append(c)
                    # today's market: same condition AND same Bitcoin zone, both periods, and without its best days
                    nm = now_day[d]
                    now_ok, now = False, None
                    if nm.sum() >= 40:
                        pp = per[d[nm]]
                        cells = {}
                        good = True
                        for pi, pn in enumerate(("train", "unseen")):
                            sel = pp == pi
                            rr, dd = r[nm][sel], d[nm][sel]
                            if not len(rr):
                                good = False
                                cells[pn] = {"n": 0}
                                continue
                            ds = pd.Series(rr).groupby(dd).mean()
                            cells[pn] = {"n": int(len(rr)), "days": int(ds.size), "win": round(float((rr > 0).mean()), 3), "avg": round(float(rr.mean()), 4),
                                         "day_win": round(float((ds > 0).mean()), 3)}
                            good &= _passes(len(rr), ds.size, float((rr > 0).sum()), float(rr.sum()), float((ds > 0).sum()), BP[pn])
                        rr_all, dd_all = r[nm], d[nm]
                        dsum_now = pd.Series(rr_all).groupby(dd_all).sum().sort_values(ascending=False)
                        drop = set(dsum_now.index[:max(1, int(round(ROBUST["drop"] * dsum_now.size)))])
                        keep = ~np.isin(dd_all, list(drop))
                        rb = rr_all[keep]
                        cells["without_best_days"] = {"n": int(len(rb)), "win": round(float((rb > 0).mean()), 3) if len(rb) else None,
                                                      "avg": round(float(rb.mean()), 4) if len(rb) else None}
                        now_ok = bool(good and len(rb) >= 20 and (rb > 0).mean() >= ROBUST["win"] and rb.mean() > 0)
                        now = cells
                    is_aw = len(won) >= 3
                    if not (is_aw or now_ok or len(won) + len(near_won) >= 3 or (now_c in won)):
                        continue
                    quiet_days, send = None, np.ones(idx.size, dtype=bool)
                    if kq:
                        newc = np.bincount(d[~pre_f[idx]], minlength=T)        # coins this lead would add to the day's count
                        qd = (day_coins[d] + newc[d]) < kq
                        rq, dq_, pq = r[qd], d[qd], per[d[qd]]

                        def qcell(i):
                            m_ = pq == i
                            return {"n": int(m_.sum()), "days": int(np.unique(dq_[m_]).size), "win": round(float((rq[m_] > 0).mean()), 3) if m_.any() else None,
                                    "avg": round(float(rq[m_].mean()), 4) if m_.any() else None}
                        qt, qu = qcell(0), qcell(1)
                        own = bool(rq.size >= 40 and np.unique(dq_).size >= 15 and qt["n"] >= 10 and qu["n"] >= 5 and (rq > 0).mean() >= q_win
                                   and qt["win"] >= q_watch and qu["win"] >= q_watch and rq.mean() > 0.004)
                        if own:                                                # ...and still winning without its best tenth of days, as the rule asks
                            dsum_q = pd.Series(rq).groupby(dq_).sum().sort_values(ascending=False)
                            rbq = rq[~np.isin(dq_, list(dsum_q.index[:max(1, int(round(ROBUST["drop"] * dsum_q.size)))]))]
                            own = bool(len(rbq) >= 10 and (rbq > 0).mean() >= q_watch and rbq.mean() > 0)
                        quiet_days = {"min_coins": kq, "share": round(float(qd.mean()), 3), "train": qt, "unseen": qu, "own_record": own}
                        if not own:
                            send = ~qd
                    tot_s = int(send.sum())
                    novi = idx[~book_f[idx] & send]
                    rn, pn_ = Rf[novi], per[novi // N]
                    yr = years[d]
                    by_year = {int(y): [int((yr == y).sum()), round(float((r[yr == y] > 0).mean()), 2)] for y in np.unique(yr) if (yr == y).sum() >= 15}
                    rec = {"tier": tier_name, "coin": list(names), "market": mname, "plan": pname, "conditions_won": won, "conditions_near": near_won,
                           "now_ready": now_ok, "now": now, "all_weather": is_aw, "breakeven": round(be_plan, 3),
                           "overlap_with_book": round(1 - float(novi.size) / float(tot_s), 2) if tot_s else 1.0,
                           "overlap_all_signals": round(1 - float((~book_f[idx]).sum()) / float(tot), 2), "sendable": tot_s, "quiet_days": quiet_days,
                           "novel": {p_: {"n": int((pn_ == i_).sum()), "win": round(float((rn[pn_ == i_] > 0).mean()), 3) if (pn_ == i_).any() else None}
                                     for i_, p_ in enumerate(("train", "unseen"))},
                           "all": {pn: {"n": int(n[q0:q0 + 4].sum()), "win": round(float(w[q0:q0 + 4].sum() / max(1, n[q0:q0 + 4].sum())), 3),
                                        "avg": round(float(s[q0:q0 + 4].sum() / max(1, n[q0:q0 + 4].sum())), 4)} for pn, q0 in (("train", 0), ("unseen", 4))},
                           "by_condition": {c: {pn: {"n": int(n[q]), "win": round(float(w[q] / n[q]), 3) if n[q] else None, "avg": round(float(s[q] / n[q]), 4) if n[q] else None,
                                                     "days": int(days[q])} for pn, q in (("train", i), ("unseen", 4 + i))} for i, c in enumerate(I.CONDITIONS)},
                           "by_year": by_year, "worst_year_win": min((v[1] for v in by_year.values()), default=None),
                           "spec_conditions": ([] if tier_name == "wide" else ["is_core > 0.5"]) + [COIN[x] for x in names] + ([MARKET[mname]] if MARKET[mname] else []),
                           "spec_plan": plan, "_idx": idx, "_hold": _holdout(R, ok_h & tier_m, names, mname)}
                    (found if (is_aw or now_ok or now_c in won) else near).append(rec)
        log(f"{pname}: {round(time.time() - t0)} s, {len(found)} found, {len(near)} near so far")

    def weaker(x, cs=None):
        cs = cs or x["conditions_won"] or x["conditions_near"]
        vals = [min(x["by_condition"][c]["train"]["win"] or 0, x["by_condition"][c]["unseen"]["win"] or 0) for c in cs] or [0]
        return float(np.mean(vals))

    def thin(lst, key, k):
        lst = sorted(lst, key=key, reverse=True)
        kept = []
        for x in lst:
            if all(np.intersect1d(x["_idx"], y["_idx"], assume_unique=True).size / max(1, min(x["_idx"].size, y["_idx"].size)) < 0.6 for y in kept):
                kept.append(x)
            if len(kept) >= k:
                break
        return kept

    def held_on_holdout(x):
        """The holdout record clears the A+ win bar AND the plan's own breakeven, with a real average trade."""
        ha = ((x.get("_hold") or x.get("holdout") or {}).get("all")) or {}
        return bool(ha.get("n", 0) >= 15 and (ha.get("win") or 0) >= max(0.66, x["breakeven"]) and (ha.get("avg") or 0) >= 0.004)
    # win rate first, then what the trade earns for what it risks: the margin of its weaker win rate over its breakeven
    edge = lambda x, cs=None: round(weaker(x, cs) - x["breakeven"], 3)
    # Novel first (3 Dec 2026): leads the book does not already trade (under half of their signals fall on setups the
    # book actually sends, see mine.book_mask), the ones that held on the holdout ahead of the rest. On 3 Dec all 7
    # held leads were 93-99% the book's own by the old measure (any live signal) and the four tested came back
    # redundant, so the lists below now come second.
    # 4 Dec 2026: a lead with a quiet-day record of its own is the only kind that adds setups on a quiet day, so it goes
    # ahead of the others, and a lead with fewer than 40 signals the rule would let through is not listed as novel.
    own_q = lambda x: bool((x.get("quiet_days") or {}).get("own_record"))
    novel = thin([x for x in found if x["overlap_with_book"] < 0.5 and x.get("sendable", 0) >= 40],
                 lambda x: (held_on_holdout(x) if holdout else False, own_q(x), len(x["conditions_won"]), round(weaker(x), 2), edge(x), -x["overlap_with_book"]), top)
    aw = thin([x for x in found if x["all_weather"]], lambda x: (len(x["conditions_won"]), x["overlap_with_book"] < 0.7, round(weaker(x), 2), edge(x), x["all"]["unseen"]["avg"]), top)
    nowl = thin([x for x in found if x["now_ready"]], lambda x: (min(x["now"]["train"]["win"], x["now"]["unseen"]["win"]), x["now"]["without_best_days"]["win"] or 0), top)
    cur = thin([x for x in found if now_c in x["conditions_won"] and not x["all_weather"]],
               lambda x: (x["overlap_with_book"] < 0.7, weaker(x, [now_c]), x["by_condition"][now_c]["unseen"]["avg"] or 0), top)
    nr = thin(near, lambda x: (len(x["conditions_won"]) + len(x["conditions_near"]), weaker(x)), top)
    for lst in (novel, aw, nowl, cur, nr):
        for x in lst:
            x.pop("_idx", None)
            if "holdout" not in x:
                x["holdout"] = x.pop("_hold", None)
            x["held"] = held_on_holdout(x) if x["holdout"] else None
    for x in found + near:
        x.pop("_hold", None) if "holdout" in x else None
    return {"bar_date": str(dates[-1].date()), "holdout_from": holdout, "market_now": {"condition": now_c, "zone": now_z, "days_like_today": int(now_day.sum())},
            "combinations_tried": tried, "found": len(found), "near": len(near),
            "novel": novel, "all_weather": aw, "today": nowl, "current_condition": cur, "near_misses": nr,
            "how_to_read": "novel: leads the book does not already trade (under half of their signals fall within two days of a setup the book actually sends for that coin: "
                           "A+ in that market, outside blocked zones, not a calm coin, not a quiet day), held ones first, then those with a quiet-day record of "
                           "their own: read these first, they are where new setups come from. overlap_with_book uses that same measure in every list, and counts only "
                           "the signals the quiet-day rule would let through (sendable): a lead's signals on days with fewer coins than the rule asks for go to the "
                           "watchlist unless quiet_days.own_record is true (its record on such days clears the bar in both periods and without its best tenth of days), "
                           "so they are not new setups; overlap_all_signals is the same share over every signal. all_weather: cleared the A+ screen in 3+ market conditions in the training years and on unseen data. today: cleared it in today's exact "
                           "condition and Bitcoin zone in both periods and still wins without its best tenth of days (the zone-exemption test), so it could alert now. "
                           "current_condition: clears today's condition (any zone). near_misses: grade-A territory in 3+ conditions, worth a variant. Every candidate "
                           "must still pass engine.research test: conditions = spec_conditions; entry, exit, stop, target, max_hold from spec_plan. "
                           "breakeven: the win rate the plan's ticket needs after fees if every loser ran to the stop; the screen's win bar is never under it. "
                           "held: the holdout record (15+ trades) wins at least 66% and at least the breakeven, at +0.4% a trade or more: only held leads are worth testing."}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--state", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--plans", default="all", choices=["all", "fast"])
    ap.add_argument("--holdout", default=None, help="YYYY-MM-DD: the screen never sees these days; candidates are then judged on them")
    a = ap.parse_args()
    o = pathlib.Path(a.out)
    o.mkdir(parents=True, exist_ok=True)
    res = hunt(a.data, a.state, a.top, a.plans, log=lambda s: print(s, flush=True), holdout=a.holdout)
    (o / "hunt.json").write_text(json.dumps(res, indent=1, default=str))
    brief = {k: [{"tier": c["tier"], "coin": c["coin"], "market": c["market"], "plan": c["plan"], "won": c["conditions_won"], "overlap": c["overlap_with_book"],
                  "train": c["all"]["train"], "unseen": c["all"]["unseen"], "now": c["now"]} for c in res[k][:8]] for k in ("all_weather", "today", "current_condition")}
    print(json.dumps({"file": str((o / "hunt.json").resolve()), "tried": res["combinations_tried"], "found": res["found"], "market_now": res["market_now"], **brief}, default=str))
