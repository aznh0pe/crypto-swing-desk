import json, sys, pickle, pandas as pd, numpy as np, copy
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import calibrate as C, indicators as I, rules, backtest as bt, strategies as S
P = json.load(open('/tmp/cal5/params.json'))
ind, *_ = C.load_ind('/home/claude/cdata', P); b = I.base_masks(ind)
g, table, table_w = pickle.load(open('g.pkl','rb'))
specs = S.all_specs(P)
for f in ('research_seed_hunt', 'research_seed_own', 'research_seed_tune'):
    for sp in json.load(open(f'/home/claude/crypto-swing-desk/engine/{f}.json')):
        specs.setdefault(sp['id'], sp)
ap = {(s, 'core', c) for s, v in table.items() for c, x in v.items() if x.get('grade') == 'A+'} | {(s, 'wide', c) for s, v in table_w.items() for c, x in v.items() if x.get('grade') == 'A+'}
split = pd.Timestamp(P['split']); rows = []
used = g.groupby('strategy')['src'].first()
def num(v, params):
    try: return float(str(v).format(**params))
    except Exception: return None
for sid in used.index:
    spec = specs[sid]; rec = P['strategies'].get(sid) or {}
    params = rec.get('params') or spec.get('params') or {}
    s0 = num((spec.get('stop') or {}).get('atr'), params); t0 = num((spec.get('target') or {}).get('atr'), params) if isinstance(spec.get('target'), dict) else None
    if s0 is None: continue
    near = t0 is not None and t0 <= 1.5 and spec.get('exit') in (None, 'none')
    combos = [(s, t0) for s in (1.0, 1.5, 2.0, 3.0)] + ([(s, t) for s in (1.0, 1.5, 2.0) for t in (1.0, 1.5, 2.0) if t != t0] if near else [])
    for s, t in dict.fromkeys(combos + [(s0, t0)]):
        sp = copy.deepcopy(spec); sp['stop'] = {'atr': s}
        if t is not None and isinstance(sp.get('target'), dict) and 'atr' in sp['target']: sp['target'] = {**sp['target'], 'atr': t}
        try:
            plan = rules.build_plan({k: v for k, v in sp.items() if k != 'market_conditions'}, ind, P, b, params, name=sid)
            tr = bt.done(bt.simulate(plan, ind, P['costs'], manage=P.get('manage')))
        except Exception as e:
            print('ERR', sid, s, t, str(e)[:80]); continue
        tr = tr[[(sid, ti, c) in ap for ti, c in zip(tr['tier'], tr['condition'])]]
        tr = tr[tr['reason'] != 'mark']
        if not len(tr): continue
        sf = (1 - tr['stop'] / tr['fill']).clip(lower=1e-4); acct = np.minimum(0.02 / sf, 0.30) * tr['ret']
        for per, m in (('train', tr['signal_date'] < split), ('unseen', tr['signal_date'] >= split)):
            x = tr[m]
            if len(x) < 15: continue
            rows.append({'sid': sid, 'near': near, 'cur': (s == s0 and t == t0), 'stop': s, 'tgt': t, 'per': per, 'n': len(x), 'win': (x.ret > 0).mean(), 'avg': x.ret.mean(),
                         'avgR': x.r_mult.mean(), 'acct': acct[m].mean(), 'stopped': (x.reason == 'stop').mean(), 'days': x.signal_date.nunique()})
    pd.DataFrame(rows).to_csv('study2.csv', index=False)
print('done', len(rows))
