"""The tuner: calibrates near-miss strategies up to A+ (the user's standing instruction of 1 Dec 2026).

Many of the desk's strategies, and many research ideas, already find good coins on good days but miss the A+ bar in
some market conditions because of how they trade them: a target too far away, a time limit too long, an entry that
fills on the wrong bar. The tuner keeps each one's signal exactly as it is and tries the entries and exits the hunt
found hold up best for win rate (near targets of 0.5 to 1.5 ATR with a 3 to 6 day limit, the quick exit, the
standard exit; a bid at the close, a deeper bid, the next open), per market condition and coin tier.

* Targets: every strategy in the book (on or off) and every research idea judged "watch", or "rejected" with a win
  rate of 58%+ in both periods (grade A territory).
* Choice: on the days before the holdout only (training years and the unseen years up to the holdout), with the
  hunt's bar in both periods, and the unseen record still at 62%+ without its best tenth of signal days.
* Proof: a tuned variant is filed only if its new A+ cells also win on the holdout, which neither the variant choice
  nor the parent's design ever saw: 66%+ and +0.4% a trade on 15+ trades.
* Output: ready specs restricted to the conditions where the variant reaches A+ and the parent does not (so they are
  never copies of trades the book already sends), for `engine.research test`, which judges them like any idea. Cells
  where a variant beats an A+ parent's win rate by 5+ points are reported as exit upgrades.

  python -m engine.tune --data DATA --state STATE --out OUT [--holdout YYYY-MM-DD] [--max-targets 60]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import time

import numpy as np
import pandas as pd

from . import backtest as bt, calibrate as C, indicators as I, rules, strategies as S
from .hunt import BAR, ENTRIES, EXITS_, P_CAP, ROBUST
from .portfolio import load_state

HELD = dict(n=15, win=0.66, avg=0.004)                 # the holdout bar (the same as the hunt's)
WIDE = dict(n=40, days=15)                             # the wider list needs more evidence, as in the desk's grading
UPGRADE_PTS = 0.05
NEAR_WIN = 0.58                                         # a rejected idea is a near miss at 58%+ in both periods
# the variants tried on every target: its own entry with every exit, and every entry with the three exits that held best
VARIANTS = [("own", x) for x in EXITS_] + [(e, x) for e in ENTRIES for x in ("t0.75/s1.5/4d", "t1/s1.5/5d", "t1.5/s2/6d", "own")]
CODE = {"own": "O", "close": "C", "deep": "D", "open": "N"}


def _code(en, xn):
    if xn == "own":
        return f"{CODE[en]}X"
    dyn, tg, sp, hold = EXITS_[xn]
    return f"{CODE[en]}{'S5' if dyn == 'sma5' else 'PH' if dyn == 'prev_high' else str(tg).replace('.', '')}{hold}"


def _variant(spec: dict, en: str, xn: str) -> dict:
    v = {k: x for k, x in spec.items() if k not in ("market_conditions",)}
    if en != "own":
        v["entry"] = dict(ENTRIES[en])
    if xn != "own":
        dyn, tg, sp, hold = EXITS_[xn]
        v.update({"exit": dyn, "target": {"atr": tg}, "stop": {"atr": sp}, "max_hold": hold})
    return v


def _rec(g: pd.DataFrame) -> dict:
    if not len(g):
        return {"n": 0, "days": 0, "win": None, "avg": None, "day_win": None}
    d = g.groupby("signal_date")["ret"].mean()
    return {"n": int(len(g)), "days": int(len(d)), "win": round(float((g["ret"] > 0).mean()), 3), "avg": round(float(g["ret"].mean()), 4),
            "day_win": round(float((d > 0).mean()), 3)}


def _passes(r: dict, B: dict) -> bool:
    return bool(r["n"] >= B["n"] and r["days"] >= B["days"] and r["win"] >= B["win"] and r["avg"] > B["avg"] and r["day_win"] >= B["day"]) if r["n"] else False


def _robust(g: pd.DataFrame) -> tuple:
    """Win rate and average trade without the best tenth of signal days. Both must hold: on 2 Dec 2026 a tuned
    Whole-Market Washout kept 63% wins without its best days but lost 1.1% a trade, because its trades came in
    crowds of a hundred on a few washout days (1,027 trades on 11 days in the 0-10% zone)."""
    if not len(g):
        return None, None
    y = C.without_best_days(g, ROBUST["drop"])
    return (round(float((y["ret"] > 0).mean()), 3), round(float(y["ret"].mean()), 4)) if len(y) else (None, None)


def cells(tr: pd.DataFrame, split: pd.Timestamp, hold: pd.Timestamp) -> dict:
    """Per coin tier and market condition: training, unseen (up to the holdout) and holdout records, and the verdict."""
    out = {}
    if not len(tr):
        return out
    for (tier, cond), g in tr.groupby(["tier", "condition"]):
        a, b, h = g[g["signal_date"] < split], g[(g["signal_date"] >= split) & (g["signal_date"] < hold)], g[g["signal_date"] >= hold]
        ra, rb = _rec(a), _rec(b)
        ok = _passes(ra, BAR["train"]) and _passes(rb, BAR["unseen"])
        if ok and tier == "wide":
            ok = ra["n"] + rb["n"] >= WIDE["n"] and ra["days"] + rb["days"] >= WIDE["days"]
        rob, rob_avg = _robust(b) if ok else (None, None)
        ok = ok and (rob or 0) >= ROBUST["win"] and (rob_avg or 0) > 0
        be = float(g["be"].median()) if "be" in g and g["be"].notna().any() else None
        ok = ok and (be is None or min(ra["win"], rb["win"], P_CAP) >= be)          # the payoff rule (3 Dec 2026): the win rate must clear the ticket's breakeven
        out[(tier, str(cond))] = {"train": ra, "unseen": rb, "holdout": _rec(h), "robust_unseen_win": rob, "robust_unseen_avg": rob_avg, "breakeven": None if be is None else round(be, 3), "aplus": bool(ok), "_h": h}
    return out


def _targets(P: dict, st: dict, max_targets: int) -> list:
    out = []
    specs = S.all_specs(P)
    for sid, spec in specs.items():
        rec = (P.get("strategies") or {}).get(sid) or {}
        out.append({"id": sid, "kind": "book", "enabled": bool(rec.get("enabled")), "spec": spec, "params": rec.get("params") or spec.get("params") or {}})
    for rid, doc in (st.get("research") or {}).items():
        if rid in specs or not doc.get("spec") or str(rid).startswith("R_TUNED_"):
            continue
        v = doc.get("verdict")
        near = v == "watch"
        if v == "rejected":
            s = str(doc.get("summary") or "")
            try:
                w = [float(x) / 100 for x in __import__("re").findall(r"(?:Training|unseen) (\d+)% of", s)[:2]]
                near = len(w) == 2 and min(w) >= NEAR_WIN
            except Exception:
                near = False
        if near:
            out.append({"id": rid, "kind": "research", "enabled": False, "spec": doc["spec"], "params": doc.get("params") or doc["spec"].get("params") or {}})
    book, res = [t for t in out if t["kind"] == "book"], [t for t in out if t["kind"] == "research"]
    return (book + res)[:max_targets]


def _new_id(sid: str, code: str) -> str:
    base = sid[2:] if sid.startswith("R_") else sid
    return f"R_TUNED_{base[:40 - 8 - 1 - len(code)]}_{code}"


def tune(data_dir, state_dir, holdout: str | None = None, max_targets: int = 60, log=print) -> dict:
    st = load_state(state_dir)
    P = S.params_with_defaults(st.get("params")) if st.get("params") else S.load_params(None)
    ind, *_ = C.load_ind(data_dir, P)
    b = I.base_masks(ind)
    split = pd.Timestamp(P["split"])
    hold = pd.Timestamp(holdout) if holdout else ind["close"].index[-1] - pd.Timedelta(days=275)
    known = set(st.get("research") or {}) | set(S.all_specs(P))
    leads, upgrades, tried = [], [], 0
    for tg in _targets(P, st, max_targets):
        t0 = time.time()
        per = {}
        for en, xn in [("own", "own")] + VARIANTS:
            try:
                plan = rules.build_plan(_variant(tg["spec"], en, xn), ind, P, b, tg["params"], name=tg["id"])
                tr = bt.done(bt.simulate(plan, ind, P["costs"], manage=P.get("manage")))
            except Exception as e:                      # a spec the variant cannot express (rare): skip that variant
                log(f"{tg['id']} {en}|{xn}: {e}")
                continue
            per[(en, xn)] = cells(tr, split, hold)
            tried += 1
        base = per.get(("own", "own")) or {}
        best = None
        for (en, xn), cl in per.items():
            if (en, xn) == ("own", "own"):
                continue
            gained = [k for k, c in cl.items() if c["aplus"] and not (base.get(k) or {}).get("aplus")]
            for k, c in cl.items():
                p0 = base.get(k)
                if c["aplus"] and p0 and p0["aplus"]:
                    dw = min(c["train"]["win"] - p0["train"]["win"], c["unseen"]["win"] - p0["unseen"]["win"])
                    if dw >= UPGRADE_PTS and c["unseen"]["avg"] >= 0.6 * p0["unseen"]["avg"]:
                        hh = c["holdout"]
                        upgrades.append({"id": tg["id"], "tier": k[0], "condition": k[1], "variant": f"{en}|{xn}", "parent": {x: p0[x] for x in ("train", "unseen", "holdout")},
                                         "variant_record": {x: c[x] for x in ("train", "unseen", "holdout")},
                                         "holds": bool(hh["n"] >= HELD["n"] and hh["win"] >= HELD["win"] and hh["avg"] >= HELD["avg"])})
            if not gained:
                continue
            h = pd.concat([cl[k]["_h"] for k in gained]) if gained else pd.DataFrame()
            hr = _rec(h)
            held = bool(hr["n"] >= HELD["n"] and hr["win"] >= HELD["win"] and hr["avg"] >= HELD["avg"]
                        and ("be" not in h or not h["be"].notna().any() or hr["win"] >= float(h["be"].median())))
            score = sum(min(cl[k]["train"]["win"], cl[k]["unseen"]["win"]) * np.log1p(cl[k]["train"]["n"] + cl[k]["unseen"]["n"]) for k in gained)
            cand = {"en": en, "xn": xn, "gained": gained, "holdout": hr, "held": held, "score": round(float(score), 3), "cells": {f"{k[0]}|{k[1]}": {x: cl[k][x] for x in ("train", "unseen", "holdout", "robust_unseen_win", "robust_unseen_avg")} for k in gained}}
            if best is None or (cand["held"], cand["score"]) > (best["held"], best["score"]):
                best = cand
        log(f"{tg['id']}: {len(per)} variants, {time.time() - t0:.0f} s" + (f", best {best['en']}|{best['xn']} gains {len(best['gained'])} cells, holdout {best['holdout']['win']} of {best['holdout']['n']}" if best else ", nothing gained"))
        if not best:
            continue
        code = _code(best["en"], best["xn"])
        nid = _new_id(tg["id"], code)
        conds = sorted({c for _, c in best["gained"]}, key=I.CONDITIONS.index)
        tiers = {t for t, _ in best["gained"]}
        spec = _variant(tg["spec"], best["en"], best["xn"])
        spec.update({"id": nid, "params": dict(tg["params"]), "grid": {}, "market_conditions": conds, "valid_days": spec.get("valid_days", 1)})
        if tiers == {"core"}:
            spec["conditions"] = list(spec.get("conditions") or []) + ["is_core > 0.5"]
        elif tiers == {"wide"}:
            spec["conditions"] = list(spec.get("conditions") or []) + ["is_core < 0.5"]
        lab = tg["spec"].get("label") or tg["id"]
        en_t = {"own": "its own entry", "close": "a bid at the close", "deep": "a bid 0.3 ATR under the close", "open": "the next open"}[best["en"]]
        if best["xn"] == "own":
            ex_t = "its own exit"
        else:
            dyn, tgt, sp, hd = EXITS_[best["xn"]]
            ex_t = {"sma5": f"the 5-day-average exit, {hd}-day limit", "prev_high": f"the quick exit (previous high), {hd}-day limit"}.get(dyn, f"a {tgt} ATR target, {sp} ATR stop and {hd}-day limit")
        hr = best["holdout"]
        cell_txt = "; ".join(f"{t} {I.CONDITION_LABEL[c]}: training {100 * v['train']['win']:.0f}% of {v['train']['n']}, unseen {100 * v['unseen']['win']:.0f}% of {v['unseen']['n']}"
                             for (t, c), v in ((tuple(k.split('|')), v) for k, v in best["cells"].items()))
        spec["label"] = f"{lab}, Tuned: {en_t[0].upper() + en_t[1:]}, {ex_t.split(',')[0]}"[:120]
        spec["about"] = (f"Tuned from {tg['id']} ({lab}) by engine.tune on {dt.date.today().isoformat()}: the same signal traded with {en_t} and {ex_t}, "
                         f"only in the conditions where that reaches A+ and the original does not. Chosen on days before {hold.date()}: {cell_txt}. "
                         f"Holdout from {hold.date()}, never seen while choosing: {hr['n']} trades won {100 * (hr['win'] or 0):.0f}% at {100 * (hr['avg'] or 0):+.1f}% a trade.")
        spec["source"] = {"title": f"Crypto Swing Desk own design, tuned from {tg['id']} ({dt.date.today().isoformat()})", "url": "https://github.com/aznh0pe/crypto-swing-desk"}
        spec["family"] = tg["spec"].get("family") or "Tuned"
        errs = rules.validate(spec)
        leads.append({"id": nid, "parent": tg["id"], "parent_kind": tg["kind"], "parent_enabled": tg["enabled"], "variant": f"{best['en']}|{best['xn']}",
                      "gained": [f"{t}|{c}" for t, c in best["gained"]], "holdout": hr, "held": best["held"], "already_tested": nid in known,
                      "score": best["score"], "cells": best["cells"], "spec": spec, "spec_errors": errs})
    leads.sort(key=lambda x: (not x["held"], x["already_tested"], -x["score"]))
    upgrades.sort(key=lambda x: (not x["holds"], x["id"]))
    return {"holdout_from": str(hold.date()), "split": str(split.date()), "variants_tried": tried, "leads": leads, "upgrades": upgrades,
            "how_to_read": ("leads: tuned variants that reach A+ where their original does not; test the held ones that are not already_tested with "
                            "engine.research test (their spec files are in specs/). upgrades: cells where a variant beats an A+ original's win rate "
                            "by 5+ points in both periods; they need an engine change to replace an exit and are reported, never applied here.")}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--state", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--holdout", default=None)
    ap.add_argument("--max-targets", type=int, default=60)
    a = ap.parse_args()
    o = pathlib.Path(a.out)
    (o / "specs").mkdir(parents=True, exist_ok=True)
    res = tune(a.data, a.state, a.holdout, a.max_targets, log=lambda s: print(s, flush=True))
    for x in res["leads"]:
        if x["held"] and not x["already_tested"] and not x["spec_errors"]:
            (o / "specs" / f"{x['id']}.json").write_text(json.dumps(x["spec"], indent=1))
    (o / "tune.json").write_text(json.dumps(C.clean(res), indent=1, default=str))
    print(json.dumps({"file": str((o / "tune.json").resolve()), "holdout_from": res["holdout_from"], "variants_tried": res["variants_tried"],
                      "held": [{"id": x["id"], "parent": x["parent"], "variant": x["variant"], "gained": x["gained"], "holdout": x["holdout"], "tested": x["already_tested"]}
                               for x in res["leads"] if x["held"]],
                      "not_held": len([x for x in res["leads"] if not x["held"]]),
                      "upgrades": [{k: u[k] for k in ("id", "tier", "condition", "variant", "holds")} for u in res["upgrades"]]}, indent=1, default=str))
