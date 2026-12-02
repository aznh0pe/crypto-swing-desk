"""Coin pool study, 2 Dec 2026: do the coins below the $150K-a-day floor hold A+ setups once the exits are built for win rate?

The floor (60 days of age, $150K median 30-day dollar volume) was set on the standard exits: the $100-150K band won 66% under
doubled friction against the 72% the desk needs. This runs the hunt (engine/hunt.py: every coin state and market state, 21
plans with near-target exits, a holdout the selection never sees) on one band of thin coins only, at doubled wide-list
friction (slippage 0.70%, fill margin 0.60%), and reports what held up on the holdout.

Usage: python3 research_notes/coin_pool_hunt_2026-12-02.py <data> <state> <out> <lo_dv> <hi_dv> [holdout]
"""
import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from engine import calibrate as C  # noqa: E402
from engine import hunt as H  # noqa: E402
from engine import strategies as S  # noqa: E402

data, state, out, lo, hi = sys.argv[1], sys.argv[2], pathlib.Path(sys.argv[3]), float(sys.argv[4]), float(sys.argv[5])
holdout = sys.argv[6] if len(sys.argv) > 6 else "2026-03-01"
out.mkdir(parents=True, exist_ok=True)

_load, _pwd, _lp = C.load_ind, S.params_with_defaults, S.load_params


def thin_costs(P):
    P = dict(P)
    k = dict(P["costs"])
    k["wide_slippage_pct"] = 2 * k.get("wide_slippage_pct", 0.35)
    k["wide_fill_margin_pct"] = 2 * k.get("wide_fill_margin_pct", 0.30)
    P["costs"] = k
    return P


def load_band(data_dir, P=None):
    P2 = dict(P or {})
    P2["universe"] = {**(P2.get("universe") or {}), "min_dv": min(lo, 50_000)}
    ind, *rest = _load(data_dir, P2)
    band = ind["liquid"] & (ind["dv30"] >= lo) & (ind["dv30"] < hi)
    ind["liquid"] = band
    ind["is_core"] = band & False          # thin coins are never core: wide-list costs apply, and only the wide tier runs
    return (ind, *rest)


C.load_ind = load_band
S.params_with_defaults = lambda p: thin_costs(_pwd(p))
S.load_params = lambda p: thin_costs(_lp(p))
H.C.load_ind, H.S.params_with_defaults, H.S.load_params = C.load_ind, S.params_with_defaults, S.load_params

res = H.hunt(data, state, 40, "all", log=lambda s: print(s, flush=True), holdout=holdout)
(out / "hunt.json").write_text(json.dumps(res, indent=1, default=str))


def held(c):
    h = (c.get("holdout") or {}).get("all") or {}
    return bool(h.get("n", 0) >= 15 and (h.get("win") or 0) >= 0.66 and (h.get("avg") or 0) >= 0.004)


summary = {"band": f"${lo / 1000:.0f}-{hi / 1000:.0f}K", "holdout_from": holdout, "tried": res["combinations_tried"], "found": res["found"]}
for k in ("all_weather", "today", "current_condition"):
    L = res[k]
    summary[k] = {"chosen": len(L), "held": sum(held(c) for c in L),
                  "best_held": [{"coin": c["coin"], "market": c["market"], "plan": c["plan"], "unseen": c["all"]["unseen"],
                                 "holdout": c["holdout"]["all"]} for c in L if held(c)][:6]}
(out / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
print(json.dumps(summary, default=str))
