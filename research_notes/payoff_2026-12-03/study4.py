import json, sys, pickle, pandas as pd, numpy as np, copy
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import calibrate as C, indicators as I, rules, backtest as bt, strategies as S
P0 = S.params_with_defaults(json.load(open('/tmp/calP2/params.json')))
ind, *_ = C.load_ind('/home/claude/cdata', P0); b = I.base_masks(ind)
specs = S.all_specs(P0); seedp = {}
for f in ('research_seed_hunt', 'research_seed_own', 'research_seed_tune'):
    for sp in json.load(open(f'/home/claude/crypto-swing-desk/engine/{f}.json')):
        if sp['id'] not in specs:
            r = C.evaluate(sp, ind, P0, b); r.pop('_trades')
            if r['enabled']: specs[sp['id']] = sp; seedp[sp['id']] = r
G = P0['grading']; split = pd.Timestamp(P0['split']); rk = P0['risk']; rows = []
own = {k: P0['split'] for k, v in specs.items() if C.wide_only(v)}
for cap in (None, 2.5, 2.0, 1.5):
    P = copy.deepcopy(P0); P['risk']['stop_cap_atr'] = cap
    frames = []
    for sid, spec in specs.items():
        rec = seedp.get(sid) or P['strategies'].get(sid) or {}
        if not rec.get('enabled'): continue
        plan = rules.build_plan({k: v for k, v in spec.items() if k != 'market_conditions'}, ind, P, b, rec.get('params') or {}, name=sid)
        tr = bt.done(bt.simulate(plan, ind, P['costs'], manage=P.get('manage')))
        if rec.get('market_conditions'): tr = tr[tr['condition'].isin(rec['market_conditions'])]
        frames.append(tr)
    allt = pd.concat(frames, ignore_index=True)
    table = C.grade_table(C.tier_of(allt, 'core'), P['split'], G); table_w = C.grade_table_wide(C.tier_of(allt, 'wide'), table, G, own=own)
    PP = copy.deepcopy(P); PP['grade_table'], PP['grade_table_wide'] = table, table_w
    g, zones = C.apply_zones(C.add_confluence(C.apply_grades(allt, table, table_w), {k: v for k, v in C.nested_groups(allt).items() if k != v}), ind, PP)
    C.payoff_grades(table); C.payoff_grades(table_w); g = C.regrade(g, table, table_w, G)
    ap = bt.done(g); ap = ap[ap['grade'] == 'A+']
    pickle.dump(ap, open(f'/home/claude/rr/ap_cap_{cap}.pkl', 'wb'))
    for per, x in (('unseen', ap[ap['signal_date'] >= split]), ('train', ap[ap['signal_date'] < split])):
        x2 = x[x['reason'] != 'mark']
        base = {'cap': cap or 3.0, 'per': per, 'blocked': ','.join(zones.get('blocked') or []), 'n': len(x), 'win': round((x.ret > 0).mean(), 4), 'avg': round(100 * x.ret.mean(), 2),
                'R': round(x2.r_mult.mean(), 3), 'stopped': round((x2.reason == 'stop').mean(), 3), 'worst5': round(100 * x.ret.quantile(0.05), 1)}
        for rp in (1.5, 2.0, 2.5, 3.0, 4.0):
            pf = bt.portfolio(x, 1500.0, rk['max_open_positions'], rp, rk['max_position_pct'])
            rows.append({**base, 'risk': rp, 'end': pf['end_capital'], 'cagr': pf['cagr'], 'dd': pf['max_dd'], 'pf_win': pf['win_rate'], 'pf_trades': pf['trades']})
    pd.DataFrame(rows).to_csv('/home/claude/rr/study4.csv', index=False); print('cap', cap, 'done', flush=True)
