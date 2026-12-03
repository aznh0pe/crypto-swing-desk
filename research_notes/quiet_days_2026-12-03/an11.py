import pickle, pandas as pd, numpy as np, sys
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import backtest as bt, calibrate as C
src = open('study5.py').read(); exec(src[src.index('def port('):src.index("per = {'unseen'")])
ap = pickle.load(open('ap6.pkl', 'rb')); ap = ap[ap.n_day >= 4].copy()
split = pd.Timestamp('2023-01-01'); rows = []
for (s, tier), x in ap.groupby(['strategy', 'tier']):
    if len(x) < 40: continue
    y = C.without_best_days(x, 0.10); a, w = float(y.ret.mean()), float((y.ret > 0).mean())
    tr, un = x[x.signal_date < split], x[x.signal_date >= split]
    rows.append({'strategy': s[:36], 'tier': tier, 'n': len(x), 'days': x.signal_date.nunique(), 'win': round((x.ret > 0).mean(), 3), 'avg%': round(100 * x.ret.mean(), 2), 'rob_win': round(w, 3), 'rob_avg%': round(100 * a, 2),
                 'fails': bool(a < 0.004 and (a <= 0 or w < 0.58)), 'win_tr': round((tr.ret > 0).mean(), 3) if len(tr) else None, 'win_un': round((un.ret > 0).mean(), 3) if len(un) else None, 'key': f'{s}|{tier}'})
d = pd.DataFrame(rows); pd.set_option('display.width', 220)
print(d[d.fails].drop(columns='key').to_string(index=False)); print('lists', len(d), 'failing', int(d.fails.sum()))
bad = set(d[d.fails].key); ap['k'] = ap.strategy + '|' + ap.tier
for per in ('unseen', 'train'):
    x = ap[ap.per == per]
    for name, y in (('all', x), ('without failing lists', x[~x.k.isin(bad)]), ('failing lists only', x[x.k.isin(bad)])):
        r = port(y, 2.0, 'score') if len(y) else {}
        print(per, name, '| setups', len(y), 'win', round((y.ret > 0).mean(), 3), 'avg%', round(100 * y.ret.mean(), 2), '| account', r)
