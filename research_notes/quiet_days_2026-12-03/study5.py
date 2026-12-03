import pickle, pandas as pd, numpy as np, sys, json
sys.path.insert(0, '/home/claude/crypto-swing-desk')
from engine import backtest as bt
ap = pickle.load(open('ap_cap_None.pkl', 'rb')).copy()
split = pd.Timestamp('2023-01-01')
print('cols', [c for c in ap.columns if c in ('score','p','confluence','r_mult','be','rs_pct','atr_pct','dv30','tier','condition','zone')], len(ap))
tr = ap[(ap.signal_date < split) & (ap.reason != 'mark')]
cellR = tr.groupby(['strategy', 'tier', 'condition']).r_mult.mean(); stratR = tr.groupby('strategy').r_mult.mean(); allR = tr.r_mult.mean()
cellA = tr.groupby(['strategy', 'tier', 'condition']).ret.mean()
key = list(zip(ap.strategy, ap.tier, ap.condition))
ap['cell_r'] = [cellR.get(k, stratR.get(k[0], allR)) for k in key]
ap['cell_avg'] = [cellA.get(k, tr.ret.mean()) for k in key]
ap['s_p'] = 100 * ap['p']; ap['s_r'] = ap['cell_r']; ap['s_pr'] = ap['p'] * ap['cell_r']
ap['s_conf'] = ap['confluence'].clip(upper=3) * 1000 + ap['score']
ap['s_rconf'] = ap['cell_r'] + 0.05 * (ap['confluence'].clip(upper=3) - 1)
ap['s_liq'] = np.log10(ap['dv30'].clip(lower=1)); ap['s_atr'] = ap['atr_pct']; ap['s_inv'] = -ap['score']
rng = np.random.default_rng(7)
def port(t, risk_pct=2.0, score_col='score', wcol=None, max_open=8, max_pos=30.0, start=1500.0):
    t = bt.done(t).sort_values(['signal_date', score_col], ascending=[True, False])
    cap, open_pos, taken, peak, mdd = start, [], [], start, 0.0
    for day, g in t.groupby('signal_date', sort=True):
        still = []
        for p in open_pos:
            if p['exit_date'] <= day: cap += p['pnl']
            else: still.append(p)
        open_pos = still; peak = max(peak, cap); mdd = max(mdd, 1 - cap / peak)
        held = {p['ticker'] for p in open_pos}; used = sum(p['cost'] for p in open_pos)
        for r in g.itertuples():
            if len(open_pos) >= max_open: break
            if r.ticker in held: continue
            rf = max(1e-6, 1 - r.stop / r.fill); w = getattr(r, wcol) if wcol else 1.0
            cost = min(cap * risk_pct * w / 100 / rf, cap * max_pos / 100, max(0.0, cap - used))
            if cost < 10: continue
            open_pos.append({'ticker': r.ticker, 'exit_date': r.exit_date, 'pnl': cost * r.ret, 'cost': cost}); held.add(r.ticker); used += cost; taken.append((r.ret, r.r_mult))
    cap += sum(p['pnl'] for p in open_pos); peak = max(peak, cap); mdd = max(mdd, 1 - cap / peak)
    yrs = max((t.signal_date.max() - t.signal_date.min()).days / 365.25, 0.25); tk = np.array(taken)
    return {'n': len(tk), 'win': round(float((tk[:, 0] > 0).mean()), 3), 'R': round(float(np.nanmean(tk[:, 1])), 3), 'end': round(cap), 'cagr': round((cap / start) ** (1 / yrs) - 1, 3), 'dd': round(mdd, 3)}
per = {'unseen': ap[ap.signal_date >= split], 'train': ap[ap.signal_date < split]}
for name, x in per.items():
    d = x.groupby('signal_date').size(); print(name, 'A+ days', len(d), 'days with >8 setups', int((d > 8).sum()), 'share of setups on those days', round(d[d > 8].sum() / d.sum(), 3), 'trade-level win', round((x.ret > 0).mean(), 3), 'R', round(x.r_mult.mean(), 3))
rows = []
for name, x in per.items():
    for sc in ('score', 's_p', 's_r', 's_pr', 's_conf', 's_rconf', 's_liq', 's_atr', 's_inv'):
        rows.append({'per': name, 'rank': sc, **port(x, 2.0, sc)})
    rr = []
    for k in range(5):
        y = x.assign(s_rand=rng.random(len(x))); rr.append(port(y, 2.0, 's_rand'))
    rows.append({'per': name, 'rank': 'random(avg5)', **{k: round(float(np.mean([r[k] for r in rr])), 3) for k in rr[0]}})
pd.set_option('display.width', 200); print(pd.DataFrame(rows).to_string(index=False))
pickle.dump(ap, open('ap5.pkl', 'wb'))
# what predicts a trade's result inside crowded days? rank correlation of each score with r_mult within day
for name, x in per.items():
    big = x.groupby('signal_date').filter(lambda g: len(g) > 8)
    out = {}
    for sc in ('score', 's_p', 's_r', 's_conf', 's_liq', 's_atr', 'rs_pct'):
        c = big.groupby('signal_date').apply(lambda g: g[sc].rank().corr(g['r_mult'].rank()) if g[sc].nunique() > 1 else np.nan)
        out[sc] = round(float(c.mean()), 3)
    print(name, 'within-day rank correlation with R on crowded days:', out)
