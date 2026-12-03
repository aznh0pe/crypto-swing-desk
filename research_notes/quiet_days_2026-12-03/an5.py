import pickle, pandas as pd, numpy as np
ap = pickle.load(open('ap5.pkl', 'rb')); ap = ap[ap.reason != 'mark'].copy()
split = pd.Timestamp('2023-01-01'); ap['per'] = np.where(ap.signal_date < split, 'train', 'unseen')
nd = ap.groupby('signal_date').size(); ap['n_day'] = ap.signal_date.map(nd)
ap['b'] = pd.cut(ap.n_day, [0, 1, 3, 8, 20, 60, 10000], labels=['1', '2-3', '4-8', '9-20', '21-60', '61+'])
pd.set_option('display.width', 220)
t = ap.groupby(['b', 'per'], observed=True).agg(n=('ret', 'size'), days=('signal_date', 'nunique'), win=('win', 'mean'), avg=('ret', lambda x: 100 * x.mean()), R=('r_mult', 'mean')).round(3)
dw = ap.groupby(['signal_date', 'b', 'per'], observed=True).ret.mean().reset_index(); dwin = dw.assign(w=dw.ret > 0).groupby(['b', 'per'], observed=True).w.mean().round(3)
t['day_win'] = dwin; print('by number of A+ setups on the same day:'); print(t.unstack('per').to_string())
# by condition x isolated(<=3) vs crowded
ap['iso'] = np.where(ap.n_day <= 3, 'iso<=3', np.where(ap.n_day <= 8, '4-8', 'crowd'))
print('\nby market condition:'); print(ap.groupby(['condition', 'iso', 'per']).agg(n=('ret', 'size'), win=('win', 'mean'), avg=('ret', lambda x: 100 * x.mean())).round(3).unstack('per').to_string())
# strategies: which carry the isolated-day trades
iso = ap[ap.n_day <= 3]
s = iso.groupby('strategy').agg(n=('ret', 'size'), win=('win', 'mean'), avg=('ret', lambda x: 100 * x.mean()), R=('r_mult', 'mean')).round(3).sort_values('n', ascending=False)
c = ap[ap.n_day > 8].groupby('strategy').agg(win_crowd=('win', 'mean'), n_crowd=('ret', 'size')).round(3)
s = s.join(c); s.index = s.index.str.slice(0, 34); print('\nisolated-day (<=3 setups) trades by strategy:'); print(s.head(16).to_string())
# confluence within isolated
print('\nisolated by confluence:', iso.groupby([iso.confluence.clip(upper=3), 'per']).agg(n=('ret', 'size'), win=('win', 'mean'), avg=('ret', lambda x: 100 * x.mean())).round(3).to_dict('index'))
# market washed-out share proxy: none in frame; use zone & tier
print('\nisolated by tier:', iso.groupby(['tier', 'per']).agg(n=('ret', 'size'), win=('win', 'mean'), avg=('ret', lambda x: 100 * x.mean())).round(3).to_dict('index'))
