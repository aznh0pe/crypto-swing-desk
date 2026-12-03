import pickle, pandas as pd, numpy as np
g, table, table_w = pickle.load(open('g.pkl','rb'))
a = g[(g['grade']=='A+') & (g['reason']!='mark')].copy()
a['stop_pct'] = 1 - a['stop']/a['fill']; a['tgt_pct'] = a['target']/a['fill'] - 1
a['rr_plan'] = a['tgt_pct']/a['stop_pct']
a['unseen'] = a['signal_date'] >= pd.Timestamp('2023-01-01')
def row(x):
    w = x[x.ret>0]; l = x[x.ret<=0]
    return pd.Series({'n': len(x), 'win': round((x.ret>0).mean(),3), 'avg%': round(100*x.ret.mean(),2), 'avgR': round(x.r_mult.mean(),3),
      'aW%': round(100*w.ret.mean(),1), 'aL%': round(100*l.ret.mean(),1) if len(l) else 0, 'stop%': round(100*x.stop_pct.median(),1),
      'tgt%': round(100*x.tgt_pct.median(),1), 'rrPlan': round(x.rr_plan.median(),2), 'stopped': round((x.reason=='stop').mean(),3),
      'beW': round((-l.ret.mean()/(w.ret.mean()-l.ret.mean())) if len(l) and len(w) else 0,2)})
t = a.groupby(['strategy','tier']).apply(row).reset_index()
t = t[t.n>=25].sort_values('avgR')
pd.set_option('display.width', 250); pd.set_option('display.max_rows', 200)
t['strategy'] = t['strategy'].str.slice(0,38)
print(t.to_string(index=False))
print('\nALL A+: ', row(a).to_dict())
print('by reason:', a.groupby('reason').agg(n=('ret','size'), win=('win','mean'), avg=('ret','mean'), avgR=('r_mult','mean')).round(3).to_dict('index'))
