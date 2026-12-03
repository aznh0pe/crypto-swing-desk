import pickle, pandas as pd, numpy as np, sys
sys.path.insert(0, '/home/claude/crypto-swing-desk')
exec(open('study5.py').read().split("per = {'unseen'")[0].split("ap = pickle.load")[0])
from engine import backtest as bt
src = open('study5.py').read(); port_src = src[src.index('def port('):src.index("per = {'unseen'")]; exec(port_src)
ap = pickle.load(open('ap6.pkl', 'rb')); split = pd.Timestamp('2023-01-01')
pd.set_option('display.width', 220)
ap['fb'] = pd.cut(ap.m_flush7, [-1, 0.05, 0.10, 0.20, 0.35, 0.6, 1.01], labels=['<5%', '5-10%', '10-20%', '20-35%', '35-60%', '60%+'])
t = ap.groupby(['fb', 'per'], observed=True).agg(n=('ret', 'size'), days=('signal_date', 'nunique'), win=('win', 'mean'), avg=('ret', lambda x: 100 * x.mean()), R=('r_mult', 'mean')).round(3)
print('A+ trades by share of core coins flushing on the week (flush7):'); print(t.unstack('per').to_string())
# flush7 x coins interaction on low-count days
lo = ap[ap.n_day <= 8]; lo = lo.assign(ff=np.where(lo.m_flush7 >= 0.2, 'flush>=20%', 'flush<20%'))
print('\ndays with <=8 coins, by flush:', lo.groupby(['ff', 'per']).agg(n=('ret', 'size'), win=('win', 'mean'), avg=('ret', lambda x: 100 * x.mean())).round(3).to_dict('index'))
hi = ap[ap.n_day > 8]; hi = hi.assign(ff=np.where(hi.m_flush7 >= 0.2, 'flush>=20%', 'flush<20%'))
print('days with >8 coins, by flush:', hi.groupby(['ff', 'per']).agg(n=('ret', 'size'), win=('win', 'mean'), avg=('ret', lambda x: 100 * x.mean())).round(3).to_dict('index'))
rows = []
gates = [('none', lambda x: x), ] + [(f'coins>={k}', (lambda k: lambda x: x[x.n_day >= k])(k)) for k in (2, 4, 6, 9, 15)] + [(f'flush7>={int(100*f)}%', (lambda f: lambda x: x[x.m_flush7 >= f])(f)) for f in (0.05, 0.10, 0.20, 0.35)]
for per in ('unseen', 'train'):
    x0 = ap[ap.per == per]
    wk_all = x0.assign(w=x0.signal_date.dt.to_period('W')).groupby('w').size()
    nweeks = (x0.signal_date.max() - x0.signal_date.min()).days / 7
    for name, f in gates:
        x = f(x0); r = port(x, 2.0, 'score')
        wk = x.assign(w=x.signal_date.dt.to_period('W')).groupby('w').ticker.nunique()
        rows.append({'per': per, 'gate': name, 'setups': len(x), 'days': x.signal_date.nunique(), 'tr_win': round((x.ret > 0).mean(), 3), **r, 'ret/dd': round(r['cagr'] / max(r['dd'], 1e-9), 2), 'wk>=5': round((wk >= 5).sum() / nweeks, 3)})
print(); print(pd.DataFrame(rows).to_string(index=False))
