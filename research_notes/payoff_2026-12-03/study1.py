import json, sys, pickle, pandas as pd, numpy as np
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import calibrate as C, indicators as I, rules, backtest as bt, strategies as S
P = json.load(open('/tmp/cal5/params.json'))
ind, *_ = C.load_ind('/home/claude/cdata', P); b = I.base_masks(ind)
specs = S.all_specs(P)
extra = {}
for f in ('research_seed_hunt', 'research_seed_own', 'research_seed_tune'):
    for sp in json.load(open(f'engine/{f}.json')):
        if sp['id'] not in specs: extra[sp['id']] = sp
frames = []
for sid, spec in {**specs, **extra}.items():
    rec = (P['strategies'].get(sid) or {})
    try:
        if sid in extra:
            r = C.evaluate(spec, ind, P, b); tr = r.pop('_trades')
            if not r['enabled']: continue
            mc = r['market_conditions']
        else:
            if not rec.get('enabled'): continue
            plan = rules.build_plan({k: v for k, v in spec.items() if k != 'market_conditions'}, ind, P, b, rec.get('params') or {}, name=sid)
            tr = bt.simulate(plan, ind, P['costs'], manage=P.get('manage')); mc = rec.get('market_conditions')
        tr = bt.done(tr)
        if mc: tr = tr[tr['condition'].isin(mc)]
        tr = tr.assign(src='seed' if sid in extra else 'book'); frames.append(tr)
    except Exception as e:
        print('ERR', sid, str(e)[:100])
allt = pd.concat(frames, ignore_index=True)
G = P['grading']
table = C.grade_table(C.tier_of(allt, 'core'), P['split'], G)
table_w = C.grade_table_wide(C.tier_of(allt, 'wide'), table, G, own={k: P['split'] for k, v in {**specs, **extra}.items() if C.wide_only(v)})
g = C.apply_grades(allt, table, table_w)
pickle.dump((g, table, table_w), open('/home/claude/rr/g.pkl', 'wb'))
print(len(g), g['strategy'].nunique(), list(g.columns))
