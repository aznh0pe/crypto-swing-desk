import pickle, pandas as pd, numpy as np, sys, json
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import calibrate as C, strategies as S
G = S.DEFAULT_PARAMS['grading']; print({k: v for k, v in G.items() if k.startswith('aplus') or k in ('shrink', 'min_n', 'min_days')})
ap = pickle.load(open('ap6.pkl', 'rb'))
rows = []
for K in (2, 3, 4, 6, 9, 13, 21):
    for per in ('train', 'unseen'):
        x = ap[(ap.per == per) & (ap.n_day < K)]; y = C.without_best_days(x, 0.10) if len(x) else x
        ab = ap[(ap.per == per) & (ap.n_day >= K)]
        rows.append({'below K': K, 'per': per, 'n': len(x), 'days': x.signal_date.nunique(), 'win': round((x.ret > 0).mean(), 3), 'avg%': round(100 * x.ret.mean(), 2), 'day_win': round((x.groupby('signal_date').ret.mean() > 0).mean(), 3),
                     'rob_win': round((y.ret > 0).mean(), 3) if len(y) else None, 'rob_avg%': round(100 * y.ret.mean(), 2) if len(y) else None,
                     '| at/above: n': len(ab), 'win_': round((ab.ret > 0).mean(), 3), 'avg%_': round(100 * ab.ret.mean(), 2)})
pd.set_option('display.width', 220); print(pd.DataFrame(rows).to_string(index=False))
# by year for days with <4 coins and >=9
ap['yr'] = ap.signal_date.dt.year; ap['grp'] = np.where(ap.n_day < 4, 'lt4', np.where(ap.n_day < 9, '4-8', 'ge9'))
print(ap.groupby(['yr', 'grp']).agg(n=('ret', 'size'), win=('win', 'mean'), avg=('ret', lambda v: 100 * v.mean())).round(2).unstack('grp').to_string())
