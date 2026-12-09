"""Backtests, parameter selection, grading and the report the dashboard shows.

  python -m engine.calibrate backtest --data D [--state S] --out O    full calibration (weekly, and at set-up)

Method: each strategy's small parameter grid is searched on the training years only (before
strategies.SPLIT); the chosen setting is then judged once on unseen data. A strategy trades live only
while it passes strategies.ENABLE_RULE, overall or as a specialist in named market conditions.
Grading is by evidence: a setup is A+ when its strategy's record in today's market condition is strong
in training AND on unseen data. Everything is after fees.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib

import numpy as np
import pandas as pd

from . import backtest as bt
from . import data as D
from . import indicators as I
from . import rules, strategies as S

SPECIALIST = {"train_win": 0.62, "train_pf": 1.30, "train_n": 30, "oos_win": 0.58, "oos_pf": 1.10, "oos_n": 12}
WEAK = {"win": 0.50, "train_n": 30, "oos_n": 10}
WIDE_SPLIT = "2025-01-01"     # the wider list has little history before 2023: its own check splits its record here
TOPUP = {"floors": (0.58, 0.60, 0.62, 0.64, 0.66, 0.68, 0.70), "win": 0.62, "avg": 0.004, "pf": 1.25, "min_trades": 40}
DV_BANDS = [(75_000, 100_000, "$75-100K"), (100_000, 150_000, "$100-150K"), (150_000, 250_000, "$150-250K"), (250_000, 500_000, "$250-500K"),
            (500_000, 2_000_000, "$0.5-2M"), (2_000_000, 1e15, "core $2M+")]
FLOORS = [75_000, 100_000, 150_000, 250_000, 500_000]      # the liquidity floors the weekly probe may move between, one step at a time
FLOOR_RULE = {"lower_win": 0.72, "lower_avg": 0.015, "lower_n": 150, "lower_days": 40, "raise_win": 0.62, "raise_n": 100}


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_ind(data_dir, P=None):
    w, part, meta = D.load_daily(data_dir)
    min_dv = float(((P or {}).get("universe") or {}).get("min_dv") or I.MIN_DV)
    ind = I.compute(w, D.load_fng(data_dir), min_dv=min_dv)
    return ind, w, part, meta


def split_trades(tr: pd.DataFrame, split: str):
    if tr is None or tr.empty:
        return tr, tr
    cut = pd.Timestamp(split)
    return tr[tr["signal_date"] < cut], tr[tr["signal_date"] >= cut]


BOOK_MAX_KB = 220        # no single document of the strategy book may pass this (since 3 Dec it is stored in parts, engine/book.py, so only a main document that outgrows its layout can reach it)


def wide_only(spec: dict) -> bool:
    """A strategy written for the wider list alone (its conditions say "is_core < 0.5"). Since 2 Dec 2026 it is chosen,
    switched on and graded on the wider list's own record, training years and unseen data alike; before, every
    strategy was judged on the core list only, so a wider-list idea had no trades to be judged on and never alerted."""
    return any(str(c).replace(" ", "") == "is_core<0.5" for c in ((spec or {}).get("conditions") or []))


def main_tier(spec: dict) -> str:
    return "wide" if wide_only(spec) else "core"


def tier_of(tr: pd.DataFrame, tier: str) -> pd.DataFrame:
    return tr[tr["tier"] == tier] if tr is not None and len(tr) and "tier" in tr else tr


def pick_combo(spec: dict, ind: dict, P: dict, b: dict):
    """Grid search on the core list's training years only. Win rate first, with floors that keep it honest."""
    best, tried = None, []
    for pr in rules.combos(spec):
        try:
            plan = rules.build_plan(spec, ind, P, b, pr, name=spec["id"])
            tr = bt.simulate(plan, ind, P["costs"], include_unfilled=True, manage=P.get("manage"))
        except Exception as e:
            tried.append({"params": pr, "error": str(e)[:120]})
            continue
        a, _ = split_trades(tier_of(tr, main_tier(spec)), P["split"])
        st = bt.stats(a) if a is not None and len(a) else {"trades": 0}
        ok = st.get("trades", 0) >= S.ENABLE_RULE["train_n"] and (st.get("fill_rate") or 0) >= 0.30
        obj = (st.get("win_rate", 0) + 0.02 * min(3.0, 100 * st.get("avg_ret", 0))
               + (0.0 if (st.get("profit_factor") or 0) >= 1.2 else -0.15)) if ok else -1 + 0.001 * st.get("trades", 0)
        tried.append({"params": pr, "trades": st.get("trades", 0), "win_rate": st.get("win_rate"), "avg_ret": st.get("avg_ret"),
                      "profit_factor": st.get("profit_factor"), "fill_rate": st.get("fill_rate")})
        if best is None or obj > best[0]:
            best = (obj, pr, tr)
    if best is None:
        return dict(spec.get("params") or {}), pd.DataFrame(), tried
    return best[1], best[2], tried


def cell_ok(tr_c: dict, te_c: dict, q=SPECIALIST) -> bool:
    return bool((tr_c.get("trades", 0) >= q["train_n"] and (tr_c.get("win_rate") or 0) >= q["train_win"]
                 and (tr_c.get("profit_factor") or 9) >= q["train_pf"] and te_c.get("trades", 0) >= q["oos_n"]
                 and (te_c.get("win_rate") or 0) >= q["oos_win"] and (te_c.get("profit_factor") or 9) >= q["oos_pf"]))


def evaluate(spec: dict, ind: dict, P: dict, b: dict) -> dict:
    """One strategy end to end: parameters chosen and judged on the core list (training years, then unseen data),
    per market condition, with the wider list's own record alongside."""
    pr, tr, tried = pick_combo(spec, ind, P, b)
    core = tier_of(tr, main_tier(spec))           # the wider list for a wider-list strategy, else the core list
    a, o = split_trades(core, P["split"])
    st_a, st_o = (bt.stats(a) if a is not None and len(a) else {"trades": 0}), (bt.stats(o) if o is not None and len(o) else {"trades": 0})
    ok, checks, reason = S.enable_checks(st_a, st_o)
    bc_a, bc_o = (bt.by_condition(a) if len(tr) else {}), (bt.by_condition(o) if len(tr) else {})
    conds, mode = [], "off"
    if ok:
        mode = "all"   # trade everywhere except conditions where it is clearly weak in both periods
        weak = [c for c in I.CONDITIONS if bc_a.get(c, {}).get("trades", 0) >= WEAK["train_n"] and bc_a[c]["win_rate"] < WEAK["win"]
                and bc_o.get(c, {}).get("trades", 0) >= WEAK["oos_n"] and bc_o[c]["win_rate"] < WEAK["win"]]
        if weak:
            conds, mode = [c for c in I.CONDITIONS if c not in weak], "all_but_weak"
            reason += " Paused in " + ", ".join(I.CONDITION_LABEL[c].lower() for c in weak) + " (under 50% wins there in both periods)."
    else:
        good = [c for c in I.CONDITIONS if cell_ok(bc_a.get(c, {}), bc_o.get(c, {}))]
        if good:
            conds, mode, ok = good, "specialist", True
            reason = ("Specialist: fails the bar overall but passes it in " + ", ".join(I.CONDITION_LABEL[c].lower() for c in good)
                      + f" ({', '.join(f'{100 * bc_a[c]['win_rate']:.0f}% training / {100 * bc_o[c]['win_rate']:.0f}% unseen' for c in good)}). It trades only there.")
    wide = tier_of(tr, "wide")
    if conds and wide is not None and len(wide):
        wide = wide[wide["condition"].isin(conds)]
    st_w = bt.stats(wide) if wide is not None and len(wide) else {"trades": 0}
    return {"id": spec["id"], "label": spec["label"], "family": spec.get("family"), "about": spec.get("about"), "params": pr,
            "enabled": bool(ok), "mode": mode, "market_conditions": conds, "reason": reason, "checks": checks,
            "train": st_a, "oos": st_o, "wide": st_w, "by_condition": {"train": bc_a, "oos": bc_o},
            "yearly": bt.yearly(core) if len(tr) else {}, "grid": tried[:40], "rules": rules.describe({**spec, "params": {**(spec.get("params") or {}), **pr}}),
            "_trades": tr}


def payoff_fields(x: pd.DataFrame, p: float, G: dict) -> dict:
    """What a cell's trades offer for what they risk. "be" is the win rate its tickets need to break even after fees
    if every loser ran to its stop (the median over the cell's trades); "r" is what a trade earned per unit risked at
    the stop, the measure the account grows by because positions are sized by that risk. "payoff" is the A+ payoff
    rule: the win odds, never counted above what such odds have delivered on unseen data, must clear the breakeven.
    3 Dec 2026: target 0.5 ATR against a stop 3 ATR away needed 86-89% wins on records of 67-78%; twelve strategies
    built that way earned 0.05 of their risk a trade against 0.17 for the rest of the book."""
    out = {}
    if len(x) and "be" in x and x["be"].notna().any():
        be = float(x["be"].median())
        out["be"] = round(be, 3)
        out["payoff"] = bool(min(p, float(G.get("payoff_p_cap", 0.83))) >= be) if G.get("payoff_rule", True) else True
    if len(x) and "r_mult" in x and x["r_mult"].notna().any():
        out["r"] = round(float(x["r_mult"].mean()), 3)
    return out


def payoff_grades(table: dict) -> dict:
    """Apply the payoff rule to a grade table, in place: an A+ cell whose win odds do not clear its tickets' breakeven
    drops to A (watchlist) and keeps its win-rate grade as "grade_win". Run AFTER the danger zones are judged: the
    zone test keeps reading every win-rate A+ trade, so this rule can never reopen a zone by thinning its record."""
    for cells in (table or {}).values():
        for cell in cells.values():
            if cell.get("grade") == "A+" and cell.get("payoff") is False:
                cell["grade"], cell["grade_win"] = "A", "A+"
    return table


def calm_coin(g: pd.DataFrame, G: dict) -> pd.Series:
    """True for a setup on a coin whose daily range (14-day ATR over its price) is under the floor. 3 Dec 2026: A+ trades
    on coins moving under 8% a day won 67% in training and 61% of 1,396 on unseen data at +0.07% and +0.06% a trade
    (under 6% a day: 48% at -2.1%), against 74% and +3.7% and better on livelier coins; nearly every strategy shows it
    (Whole-Market Washout 60% against 81%). A bounce on a calm coin does not cover the fees."""
    floor = float(G.get("min_atr_pct") or 0)
    if not floor or "atr_pct" not in g:
        return pd.Series(False, index=g.index)
    return g["atr_pct"].astype(float) < floor


def regrade(g: pd.DataFrame, table: dict, table_wide: dict | None = None, G: dict | None = None) -> pd.DataFrame:
    """The serve rules, applied after the danger zones are judged: trades whose cell lost its A+ to the payoff rule,
    and setups on calm coins (calm_coin), drop to A. Zone columns and everything else are kept."""
    if not len(g):
        return g
    tw = table_wide or {}
    cg = [((tw if tier == "wide" else table).get(s, {}).get(c) or {}).get("grade", "B") for s, c, tier in zip(g["strategy"], g["condition"], g["tier"])]
    g = g.copy()
    g.loc[(g["grade"] == "A+") & (np.array(cg) != "A+"), "grade"] = "A"
    if G:
        g.loc[(g["grade"] == "A+") & calm_coin(g, G), "grade"] = "A"
    return g


def grade_table(trades: pd.DataFrame, split: str, G: dict, train_only: bool = False) -> dict:
    """Core list: win odds per strategy x market condition, shrunk toward the strategy's overall rate.
    {sid: {cond: {"p", "n", "days", "train", "oos", "grade"}}}. With train_only the unseen data is not used (honesty check)."""
    out = {}
    t = bt.done(trades)
    if t.empty:
        return out
    cut = pd.Timestamp(split)
    for sid, g in t.groupby("strategy"):
        src = g[g["signal_date"] < cut] if train_only else g
        base = float((src["ret"] > 0).mean()) if len(src) else 0.5
        out[sid] = {}
        for c in I.CONDITIONS:
            x = src[src["condition"] == c]
            a, o = g[(g["condition"] == c) & (g["signal_date"] < cut)], g[(g["condition"] == c) & (g["signal_date"] >= cut)]
            n, w = len(x), int((x["ret"] > 0).sum())
            days = int(x["signal_date"].nunique())
            p = (w + 20 * base) / (n + 20)
            aw, ow = (float((a["ret"] > 0).mean()) if len(a) else None), (float((o["ret"] > 0).mean()) if len(o) else None)
            avg = float(x["ret"].mean()) if n else 0.0
            dwin = float((x.groupby("signal_date")["ret"].mean() > 0).mean()) if n else 0.0     # same-day setups move together: days are the honest count
            strong = (n >= G["aplus_min_n"] and days >= G.get("aplus_min_days", 10) and p >= G["aplus_win"] and avg > 0.004 and dwin >= G.get("aplus_day_win", 0.58)
                      and (aw is None or len(a) < 10 or aw >= G["watch_win"])
                      and (train_only or (ow is not None and len(o) >= 8 and ow >= G["watch_win"])))
            grade = "A+" if strong else ("A" if p >= G["watch_win"] and avg > 0 else "B")
            out[sid][c] = {"p": round(p, 4), "n": int(n), "days": days, "day_win": round(dwin, 3), "avg_ret": round(avg, 4), "train": None if aw is None else round(aw, 3),
                           "train_n": int(len(a)), "oos": None if ow is None else round(ow, 3), "oos_n": int(len(o)), "grade": grade, **payoff_fields(x, p, G)}
    return out


def odds_map(trades: pd.DataFrame, split: str, G: dict, min_trades: int = 150) -> dict:
    """What the win odds really deliver. Cells are graded A+ on the training years only, as the desk would have graded
    them then; their predicted odds are set against what those cells won on unseen data. Bins of predicted odds
    (merged until each holds `min_trades` unseen trades) are fitted with a non-decreasing line (pool adjacent
    violators). Alerts then show the lower of the raw estimate and this map, so the odds are never higher than what
    comparable odds delivered. On 2026-12-02 cells predicted at 85%+ delivered 80% on 344 unseen trades, and the first
    28 live alerts promised 85% on average and delivered 75%."""
    t = bt.done(trades)
    if t.empty:
        return {"knots": [], "note": "no trades"}
    cut = pd.Timestamp(split)
    tab = grade_table(t, split, G, train_only=True)
    rows = []
    for sid, cells in tab.items():
        for c, cell in cells.items():
            if cell["grade"] != "A+":
                continue
            o = t[(t["strategy"] == sid) & (t["condition"] == c) & (t["signal_date"] >= cut)]
            if len(o):
                rows.append((float(cell["p"]), int(len(o)), int((o["ret"] > 0).sum())))
    if not rows:
        return {"knots": [], "note": "no A+ cell graded on the training years has unseen trades"}
    rows.sort()
    bins, cur = [], [0.0, 0, 0]                                   # [sum of p * n, n, wins]
    for p_, n_, w_ in rows:
        cur = [cur[0] + p_ * n_, cur[1] + n_, cur[2] + w_]
        if cur[1] >= min_trades:
            bins.append(cur); cur = [0.0, 0, 0]
    if cur[1]:
        if bins:
            bins[-1] = [bins[-1][0] + cur[0], bins[-1][1] + cur[1], bins[-1][2] + cur[2]]
        else:
            bins.append(cur)
    pts = [[b[0] / b[1], b[2] / b[1], b[1]] for b in bins]    # predicted, delivered, unseen trades
    i = 0                                                       # pool adjacent violators: delivered must not fall as predicted rises
    while i < len(pts) - 1:
        if pts[i][1] > pts[i + 1][1]:
            n = pts[i][2] + pts[i + 1][2]
            pts[i] = [(pts[i][0] * pts[i][2] + pts[i + 1][0] * pts[i + 1][2]) / n, (pts[i][1] * pts[i][2] + pts[i + 1][1] * pts[i + 1][2]) / n, n]
            del pts[i + 1]
            i = max(i - 1, 0)
        else:
            i += 1
    return {"knots": [[round(a, 4), round(b, 4), int(n)] for a, b, n in pts], "cells": len(rows), "unseen_trades": int(sum(r[1] for r in rows)),
            "note": "Each knot: predicted odds of A+ cells graded on the training years, what they won on unseen data, unseen trades."}


def calibrated_p(p: float, omap: dict | None) -> float:
    """The odds an alert shows: the lower of the raw estimate and what comparable odds delivered (linear between
    knots, flat beyond the ends). Without a map the raw estimate stands."""
    k = (omap or {}).get("knots") or []
    if p is None or not k:
        return p
    if p <= k[0][0]:
        d = k[0][1]
    elif p >= k[-1][0]:
        d = k[-1][1]
    else:
        j = next(i for i in range(1, len(k)) if p <= k[i][0])
        (x0, y0, _), (x1, y1, _) = k[j - 1], k[j]
        d = y0 + (y1 - y0) * (p - x0) / max(x1 - x0, 1e-9)
    return float(min(p, d))


def grade_table_wide(trades: pd.DataFrame, core_table: dict, G: dict, own: dict | None = None) -> dict:
    """Wider list: graded on its own record. A cell is A+ only if the strategy has already earned A or A+ there on
    the core list AND the wider list's own trades clear the A+ bar (more trades and days are asked for, and the
    later half of them must hold up, because this list has no training-years history to check against).
    `own` = {strategy: split date} for wider-list strategies (wide_only): they have no core record, so instead of the
    core grade their wider-list cell must hold in both periods (58%+ on 25+ training trades and 15+ unseen trades)."""
    own = own or {}
    out = {}
    t = bt.done(trades)
    if t.empty:
        return out
    for sid, g in t.groupby("strategy"):
        base = float((g["ret"] > 0).mean())
        out[sid] = {}
        for c in I.CONDITIONS:
            x = g[g["condition"] == c].sort_values("signal_date")
            n, w, days = len(x), int((x["ret"] > 0).sum()), int(x["signal_date"].nunique())
            p = (w + 20 * base) / (n + 20)
            avg = float(x["ret"].mean()) if n else 0.0
            dwin = float((x.groupby("signal_date")["ret"].mean() > 0).mean()) if n else 0.0
            late = x.iloc[n // 2:]
            lw = float((late["ret"] > 0).mean()) if len(late) >= 10 else None
            core_g = ((core_table.get(sid) or {}).get(c) or {}).get("grade", "B")
            if sid in own:
                cut_ = pd.Timestamp(own[sid])
                xa, xo = x[x["signal_date"] < cut_], x[x["signal_date"] >= cut_]
                both = (len(xa) >= 25 and float((xa["ret"] > 0).mean()) >= G["watch_win"] and len(xo) >= 15 and float((xo["ret"] > 0).mean()) >= G["watch_win"])
                core_g = "A" if both else "B"
            strong = (core_g in ("A+", "A") and n >= G.get("wide_min_n", 40) and days >= G.get("wide_min_days", 15) and p >= G["aplus_win"]
                      and avg > 0.004 and dwin >= G.get("aplus_day_win", 0.58) and lw is not None and lw >= G["watch_win"])
            grade = "A+" if strong else ("A" if n >= 10 and p >= G["watch_win"] and avg > 0 else "B")
            out[sid][c] = {"p": round(p, 4), "n": int(n), "days": days, "day_win": round(dwin, 3), "avg_ret": round(avg, 4), "late": None if lw is None else round(lw, 3),
                           "core_grade": core_g, "grade": grade, **payoff_fields(x, p, G)}
    return out


def apply_grades(trades: pd.DataFrame, table: dict, table_wide: dict | None = None) -> pd.DataFrame:
    t = trades.copy()
    tw = table_wide or {}
    cells = [((tw if tier == "wide" else table).get(s, {}).get(c) or {}) for s, c, tier in zip(t["strategy"], t["condition"], t["tier"])]
    t["p"] = [c.get("p", np.nan) for c in cells]
    t["grade"] = [c.get("grade", "B") for c in cells]
    rr = ((t["target"] - t["limit"]) / (t["limit"] - t["stop"]).replace(0, np.nan)).clip(0, 4).fillna(1.0)
    t["score"] = (100 * t["p"].fillna(0.5) + 2.0 * rr + 3.0 * t["rs_pct"].fillna(0.5)).round(1)
    return t


CONFLUENCE_BONUS = 10.0     # score points per extra A+ strategy that flags the same coin on the same day (capped at two extra)


def nested_groups(trades: pd.DataFrame, share: float = 0.9) -> dict:
    """Strategies whose signals are (almost) the same trades count as one voice. When 90%+ of one strategy's
    (coin, day) signals are also another's, their agreement is mechanical, not independent confirmation, so they
    share a group and never earn the agreement bonus from each other. Returns {strategy: group name}."""
    if not len(trades):
        return {}
    sigs = {sid: set(zip(x["ticker"], x["signal_date"])) for sid, x in trades.groupby("strategy")}
    ids = sorted(sigs, key=lambda k: -len(sigs[k]))
    grp = {k: k for k in ids}
    find = lambda k: k if grp[k] == k else find(grp[k])
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            small = min(len(sigs[a]), len(sigs[b]))
            if small and len(sigs[a] & sigs[b]) >= share * small:
                grp[find(b)] = find(a)
    return {k: find(k) for k in ids}


def add_confluence(g: pd.DataFrame, groups: dict | None = None) -> pd.DataFrame:
    """How many independent A+ strategies flag the same coin on the same day. Agreement is the strongest ranking
    signal the desk has measured, so it lifts the score (which decides what the account funds first). Strategies in
    one nested group (see nested_groups) count once."""
    g = g.copy()
    groups = groups or {}
    ap = g[g["grade"] == "A+"].assign(_grp=lambda x: x["strategy"].map(lambda s: groups.get(s, s)))
    k = ap.groupby(["ticker", "signal_date"])["_grp"].nunique().rename("confluence")
    g = g.join(k, on=["ticker", "signal_date"])
    g["confluence"] = g["confluence"].fillna(1).astype(int)
    g.loc[g["grade"] == "A+", "score"] = (g["score"] + CONFLUENCE_BONUS * (g["confluence"].clip(upper=3) - 1)).round(1)
    return g


def confluence_report(ap: pd.DataFrame, split: str) -> list:
    o = one_per_coin(ap)
    o = o[o["signal_date"] >= pd.Timestamp(split)]
    out = []
    for k, label in ((1, "1 strategy"), (2, "2 strategies"), (3, "3 or more")):
        x = o[o["confluence"] == k] if k < 3 else o[o["confluence"] >= 3]
        if len(x):
            out.append({"agree": label, "trades": int(len(x)), "win_rate": round(float((x["ret"] > 0).mean()), 3), "avg_ret": round(float(x["ret"].mean()), 4),
                        "days": int(x["signal_date"].nunique())})
    return out


ZONE_RULE = {"min_n": 150, "min_days": 30, "win": 0.58, "avg": 0.004, "drop_days": 0.10}


def without_best_days(y: pd.DataFrame, share: float) -> pd.DataFrame:
    """The same trades without their best signal days: the top `share` of days by total return, at least one day.
    A market-wide bounce day can carry a hundred trades; a record that only holds with those days is not an edge."""
    if not len(y):
        return y
    d = y.groupby("signal_date")["ret"].sum().sort_values(ascending=False)
    return y[~y["signal_date"].isin(d.index[:max(1, int(round(share * len(d))))])]


def unblocked(t: pd.DataFrame, ind: dict, zones: dict) -> pd.Series:
    """True for trades a danger zone would not hold back (outside blocked zones, or exempt there). The honest checks
    report this "served" view beside the plain one, which also counts trades in blocked zones that the book never
    sends: the served figure is the record of what the book would actually have sent."""
    if not len(t):
        return pd.Series([], dtype=bool)
    d = ind["market"]["btc_dist200"].reindex(pd.to_datetime(t["signal_date"])).values
    zz = [I.zone_of(x) for x in d]
    blocked, ex = set(zones.get("blocked") or []), zones.get("exempt") or {}
    return pd.Series([z not in blocked or f"{s}|{k}" in (ex.get(z) or {}) for z, s, k in zip(zz, t["strategy"], t["tier"])], index=t.index)


def apply_zones(g: pd.DataFrame, ind: dict, P: dict) -> tuple[pd.DataFrame, dict]:
    """Danger zones. A+ results are split by where Bitcoin sits against its 200-day average; a zone where the A+ book
    wins under 58% with no real average gain, on enough trades and days, in training AND on unseen data, is blocked:
    its setups drop to the watchlist until a calibration shows the zone winning again."""
    g = g.copy()
    d = ind["market"]["btc_dist200"].reindex(pd.to_datetime(g["signal_date"])).values
    g["zone"] = [I.zone_of(x) for x in d]
    cut, R, G = pd.Timestamp(P["split"]), ZONE_RULE, P["grading"]
    apz_all = bt.done(g[g["grade"] == "A+"])
    # Fresh trades decide nothing on their own. A trade still open (counted at its mark) or signalled in the last
    # week can lift a zone's record on one bounce day: on 2026-11-22 one washout day's 90 one-day-old trades reopened
    # a zone that the same engine kept blocked a day earlier. So every zone judgement is made twice, on all trades
    # and on settled trades only, and the stricter answer wins.
    last_sig = apz_all["signal_date"].max() if len(apz_all) else None
    settled_mask = lambda df: ((df["reason"] != "mark") if "reason" in df else True) & ((df["signal_date"] <= last_sig - pd.Timedelta(days=7)) if last_sig is not None else True)
    # 1. Each strategy x coin tier is judged on its own record inside each zone: one that clears the full A+ bar
    #    there has earned its place in that zone whatever the rest of the book does.
    exempt, aside = {}, set()
    for (zone, sid, tier), x in apz_all.groupby(["zone", "strategy", "tier"]):
        tr_, un_ = x[x["signal_date"] < cut], x[x["signal_date"] >= cut]
        n, days = len(x), x["signal_date"].nunique()
        base = min(0.5, float((apz_all[apz_all["zone"] == zone]["ret"] > 0).mean()))   # shrink toward a coin flip, never toward the zone's own specialists
        p = (float((x["ret"] > 0).sum()) + 20 * base) / (n + 20)
        dwin = float((x.groupby("signal_date")["ret"].mean() > 0).mean())
        def passes(x):
            tr_, un_ = x[x["signal_date"] < cut], x[x["signal_date"] >= cut]
            n, days = len(x), x["signal_date"].nunique()
            if not n:
                return False
            p = (float((x["ret"] > 0).sum()) + 20 * base) / (n + 20)
            dwin = float((x.groupby("signal_date")["ret"].mean() > 0).mean())
            return bool(n >= G.get("wide_min_n", 40) and days >= G.get("wide_min_days", 15) and p >= G["aplus_win"] and float(x["ret"].mean()) > 0.004 and dwin >= G.get("aplus_day_win", 0.58)
                        and len(tr_) >= 10 and len(un_) >= 5 and float((tr_["ret"] > 0).mean()) >= G["watch_win"] and float((un_["ret"] > 0).mean()) >= G["watch_win"])
        ok = passes(x) and passes(x[settled_mask(x)])      # an exemption must hold without its freshest trades too
        # ...and without its best signal days, the same view that judges the zone itself. On 2026-12-02 the one exempt
        # strategy still alerting in the quiet slide zone (Coin a Quarter Below Its 20-Day Average: 67% of 510, +3.5%)
        # read 53% and -3.6% a trade without its best tenth of days: its zone record was a few flush days.
        rb = without_best_days(x[settled_mask(x)], R["drop_days"])
        ok = ok and len(rb) >= 10 and float((rb["ret"] > 0).mean()) >= G["watch_win"] and float(rb["ret"].mean()) > 0
        # A strategy that wins in the zone on its own record but falls short of the exemption bar is set aside too:
        # its trades must never lift the rest of the book over the block test (2026-11-24: one at 65.7% against 66%
        # reopened the zone for every strategy that loses there). It stays blocked in the zone like the rest.
        edge = lambda y: bool(len(y) >= 20 and float((y["ret"] > 0).mean()) >= G["watch_win"] and float(y["ret"].mean()) > 0.004)
        if not ok and edge(x) and edge(x[settled_mask(x)]):
            aside.add((zone, f"{sid}|{tier}"))
        if ok:
            exempt.setdefault(zone, {})[f"{sid}|{tier}"] = {"p": round(p, 4), "n": int(n), "days": int(days), "day_win": round(dwin, 3), "avg_ret": round(float(x["ret"].mean()), 4),
                                                            "train": round(float((tr_["ret"] > 0).mean()), 3), "oos": round(float((un_["ret"] > 0).mean()), 3)}
    # 2. A zone is judged on the rest of the book: strategies that earned their own place there must not lift the
    #    zone's average and so reopen it to the strategies that lose in it.
    isx = pd.Series([f"{s_}|{t_}" in (exempt.get(z_) or {}) or (z_, f"{s_}|{t_}") in aside for z_, s_, t_ in zip(apz_all["zone"], apz_all["strategy"], apz_all["tier"])], index=apz_all.index, dtype=bool)
    ap = one_per_coin(apz_all[~isx])
    table, blocked = {}, []
    stat = lambda y: {"trades": int(len(y)), "days": int(y["signal_date"].nunique()), "win_rate": round(float((y["ret"] > 0).mean()), 3) if len(y) else None,
                      "avg_ret": round(float(y["ret"].mean()), 4) if len(y) else None}
    # bad = no real edge: the average trade is under +0.4%, and either it loses money or it wins under 58%.
    # A win rate that edges over 58% must never reopen a zone where the average trade still loses.
    bad = lambda s: bool(s["trades"]) and s["avg_ret"] < R["avg"] and (s["win_rate"] < R["win"] or s["avg_ret"] < 0)
    for name, lo, hi, label in I.ZONES:
        x = ap[ap["zone"] == name]
        row = {"label": label}
        verdicts = []
        for tag, xx in (("", x), ("settled_", x[settled_mask(x)])):
            for key, y in (("all", xx), ("train", xx[xx["signal_date"] < cut]), ("unseen", xx[xx["signal_date"] >= cut])):
                row[tag + key] = stat(y)
            verdicts.append(row[tag + "all"]["trades"] >= R["min_n"] and row[tag + "all"]["days"] >= R["min_days"]
                            and bad(row[tag + "all"]) and bad(row[tag + "train"]) and bad(row[tag + "unseen"]))
        # Third view: the settled record without its best signal days. On 2026-11-30 the zone reopened because one
        # washout bounce day (93 trades, 90% winners) turned eight days old: unseen data read 67% of 330, but 59% and
        # a losing average without its best day and 38% without its best two, with the training years at 47%.
        xs = x[settled_mask(x)]
        for key, y in (("all", xs), ("train", xs[xs["signal_date"] < cut]), ("unseen", xs[xs["signal_date"] >= cut])):
            row["robust_" + key] = stat(without_best_days(y, R["drop_days"]))
        verdicts.append(row["settled_all"]["trades"] >= R["min_n"] and row["settled_all"]["days"] >= R["min_days"]
                        and bad(row["robust_all"]) and bad(row["robust_train"]) and bad(row["robust_unseen"]))
        row["blocked"] = bool(any(verdicts))          # blocked if any view says no edge
        if row["blocked"]:
            blocked.append(name)
        table[name] = row
    exempt = {z: v for z, v in exempt.items() if z in blocked}
    keep = pd.Series([f"{s}|{t}" in (exempt.get(z) or {}) for z, s, t in zip(g["zone"], g["strategy"], g["tier"])], index=g.index)
    g.loc[(g["grade"] == "A+") & g["zone"].isin(blocked) & ~keep, "grade"] = "A"
    return g, {"blocked": blocked, "table": table, "exempt": exempt, "set_aside": sorted(f"{z}: {k}" for z, k in aside),
               "rule": f"A zone is blocked when A+ setups there make no real edge (an average trade under +{100 * R['avg']:.1f}% that either loses money or wins under {100 * R['win']:.0f}%), in the training years and on unseen data alike, on {R['min_n']}+ trades over {R['min_days']}+ days. The record is read three ways (all trades, settled trades, and settled trades without their best tenth of signal days) and the strictest answer wins, so one bounce day cannot reopen a zone. A strategy still trades a blocked zone on a coin tier where its own record there clears the full A+ bar (40+ trades on 15+ days, both periods). Re-tested at every calibration."}


# Coins with an A+ setup on the same signal day: [from, under). 5 Dec 2026: widened by one band, 13 to 16. The first
# live figures (journal 2026-12-05-figures-0042) held 13 at the top of the search, and the account replay at 17 won more
# often than at 13 in both periods with more money at the end in both (unseen data 71.6% against 70.9%, $9,897 against
# $9,797; training years 79.4% against 77.9%, $10,463 against $8,640, worst drop 6.4% against 17.5%), the test set on
# 4 Dec for widening. The search grows one band at a time and only on that evidence: the account at the next band's
# number has to win more often than at the number in force in both periods, with no less money at the end in both
# (on 5 Dec, 21 against 17 failed it: 77.6% against 79.4% in the training years).
BREADTH_BANDS = ((1, 4), (4, 6), (6, 9), (9, 13), (13, 17))
# Measured every night and never applied (4 Dec 2026): the bands above the search. A number at the top of its range is
# a limit of the search, not a finding, so the report shows what the days above it look like and what the account gets
# at each number (BREADTH_SWEEP) before the search is ever widened.
BREADTH_BEYOND = ((17, 21), (21, 31))
BREADTH_SWEEP = (0, 4, 6, 9, 13, 17, 21, 31)           # quiet-day numbers the account replay is shown at (0 = no rule)


def day_coins(g: pd.DataFrame) -> pd.Series:
    """How many different coins have an A+ setup on each signal day (every A+ signal counts, filled or not: it is what
    the scan sees when it writes the tickets)."""
    a = g[g["grade"] == "A+"]
    return a.groupby("signal_date")["ticker"].nunique() if len(a) else pd.Series(dtype=float)


def quiet_record(x: pd.DataFrame, base: float, cut: pd.Timestamp, G: dict, settled) -> tuple[str | None, dict]:
    """One strategy on one coin list, its filled A+ trades on quiet days only. "exempt": the record clears the full A+
    bar the way a zone exemption must (40+ trades on 15+ days, win odds shrunk toward `base`, both periods holding; on
    all trades, on settled trades, and still winning without its best tenth of days). "aside": it wins there but falls
    short of that bar, so it is left out of the band's own test. Otherwise None. One function for the quiet-day rule
    and for the research test (4 Dec 2026), so an idea is told it has a quiet-day record of its own by exactly the
    test that later decides its alerts. `settled` maps a frame to its settled trades."""
    R = ZONE_RULE
    if not len(x):
        return None, {}

    def passes(y):
        tr_, un_ = y[y["signal_date"] < cut], y[y["signal_date"] >= cut]
        n = len(y)
        if not n:
            return False
        p_ = (float((y["ret"] > 0).sum()) + 20 * base) / (n + 20)
        dwin = float((y.groupby("signal_date")["ret"].mean() > 0).mean())
        return bool(n >= G.get("wide_min_n", 40) and y["signal_date"].nunique() >= G.get("wide_min_days", 15) and p_ >= G["aplus_win"] and float(y["ret"].mean()) > 0.004
                    and dwin >= G.get("aplus_day_win", 0.58) and len(tr_) >= 10 and len(un_) >= 5
                    and float((tr_["ret"] > 0).mean()) >= G["watch_win"] and float((un_["ret"] > 0).mean()) >= G["watch_win"])
    xs = settled(x)
    rb = without_best_days(xs, R["drop_days"])
    ok = passes(x) and passes(xs) and len(rb) >= 10 and float((rb["ret"] > 0).mean()) >= G["watch_win"] and float(rb["ret"].mean()) > 0
    edge = lambda y: bool(len(y) >= 20 and float((y["ret"] > 0).mean()) >= G["watch_win"] and float(y["ret"].mean()) > 0.004)
    rec = {"p": round((float((x["ret"] > 0).sum()) + 20 * base) / (len(x) + 20), 4), "n": int(len(x)), "days": int(x["signal_date"].nunique()),
           "avg_ret": round(float(x["ret"].mean()), 4)}
    return ("exempt" if ok else "aside" if edge(x) and edge(xs) else None), rec


def settled_trades(last_sig: pd.Timestamp):
    """A frame's settled trades: closed (not counted at a mark) and signalled at least a week before the last signal."""
    return lambda df: df[((df["reason"] != "mark") if "reason" in df else True) & (df["signal_date"] <= last_sig - pd.Timedelta(days=7))]


def _quiet_parts(g: pd.DataFrame, P: dict) -> dict:
    """What the quiet-day rule, its report and its sweep share: coins with an A+ setup per signal day, the filled A+
    trades with that count, and each strategy's own quiet-day record under a given number of coins."""
    cut, G = pd.Timestamp(P["split"]), P["grading"]
    coins = day_coins(g)
    nd = g["signal_date"].map(coins).fillna(0)
    ap = g[(g["grade"] == "A+") & g["filled"].astype(bool)] if "filled" in g else g[g["grade"] == "A+"]
    apn = nd.loc[ap.index]
    settled = settled_trades(g["signal_date"].max())
    memo = {}

    def own_records(hi):
        """Strategy x tier records on days with fewer than `hi` coins: exempt (clears the full A+ bar, settled and
        without its best days too) and set aside (wins there but short of the bar: left out of the band's test)."""
        if hi not in memo:
            q = ap[apn < hi]
            base = min(0.5, float((q["ret"] > 0).mean())) if len(q) else 0.5
            ex, aside = {}, set()
            for (sid, tier), x in q.groupby(["strategy", "tier"]):
                verdict, rec = quiet_record(x, base, cut, G, settled)
                if verdict == "exempt":
                    ex[f"{sid}|{tier}"] = rec
                elif verdict == "aside":
                    aside.add(f"{sid}|{tier}")
            memo[hi] = (ex, aside)
        return memo[hi]
    return {"cut": cut, "coins": coins, "nd": nd, "ap": ap, "apn": apn, "settled": settled, "own_records": own_records,
            "key": pd.Series([f"{s}|{t_}" for s, t_ in zip(ap["strategy"], ap["tier"])], index=ap.index)}


def _band_row(q: dict, lo: int, hi: int) -> tuple[dict, dict]:
    """One band of days ([lo, hi) coins with an A+ setup) held to the danger-zone standard: (its row, the exemptions
    that go with it). Strategies with a quiet-day record of their own, exempt or set aside, are left out of the test."""
    R, cut, ap, apn, settled = ZONE_RULE, q["cut"], q["ap"], q["apn"], q["settled"]
    stat = lambda x: {"trades": int(len(x)), "days": int(x["signal_date"].nunique()) if len(x) else 0, "win_rate": round(float((x["ret"] > 0).mean()), 4) if len(x) else None,
                      "avg_ret": round(float(x["ret"].mean()), 4) if len(x) else None}
    bad = lambda s: bool(s["trades"]) and s["avg_ret"] < R["avg"] and (s["win_rate"] < R["win"] or s["avg_ret"] < 0)
    ex, aside = q["own_records"](hi)
    band = (apn >= lo) & (apn < hi)
    x = ap[band & ~q["key"].isin(set(ex) | aside)]
    xs = settled(x)
    row = {"coins": f"{lo} to {hi - 1}" if hi - lo > 1 else str(lo)}
    verdicts = []
    for tag, xx in (("", x), ("settled_", xs)):
        for k_, y in (("all", xx), ("train", xx[xx["signal_date"] < cut]), ("unseen", xx[xx["signal_date"] >= cut])):
            row[tag + k_] = stat(y)
        verdicts.append(row[tag + "all"]["trades"] >= R["min_n"] and row[tag + "all"]["days"] >= R["min_days"]
                        and bad(row[tag + "all"]) and bad(row[tag + "train"]) and bad(row[tag + "unseen"]))
    for k_, y in (("all", xs), ("train", xs[xs["signal_date"] < cut]), ("unseen", xs[xs["signal_date"] >= cut])):
        row["robust_" + k_] = stat(without_best_days(y, R["drop_days"]))
    verdicts.append(row["settled_all"]["trades"] >= R["min_n"] and row["settled_all"]["days"] >= R["min_days"]
                    and bad(row["robust_all"]) and bad(row["robust_train"]) and bad(row["robust_unseen"]))
    row["quiet"] = bool(any(verdicts))
    row["judged"] = bool(row["all"]["trades"] >= R["min_n"] and row["all"]["days"] >= R["min_days"])     # too few trades or days: left alone, not cleared
    # 4 Dec 2026: which reading failed (all trades, settled trades, or settled trades without their best tenth of days),
    # and the whole band beside the part that was tested, so the report shows how much of it was left out of the test
    row["failed_on"] = [n_ for n_, v in zip(("all trades", "settled trades", "settled trades without their best tenth of days"), verdicts) if v]
    row["whole_band"] = stat(ap[band])
    row["left_out"] = {"exempt": len(ex), "set_aside": len(aside)}
    return row, ex


def apply_breadth(g: pd.DataFrame, P: dict, max_k: int | None = None) -> tuple[pd.DataFrame, dict]:
    """The quiet-day rule: an A+ setup needs company. Held to the danger-zone standard, band by band.

    3 Dec 2026: 92% of A+ setups come on days when more than 8 coins qualify, but the account can only take 8, so half
    of the days it trades are days when one to three coins qualify, and those setups are not A+ quality: 70% wins in
    training and 58% on unseen data, losing 1.3% and 1.0% a trade without their best tenth of days (2022 to 2026: 59,
    61, 60, 56 and 49% wins a year), against 83% and 78% when 4 or more qualify. The account replay took 65% winners
    where the setups won 78%. A day is "quiet" while every band of days with fewer coins shows no real edge by the
    danger-zone rule (the average trade under +0.4% that either loses or wins under 58%, in the training years, on
    unseen data and overall; judged on all trades, on settled trades and on settled trades without their best tenth
    of signal days, 150+ trades on 30+ days). The bands are judged in order and the first one that holds up ends the
    search, so a band is never blocked for the sake of the days under it. A strategy keeps its A+ on quiet days on a
    coin tier where its own quiet-day record clears the full A+ bar the way a zone exemption must; the rest of the
    book is judged without it. Applied after the danger zones, the payoff rule and the calm-coin rule."""
    G = P["grading"]
    info = {"min_coins": None, "bands": [], "exempt": {}, "blocked_setups": 0}
    if not len(g) or not G.get("breadth_rule", True):
        return g, info
    q = _quiet_parts(g, P)
    coins, nd = q["coins"], q["nd"]
    K, exempt = None, {}
    for lo, hi in BREADTH_BANDS:
        if max_k is not None and hi > max_k:        # the account check (run_backtest) does not let the number pass this
            break
        row, ex = _band_row(q, lo, hi)
        info["bands"].append(row)
        if not row["quiet"]:
            break
        K, exempt = hi, ex
    # measured, never applied: every band the search did not reach, and the bands above its range
    seen = {r["coins"] for r in info["bands"]}
    info["beyond"] = [r for r in (_band_row(q, lo, hi)[0] for lo, hi in BREADTH_BANDS + BREADTH_BEYOND) if r["coins"] not in seen]
    if K:
        key_g = pd.Series([f"{s}|{t_}" for s, t_ in zip(g["strategy"], g["tier"])], index=g.index)
        hit = (g["grade"] == "A+") & (nd < K) & ~key_g.isin(set(exempt))
        info["blocked_setups"] = int(hit.sum())
        g = g.copy()
        g.loc[hit, "grade"] = "A"
        g["quiet_blocked"] = hit
    info["_coins"] = coins                                  # per-day counts before the rule (not saved)
    info.update({"min_coins": K, "exempt": exempt, "top_of_search": bool(K and K == BREADTH_BANDS[-1][1]),
                 "rule": ("An A+ setup needs company: on a day when fewer than "
                          + (f"{K} coins" if K else "a set number of coins (none at present)")
                          + " have an A+ setup, setups go to the watchlist. On such days the strategies without a quiet-day record of their own show no real edge "
                            "by the danger-zone rule, and the account, which has only so many slots, wins more often keeping them for the days when many coins "
                            "qualify: the number stands only while the account replay wins more often with it than without it, in the training years and on "
                            "unseen data alike. A strategy keeps its A+ on those days where its own quiet-day record clears the full A+ bar.")})
    return g, info


def account_check(sweep: list, k: int | None) -> dict:
    """Does the account bear the quiet-day number out (4 Dec 2026)? The band test judges setups, and only the part of
    each band left after the strategies with a record of their own are taken out; the account is what the desk is
    judged by. So a number stands only if the account replay wins more often with it than with no rule, in the
    training years and on unseen data alike, and its end capital is not lower in both. Returns the number that
    stands: `k` itself, else the highest lower number of the search that passes, else None."""
    by = {r["min_coins"]: r for r in sweep or []}
    base = by.get(0)

    def ok(K):
        r = by.get(K)
        if not r or not base:
            return True                                  # nothing to judge by: the band test's answer stands
        wr = lambda x, p: (x.get(p) or {}).get("win_rate") or 0.0
        cap = lambda x, p: (x.get(p) or {}).get("end_capital") or 0.0
        return bool(all(wr(r, p) > wr(base, p) for p in ("unseen", "training")) and not all(cap(r, p) < cap(base, p) for p in ("unseen", "training")))
    if not k or ok(k):
        return {"from_bands": k, "stands": k, "passed": True}
    lower = [hi for _, hi in BREADTH_BANDS if hi < k and hi in by and ok(hi)]
    return {"from_bands": k, "stands": max(lower) if lower else None, "passed": False,
            "note": (f"The band test gave {k} coins, but the account replay does not win more often with it than without a rule in both periods"
                     + (f"; {max(lower)} is the highest number that does." if lower else "; no number does, so no number is in force."))}


def zone_what_if(g0: pd.DataFrame, ind: dict, P: dict, zones: dict, table: dict, table_w: dict, breadth: dict) -> list:
    """Each danger zone through the account (roadmap 25, 9 Dec 2026). A report, never a decision: the zone test judges
    setups, and only the part of each zone left after the strategies with a zone record of their own are taken out,
    while the desk is judged by the account. For every zone with A+ setups: the account replay as the book serves it
    and with that one zone flipped (a blocked zone opened to every strategy; an open zone, such as the deep zone,
    closed to all), in the training years and on unseen data, and the zone's own A+ setups by period and signal day.
    The serve rules run as the calibration runs them (zones, then the payoff and calm-coin rules, then the quiet-day
    number in force with its exemptions, coins counted after the zones). `g0` is the graded frame before the zones,
    `table`/`table_w` the grade tables after the payoff rule. "as_served_matches" checks the replay against the
    night's own account replay."""
    if not len(g0):
        return []
    G, rk, cut = P["grading"], P["risk"], pd.Timestamp(P["split"])
    d = ind["market"]["btc_dist200"].reindex(pd.to_datetime(g0["signal_date"])).values
    zcol = pd.Series([I.zone_of(x) for x in d], index=g0.index)
    key = pd.Series([f"{s}|{t_}" for s, t_ in zip(g0["strategy"], g0["tier"])], index=g0.index)
    blocked, ex = set(zones.get("blocked") or []), zones.get("exempt") or {}
    K, exq = breadth.get("min_coins"), set(breadth.get("exempt") or {})
    keep = ("trades", "win_rate", "end_capital", "cagr", "max_dd")
    port = lambda x: {k: v for k, v in bt.portfolio(x, 1500.0, rk["max_open_positions"], rk["risk_pct"], rk["max_position_pct"]).items() if k in keep}

    def served(closed: set) -> pd.DataFrame:
        g = g0.copy()
        for z in closed:
            g.loc[(g["grade"] == "A+") & (zcol == z) & ~key.isin(set(ex.get(z) or {}) if z in blocked else set()), "grade"] = "A"
        g = regrade(g, table, table_w, G)
        if K:
            nd = g["signal_date"].map(day_coins(g)).fillna(0)
            g.loc[(g["grade"] == "A+") & (nd < K) & ~key.isin(exq), "grade"] = "A"
        dn = bt.done(g)
        return dn[dn["grade"] == "A+"]

    def both(x):
        return {"training": port(x[x["signal_date"] < cut]), "unseen": port(x[x["signal_date"] >= cut])}

    def setups(x):
        st = lambda y: {"trades": int(len(y)), "days": int(y["signal_date"].nunique()) if len(y) else 0,
                        "win_rate": round(float((y["ret"] > 0).mean()), 3) if len(y) else None, "avg_ret": round(float(y["ret"].mean()), 4) if len(y) else None}
        return {"training": st(x[x["signal_date"] < cut]), "unseen": st(x[x["signal_date"] >= cut])}

    base = served(blocked)
    base_acc = both(base)
    rows = []
    for name, lo, hi, label in I.ZONES:
        flip = blocked - {name} if name in blocked else blocked | {name}
        alt = served(flip)
        opened = alt if name in blocked else base          # the book with this zone open
        inz = opened[zcol.reindex(opened.index) == name]
        if not len(inz):
            continue
        rows.append({"zone": name, "label": label, "blocked": name in blocked, "exempt": len(ex.get(name) or {}) if name in blocked else 0,
                     "as_served": base_acc, ("opened" if name in blocked else "closed"): both(alt),
                     "zone_setups_open": setups(inz), "zone_setups_served": setups(base[zcol.reindex(base.index) == name])})
    return rows


def breadth_sweep(g: pd.DataFrame, P: dict, min_week: int, in_force: int | None = None) -> list:
    """What the account gets at each quiet-day number (4 Dec 2026): `g` is the graded frame BEFORE the rule. For each
    number in BREADTH_SWEEP (0 = no rule) the setups it would move to the watchlist, with the exemptions that number
    brings, then the A+ record, the account replay in the training years and on unseen data, and the weekly pace.
    A report, never a decision: the rule's number comes from apply_breadth. It is here because the rule was built on a
    rehearsal book a third the size of the live one, and the first live number (13 against 4) could only be judged
    by reading the account replay of one night against the night before."""
    if not len(g):
        return []
    q = _quiet_parts(g, P)
    rk, cut = P["risk"], q["cut"]
    key_g = pd.Series([f"{s}|{t_}" for s, t_ in zip(g["strategy"], g["tier"])], index=g.index)
    is_ap = g["grade"] == "A+"
    since52 = str((g["signal_date"].max() - pd.Timedelta(weeks=52)).date())
    lite = g[[c for c in ("signal_date", "ticker", "grade", "score", "p") if c in g]]
    keep = ("trades", "win_rate", "end_capital", "cagr", "max_dd")
    port = lambda x: {k: v for k, v in bt.portfolio(x, 1500.0, rk["max_open_positions"], rk["risk_pct"], rk["max_position_pct"]).items() if k in keep}
    rows = []
    for K in BREADTH_SWEEP:
        ex = set(q["own_records"](K)[0]) if K else set()
        hit = (is_ap & (q["nd"] < K) & ~key_g.isin(ex)) if K else pd.Series(False, index=g.index)
        apk = bt.done(g[is_ap & ~hit])
        st = bt.stats(apk) if len(apk) else {"trades": 0}
        gk = lite.copy()
        gk.loc[hit, "grade"] = "A"
        p52, pall = pace_report(gk, since52, min_week), pace_report(gk, P["split"], min_week)
        rows.append({"min_coins": K, "in_force": bool((in_force or 0) == K), "exempt": len(ex), "held_back": int(hit.sum()),
                     "setups": {k: st.get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")},
                     "unseen": port(apk[apk["signal_date"] >= cut]) if len(apk) else {"trades": 0},
                     "training": port(apk[apk["signal_date"] < cut]) if len(apk) else {"trades": 0},
                     "weeks_at_min_52": p52["weeks_at_min"], "per_week_52": p52["per_week"], "weeks_at_min": pall["weeks_at_min"]})
    return rows


def one_per_coin(t: pd.DataFrame) -> pd.DataFrame:
    """One setup per coin and day, the best-scored, as the scanner sends them."""
    return t.sort_values(["score", "p"], ascending=False).drop_duplicates(["signal_date", "ticker"])


def week_of(dates: pd.Series) -> pd.Series:
    return (dates - pd.to_timedelta(dates.dt.dayofweek, unit="D")).dt.normalize()


def pace_report(g: pd.DataFrame, since: str, min_week: int) -> dict:
    """How often the A+ bar alone fills a week: setups a week since `since` (every signal, filled or not)."""
    s = one_per_coin(g[(g["grade"] == "A+") & (g["signal_date"] >= pd.Timestamp(since))])
    weeks = pd.date_range(pd.Timestamp(since), g["signal_date"].max(), freq="W-MON")
    wk = week_of(s["signal_date"]).value_counts().reindex(weeks, fill_value=0) if len(weeks) else pd.Series(dtype=float)
    days = s["signal_date"].nunique()
    return {"since": since, "weeks": int(len(wk)), "per_week": round(float(wk.mean()), 2) if len(wk) else 0.0,
            "weeks_with_any": round(float((wk >= 1).mean()), 3) if len(wk) else 0.0,
            "weeks_at_min": round(float((wk >= min_week).mean()), 3) if len(wk) else 0.0, "min_week": min_week,
            "days_with_setups_pct": round(100 * days / max(1, (g["signal_date"].max() - pd.Timestamp(since)).days), 1)}


def topup_ok(d: pd.DataFrame, floor: float, G: dict | None = None) -> pd.Series:
    """Which setups may be sent as a top-up: grade A on its own record with win odds at or above the floor. Never a
    setup that a serve rule holds back (a danger zone, the payoff rule, the calm-coin rule, the quiet-day rule: those
    were judged and found without an edge), never a ticket that cannot pay for its own stop, never a calm coin. The
    scanner applies the same tests (scan: topups), so the nightly test measures exactly what would be sent. Until
    4 Dec 2026 the test counted held-back A+ setups as its first candidates and checked neither payoff nor range."""
    ok = (d["grade"] == "A") & (d["p"] >= floor)
    if "held_back" in d:                               # ("held" is the trade's days held)
        ok &= ~d["held_back"].fillna(False).astype(bool)
    if "be" in d:
        ok &= ~(d["p"] < d["be"])                       # the win odds must clear the ticket's breakeven, as for A+
    floor_atr = float((G or {}).get("min_atr_pct") or 0)
    if floor_atr and "atr_pct" in d:
        ok &= ~(d["atr_pct"].astype(float) < floor_atr)
    return ok


def simulate_topups(g: pd.DataFrame, floor: float, min_week: int, since: str, G: dict | None = None) -> tuple[pd.DataFrame, pd.Series]:
    """Replays the weekly pace rule day by day: every A+ setup counts first; when the week is behind its pace
    (one more setup each day Monday to Friday, up to min_week), the best-scored grade-A setups that pass topup_ok
    are added (the score is led by the win odds, so the highest win odds go first). Returns (the top-ups sent,
    setups per week)."""
    s = one_per_coin(g[g["signal_date"] >= pd.Timestamp(since)])
    picks, counts = [], {}
    for day, d in s.groupby("signal_date", sort=True):
        wk = day - pd.Timedelta(days=day.dayofweek)
        na = int((d["grade"] == "A+").sum())
        so_far = counts.get(wk, 0)
        need = max(0, min(min_week, day.dayofweek + 1) - so_far - na)
        tu = d[topup_ok(d, floor, G)].sort_values("score", ascending=False).head(need) if need else d.iloc[0:0]
        counts[wk] = so_far + na + len(tu)
        if len(tu):
            picks.append(tu)
    weeks = pd.date_range(pd.Timestamp(since), s["signal_date"].max(), freq="W-MON") if len(s) else []
    wkc = pd.Series({w: counts.get(w, 0) for w in weeks}, dtype=float)
    return (pd.concat(picks) if picks else s.iloc[0:0]), wkc


def topup_passes(row: dict) -> bool:
    """The top-up test: 40+ top-ups that won 62%+ at +0.4% a trade or more, profit factor 1.25+, most signal days winners.
    Top-ups that never lost have no profit factor: that is a pass (until 4 Dec 2026 it read as a fail)."""
    pf = row.get("profit_factor")
    return bool((row.get("trades") or 0) >= TOPUP["min_trades"] and (row.get("win_rate") or 0) >= TOPUP["win"] and (row.get("avg_ret") or 0) >= TOPUP["avg"]
                and (pf is None or pf >= TOPUP["pf"]) and (row.get("day_win_rate") or 0) >= 0.55)


def calibrate_topups(g: pd.DataFrame, since: str, min_week: int, G: dict | None = None, floors: tuple | None = None) -> dict:
    """The weekly top-up rule: among the win-odds floors whose top-ups passed the test on unseen data, the one with
    the highest win rate, then the larger average trade (win rate first, profits second: the owner's standing order;
    until 4 Dec 2026 the lowest passing floor was taken, which favoured the number of top-ups). Off when none passes."""
    best, tried = None, []
    for floor in (floors or TOPUP["floors"]):
        tu, wk = simulate_topups(g, floor, min_week, since, G)
        st = bt.stats(tu) if len(tu) else {"trades": 0}
        row = {"floor": floor, "trades": st.get("trades", 0), "win_rate": st.get("win_rate"), "avg_ret": st.get("avg_ret"), "profit_factor": st.get("profit_factor"),
               "day_win_rate": st.get("day_win_rate"), "weeks_at_min": round(float((wk >= min_week).mean()), 3) if len(wk) else 0.0,
               "per_week": round(float(wk.mean()), 2) if len(wk) else 0.0}
        tried.append(row)
        ok = topup_passes(row)
        row["passed"] = bool(ok)
        if ok and (best is None or (row["win_rate"], row["avg_ret"]) > (best["win_rate"], best["avg_ret"])):
            best = row
    if best is None:
        return {"ok": False, "min_week": min_week, "tried": tried,
                "note": (f"Top-ups are off: no grade-A rule won {100 * TOPUP['win']:.0f}%+ with a +{100 * TOPUP['avg']:.1f}% average trade on unseen data"
                         + (f" (the best won {100 * max((r['win_rate'] or 0) for r in tried):.0f}% of its top-ups)" if any(r["trades"] for r in tried) else "")
                         + ". The weekly pace is served by A+ setups only.")}
    return {"ok": True, "min_week": min_week, **best, "tried": tried,
            "note": (f"When a week is behind its pace (one setup a day Monday to Friday, {min_week} a week), the best grade-A setups with win odds of "
                     f"{100 * best['floor']:.0f}%+ are sent as top-ups. On unseen data they won {100 * best['win_rate']:.0f}% of {best['trades']} "
                     f"(average {100 * best['avg_ret']:+.1f}% after fees) and {100 * best['weeks_at_min']:.0f}% of weeks reached {min_week} setups.")}


TOPUP_WHAT_IF_DAYS = (1, 4, 6, 9)       # the fewest coins with an A+ setup a day must have for a quiet-day setup to be a top-up


def topup_what_if(fair: list, since: str, min_week: int, G: dict | None, min_coins: int | None, risk: dict | None = None) -> dict:
    """Measured every night and NOT in force (4 Dec 2026). The setups the quiet-day rule alone holds back are A+ by
    their own record, on a lively coin, outside every blocked zone: the best setups the book does not send. With the
    number at 13 on the live book they are most of the week on three weeks in four. Would they pass the top-up test
    (the same bar, the same fair frames, the same weekly pace) if they alone were sent as top-ups, and does it matter
    how much company the day has? One row per least number of coins. Each row also replays the account with and
    without those top-ups, because a setup can win on its own record and still cost the account: it holds a slot and
    capital that a broad day's better setups would have used (the reason the quiet-day number helps the account at
    all). Nothing here changes what is sent: switching it on would need the scanner to offer those setups as top-ups."""
    out = {"in_force": False, "what": "Top-ups drawn only from setups the quiet-day rule alone holds back, by the fewest coins with an A+ setup that day",
           "min_coins": min_coins, "rows": []}
    if not fair or not min_coins:
        out["note"] = "No quiet-day number is in force, so there is nothing to measure."
        return out
    rk = {"max_open_positions": 8, "risk_pct": 2.0, "max_position_pct": 30.0, **(risk or {})}
    keep = ("trades", "win_rate", "end_capital", "max_dd")
    acct = lambda x: {k: v for k, v in bt.portfolio(x, 1500.0, rk["max_open_positions"], rk["risk_pct"], rk["max_position_pct"]).items() if k in keep}
    allf = pd.concat(fair)
    sent = bt.done(allf[allf["grade"] == "A+"])
    out["account_without"] = acct(sent) if len(sent) else {"trades": 0}
    floor = TOPUP["floors"][0]
    for m in TOPUP_WHAT_IF_DAYS:
        if m >= min_coins:
            break
        z = allf.copy()
        z["held_back"] = ~(z["quiet_only"] & (z["day_coins"] >= m))          # every other grade-A setup is left out: this measures the one pool
        tu, wk = simulate_topups(z, floor, min_week, since, G)
        st = bt.stats(tu) if len(tu) else {"trades": 0}
        row = {"day_coins_from": m, **{k: st.get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor", "day_win_rate")},
               "weeks_at_min": round(float((wk >= min_week).mean()), 3) if len(wk) else 0.0, "per_week": round(float(wk.mean()), 2) if len(wk) else 0.0}
        row["passed"] = topup_passes(row)
        row["account_with"] = acct(pd.concat([sent, bt.done(tu)])) if len(tu) else out["account_without"]
        out["rows"].append(row)
    ok = [r for r in out["rows"] if r.get("passed")]
    out["note"] = ("Not in force. " + (("Sent as top-ups, the quiet-day setups would pass the top-up test from " + ", ".join(str(r["day_coins_from"]) for r in ok) + " coins a day.") if ok
                                       else "Sent as top-ups, the quiet-day setups would not pass the top-up test at any number of coins tried."))
    return out


def band_stats(t: pd.DataFrame, lo: float, hi: float) -> dict | None:
    x = t[(t["dv30"] >= lo) & (t["dv30"] < hi)]
    if not len(x):
        return None
    return {"trades": int(len(x)), "win_rate": round(float((x["ret"] > 0).mean()), 3), "avg_ret": round(float(x["ret"].mean()), 4),
            "days": int(x["signal_date"].nunique()), "day_win_rate": round(float((x.groupby("signal_date")["ret"].mean() > 0).mean()), 3)}


def floor_probe(data_dir, P: dict) -> dict:
    """Should the coin list be wider or narrower? Replays the live A+ book on the band of coins just below the
    floor, with DOUBLE the wider-list friction (thin coins have wide spreads), on unseen data. The floor moves one
    step down only when that band clearly holds up, and one step up when the lowest band in the list stops winning."""
    floor = float(P["universe"]["min_dv"])
    lower = max([f for f in FLOORS if f < floor], default=None)
    upper = min([f for f in FLOORS if f > floor], default=None)
    out = {"floor": floor, "decision": "keep", "note": ""}
    cut, R = pd.Timestamp(P["split"]), FLOOR_RULE
    if lower:
        w, _, _ = D.load_daily(data_dir)
        ind = I.compute(w, D.load_fng(data_dir), min_dv=lower)
        costs = {**P["costs"], "wide_fill_margin_pct": 2 * P["costs"].get("wide_fill_margin_pct", 0.3), "wide_slippage_pct": 2 * P["costs"].get("wide_slippage_pct", 0.35)}
        frames = []
        for sid, plan in S.all_plans(ind, P).items():
            tr = bt.simulate(plan, ind, costs, manage=P.get("manage"))
            mc = P["strategies"][sid].get("market_conditions")
            frames.append(tr[tr["condition"].isin(mc)] if mc else tr)
        t = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        if len(t):
            g = bt.done(apply_grades(t, P.get("grade_table") or {}, P.get("grade_table_wide") or {}))
            ap = one_per_coin(g[(g["grade"] == "A+") & (g["signal_date"] >= cut)])
            st = band_stats(ap, lower, floor)
            out["below"] = {"band": f"${lower / 1000:.0f}-{floor / 1000:.0f}K", "coins_today": int((ind["liquid"].iloc[-1] & (ind["dv30"].iloc[-1] < floor)).sum()), **(st or {"trades": 0})}
            if st and st["trades"] >= R["lower_n"] and st["days"] >= R["lower_days"] and st["win_rate"] >= R["lower_win"] and st["avg_ret"] >= R["lower_avg"] and st["day_win_rate"] >= 0.6:
                out.update({"decision": "lower", "new_floor": lower,
                            "note": f"Coins trading ${lower / 1000:.0f}-{floor / 1000:.0f}K a day held up under doubled friction on unseen data ({100 * st['win_rate']:.0f}% of {st['trades']} A+ trades on {st['days']} days), so the list widens to ${lower / 1000:.0f}K."})
            else:
                out["note"] = (f"Coins just below the floor (${lower / 1000:.0f}-{floor / 1000:.0f}K a day) won {100 * st['win_rate']:.0f}% of {st['trades']} A+ trades on {st['days']} days under doubled friction: "
                               f"short of the {100 * R['lower_win']:.0f}% on {R['lower_days']}+ days needed to widen the list." if st else "No A+ trades in the band below the floor yet.")
    return out


def universe_report(ap: pd.DataFrame, ind: dict, P: dict) -> dict:
    """Is the coin list as wide as the evidence supports? A+ results by liquidity band, unseen years."""
    cut = pd.Timestamp(P["split"])
    t = bt.done(ap)
    t = t[t["signal_date"] >= cut]
    floor = float(P["universe"]["min_dv"])
    bands = []
    for lo, hi, label in DV_BANDS:
        st = band_stats(t, lo, hi) if hi > floor else None
        if st:
            bands.append({"band": label, **st})
    liq, core = ind["liquid"].iloc[-1], ind["is_core"].iloc[-1]
    low = bands[0] if bands else None
    upper = min([f for f in FLOORS if f > floor], default=None)
    raise_it = bool(low and upper and low["trades"] >= FLOOR_RULE["raise_n"] and low["win_rate"] < FLOOR_RULE["raise_win"])
    return {"min_dv": floor, "core_dv": I.CORE_DV, "scanned_today": int(liq.sum()), "core_today": int(core.sum()),
            "wide_today": int((liq & ~core).sum()), "bands": bands, "raise_to": upper if raise_it else None,
            "rule": (f"Every Coinbase USD pair that trades normally, with a median daily dollar volume of ${floor / 1000:.0f}K+ over 30 days and {I.MIN_AGE}+ days of history, is scanned; "
                     "the list is rebuilt from fresh volumes at every scan. Coins under $2M a day are the wider list: graded on their own record, with stricter fill and slippage assumptions. "
                     "Each weekly calibration re-tests the floor and moves it one step when the evidence says so.")}


def run_backtest(data_dir, state_params: dict | None = None, extra_specs: list | None = None, probe: bool = True) -> tuple[dict, dict]:
    P = S.params_with_defaults({k: v for k, v in (state_params or {}).items() if k in ("costs", "risk", "manage", "grading", "custom", "retired", "split", "universe", "pace")})
    ind, w, part, meta = load_ind(data_dir, P)
    b = I.base_masks(ind)
    specs = S.all_specs(P)
    for sp in extra_specs or []:
        specs[sp["id"]] = sp
    results, frames = {}, []
    for sid, spec in specs.items():
        r = evaluate(spec, ind, P, b)
        tr = r.pop("_trades")
        results[sid] = r
        P["strategies"][sid] = {"enabled": r["enabled"], "params": r["params"], "market_conditions": r["market_conditions"], "mode": r["mode"]}
        if r["enabled"] and len(tr):
            if r["market_conditions"]:
                tr = tr[tr["condition"].isin(r["market_conditions"])]
            frames.append(tr)
    allt = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    G, min_week = P["grading"], int(P["pace"]["min_week"])
    table = grade_table(tier_of(allt, "core"), P["split"], G) if len(allt) else {}
    table_w = grade_table_wide(tier_of(allt, "wide"), table, G, own={k: P["split"] for k, v in specs.items() if wide_only(v)}) if len(allt) else {}
    P["grade_table"], P["grade_table_wide"] = table, table_w
    grading = {"rule": (f"A+ = the strategy's record in today's market condition shows {100 * G['aplus_win']:.0f}%+ wins after fees "
                        f"(at least {G['aplus_min_n']} trades on {G.get('aplus_min_days', 10)}+ separate days, shrunk toward its overall rate), most of its signal days were winners, and it held up on unseen data. "
                        f"Wider-list coins are graded on their own record ({G.get('wide_min_n', 40)}+ trades on {G.get('wide_min_days', 15)}+ days, the later half holding up) "
                        "and only where the strategy has already earned A or A+ on the core list. A = 58%+: watchlist only. When several A+ strategies flag the same coin on the same day, it ranks first.")}
    pace, universe = {}, {}
    if len(allt):
        P["confluence_groups"] = {k: v for k, v in nested_groups(allt).items() if k != v}
        g0 = add_confluence(apply_grades(allt, table, table_w), P["confluence_groups"])
        was_aplus = g0["grade"] == "A+"
        g, zones = apply_zones(g0, ind, P)
        P["zones"] = zones
        # The payoff rule comes after the zones on purpose (see payoff_grades): cells that win often but cannot clear
        # their own tickets' breakeven drop to A in the saved tables and in every figure below.
        payoff_cut = sorted(f"{s}|{tier}|{c}" for tier, tab in (("core", table), ("wide", table_w)) for s, cells in tab.items() for c, cell in cells.items()
                            if cell.get("grade") == "A+" and cell.get("payoff") is False)
        payoff_grades(table); payoff_grades(table_w)
        before_payoff = bt.stats(bt.done(g[g["grade"] == "A+"]))
        calm_n = int(((g["grade"] == "A+") & calm_coin(g, G)).sum())
        g = regrade(g, table, table_w, G)
        before_breadth = bt.stats(bt.done(g[g["grade"] == "A+"]))
        g_pre = g                                        # the graded frame before the quiet-day rule (apply_breadth returns a copy when it cuts)
        g, breadth = apply_breadth(g, P)                 # the quiet-day rule, last of the serve rules
        sweep = breadth_sweep(g_pre, P, min_week, breadth.get("min_coins"))      # what the account gets at each number
        chk = account_check(sweep, breadth.get("min_coins"))
        if not chk["passed"]:                            # the account does not bear the number out: fall back to the highest one it does
            g, breadth = apply_breadth(g_pre, P, max_k=chk["stands"] or 0)
            for r in sweep:
                r["in_force"] = bool((breadth.get("min_coins") or 0) == r["min_coins"])
        breadth.pop("_coins", None)
        breadth["sweep"], breadth["account_check"] = sweep, chk
        del g_pre
        P["breadth"] = {k: breadth.get(k) for k in ("min_coins", "exempt", "rule")}
        try:                                             # roadmap 25: each zone through the account (a report; a failure here never stops the night's book)
            grading["zone_what_if"] = zone_what_if(g0, ind, P, zones, table, table_w, breadth)
        except Exception as e:
            grading["zone_what_if"] = [{"error": f"{type(e).__name__}: {str(e)[:200]}"}]
        g["held_back"] = was_aplus.reindex(g.index).fillna(False) & (g["grade"] != "A+")      # A+ by its record, held back by a zone or a serve rule
        done_g = bt.done(g)
        ap = done_g[done_g["grade"] == "A+"]
        grading["aplus"] = {**bt.stats(ap), "by_year": bt.yearly(ap), "by_condition": bt.by_condition(ap)}
        grading["aplus_core"], grading["aplus_wide"] = bt.stats(tier_of(ap, "core")), bt.stats(tier_of(ap, "wide"))
        grading["confluence"] = confluence_report(ap, P["split"])
        grading["zones"] = zones
        grading["breadth"] = {**breadth, "aplus_before": {k: before_breadth.get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")},
                              "aplus_after": {k: grading["aplus"].get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")}}
        grading["payoff"] = {"rule": ("A+ also needs a sensible payoff: the win odds (never counted above "
                                      f"{100 * float(G.get('payoff_p_cap', 0.83)):.0f}%, the most such odds have delivered on unseen data) must clear the win rate the ticket needs to "
                                      "break even after fees if every loser ran to its stop. A cell that wins often but fails this drops to A (watchlist)."),
                             "cells_dropped": payoff_cut, "aplus_before": {k: before_payoff.get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")},
                             "aplus_after": {k: grading["aplus"].get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")},
                             "avg_r": round(float(ap["r_mult"].mean()), 3) if len(ap) and "r_mult" in ap else None,
                             "calm_coins": {"rule": f"An A+ setup also needs a coin whose daily range (14-day ATR over its price) is {100 * float(G.get('min_atr_pct') or 0):.0f}% or more: "
                                                    "on calmer coins A+ setups made nothing after fees in training and on unseen data alike.",
                                            "setups_dropped": calm_n}}
        P["confluence"] = grading["confluence"]
        core_all = tier_of(allt, "core")
        honest = apply_grades(core_all, payoff_grades(grade_table(core_all, P["split"], G, train_only=True)))
        honest["was_aplus"] = honest["grade"] == "A+"
        honest.loc[(honest["grade"] == "A+") & calm_coin(honest, G), "grade"] = "A"
        wide_all, wcut = tier_of(allt, "wide"), pd.Timestamp(WIDE_SPLIT)
        hw = None
        if len(wide_all):
            hw = apply_grades(wide_all, table, payoff_grades(grade_table_wide(wide_all[wide_all["signal_date"] < wcut], table, G)))
            hw["was_aplus"] = hw["grade"] == "A+"
            hw.loc[(hw["grade"] == "A+") & calm_coin(hw, G), "grade"] = "A"
        # The headline of each honest check stays what it says: cells chosen from the earlier years only, measured on
        # the later ones, with nothing in it that was worked out with the later years in view. The danger zones and the
        # quiet-day number are worked out on the whole record, so they belong in the "served" view beside it (what the
        # book as it stands would have sent). Quiet days are counted the way the scanner counts them: coins with an A+
        # setup that day in these early-years books, after the zones.
        hz = [x[(x["grade"] == "A+") & unblocked(x, ind, zones)] for x in (honest, hw) if x is not None and len(x)]
        hcoins = day_coins(pd.concat(hz)) if hz else pd.Series(dtype=float)
        kq, exq = breadth.get("min_coins"), set(breadth.get("exempt") or {})

        def served(x: pd.DataFrame) -> pd.Series:
            ok = unblocked(x, ind, zones)
            if kq and len(x):
                quiet = x["signal_date"].map(hcoins).fillna(0) < kq
                own = pd.Series([f"{s}|{t_}" in exq for s, t_ in zip(x["strategy"], x["tier"])], index=x.index)
                ok = ok & ~(quiet & ~own)
            return ok
        ho = bt.done(honest[(honest["grade"] == "A+") & (honest["signal_date"] >= pd.Timestamp(P["split"]))])
        grading["honest_check"] = {"what": "Core list: A+ cells chosen from the training years only, measured on unseen data", **bt.stats(ho),
                                   "served": bt.stats(ho[served(ho)]) if len(ho) else {"trades": 0}}
        P["odds_map"] = grading["odds_map"] = odds_map(core_all, P["split"], G)
        if hw is not None:
            hwo = bt.done(hw[(hw["grade"] == "A+") & (hw["signal_date"] >= wcut)])
            grading["honest_check_wide"] = {"what": f"Wider list: A+ cells chosen from its trades before {WIDE_SPLIT[:4]} only, measured on {WIDE_SPLIT[:4]} to now", **bt.stats(hwo),
                                            "served": bt.stats(hwo[served(hwo)]) if len(hwo) else {"trades": 0}}
        grading["all_enabled"] = bt.stats(done_g)
        rk = P["risk"]
        cutp = pd.Timestamp(P["split"])
        grading["account_replay"] = {"what": f"$1,500 start, A+ setups only, {rk['max_open_positions']} slots, {rk['risk_pct']}% risk a trade, position cap {rk['max_position_pct']}%",
                                     "full_history": bt.portfolio(ap, 1500.0, rk["max_open_positions"], rk["risk_pct"], rk["max_position_pct"]),
                                     "unseen_only": bt.portfolio(ap[ap["signal_date"] >= cutp], 1500.0, rk["max_open_positions"], rk["risk_pct"], rk["max_position_pct"]),
                                     "training_only": bt.portfolio(ap[ap["signal_date"] < cutp], 1500.0, rk["max_open_positions"], rk["risk_pct"], rk["max_position_pct"])}
        for r in grading.get("zone_what_if") or []:      # the replay above must be the one the zones report starts from
            if r.get("as_served"):
                r["as_served_matches"] = abs(float((r["as_served"]["unseen"] or {}).get("end_capital") or 0) - float(grading["account_replay"]["unseen_only"].get("end_capital") or 0)) < 0.01
        grading["sizing"] = [{"risk_pct": rp, **{k: bt.portfolio(x, 1500.0, rk["max_open_positions"], rp, rk["max_position_pct"]) for k, x in (("full_history", ap), ("unseen_only", ap[ap["signal_date"] >= cutp]))}}
                             for rp in (1.0, 2.0, 3.0, 5.0)]
        grading["slots"] = [{"slots": n, **bt.portfolio(ap[ap["signal_date"] >= cutp], 1500.0, n, rk["risk_pct"], rk["max_position_pct"])} for n in (4, 6, 8, 12)]
        pace = {"aplus_only": pace_report(g, P["split"], min_week), "last_52_weeks": pace_report(g, str((g["signal_date"].max() - pd.Timedelta(weeks=52)).date()), min_week)}
        # Top-ups are judged the way the honest check judges A+: cells graded on the earlier years only, measured on the
        # later ones, and only setups the book as it stands would not hold back. Graded with the later years in view (as
        # until 4 Dec 2026), a grade-A cell is often one that has just failed on them, so the test was stacked against
        # every top-up rule: 23 to 38% wins on the rehearsal book where the fair test reads 44 to 47% (52 to 57% on the core list alone).
        fair = []
        for x, c0 in ((honest, pd.Timestamp(P["split"])), (hw, wcut)):
            if x is None or not len(x):
                continue
            y = x[x["signal_date"] >= c0].copy()
            y["held_back"] = y["was_aplus"] & ~((y["grade"] == "A+") & served(y))
            # held back by the quiet-day rule and by nothing else: A+ by its early-years cell, a lively coin, a free zone
            y["quiet_only"] = (y["grade"] == "A+") & unblocked(y, ind, zones) & y["held_back"]
            y["day_coins"] = y["signal_date"].map(hcoins).fillna(0)
            y.loc[y["held_back"], "grade"] = "A"
            fair.append(y)
        P["topup"] = calibrate_topups(pd.concat(fair) if fair else g.iloc[0:0], P["split"], min_week, G)
        P["topup"]["basis"] = "Cells graded on the earlier years only, measured on the later ones (core list from the split, wider list from its own split); setups a zone or a serve rule holds back are never top-ups."
        pace["topup"] = P["topup"]
        pace["topup_what_if"] = topup_what_if(fair, P["split"], min_week, G, kq, P.get("risk"))
        universe = universe_report(ap, ind, P)
        if probe:                                    # keep the coin list as wide as the evidence supports, and no wider
            try:
                pr = floor_probe(data_dir, P)
            except Exception as e:
                pr = {"decision": "keep", "note": f"The floor probe could not run ({str(e)[:100]})."}
            if universe.get("raise_to"):
                pr = {**pr, "decision": "raise", "new_floor": universe["raise_to"],
                      "note": f"The lowest band in the list ({universe['bands'][0]['band']}) won only {100 * universe['bands'][0]['win_rate']:.0f}% of its A+ trades on unseen data, so the floor rises to ${universe['raise_to'] / 1000:.0f}K."}
            universe["probe"] = pr
            if pr.get("new_floor"):
                sp2 = {**(state_params or {}), "universe": {**P["universe"], "min_dv": float(pr["new_floor"]), "changed": now_iso()[:10], "why": pr["note"]}}
                P2, rep2 = run_backtest(data_dir, sp2, extra_specs, probe=False)
                rep2["universe"]["probe"] = pr
                return P2, rep2
    mk = ind["market"]
    cs = I.condition_series(mk).dropna()
    share = cs.value_counts(normalize=True).round(3).to_dict()
    P.update({"calibrated_at": now_iso(), "data_through": str(ind["close"].index.max().date()), "rev": int((state_params or {}).get("rev", 0)) + 1})
    report = {"generated_at": now_iso(), "data": {"first_bar": str(ind["close"].index.min().date()), "last_bar": str(ind["close"].index.max().date()),
                                                  "pairs": int(ind["close"].shape[1]), "liquid_today": int(ind["liquid"].iloc[-1].sum()),
                                                  "core_today": int(ind["is_core"].iloc[-1].sum()), "source": meta.get("source")},
              "split": P["split"], "costs": P["costs"], "enable_rule": S.ENABLE_RULE, "specialist_rule": SPECIALIST,
              "condition_rule": I.CONDITION_RULE, "condition_share": share, "condition_labels": I.CONDITION_LABEL,
              "strategies": results, "grading": grading, "pace": pace, "universe": universe, "grade_table": table}
    return P, report


def clean(o):
    """JSON-safe: NaN/inf -> None, numpy scalars -> python."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp, dt.date, dt.datetime)):
        return str(o)
    return o


KEEP_STATS = ("trades", "win_rate", "avg_ret", "profit_factor", "avg_hold", "fill_rate", "signal_days", "day_win_rate", "worst_loss")


def figures_doc(report: dict, P: dict) -> tuple:
    """The night's figures as one small journal document, written by the engine itself (4 Dec 2026).

    Two reasons. The backtest report is replaced every night (a weekly copy goes to the vault), so the nightly numbers
    the desk learns from survived only as sentences in the recalibration's journal entry; this keeps them as numbers,
    one document a night, packed into the vault with the other journals when they age. And the desk's daily check-in
    cannot load the 150 KB report, which is how the first live quiet-day number (13, against 4 in rehearsal) arrived
    with no band records to judge it by. The document reads as a journal entry on the dashboard (plain sentences) and
    carries the same figures as numbers under "figures". Its id carries the time, so it is always a new document."""
    g, pace = report.get("grading") or {}, report.get("pace") or {}
    br, stamp = g.get("breadth") or {}, now_iso()
    pc = lambda v, d=0: "n/a" if v is None else f"{100 * float(v):.{d}f}%"
    usd = lambda v: "n/a" if v is None else f"${float(v):,.0f}"
    rec = lambda s: "no trades" if not (s or {}).get("trades") else f"{pc(s.get('win_rate'))} of {s['trades']:,} at {100 * float(s.get('avg_ret') or 0):+.1f}% a trade"
    lines = []
    ap, hc, hw = g.get("aplus") or {}, g.get("honest_check") or {}, g.get("honest_check_wide") or {}
    if ap.get("trades"):
        lines.append(f"A+ setups, all history: {rec(ap)} (core list {rec(g.get('aplus_core'))}; wider list {rec(g.get('aplus_wide'))}).")
    if hc.get("trades"):
        lines.append(f"Honest check on unseen data (cells chosen from the earlier years only): core list {rec(hc)}, as the book would have sent them {rec(hc.get('served'))}"
                     + (f"; wider list {rec(hw)}, as sent {rec(hw.get('served'))}." if hw.get("trades") else "."))
    K = br.get("min_coins")
    if br.get("bands"):
        def band(r):
            rb, w = r.get("robust_all") or {}, r.get("whole_band") or {}
            return (f"{r['coins']} coins: {rec(r.get('all'))} (training {pc((r.get('train') or {}).get('win_rate'))}, unseen {pc((r.get('unseen') or {}).get('win_rate'))}), "
                    f"without its best tenth of days {rec(rb)}"
                    + (f"; the whole band, counting the strategies with a record of their own that the test leaves out, {rec(w)}" if w.get("trades") and w.get("trades") != (r.get("all") or {}).get("trades") else "")
                    + (": judged without an edge" + (f" (it fails on {' and on '.join(r.get('failed_on') or [])})" if r.get("failed_on") else "") if r.get("quiet") else ": holds up" if r.get("judged") else ": too few trades to judge"))
        lines.append("Quiet-day rule: " + (f"an A+ setup needs {K}+ coins with an A+ setup that day" if K else "no number in force")
                     + (", the top of the range the search covers, so it is a limit of the search and not a finding" if br.get("top_of_search") else "")
                     + f"; {br.get('blocked_setups', 0):,} setups on the watchlist for it, {len(br.get('exempt') or {})} strategy list{'' if len(br.get('exempt') or {}) == 1 else 's'} exempt. "
                     "Band by band (the part of each band the rule tests: strategies with a quiet-day record of their own are left out of it): " + "; ".join(band(r) for r in br["bands"]) + ".")
        if br.get("beyond"):
            lines.append("Measured, not applied (bands outside the search): " + "; ".join(band(r) for r in br["beyond"]) + ".")
    if br.get("sweep"):
        def sw(r):
            u, t = r.get("unseen") or {}, r.get("training") or {}
            return (("no rule" if not r["min_coins"] else f"{r['min_coins']}+ coins") + (" (in force)" if r.get("in_force") else "")
                    + f": unseen {pc(u.get('win_rate'), 1)} of {u.get('trades', 0):,}, {usd(u.get('end_capital'))}, drop {pc(u.get('max_dd'), 1)}"
                    + f"; training {pc(t.get('win_rate'), 1)} of {t.get('trades', 0):,}, {usd(t.get('end_capital'))}, drop {pc(t.get('max_dd'), 1)}"
                    + f"; weeks {pc(r.get('weeks_at_min_52'))}")
        lines.append("What the account gets at each quiet-day number (a report, not a decision; $1,500 start in each period; for each number: the account's win rate over its trades, end capital and "
                     "worst drop on unseen data, the same in the training years, and the share of the last 52 weeks with the minimum of A+ setups): " + " | ".join(sw(r) for r in br["sweep"]) + ".")
    if (br.get("account_check") or {}).get("note"):
        lines.append("Quiet-day number, account check: " + br["account_check"]["note"])
    ar = g.get("account_replay") or {}
    if ar:
        f_, u_ = ar.get("full_history") or {}, ar.get("unseen_only") or {}
        lines.append(f"Account replay: unseen data {usd(u_.get('end_capital'))}, {pc(u_.get('cagr'), 1)} a year, worst drop {pc(u_.get('max_dd'), 1)}, {pc(u_.get('win_rate'), 1)} wins over {u_.get('trades', 0):,} trades; "
                     f"full history {usd(f_.get('end_capital'))}, worst drop {pc(f_.get('max_dd'), 1)}, {pc(f_.get('win_rate'), 1)} wins.")
    zw = [r for r in (g.get("zone_what_if") or []) if r.get("zone")]
    if zw:
        acc = lambda a: (f"unseen {pc((a.get('unseen') or {}).get('win_rate'), 1)} of {(a.get('unseen') or {}).get('trades', 0):,}, {usd((a.get('unseen') or {}).get('end_capital'))}, drop {pc((a.get('unseen') or {}).get('max_dd'), 1)}"
                         f"; training {pc((a.get('training') or {}).get('win_rate'), 1)} of {(a.get('training') or {}).get('trades', 0):,}, {usd((a.get('training') or {}).get('end_capital'))}, drop {pc((a.get('training') or {}).get('max_dd'), 1)}")
        zs_ = lambda s: f"training {rec(s.get('training'))} on {(s.get('training') or {}).get('days', 0)} days, unseen {rec(s.get('unseen'))} on {(s.get('unseen') or {}).get('days', 0)} days"

        def zrow(r):
            flip = r.get("opened") or r.get("closed") or {}
            return (f"{r['label']} ({'blocked, ' + str(r.get('exempt', 0)) + ' strategy lists exempt' if r['blocked'] else 'open'}): "
                    + (f"opened to every strategy {acc(flip)}" if r["blocked"] else f"closed to all {acc(flip)}")
                    + f"; its A+ setups with the zone open {zs_(r.get('zone_setups_open') or {})}"
                    + (f", as served {zs_(r.get('zone_setups_served') or {})}" if r["blocked"] else ""))
        lines.append("Danger zones through the account (a report, not a decision; $1,500 start in each period). As served: " + acc(zw[0].get("as_served") or {})
                     + ("" if zw[0].get("as_served_matches", True) else " (does NOT match the night's account replay: read the zone figures with care)")
                     + ". " + " | ".join(zrow(r) for r in zw) + ".")
    elif g.get("zone_what_if"):
        lines.append("Danger zones through the account: the report failed tonight (" + str((g["zone_what_if"][0] or {}).get("error")) + "); the book is unaffected.")
    pa, p52 = pace.get("aplus_only") or {}, pace.get("last_52_weeks") or {}
    if pa:
        lines.append(f"Weekly pace on A+ setups alone: {pa.get('per_week')} a week since {pa.get('since')}, {pc(pa.get('weeks_at_min'))} of weeks with {pa.get('min_week')}+; "
                     f"last 52 weeks {p52.get('per_week')} a week, {pc(p52.get('weeks_at_min'))} of weeks.")
    tu, wi = pace.get("topup") or {}, pace.get("topup_what_if") or {}
    if tu:
        lines.append("Top-ups: " + str(tu.get("note") or "") + " Floors tried (win odds floor: wins of top-ups, average trade): "
                     + "; ".join(f"{pc(r.get('floor'))}: {pc(r.get('win_rate'))} of {r.get('trades', 0)}, {100 * float(r.get('avg_ret') or 0):+.1f}%" for r in (tu.get("tried") or [])) + ".")
    if wi.get("rows"):
        lines.append("Top-ups, what-if (not in force): only the setups the quiet-day rule alone holds back, sent as top-ups in weeks behind pace, by the fewest coins the day must have: "
                     + "; ".join(f"{r['day_coins_from']}+ coins: {pc(r.get('win_rate'))} of {r.get('trades') or 0} at {100 * float(r.get('avg_ret') or 0):+.1f}%, profit factor {r.get('profit_factor')}, "
                                 f"weeks at the minimum {pc(r.get('weeks_at_min'))}, the account with them {pc((r.get('account_with') or {}).get('win_rate'), 1)} wins and {usd((r.get('account_with') or {}).get('end_capital'))}"
                                 + (" (passes the top-up test)" if r.get("passed") else "") for r in wi["rows"])
                     + f"; the account without them {pc((wi.get('account_without') or {}).get('win_rate'), 1)} wins and {usd((wi.get('account_without') or {}).get('end_capital'))} (unseen data, early-years cells). " + str(wi.get("note") or ""))
    zs, pay = g.get("zones") or {}, g.get("payoff") or {}
    st_ = report.get("strategies") or {}
    figures = {"data_through": (report.get("data") or {}).get("last_bar"), "strategies": {"on": sum(1 for r in st_.values() if r.get("enabled")), "all": len(st_)},
               "aplus": {k: ap.get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor", "by_year")},
               "aplus_core": {k: (g.get("aplus_core") or {}).get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")},
               "aplus_wide": {k: (g.get("aplus_wide") or {}).get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")},
               "honest_check": {**{k: hc.get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")}, "served": {k: (hc.get("served") or {}).get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")}},
               "honest_check_wide": {**{k: hw.get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")}, "served": {k: (hw.get("served") or {}).get(k) for k in ("trades", "win_rate", "avg_ret", "profit_factor")}},
               "breadth": {k: br.get(k) for k in ("min_coins", "top_of_search", "blocked_setups", "aplus_before", "aplus_after", "sweep", "account_check")}
                          | {"exempt": sorted(br.get("exempt") or {}), **{k: [{a: b for a, b in r.items() if not a.startswith("settled_")} for r in (br.get(k) or [])] for k in ("bands", "beyond")}},
               "account_replay": {k: ar.get(k) for k in ("full_history", "unseen_only")},
               "pace": {"aplus_only": pa, "last_52_weeks": p52, "topup": {k: tu.get(k) for k in ("ok", "floor", "trades", "win_rate", "avg_ret", "tried")}, "topup_what_if": wi},
               "zones": {"blocked": zs.get("blocked"), "exempt": {z: len(v or {}) for z, v in (zs.get("exempt") or {}).items()}},
               "zone_what_if": g.get("zone_what_if") or [],
               "payoff": {"cells_dropped": len(pay.get("cells_dropped") or []), "avg_r": pay.get("avg_r"), "calm_setups_dropped": (pay.get("calm_coins") or {}).get("setups_dropped")},
               "universe": {k: (report.get("universe") or {}).get(k) for k in ("min_dv", "scanned_today", "core_today", "wide_today")}}
    did = f"{stamp[:10]}-figures-{stamp[11:13]}{stamp[14:16]}"
    return ("journal", did, {"id": did, "date": stamp[:10], "created_at": stamp, "market_label": "Recalibration figures", "kind": "figures",
                             "notes": "The numbers behind tonight's recalibration, written by the engine: kept every night so the record can be read back and compared.",
                             "insights": lines, "figures": figures})


def slim_report(report: dict) -> dict:
    """The version of the report the dashboard stores: everything it shows, without the bulky search detail
    (the full report stays in backtest_report.json)."""
    out = {k: v for k, v in report.items() if k not in ("strategies", "grade_table", "specialist_rule", "enable_rule")}
    g = out.get("grading") or {}
    for k in ("aplus", "aplus_core", "aplus_wide", "honest_check", "honest_check_wide", "all_enabled"):   # drop the bulky exit mix
        if isinstance(g.get(k), dict):
            g[k] = {a: b for a, b in g[k].items() if a not in ("exit_mix", "median_ret", "avg_r")}
    out["strategies"] = {}
    for sid, r in report["strategies"].items():
        out["strategies"][sid] = {**{k: r.get(k) for k in ("label", "family", "about", "params", "enabled", "mode", "market_conditions", "reason", "rules")},
                                  "train": {k: r["train"].get(k) for k in KEEP_STATS}, "oos": {k: r["oos"].get(k) for k in KEEP_STATS},
                                  "wide": {k: (r.get("wide") or {}).get(k) for k in ("trades", "win_rate", "avg_ret", "signal_days", "day_win_rate")},
                                  "checks": [{k: c.get(k) for k in ("key", "value", "need", "ok")} for c in r.get("checks", [])]}
    return out


def write_docs_coll(out, docs: list) -> list:
    """docs = [(collection, doc_id, data)]. Writes each under out/docs/ plus out/writes.json for the database. The
    strategy book, the backtest report and the lessons registry are written in parts (engine/book.py): their part
    documents first, then the main document that names them."""
    from . import book
    return book.write_docs(out, docs, clean)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["backtest"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--state", default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    sp, extra = None, []
    if a.state:
        from .portfolio import load_state
        st = load_state(a.state)
        sp = st.get("params")
        # Since 2 Dec 2026 a research candidate joins the book only through promotion (research promote), which applies the
        # guards: at most three a run, today's market first, barred from Bitcoin zones where it fails without its best days,
        # and the size brake on this one document. Until then the recalibration tests waiting candidates and reports them,
        # but never switches them on itself (on 2 Dec it had switched on 23 at once, around all of those guards).
        waiting = [r["id"] for r in st.get("research", {}).values() if r.get("verdict") == "candidate" and r.get("spec")
                   and r["id"] not in ((sp or {}).get("retired") or {}) and r["id"] not in ((sp or {}).get("custom") or {})]
        extra = []
    f = S.HERE / "params.json"
    shipped = json.loads(f.read_text()) if f.exists() else {}
    if not (sp and sp.get("strategies")):   # nothing saved yet: start from the settings shipped with the engine
        sp = shipped
    retired = {**(shipped.get("retired") or {}), **(sp.get("retired") or {})}
    custom = {**(shipped.get("custom") or {}), **(sp.get("custom") or {})}   # promoted strategies are never lost...
    rev_of = lambda c: int(((c or {}).get("spec") or c or {}).get("rev", 0) or 0)
    for k, c in (shipped.get("custom") or {}).items():                     # ...and a rule revised in the engine replaces its older stored version
        if rev_of(c) > rev_of(custom.get(k)):
            custom[k] = c
    sp = {**sp, "custom": {k: v for k, v in custom.items() if k not in retired}, "retired": retired}   # ...and retired ones never return
    extra = [e for e in extra if e["id"] not in retired and e["id"] not in sp["custom"]]   # a live strategy's rule lives in custom, not in its old research record
    if a.state:   # backtests use the fees the account really pays (Funds, Desk settings)
        s_ = st.get("settings") or {}
        if s_.get("maker_fee_pct") is not None and s_.get("taker_fee_pct") is not None:
            sp = {**sp, "costs": {**(sp.get("costs") or {}), "maker_pct": float(s_["maker_fee_pct"]), "taker_pct": float(s_["taker_fee_pct"])}}
        if s_.get("max_open_positions"):
            sp = {**sp, "risk": {**(sp.get("risk") or {}), "max_open_positions": int(s_["max_open_positions"]), "risk_pct": float(s_.get("risk_pct") or 2.0),
                                 "max_position_pct": float(s_.get("max_position_pct") or 30.0)}}
    P, report = run_backtest(a.data, sp, extra)
    if a.state:
        from . import book
        report["waiting_for_promotion"] = waiting
        report["book_kb"] = round(book.kb(clean(P)), 1)                                   # the whole book
        kb = book.largest_kb("strategy", "params", clean(P))                              # its largest single document
        report["book_largest_doc_kb"] = round(kb, 1)
        if kb > BOOK_MAX_KB:
            report["book_note"] = (f"One document of the strategy book is {kb:.0f} KB, over the {BOOK_MAX_KB} KB safety line: promotion is paused "
                                   "until another of its growing keys is stored in parts (engine/book.py LAYOUT).")
        if st.get("params"):   # the book as exported, merged from its parts, for the run's before/after comparison
            (out / "params_before.json").write_text(json.dumps(clean(st["params"]), indent=1, default=str))
            if "strategy/params" in book.STORED_IN_PARTS and (pathlib.Path(a.state) / "strategy").is_dir():
                # and as the exported strategy/params a run reads when it compares, so that comparison sees the whole book
                (pathlib.Path(a.state) / "strategy" / "params.json").write_text(json.dumps({**clean(st["params"]), "_parts": {"kind": "maps"}}, default=str))
    P["retired"] = retired
    for sid in [e["id"] for e in extra]:
        if sid in retired:
            continue
        if P["strategies"].get(sid, {}).get("enabled"):
            P["custom"][sid] = {"spec": next(e for e in extra if e["id"] == sid), "promoted_at": now_iso()}
        elif sid not in (P.get("custom") or {}):
            P["strategies"].pop(sid, None)
    (out / "params.json").write_text(json.dumps(clean(P), indent=1))
    (out / "backtest_report.json").write_text(json.dumps(clean(report), indent=1))
    write_docs_coll(out, [("strategy", "params", P), ("strategy", "backtest", slim_report(report)), figures_doc(report, P)])
    for sid, r in report["strategies"].items():
        t, o = r["train"], r["oos"]
        print(f"{sid:16s} {'ON ' if r['enabled'] else 'off'} {r['mode']:12s} train n={t.get('trades', 0):5d} win={t.get('win_rate')} pf={t.get('profit_factor')} avg={t.get('avg_ret')} | "
              f"unseen n={o.get('trades', 0):5d} win={o.get('win_rate')} pf={o.get('profit_factor')} avg={o.get('avg_ret')}")
    print(json.dumps(clean(report["grading"]), indent=1)[:3000])


if __name__ == "__main__":
    main()
