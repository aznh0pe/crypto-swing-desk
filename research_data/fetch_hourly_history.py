"""Hourly price history for timing studies (when to place an entry, when to sell an exit signal).

Separate from the live feed on purpose: it runs in its own workflow, writes its own branch (`data-hourly`) and
nothing the scans read depends on it. One file:

  hourly_hist.csv.gz   time,ticker,open,high,low,close   the last DAYS days of hourly bars (UTC) for every coin
                                                         that was on the scan list at any time in that span
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import sys

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "pipeline"))
import fetch_data as F  # noqa: E402

DAYS = int(os.environ.get("HOURLY_DAYS", "400"))
MIN_DV = 150_000
SRC = pathlib.Path(os.environ.get("SRC_DIR", "out"))            # a checkout of the data branch
OUT = pathlib.Path(os.environ.get("HOURLY_OUT", "hourly_out"))


def coins() -> list:
    d = pd.read_csv(SRC / "daily.csv.gz", parse_dates=["date"])
    d = d[d["date"] >= d["date"].max() - pd.Timedelta(days=DAYS + 40)]
    d["dv"] = d["close"] * d["volume"]
    dv30 = d.pivot(index="date", columns="ticker", values="dv").rolling(30, min_periods=20).median()
    keep = dv30.max()[lambda s: s >= MIN_DV].index.tolist()
    return sorted(set(keep) | {"BTC"})


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = now - dt.timedelta(days=DAYS)
    tickers, frames, problems = coins(), [], []
    for i, tk in enumerate(tickers):
        try:
            rows = F.backfill(f"{tk}-USD", 3600, start, now)
            if rows:
                f = pd.DataFrame(rows, columns=["t", "low", "high", "open", "close", "volume"])
                f["time"] = pd.to_datetime(f["t"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:00Z")
                f["ticker"] = tk
                frames.append(f[["time", "ticker", "open", "high", "low", "close"]])
        except Exception as e:  # one coin never stops the rest
            problems.append(f"{tk}: {e}"[:160])
        if i % 25 == 0:
            print(f"{i}/{len(tickers)} {tk}", flush=True)
    out = pd.concat(frames, ignore_index=True).drop_duplicates(["ticker", "time"]).sort_values(["ticker", "time"])
    out.to_csv(OUT / "hourly_hist.csv.gz", index=False, compression="gzip")
    meta = {"generated_utc": now.isoformat(), "days": DAYS, "coins": len(frames), "rows": int(len(out)),
            "first": out["time"].min(), "last": out["time"].max(), "problems": problems[:50]}
    (OUT / "meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta)[:600])


if __name__ == "__main__":
    main()
