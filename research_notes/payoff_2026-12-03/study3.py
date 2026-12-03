import json, sys, pickle, pandas as pd, numpy as np, copy
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import calibrate as C, indicators as I, rules, backtest as bt, strategies as S
P0 = json.load(open('/tmp/cal5/params.json'))
ind, *_ = C.load_ind('/home/claude/cdata', P0); b = I.base_masks(ind)
specs = S.all_specs(P0); seedp = {}
for f in ('research_seed_hunt', 'research_seed_own', 'research_seed_tune'):
    for sp in json.load(open(f'/home/claude/crypto-swing-desk/engine/{f}.json')):
        if sp['id'] not in specs:
            r = C.evaluate(sp, ind, P0, b); r.pop('_trades')
            if r['enabled']: specs[sp['id']] = sp; seedp[sp['id']] = r
out = {}
for cap in (None, 2.5, 2.0, 1.5):
    P = copy.deepcopy(P0); P['risk']['stop_cap_atr'] = cap
    frames = []
    for sid, spec in specs.items():
        rec = seedp.get(sid) or P['strategies'].get(sid) or {}
        if not rec.get('enabled'): continue
        plan = rules.build_plan({k: v for k, v in spec.items() if k != 'market_conditions'}, ind, P, b, rec.get('params') or {}, name=sid)
        tr = bt.done(bt.simulate(plan, ind, P['costs'], manage=P.get('manage')))
        if rec.get('market_conditions'): tr = tr[tr['condition'].isin(rec['market_conditions'])]
        frames.append(tr)
    out[cap] = pd.concat(frames, ignore_index=True)
    print('cap', cap, len(out[cap]), flush=True)
pickle.dump((out, {k: C.wide_only(v) for k, v in specs.items()}), open('/home/claude/rr/caps.pkl', 'wb'))
