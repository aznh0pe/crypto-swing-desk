import pickle, pandas as pd, numpy as np, sys, json
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import calibrate as C, strategies as S
P = S.params_with_defaults(json.load(open('/tmp/calP2/params.json')))
ind, *_ = C.load_ind('/home/claude/cdata', P); M = ind['market']
print('market cols:', list(M.columns))
ap = pickle.load(open('ap5.pkl', 'rb')); ap = ap[ap.reason != 'mark'].copy()
split = pd.Timestamp('2023-01-01'); ap['per'] = np.where(ap.signal_date < split, 'train', 'unseen')
ap['n_day'] = ap.signal_date.map(ap.groupby('signal_date').ticker.nunique())
for c in M.columns:
    if M[c].dtype != object: ap['m_' + c] = ap.signal_date.map(M[c])
pickle.dump(ap, open('ap6.pkl', 'wb'))
# day-level table: one row per signal day
d = ap.groupby(['signal_date', 'per']).agg(n=('ret', 'size'), coins=('ticker', 'nunique'), ret=('ret', 'mean')).reset_index()
for c in [x for x in ap.columns if x.startswith('m_')]: d[c] = d.signal_date.map(ap.groupby('signal_date')[c].first())
d['dwin'] = d.ret > 0
res = {}
for c in ['coins'] + [x for x in d.columns if x.startswith('m_')]:
    for per in ('train', 'unseen'):
        x = d[d.per == per]
        if x[c].nunique() < 5: continue
        res[(c, per)] = round(float(x[c].rank().corr(x.ret.rank())), 3)
r = pd.Series(res).unstack(); r['min_abs'] = r.abs().min(axis=1) * np.sign(r.train) * (np.sign(r.train) == np.sign(r.unseen))
pd.set_option('display.width', 200); print('day-level rank correlation of each measure with the day\'s average A+ return:'); print(r.sort_values('min_abs', ascending=False).round(3).to_string())
