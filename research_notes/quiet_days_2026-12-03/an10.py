import pickle, pandas as pd, numpy as np, sys
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import backtest as bt
src = open('study5.py').read(); exec(src[src.index('def port('):src.index("per = {'unseen'")])
ap = pickle.load(open('ap6.pkl', 'rb')); ap = ap[ap.n_day >= 4].copy()
sch = {'flat': lambda n: 1.0, 'b9x15': lambda n: 1.5 if n >= 9 else 1.0, 'b9x2': lambda n: 2.0 if n >= 9 else 1.0, 'b21x15': lambda n: 1.5 if n >= 21 else 1.0,
       'b21x2': lambda n: 2.0 if n >= 21 else 1.0, 'lo75_b21x15': lambda n: 1.5 if n >= 21 else (1.0 if n >= 9 else 0.75)}
for k, f in sch.items(): ap['w_' + k] = ap.n_day.map(f)
rows = []
for per in ('unseen', 'train'):
    x = ap[ap.per == per]
    for k in sch:
        for base in (1.5, 2.0, 2.5, 3.0):
            r = port(x, base, 'score', 'w_' + k); rows.append({'per': per, 'scheme': k, 'base': base, **r})
d = pd.DataFrame(rows); d.to_csv('an10.csv', index=False)
pd.set_option('display.width', 220)
print(d[d.base == 2.0].pivot_table(index='scheme', columns='per', values=['end', 'dd', 'win']).round(3).to_string())
print('\nend capital at an equal worst drop (interpolated over base risk):')
for per in ('unseen', 'train'):
    for target in (0.12, 0.16, 0.20):
        out = []
        for k, x in d[d.per == per].groupby('scheme'):
            x = x.sort_values('dd'); out.append((k, int(np.interp(target, x.dd, x.end)), round(float(np.interp(target, x.dd, x.base)), 2)))
        print(per, f'dd {int(100*target)}%:', sorted(out, key=lambda z: -z[1]))
# worst single days for the account: realized pnl by exit date under flat vs b21x1.5 (2% base)
