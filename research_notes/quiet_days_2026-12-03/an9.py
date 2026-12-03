import pickle, pandas as pd, numpy as np, sys
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import backtest as bt
src = open('study5.py').read(); exec(src[src.index('def port('):src.index("per = {'unseen'")])
ap = pickle.load(open('ap6.pkl', 'rb'))
for w in (0.25, 0.5, 1.0, 2.0): ap[f's_a{w}'] = ap['score'] + w * 100 * ap['atr_pct'].clip(upper=0.30)
ap['s_atr'] = ap['atr_pct']; ap['s_rs'] = ap['rs_pct']; ap['s_dd'] = -ap['rs_pct']
rows = []
for gate in (1, 6):
    for per in ('unseen', 'train'):
        x = ap[(ap.per == per) & (ap.n_day >= gate)]
        for sc in ('score', 's_a0.25', 's_a0.5', 's_a1.0', 's_a2.0', 's_atr', 's_rs', 's_dd'):
            r = port(x, 2.0, sc); rows.append({'gate': gate, 'per': per, 'rank': sc, **r})
d = pd.DataFrame(rows); pd.set_option('display.width', 200)
print(d.pivot_table(index=['gate', 'rank'], columns='per', values=['end', 'win', 'dd']).round(3).to_string())
# taken-trade quality by atr tercile inside crowded days
x = ap[ap.n_day >= 9].copy(); x['q'] = x.groupby('signal_date').atr_pct.rank(pct=True); x['qb'] = pd.cut(x.q, [0, .33, .66, 1.0], labels=['low', 'mid', 'high'])
print(x.groupby(['qb', 'per'], observed=True).agg(n=('ret', 'size'), win=('win', 'mean'), avg=('ret', lambda v: 100 * v.mean()), R=('r_mult', 'mean')).round(3).unstack('per').to_string())
