import json, sys, pickle, pandas as pd, numpy as np, copy
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import calibrate as C, indicators as I, backtest as bt
P = json.load(open('/tmp/cal5/params.json')); G = P['grading']; split = pd.Timestamp(P['split'])
ind, *_ = C.load_ind('/home/claude/cdata', P)
caps, wo = pickle.load(open('caps.pkl','rb'))
own = {k: P['split'] for k, v in wo.items() if v}
def cellstats(allt):
    x = allt[allt['reason'] != 'mark'].copy()
    x['per'] = np.where(x['signal_date'] < split, 'tr', 'un')
    x['rrp'] = ((x['target']/x['fill'] - 1 - 0.010) / (1 - x['stop']/x['fill'] + 0.014)).clip(lower=0.01)
    r = x.groupby(['strategy','tier','condition','per'])['r_mult'].agg(['mean','size']).unstack('per')
    rr = x.groupby(['strategy','tier','condition'])['rrp'].median()
    return r, rr
def run(cap, gate, rmin=0.10):
    allt = caps[cap]
    table = C.grade_table(C.tier_of(allt, 'core'), P['split'], G)
    table_w = C.grade_table_wide(C.tier_of(allt, 'wide'), table, G, own=own)
    r, rr = cellstats(allt); cut = 0
    for tier, tab in (('core', table), ('wide', table_w)):
        for sid, cells in tab.items():
            for c, cell in cells.items():
                if cell.get('grade') != 'A+': continue
                k = (sid, tier, c); ok = True
                if k in r.index:
                    rt, ru, nu = r.loc[k, ('mean','tr')], r.loc[k, ('mean','un')], r.loc[k, ('size','un')]
                    if 'R' in gate and ((pd.notna(rt) and rt < rmin) or ('t' not in gate and pd.notna(ru) and nu >= 8 and ru < rmin)): ok = False
                    if 'B' in gate and cell['p'] < 1 / (1 + rr.loc[k]): ok = False
                if not ok: cell['grade'] = 'A'; cut += 1
    PP = copy.deepcopy(P); PP['grade_table'], PP['grade_table_wide'] = table, table_w
    g, zones = C.apply_zones(C.add_confluence(C.apply_grades(allt, table, table_w), {k: v for k, v in C.nested_groups(allt).items() if k != v}), ind, PP)
    ap = bt.done(g); ap = ap[ap['grade'] == 'A+']; un = ap[ap['signal_date'] >= split]
    rk = P['risk']; pf = bt.portfolio(un, 1500.0, rk['max_open_positions'], rk['risk_pct'], rk['max_position_pct'])
    pace = C.pace_report(g, str((g['signal_date'].max() - pd.Timedelta(weeks=52)).date()), 5)
    w, l = un[un.ret > 0].ret, un[un.ret <= 0].ret
    return {'cap': cap or 3.0, 'gate': gate + (str(rmin) if 'R' in gate else ''), 'cells_cut': cut, 'blocked': ','.join(zones.get('blocked') or []), 'n_un': len(un), 'win_un': round((un.ret > 0).mean(), 4),
            'avg_un': round(100 * un.ret.mean(), 2), 'R_un': round(un.r_mult.mean(), 3), 'aW': round(100*w.mean(),1), 'aL': round(100*l.mean(),1), 'stopped': round((un.reason == 'stop').mean(), 3),
            'final': pf.get('end_capital'), 'cagr': pf.get('cagr') or pf.get('cagr_pct'), 'dd': pf.get('max_dd'),
            'pf_trades': pf.get('trades'), 'pf_win': pf.get('win_rate'), 'wk52': pace.get('weeks_at_min') or pace.get('share_at_min')}, pf, pace
rows = []
import itertools
todo = [(None,''),(2.5,''),(2.0,''),(1.5,''),(None,'B'),(None,'R'),(None,'RB'),(2.0,'B'),(2.0,'R'),(2.0,'RB'),(2.0,'Rt'),(1.5,'RB')]
for cap, gate in todo:
    row, pf, pace = run(cap, gate); rows.append(row)
    if not rows[1:]: print('pf keys', list(pf.keys()), 'pace keys', list(pace.keys()))
for rmin in (0.075, 0.15):
    rows.append(run(2.0, 'RB', rmin)[0])
pd.set_option('display.width', 250)
d = pd.DataFrame(rows); print(d.to_string(index=False)); d.to_csv('an3.csv', index=False)
