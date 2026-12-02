import sys; sys.path.insert(0, "/home/claude/crypto-swing-desk")
import pandas as pd, numpy as np
from engine import data as D, indicators as I
w, part, meta = D.load_daily("/home/claude/cdata")
c = w["close"]; v = w["volume"]
dv = (c * v).rolling(30).median()
last = c.index[-1]
uni = dv.iloc[-1][dv.iloc[-1] >= 150_000].index
age = c.notna().cumsum().iloc[-1]
uni = [t for t in uni if age[t] >= 60]
r7 = c.iloc[-1] / c.iloc[-8] - 1; r30 = c.iloc[-1] / c.iloc[-31] - 1; r1 = c.iloc[-1] / c.iloc[-2] - 1
s50 = c.rolling(50).mean().iloc[-1]; s20 = c.rolling(20).mean().iloc[-1]; s200 = c.rolling(200).mean().iloc[-1]
btc7 = r7["BTC"]; btc30 = r30["BTC"]
df = pd.DataFrame({"r1": r1, "r7": r7, "r30": r30, "vs20": c.iloc[-1]/s20-1, "vs50": c.iloc[-1]/s50-1, "vs200": c.iloc[-1]/s200-1, "dv_m": dv.iloc[-1]/1e6}).loc[uni]
print("last bar", last.date(), "coins in list", len(uni), "BTC 7d %.1f%% 30d %.1f%%" % (100*btc7, 100*btc30))
print("share up over 7d: %.0f%%, over 30d: %.0f%%; above 20d %.0f%%, above 50d %.0f%%, above 200d %.0f%%" % (100*(df.r7>0).mean(), 100*(df.r30>0).mean(), 100*(df.vs20>0).mean(), 100*(df.vs50>0).mean(), 100*(df.vs200>0).mean()))
print("beating BTC over 7d: %.0f%%, 30d: %.0f%%" % (100*(df.r7>btc7).mean(), 100*(df.r30>btc30).mean()))
print("\nTop 20 by 30-day return:")
print((df.sort_values("r30", ascending=False).head(20)*[100,100,100,100,100,100,1]).round(1).to_string())
print("\nTop 15 by 7-day return:")
print((df.sort_values("r7", ascending=False).head(15)*[100,100,100,100,100,100,1]).round(1).to_string())
# last 14 days: how many coins per day made a 20-day high
hh = (c >= c.rolling(20).max()).loc[:, uni].iloc[-14:]
print("\ncoins at a 20-day closing high, last 14 days:", hh.sum(axis=1).astype(int).to_dict())
