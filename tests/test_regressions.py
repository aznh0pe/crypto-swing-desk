"""Regression tests: one for every fault the 2026-11-16 audit found, so none of them can come back unnoticed.
Run: python3 tests/test_regressions.py"""
import json, pathlib, shutil, sys, tempfile
import numpy as np, pandas as pd
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.make_synth import make  # noqa: E402
from engine import backtest as bt, data as D, indicators as I, learn as L, portfolio as PF, rules, scan as SC, strategies as S  # noqa: E402


def entry(tk, score, grade="A+", price=10.0):
    return {"ticker": tk, "product": f"{tk}-USD", "strategy": "DIP_UPTREND", "strategy_label": "Dip", "family": "x", "about": "x", "grade": grade, "score": score,
            "win_pct": 75.0, "cell_n": 100, "cell_days": 30, "tier": "core", "min_size": "0.01", "cell_train": 0.7, "cell_oos": 0.7, "condition": "bull_calm",
            "entry_kind": "limit_next", "entry": price, "stop": price * 0.9, "target": price * 5, "atr": 0.5, "last_close": price * 1.02, "stop_pct": -10.0,
            "target_pct": 10.0, "net_win_pct": 8.9, "net_loss_pct": -11.3, "rr": 0.79, "hold_max_days": 5, "valid_days": 1, "dyn_exit": "none", "exit_signal": "",
            "signal_date": "x", "rs_pct": 50, "rsi2": 5.0, "rsi14": 30.0, "vs_50d_pct": -5.0, "vs_200d_pct": 1.0, "atr_pct": 5.0, "dollar_vol_30d": 1e7, "is_major": False}


def main():
    w = pathlib.Path(tempfile.mkdtemp())
    make(w / "data")
    now = pd.Timestamp.now(tz="UTC").tz_localize(None)

    # 1. timestamps in any form parse to naive UTC (the old one-liner crashed on some forms)
    assert D.naive_ts("2026-11-16T00:00:00Z") == pd.Timestamp("2026-11-16") == D.naive_ts("2026-11-16 00:00:00+00:00") == D.naive_ts("2026-11-16")
    assert D.naive_ts(None, "d") == "d" and D.naive_ts("garbage", "d") == "d"

    # 2. order size is floored to the exchange's step and never costs more than the budget
    assert PF._round_qty(1.23456789, "0.01") == 1.23 and PF._round_qty(0.999, "1") == 0.0 and PF._round_qty(177.979, "0.1") == 177.9
    sz = PF.size_position(0.469, 0.307, 1500, 1500, 2.0, {"maker_fee_pct": 0.5, "taker_fee_pct": 0.9, "max_position_pct": 30}, 25, "0.01")
    assert sz["qty"] * 0.469 <= 450.001 and abs(sz["qty"] * 100 - round(sz["qty"] * 100)) < 1e-6

    # 3. on daily bars alone, the high of the fill day never counts as a target hit (it may have printed before the fill)
    d0 = pd.Timestamp("2026-01-10")
    idx = pd.date_range("2026-01-08", "2026-01-11", freq="D")
    wd = {"low": pd.DataFrame({"X": [9, 9, 8.0, 9.5]}, index=idx), "high": pd.DataFrame({"X": [10, 10, 20.0, 11.0]}, index=idx)}
    ex = SC.extremes_since("X", d0 + pd.Timedelta(hours=9), wd, None, None)
    assert ex["high"] == 11.0 and ex["low"] == 8.0, ex
    hr = pd.date_range("2026-01-09", periods=72, freq="h")                     # with hourly bars covering the fill, they decide
    hd = {"low": pd.DataFrame({"X": np.r_[np.full(33, 9.0), np.full(39, 9.4)]}, index=hr), "high": pd.DataFrame({"X": np.r_[np.full(33, 20.0), np.full(39, 10.5)]}, index=hr)}
    ex = SC.extremes_since("X", d0 + pd.Timedelta(hours=9), wd, None, hd)
    assert ex["high"] == 10.5 and ex["low"] == 9.4, ex

    # 4. a trade still open when its coin stops trading is closed at the last price, not silently dropped
    P = S.load_params(None)
    wdl, part, meta = D.load_daily(w / "data")
    for f in wdl:                                                                # delist C05 forty days ago
        wdl[f].loc[wdl[f].index[-40]:, "C05"] = np.nan
    ind = I.compute(wdl, None, min_dv=P["universe"]["min_dv"])
    b = I.base_masks(ind)
    spec = {"id": "T_ALWAYS", "label": "t", "family": "t", "about": "t", "universe": "all", "conditions": ["close > 0"], "entry": {"kind": "open_next"},
            "stop": {"atr": 50}, "target": {"atr": 50}, "exit": "none", "max_hold": 30, "valid_days": 1, "params": {}, "grid": {}}
    assert not rules.validate(spec), rules.validate(spec)
    tr = bt.simulate(rules.build_plan(spec, ind, P, b, {}, "T_ALWAYS"), ind, P["costs"])
    x = tr[(tr["ticker"] == "C05") & tr["exit_date"].notna()] if "exit_date" in tr else tr[tr["ticker"] == "C05"]
    assert (x["reason"] == "delisted").any(), x["reason"].value_counts().to_dict()

    # 5. the engine lays the feed's small recent file over the history file
    d2 = w / "data2"
    shutil.copytree(w / "data", d2)
    df = pd.read_csv(d2 / "daily.csv.gz", dtype={"ticker": str})
    last = df["date"].max()
    df[df["date"] < last].to_csv(d2 / "daily.csv.gz", index=False, compression="gzip")
    rec = df[df["date"] >= sorted(df["date"].unique())[-5]].copy()
    rec.loc[(rec["ticker"] == "BTC") & (rec["date"] == sorted(df["date"].unique())[-2]), "close"] = 12345.0
    rec.to_csv(d2 / "recent.csv.gz", index=False, compression="gzip")
    w2, part2, _ = D.load_daily(d2)
    assert part2 is not None and str(part2["day"].date()) == last and float(w2["close"]["BTC"].iloc[-1]) == 12345.0

    # 6. every A+ setup is served: nothing is cut at a daily cap, and what the account cannot hold is still a full ticket
    st = w / "state"
    (st / "strategy").mkdir(parents=True)
    real_find = SC.find_entries
    px = lambda ind, tk: 0.6 * float(ind["close"][tk].iloc[-1])                  # a bid far below the market: cannot have traded yet
    SC.find_entries = lambda ind, P, uni, cond, paused: ([entry(f"C{i:02d}", 90 - i, price=px(ind, f"C{i:02d}")) for i in range(9)] + [entry("C15", 50, "A", px(ind, "C15"))], [])
    out = SC.run("close", w / "data", st, w / "scan1", now.normalize() + pd.Timedelta(minutes=20))
    js = json.loads((w / "scan1" / "scan.json").read_text())
    ents = js["entries"]
    assert len(ents) == 9 and js["scan"]["counts"]["aplus"] == 9, len(ents)
    assert 1 <= sum(e["funded"] for e in ents) <= 8 and any(not e["funded"] for e in ents) and all(e["qty"] > 0 and e["order"] for e in ents)
    assert len([x for x in json.loads((w / "scan1" / "writes.json").read_text()) if x["collection"] == "alerts"]) == 9
    assert js["scan"]["pace"]["served"] == 9 and js["scan"]["universe"]["scanned"] > 0 and len(js["scan"]["watchlist"]) == 1

    # 6b. the pre-close scan (23:08 UTC): signals from the forming bar, orders to rest at the close, tickets final
    dpre, stp = w / "data_pre", w / "state_pre"
    shutil.copytree(w / "data", dpre)
    (stp / "strategy").mkdir(parents=True)
    now_pre = now.normalize() + pd.Timedelta(hours=23, minutes=8)
    mj = json.loads((dpre / "meta.json").read_text())
    mj["generated_utc"] = (now_pre - pd.Timedelta(minutes=6)).tz_localize("UTC").isoformat()
    (dpre / "meta.json").write_text(json.dumps(mj))
    # the synthetic prices change with the calendar day, so the position this test needs (a coin whose forming bar is
    # above its 5-day average) is made, not hoped for: C00's forming bar is set 10% above its last four closes
    for fn, key in (("daily.csv.gz", "date"), ("hourly.csv.gz", "time")):
        dfp = pd.read_csv(dpre / fn)
        c0 = dfp[dfp["ticker"] == "C00"]
        lift = 1.10 * float(pd.read_csv(dpre / "daily.csv.gz").query("ticker == 'C00'")["close"].iloc[-5:-1].mean()) if fn == "daily.csv.gz" else lift
        last = c0.index[c0[key] == c0[key].max()]
        dfp.loc[last, ["close", "high"]] = [lift, lift * 1.01]
        dfp.loc[last, "low"] = dfp.loc[last, ["low", "open"]].min(axis=1).clip(upper=lift)
        dfp.to_csv(dpre / fn, index=False, compression="gzip")
    wf, _, _ = D.load_daily(dpre, drop_partial=False)
    cf, s5 = wf["close"], wf["close"].rolling(5).mean()
    up = "C00"
    assert cf[up].iloc[-1] > s5[up].iloc[-1]
    held = {"id": "tp1", "zone_cell": True, "ticker": up, "status": "open", "entry_price": float(cf[up].iloc[-1]) * 0.9, "qty": 5, "stop": float(cf[up].iloc[-1]) * 0.5, "target": float(cf[up].iloc[-1]) * 3,
            "hold_max_days": 6, "dyn_exit": "sma5", "entry_at": (now.normalize() - pd.Timedelta(days=2)).isoformat(), "strategy": "DIP_UPTREND"}
    (stp / "trades").mkdir()
    (stp / "trades" / "tp1.json").write_text(json.dumps(held))
    (stp / "trades" / "tp2.json").write_text(json.dumps({**held, "id": "tp2", "dyn_exit": "rsi2_70", "ticker": up}))
    SC.run("check", dpre, stp, w / "pre1", now_pre)                              # the 23:00 UTC check run is the pre-close scan
    jp = json.loads((w / "pre1" / "scan.json").read_text())
    assert jp["scan"]["mode"] == "preclose" and jp["scan"]["signal_date"] == str(now.normalize().date()), jp["scan"]["mode"]
    pe = jp["entries"]
    assert len(pe) >= 8 and all(e["preclose"] and e["order"].startswith("Place now") and e["valid_from"][:10] == str((now.normalize() + pd.Timedelta(days=1)).date()) for e in pe)
    pos = {p_["trade_id"]: p_ for p_ in jp["scan"]["positions"]}
    assert pos["tp1"]["code"] == "EXIT_RULE" and pos["tp1"].get("pre") and "before the close" in pos["tp1"]["label"], pos["tp1"]
    assert pos["tp2"]["code"] == "HOLD", pos["tp2"]["code"]                      # only the tested 5-day-average exit is called before the close
    assert "PRE-CLOSE SCAN" in jp["scan"]["digest"] and "PLACE BEFORE" in jp["scan"]["digest"]
    # 6c. every time the user reads is in Pacific time (user, 29 Nov): no UTC after the digest's title line, in the headline or in a ticket
    assert " UTC" not in jp["scan"]["digest"].split("\n", 1)[1] and " UTC" not in jp["scan"]["headline"] and jp["scan"]["digest"].split("\n")[0].endswith(" UTC")
    assert all(" UTC" not in json.dumps([e["order"], e.get("after_fill"), e.get("why")]) and (" PST" in e["order"] or " PDT" in e["order"]) for e in jp["entries"])
    assert SC.pacific("cancel if unfilled by 2026-12-01 00:00 UTC; close at 00:00 UTC", "2026-11-30") == "cancel if unfilled by 4:00 PM PST, Mon Nov 30; close at 4:00 PM PST"
    assert SC.pacific("Order good from 2026-07-01 00:00 to 2026-07-02 00:00 UTC.") == "Order good from 5:00 PM PDT, Tue Jun 30 to 5:00 PM PDT, Wed Jul 1."
    assert SC.pacific({"valid_until": "2026-12-01T00:00:00Z"}) == {"valid_until": "2026-12-01T00:00:00Z"}
    (stp / "alerts").mkdir()
    for x in json.loads((w / "pre1" / "writes.json").read_text()):
        if x["collection"] == "alerts":
            (stp / "alerts" / f"{x['doc_id']}.json").write_text(pathlib.Path(x["file_path"]).read_text())
    real_ld = D.load_daily
    D.load_daily = lambda d, drop_partial=True: real_ld(d, False)                # the next day: today's bar has closed
    try:
        SC.run("close", dpre, stp, w / "pre2", now.normalize() + pd.Timedelta(days=1, minutes=8))
    finally:
        D.load_daily = real_ld
    jc = json.loads((w / "pre2" / "scan.json").read_text())
    assert jc["scan"]["mode"] == "close" and not jc["entries"], len(jc["entries"])   # nothing is re-issued or overwritten
    assert not [x for x in json.loads((w / "pre2" / "writes.json").read_text()) if x["collection"] == "alerts" and x["op"] == "set" and "-EXIT_RULE-" not in x["doc_id"]]
    assert any("confirmed at the close" in n_ for n_ in jc["scan"]["notes"]), jc["scan"]["notes"]
    assert {p_["trade_id"]: p_ for p_ in jc["scan"]["positions"]}["tp1"]["code"] == "EXIT_RULE"   # the sell call made before the close stands
    # an old or missing forming bar: no pre-close scan, an ordinary check instead
    mj["generated_utc"] = (now_pre - pd.Timedelta(hours=2)).tz_localize("UTC").isoformat()
    (dpre / "meta.json").write_text(json.dumps(mj))
    SC.run("check", dpre, stp, w / "pre3", now_pre)
    j3 = json.loads((w / "pre3" / "scan.json").read_text())
    assert j3["scan"]["mode"] != "preclose" and any("pre-close scan could not run" in n_ for n_ in j3["scan"]["notes"])

    # 7. a check run catches up when no close scan ran for the bar, and does not repeat it once one has
    tnow = now if now.hour != 23 else now - pd.Timedelta(hours=2)      # in the 23:00 UTC hour a check run is the pre-close scan (test 6b)
    out = SC.run("check", w / "data", st, w / "scan2", tnow)
    s2 = json.loads((w / "scan2" / "scan.json").read_text())
    assert s2["scan"]["catch_up"] and len(s2["entries"]) >= 1
    (st / "scans").mkdir()
    (st / "scans" / "a.json").write_text(json.dumps(s2["scan"]))
    SC.run("check", w / "data", st, w / "scan3", tnow)
    s3 = json.loads((w / "scan3" / "scan.json").read_text())
    assert not s3["scan"]["catch_up"] and not s3["entries"]
    # 7b. a catch-up run never re-announces a setup an earlier scan already served
    shutil.rmtree(st / "scans")
    (st / "alerts").mkdir()
    for f in (w / "scan1" / "docs" / "alerts").glob("*.json"):
        shutil.copy(f, st / "alerts" / f.name)
    SC.run("check", w / "data", st, w / "scan3b", tnow)
    s3b = json.loads((w / "scan3b" / "scan.json").read_text())
    assert s3b["scan"]["catch_up"] and not s3b["entries"] and s3b["scan"]["counts"]["aplus"] == 0, len(s3b["entries"])
    shutil.rmtree(st / "alerts")
    # 7c. the book stamp follows what decides setups (settings, grades, floor), not the code version or the clock
    P0 = S.load_params(None)
    P0["grade_table"] = {"DIP_UPTREND": {"bull_calm": {"p": 0.7, "n": 60, "grade": "A+"}}}
    b0 = SC.book_id(P0)
    assert SC.book_id({**P0, "calibrated_at": "later", "rev": 99}) == b0
    assert SC.book_id({**P0, "grade_table": {"DIP_UPTREND": {"bull_calm": {"p": 0.6, "n": 60, "grade": "A"}}}}) != b0
    # 7d. run notes are not run problems: a second news search must never raise the alarm (2026-11-17, USELESS)
    h0 = json.loads((w / "scan1" / "scan.json").read_text())["scan"]["headline"]
    tk = json.loads((w / "scan1" / "scan.json").read_text())["entries"][0]["ticker"]
    SC.apply_news(w / "scan1", [f"{tk}=clean", "C01=maybe:could not tell"], [], ["News check for X took a second search."])
    j = json.loads((w / "scan1" / "scan.json").read_text())
    assert not j["scan"].get("run_issues") and "run problem" not in j["scan"]["headline"] and "RUN PROBLEM" not in j["scan"]["digest"]
    assert j["scan"]["headline"] == h0 and "How this run went" in j["scan"]["digest"] and j["scan"]["run_notes"]
    assert [e for e in j["entries"] if e["ticker"] == "C01"][0]["news"]["verdict"] == "unclear"
    SC.apply_news(w / "scan1", [], ["The results did not save."], [])
    j = json.loads((w / "scan1" / "scan.json").read_text())
    assert j["scan"]["run_issues"] == ["The results did not save."] and j["scan"]["headline"].startswith("⚠ run problem")
    SC.find_entries = real_find

    # 8. stale prices: no setups from old bars, and the scan says so (so the next run catches up)
    d3 = w / "data3"
    shutil.copytree(w / "data", d3)
    df = pd.read_csv(d3 / "daily.csv.gz", dtype={"ticker": str})
    df[df["date"] < sorted(df["date"].unique())[-3]].to_csv(d3 / "daily.csv.gz", index=False, compression="gzip")
    SC.run("close", d3, st, w / "scan4")
    s4 = json.loads((w / "scan4" / "scan.json").read_text())["scan"]
    assert s4["skipped_setups"] and s4["data"]["status"] == "stale" and "prices behind" in s4["headline"]

    # 9. live results feed the right tier's table; an old two-part key still means the core list
    P = S.load_params(None)
    P["grade_table"] = {"DIP_UPTREND": {"bull_calm": {"p": 0.70, "n": 60, "grade": "A+"}}}
    P["grade_table_wide"] = {"DIP_UPTREND": {"bull_calm": {"p": 0.70, "n": 60, "grade": "A+"}}}
    L.apply_live(P, {"cells": {"DIP_UPTREND|bull_calm|wide": {"n": 10, "wins": 1}}})
    assert P["grade_table"]["DIP_UPTREND"]["bull_calm"]["grade"] == "A+" and P["grade_table_wide"]["DIP_UPTREND"]["bull_calm"]["grade"] != "A+"
    L.apply_live(P, {"cells": {"DIP_UPTREND|bull_calm": {"n": 10, "wins": 1}}})
    assert P["grade_table"]["DIP_UPTREND"]["bull_calm"]["grade"] != "A+"

    # 10. the daily journal is filed under the UTC trading day that just finished, and reports run health, pace and the coin list
    r = L.review(w / "data", st, w / "learn")
    assert r["journal"] == (now.normalize() - pd.Timedelta(days=1)).strftime("%Y-%m-%d"), r["journal"]
    j = json.loads((w / "learn" / "journal.json").read_text())
    assert {"opportunities", "pace", "universe", "runs"} <= set(j) and j["universe"]["scanned"] > 0
    # 10b. lessons the desk files after a mistake are folded into the registry by the next review, once
    (pathlib.Path(st) / "learning").mkdir(parents=True, exist_ok=True)
    (pathlib.Path(st) / "learning" / "desk_lessons.json").write_text(json.dumps({"id": "desk_lessons", "items": [{"lesson": "A held trade keeps the basis it was bought on.", "topic": "execution", "evidence": "ZRO"}]}))
    L.review(w / "data", st, w / "learn2")
    j2 = json.loads((w / "learn2" / "journal.json").read_text())
    reg = json.loads((w / "learn2" / "docs" / "learning" / "lessons.json").read_text())
    assert j2["lessons"] and j2["opportunities"][0]["area"] == "Desk lessons" and reg["items"][-1]["from"] == "desk"
    (pathlib.Path(st) / "learning" / "lessons.json").write_text(json.dumps(reg))
    L.review(w / "data", st, w / "learn3")
    assert not (w / "learn3" / "docs" / "learning" / "lessons.json").exists()

    # 10c. the research focus puts every-condition strategies first, then today's market (the user's order, 28 Nov)
    from engine import research as RS, mine as MN
    nx = RS.cmd_next(st, w / "rsn", w / "data")
    assert nx["focus"].index("PRIORITY 1, every market condition") < nx["focus"].index("PRIORITY 2, the market today")
    # 10e. every scheduled scan needs its own run: the daily-close scan can't stand in for a missed pre-close scan, or the reverse
    def _sc(ts, mode):
        return {"id": ts, "started_at": ts, "mode": mode, "data": {"status": "ok"}}
    full = {t: _sc(t, m) for t, m in [("2026-11-30T19:09:00Z", "check"), ("2026-11-30T23:09:10Z", "preclose"), ("2026-12-01T00:09:30Z", "close"), ("2026-12-01T03:09:00Z", "check"),
                                      ("2026-12-01T13:09:00Z", "check"), ("2026-12-01T19:09:00Z", "check"), ("2026-12-01T23:10:00Z", "preclose"),
                                      ("2026-12-02T00:09:00Z", "close")]}
    hn, hok = pd.Timestamp("2026-12-02 00:15"), {"status": "ok", "notes": []}
    rh = L.run_health({"scans": full}, {}, hok, hn)
    assert rh["missed"] == [] and rh["expected"] == 5 and rh["ok"], rh
    rh = L.run_health({"scans": {k: v for k, v in full.items() if k != "2026-12-01T23:10:00Z"}}, {}, hok, hn)
    assert rh["missed"] == ["2026-12-01 23:08 UTC"] and not rh["ok"], rh
    rh = L.run_health({"scans": {k: v for k, v in full.items() if k != "2026-12-01T00:09:30Z"}}, {}, hok, hn)
    assert rh["missed"] == ["2026-12-01 00:08 UTC"], rh
    late = dict(full); late.pop("2026-12-01T00:09:30Z"); late["2026-12-01T00:44:00Z"] = _sc("2026-12-01T00:44:00Z", "close")   # waited for a late feed
    assert L.run_health({"scans": late}, {}, hok, hn)["missed"] == []
    old = {t: _sc(t, m) for t, m in [("2026-11-27T19:21:00Z", "check"), ("2026-11-28T01:21:50Z", "close"), ("2026-11-28T03:21:00Z", "check"),
                                     ("2026-11-28T13:21:00Z", "check"), ("2026-11-28T19:21:00Z", "check")]}     # the night the times moved
    assert L.run_health({"scans": old}, {}, hok, pd.Timestamp("2026-11-29 00:16"))["missed"] == []
    # 10f. long-term memory: the research digest stays small, old rejected ideas are archived, and nothing is forgotten
    from engine import lessons as LS, maintain as MT
    lt = pathlib.Path(tempfile.mkdtemp()) / "state"
    shutil.copytree(st, lt)
    (lt / "research").mkdir(exist_ok=True)
    day = lambda k: str((pd.Timestamp("2026-12-20") - pd.Timedelta(days=k)).date()) + "T00:20:00Z"
    ideas = {"R_OLD_REJECT": ("rejected", 40), "R_OLD_REDUNDANT": ("redundant", 25), "R_NEW_REJECT": ("rejected", 3), "R_OLD_WATCH": ("watch", 40), "R_OLD_CANDIDATE": ("candidate", 60)}
    for k, (v, age) in ideas.items():
        (lt / "research" / f"{k}.json").write_text(json.dumps({"id": k, "label": k.title(), "family": "Dip", "verdict": v, "summary": "s " * 200, "tested_at": day(age), "signature": "sig-" + k}))
    (lt / "research_results").mkdir(exist_ok=True)
    (lt / "research_results" / "R_OLD_REJECT-2026-11-10.json").write_text(json.dumps({"id": "R_OLD_REJECT-2026-11-10", "idea": "R_OLD_REJECT"}))
    (lt / "learning" / "lessons.json").write_text(json.dumps({"id": "lessons", "items": [{"n": n, "date": "2026-10-01" if n < 4 else "2026-12-19", "topic": "research method",
                                                                                         "lesson": f"Lesson number {n} about dips.", "evidence": "e " * 300} for n in range(1, 6)]}))
    dg = RS.digest(PF.load_state(lt), w / "dg", "2026-12-20")
    assert dg["tested"]["count"] >= 5 and {i["id"] for i in dg["tested"]["open"]} >= {"R_OLD_WATCH", "R_OLD_CANDIDATE"}
    assert [i["id"] for i in dg["tested"]["recent"]] == ["R_NEW_REJECT"] and len(dg["tested"]["recent"][0]["summary"]) < 240
    assert len(dg["lessons"]) == 5 and "evidence" not in dg["lessons"][0] and len(json.loads((w / "dg" / "tested_all.json").read_text())) == dg["tested"]["count"]
    bad = w / "pr_bad.json"; bad.write_text(json.dumps([{"topic": "research method", "principle": "Plain dips need stress or a surging Bitcoin to clear the bar.", "from": [1, 2]}]))
    assert not LS.principles(lt, w / "pr0", bad, 3)["saved"]                                    # lesson 3 would be dropped: refused
    good = w / "pr_good.json"; good.write_text(json.dumps([{"topic": "research method", "principle": "Plain dips need stress or a surging Bitcoin to clear the bar.", "from": [1, 2, 3]}]))
    assert LS.principles(lt, w / "pr1", good, 3)["saved"]
    shutil.copy(w / "pr1" / "docs" / "learning" / "principles.json", lt / "learning" / "principles.json")
    dg = RS.digest(PF.load_state(lt), w / "dg2", "2026-12-20")
    assert len(dg["principles"]) == 1 and [i["n"] for i in dg["lessons"]] == [4, 5]          # consolidated lessons give way to their principle
    ar = RS.archive(lt, w / "ar", "2026-12-20")
    assert ar["archived"] == 2 and ar["archive_docs"] == ["_archive-2026-11"] and ar["deletes"] == 3, ar      # the watch idea is 40 days old (90 needed), the candidate is never archived
    # nothing is lost (4 Dec 2026): the complete original of every document on the delete list is in a vault document,
    # written before the archive line, and reads back exactly; until then only the archive line would have been kept
    from engine import vault as VA
    wr_ar = json.loads((w / "ar" / "writes.json").read_text())
    assert ar["lossless"] is True and ar["vault_docs"] == ["research-2026-11-20261220-01"] and [x["collection"] for x in wr_ar] == ["vault", "research"], (ar, wr_ar)
    for wr in wr_ar:
        (lt / wr["collection"]).mkdir(exist_ok=True)
        shutil.copy(wr["file_path"], lt / wr["collection"] / f"{wr['doc_id']}.json")
    for d in json.loads((w / "ar" / "deletes.json").read_text()):
        f10 = lt / d["collection"] / f"{d['doc_id']}.json"
        assert VA.read(lt, f"{d['collection']}/{d['doc_id']}") == json.loads(f10.read_text()), d
        f10.unlink()
    assert VA.read(lt, "research/R_OLD_REJECT")["verdict"] == "rejected" and VA.read(lt, "research/R_NOT_THERE") is None
    after = PF.load_state(lt)
    assert after["research"]["R_OLD_REJECT"]["archived"] and after["research"]["R_OLD_REJECT"]["signature"] == "sig-R_OLD_REJECT" and "R_OLD_CANDIDATE" in after["research"]
    assert RS.digest(after, w / "dg3", "2026-12-20")["tested"]["count"] == dg["tested"]["count"]              # every idea is still known
    assert RS.archive(lt, w / "ar2", "2026-12-20")["archived"] == 0                                           # and nothing is archived twice
    # 10g. growth is measured every night, and a stalled check-in is reported
    cp = L.capacity(lt)
    assert cp["collections"]["research"]["docs"] >= 3 and not cp["warnings"], cp
    (lt / "learning" / "big.json").write_text(json.dumps({"id": "big", "x": "y" * 500_000}))
    assert any("big" in x for x in L.capacity(lt)["warnings"])
    (lt / "learning" / "big.json").unlink()
    assert L.desk_checkin({"learning": {}}, hn) is None and L.desk_checkin({"learning": {"desk_checkin": {"last_at": "2026-12-01T00:33:00Z"}}}, hn) is None
    assert "restart the daily check-in" in L.desk_checkin({"learning": {"desk_checkin": {"last_at": "2026-11-28T00:33:00Z"}}}, hn)
    # 10h. the monthly report, and the weekly maintenance run: journals packed, database runway measured
    (lt / "trades").mkdir(exist_ok=True)
    (lt / "trades" / "t_m1.json").write_text(json.dumps({"id": "t_m1", "status": "closed", "ticker": "AAA", "strategy": "DIP_UPTREND", "exit_at": "2026-11-20T01:00:00Z", "exit_price": 11, "pnl": 12.5, "pnl_pct": 4.1, "fee_in": 0.5, "fee_out": 0.5}))
    (lt / "trades" / "t_m2.json").write_text(json.dumps({"id": "t_m2", "status": "closed", "ticker": "BBB", "strategy": "DIP_UPTREND", "exit_at": "2026-11-22T01:00:00Z", "exit_price": 9, "pnl": -4.0, "pnl_pct": -2.0, "fee_in": 0.5, "fee_out": 0.5}))
    mr = MT.report(w / "data", lt, w / "mt", today="2026-12-01")
    assert mr["month"] == "2026-11" and any("1 of 2 won" in x and "+8.50" in x for x in mr["lines"]), mr
    assert (w / "mt" / "report.md").exists() and json.loads((w / "mt" / "writes.json").read_text())[0]["doc_id"] == "2026-11-month"
    (lt / "journal").mkdir(exist_ok=True)
    for did, date in [("2026-11-20", "2026-11-20"), ("2026-11-20-calibration", "2026-11-20"), ("2027-02-25", "2027-02-25"), ("2026-11-month", "2026-12-01")]:
        (lt / "journal" / f"{did}.json").write_text(json.dumps({"id": did, "date": date, "notes": "What the day decided.", "lessons": ["kept"], "regime": {"x": "y" * 4000},
                                                               "research": [{"id": "R_X", "label": "X", "verdict": "rejected", "summary": "z" * 900}], "insights": [str(k) for k in range(9)]}))
    (lt / "learning" / "capacity_log.json").write_text(json.dumps({"id": "capacity_log", "items": [{"date": "2026-12-01", "documents": 1000, "bytes": 5_000_000}]}))
    long10 = [{"date": str((pd.Timestamp("2015-01-05") + pd.Timedelta(weeks=k)).date()), "documents": 10 + k, "bytes": 1000 * k} for k in range(600)]
    assert len(MT.database({"learning": {"capacity_log": {"id": "capacity_log", "items": long10}}}, pd.Timestamp("2027-03-01"), 4000, 17_000_000, 25000, 100_000_000)[0]["items"]) == 601      # every week is kept
    (lt / "strategy").mkdir(exist_ok=True)
    book10 = {"params": {"id": "params", "strategies": {"S1": {"enabled": True, "note": "x" * 3000}}, "calibrated_at": "2027-02-28"}, "backtest": {"id": "backtest", "grading": {"aplus": {"trades": 10, "win_rate": 0.8}}}}
    for k10, d10 in book10.items():
        (lt / "strategy" / f"{k10}.json").write_text(json.dumps(d10))
    wk = MT.run(w / "data", lt, w / "wk", today="2027-03-01", usage={"docs": 4000, "bytes": 17_000_000, "max_docs": 25000, "max_bytes": 100_000_000})
    # a weekly copy of the strategy book and the backtest report goes into the vault whole (both are overwritten nightly)
    snap10 = json.loads((w / "wk" / "docs" / "vault" / "book-2027-03-20270301-01.json").read_text())
    assert wk["book_snapshot"] == {"vault_docs": ["book-2027-03-20270301-01"], "holds": ["strategy/params", "strategy/backtest"]} and {i: d for _, i, d in VA.unpack(snap10)} == book10, wk["book_snapshot"]
    assert "monthly" not in wk and wk["journal_archive"] == {"archived": 2, "archive_docs": ["_archive-2026-11"], "vault_docs": ["journal-2026-11-20270301-01"]}, wk["journal_archive"]      # the recent day and the monthly report stay
    # the complete journals are in the vault (the archive entry is only the short form), confirmed before any delete
    vj = json.loads((w / "wk" / "docs" / "vault" / "journal-2026-11-20270301-01.json").read_text())
    full10 = {i: d for _, i, d in VA.unpack(vj)}
    assert set(full10) == {"2026-11-20", "2026-11-20-calibration"} and full10["2026-11-20"]["regime"] == {"x": "y" * 4000} and len(full10["2026-11-20"]["insights"]) == 9 and len(full10["2026-11-20"]["research"][0]["summary"]) == 900
    assert wk["lossless"] is True and wk["confirm_before_deleting"][0].startswith("vault/") and "vault/journal-2026-11-20270301-01" in wk["confirm_before_deleting"]
    held10 = {h for x in json.loads((w / "wk" / "writes.json").read_text()) if x["collection"] == "vault" for h in json.loads(pathlib.Path(x["file_path"]).read_text())["holds"]}
    assert all(f"{d['collection']}/{d['doc_id']}" in held10 for d in json.loads((w / "wk" / "deletes.json").read_text()))          # no delete without its original in the vault
    try:
        VA.unpack({**vj, "sha256": "0" * 64}); raise SystemExit("a vault document that fails its checksum must be refused")
    except ValueError:
        pass
    rng10 = np.random.default_rng(10)                       # numbers that do not compress, so the split into several documents is exercised
    many10 = [("journal", f"d{k}", {"id": f"d{k}", "numbers": rng10.integers(0, 1 << 60, 800).tolist()}) for k in range(60)]
    packed10 = VA.pack("journal", "2030-01", "20300201", many10, "2030-02-01T00:00:00Z", max_kb=60)
    assert len(packed10) > 1 and all(len(d["data"]) <= 60 * 1024 for _, _, d in packed10) and [x for _, _, d in packed10 for x in VA.unpack(d)] == many10
    # one record larger than a vault document continues in further documents, written before the one that names them
    big10 = [("strategy", "params", {"id": "params", "numbers": rng10.integers(0, 1 << 60, 20000).tolist()})]
    pk10 = VA.pack("book", "2030-01", "20300201", big10, "2030-02-01T00:00:00Z", max_kb=60)
    main10 = pk10[-1][2]
    assert len(pk10) > 2 and all(len(d["data"]) <= 60 * 1024 for _, _, d in pk10) and main10["more"] == [i for _, i, _ in pk10[:-1]] and VA.held(pk10) == {"strategy/params"}
    assert VA.unpack(main10, {i: d for _, i, d in pk10}) == big10
    try:
        VA.unpack(main10); raise SystemExit("a vault document must not be read without the documents it continues in")
    except ValueError:
        pass
    ja = json.loads((w / "wk" / "docs" / "journal" / "_archive-2026-11.json").read_text())
    assert ja["archive"] and len(ja["items"]) == 2 and ja["items"][0]["notes"] and "regime" not in ja["items"][0] and len(ja["items"][0]["insights"]) == 4 and len(ja["items"][0]["research"][0]["summary"]) == 200
    assert {d["doc_id"] for d in json.loads((w / "wk" / "deletes.json").read_text()) if d["collection"] == "journal"} == {"2026-11-20", "2026-11-20-calibration"}
    assert "journal/_archive-2026-11" in wk["confirm_before_deleting"]
    db = wk["database"]
    assert db["documents_per_month"] == round(3000 / 90 * 30.4) and db["documents_months_to_70pct"] == round((17500 - 4000) / (3000 / 90 * 30.4), 1) and not db["warnings"], db
    assert json.loads((w / "wk" / "docs" / "learning" / "capacity_log.json").read_text())["items"][-1] == {"date": "2027-03-01", "documents": 4000, "bytes": 17_000_000}
    assert MT.run(w / "data", lt, w / "wk2", today="2027-03-01", usage={"docs": 13000, "bytes": 17_000_000, "max_docs": 25000, "max_bytes": 100_000_000})["database"]["warnings"]
    r3 = MT.run(w / "data", lt, w / "wk3", today="2027-03-01")                                  # no usage figures: counted from the export, so the log has no gap
    assert r3["database"]["estimated"] and r3["database"]["documents"] == sum(c["docs"] for c in r3["capacity"]["collections"].values()) and r3["database"]["max_documents"] == 25000
    assert json.loads((w / "wk3" / "docs" / "learning" / "capacity_log.json").read_text())["items"][-1]["estimated"] is True
    # 10i. the hunt runs end to end with a holdout it never chooses on, and every lead is a valid spec carrying its holdout record
    from engine import hunt as HU
    import engine.mine as MNm
    hold_day = str((pd.Timestamp.now().normalize() - pd.Timedelta(days=120)).date())
    hu = HU.hunt(w / "data", st, top=3, which="fast", log=lambda *_: None, holdout=hold_day)
    assert hu["holdout_from"] == hold_day and {"all_weather", "today", "current_condition", "near_misses"} <= set(hu)
    for lst in ("all_weather", "today", "current_condition"):
        for cnd in hu[lst]:
            assert set(cnd["holdout"]) == {"all", "today_market"} and "_idx" not in cnd
            assert not rules.validate({"id": "R_HUNT_X", "label": "x", "family": "Hunt", "about": "x", "universe": "all", "valid_days": 1,
                                       "source": {"title": "t", "url": "https://github.com/aznh0pe/crypto-swing-desk"}, "conditions": cnd["spec_conditions"], **cnd["spec_plan"]})
    # 10i-b. with a quiet-day number in force the hunt counts only the signals the rule would let through (4 Dec 2026: at 13
    # on the live book the book sends nothing on most days, so by the old count nearly every lead looked new)
    for lst in ("novel", "all_weather", "today", "current_condition", "near_misses"):
        assert all(c["quiet_days"] is None and c["sendable"] > 0 and c["overlap_with_book"] == c["overlap_all_signals"] for c in hu[lst]), lst   # no number: every signal counts, as before
    stq = w / "state_quiet"
    (stq / "strategy").mkdir(parents=True)
    (stq / "strategy" / "params.json").write_text(json.dumps({**S.load_params(None), "breadth": {"min_coins": 10 ** 6, "exempt": {}}}, default=str))
    # the synthetic prices move with the calendar day, and on some days (5 Dec 2026) the fast hunt finds no lead at all on
    # them: the check needs leads to look at, so it takes the first of a few seeds whose prices give some
    for sd in (7, 11, 19, 23, 31):
        dq = w / "data" if sd == 7 else w / f"data_q{sd}"                   # make() seeds 7 by default: the data above
        if sd != 7:
            make(dq, seed=sd)
        huq = HU.hunt(dq, stq, top=3, which="fast", log=lambda *_: None, holdout=hold_day)
        seen_q = [c for lst in ("novel", "all_weather", "today", "current_condition", "near_misses") for c in huq[lst]]
        if seen_q:
            break
    assert seen_q and all(c["quiet_days"]["min_coins"] == 10 ** 6 and c["quiet_days"]["share"] == 1.0 for c in seen_q)          # every day is a quiet day under such a number
    for c in seen_q:
        if c["quiet_days"]["own_record"]:
            assert c["sendable"] > 0                                         # a quiet-day record of its own: its signals are setups it could send
        else:
            assert c["sendable"] == 0 and c["overlap_with_book"] == 1.0      # none of its signals would be sent: nothing new, whatever the plain count says
    assert all(c["sendable"] >= 40 for c in huq["novel"])
    cov = MNm.book_cover(ind, S.load_params(None))
    assert (cov["wide"] == MNm.book_mask(ind, S.load_params(None))).all() and cov["day_coins"].shape == (ind["close"].shape[0],) and (cov["day_coins"] == cov["aplus"].sum(axis=1)).all()
    # 10j. an idea is redundant only against trades the book actually sends: a strategy blocked in a zone, or not A+ there, does not own them
    from engine import research as RSx, strategies as Sx, calibrate as Cx
    Px = Sx.load_params(None)
    indx, *_ = Cx.load_ind(w / "data", Px)
    sent_all = RSx.served_trades(indx, Px)                                  # no grade table: every enabled strategy's trades count
    Pb = {**Px, "grade_table": {"__none__": {}}, "grade_table_wide": {}}
    assert len(RSx.served_trades(indx, Pb)) == 0 < len(sent_all)            # nothing graded A+, so the book sends nothing
    # 10d. the miner runs end to end and every candidate it returns is a spec the rule language accepts
    mined = MN.mine(w / "data", st, top=3)
    assert {"candidates", "passed", "thinnest_condition"} <= set(mined)
    for cnd in mined["candidates"]:
        assert not rules.validate({"id": "R_MINED_X", "label": "x", "family": "Mean reversion", "about": "x", "universe": "all", "valid_days": 1,
                                   "source": {"title": "t", "url": "https://github.com/aznh0pe/crypto-swing-desk"}, "conditions": cnd["spec_conditions"], **cnd["spec_plan"]})

    # 11. the radar explains what is missing in plain words
    assert rules.plain_condition("ret7 <= -0.3")[0] == "7-day change at or below -30.0%" and rules.plain_condition("rsi2 < 8")[0] == "RSI(2) below 8"
    # 12. danger zones: the middle of a bear market is its own zone, and a blocked zone sends no A+ alert (2026-11-17)
    assert [I.zone_of(x) for x in (0.05, -0.05, -0.11, -0.34, -0.36, float("nan"))] == ["bull", "shallow", "slide", "slide", "deep", "bull"]
    Pz = S.load_params(None)
    indz = I.compute(D.load_daily(w / "data")[0], None, min_dv=Pz["universe"]["min_dv"])
    zone = I.zone_of(indz["market"]["btc_dist200"].iloc[-1])
    sid = next(k for k, v in Pz["strategies"].items() if v.get("enabled"))
    all_a = {c: {"p": 0.9, "n": 99, "days": 30, "grade": "A+"} for c in I.CONDITIONS}
    Pz["grade_table"] = {k: dict(all_a) for k in Pz["strategies"]}
    Pz["grade_table_wide"] = {k: dict(all_a) for k in Pz["strategies"]}
    open_found, _ = SC.find_entries(indz, Pz, {}, I.condition_series(indz["market"]).iloc[-1] if hasattr(I, "condition_series") else "bull_calm", {})
    Pz["zones"] = {"blocked": [zone], "table": {zone: {"train": {"win_rate": 0.46}, "unseen": {"win_rate": 0.58}, "all": {"trades": 755, "days": 70}}}}
    blocked_found, notes = SC.find_entries(indz, Pz, {}, I.condition_series(indz["market"]).iloc[-1] if hasattr(I, "condition_series") else "bull_calm", {})
    assert not [e for e in blocked_found if e["grade"] == "A+"] and len(blocked_found) == len(open_found)
    assert any("Danger zone" in n for n in notes)
    # 12b. ...except for a strategy x coin tier with its own A+ record in that zone, shown with the zone's odds
    Pz["zones"]["exempt"] = {zone: {f"{k}|{t}": {"p": 0.67, "n": 49, "days": 17, "train": 0.75, "oos": 0.67} for k in Pz["strategies"] for t in ("core", "wide")}}
    ex_found, _ = SC.find_entries(indz, Pz, {}, I.condition_series(indz["market"]).iloc[-1] if hasattr(I, "condition_series") else "bull_calm", {})
    assert len([e for e in ex_found if e["grade"] == "A+"]) == len([e for e in open_found if e["grade"] == "A+"])
    assert all(e["win_pct"] == 67.0 and e["zone_cell"] for e in ex_found if e["grade"] == "A+")
    # 13. an open position whose strategy has no record of its own in a blocked zone gets a sell call; an exempt one holds
    wd0, part0, _ = D.load_daily(w / "data")
    tk0 = [c for c in indz["close"].columns if c.startswith("C")][0]
    px0 = {tk0: float(indz["close"][tk0].iloc[-1])}
    trade = {"id": "t1", "ticker": tk0, "entry_price": px0[tk0] * 0.98, "qty": 10, "stop": px0[tk0] * 0.5, "target": px0[tk0] * 3, "hold_max_days": 6, "dyn_exit": "none",
             "entry_at": (now - pd.Timedelta(hours=3)).isoformat(), "strategy": sid}
    Pz["zones"]["exempt"] = {}
    st1 = SC.check_position(trade, indz, wd0, part0, None, px0, Pz, "check", now)
    assert st1["code"] == "ZONE_EXIT" and st1["tone"] == "sell", st1["code"]
    tier0 = "core" if bool(indz["is_core"][tk0].iloc[-1]) else "wide"
    Pz["zones"]["exempt"] = {zone: {f"{sid}|{tier0}": {"p": 0.67, "n": 49, "days": 17}}}
    assert SC.check_position(trade, indz, wd0, part0, None, px0, Pz, "check", now)["code"] == "HOLD"
    # 13b. the exemption follows the tier the trade was bought on, not today's volume (ZRO, 25 Nov)
    other = "wide" if tier0 == "core" else "core"
    Pz["zones"]["exempt"] = {zone: {f"{sid}|{other}": {"p": 0.67, "n": 49, "days": 17}}}
    assert SC.check_position({**trade, "tier": other}, indz, wd0, part0, None, px0, Pz, "check", now)["code"] == "HOLD"
    assert SC.check_position(trade, indz, wd0, part0, None, px0, Pz, "check", now)["code"] == "ZONE_EXIT"
    # 13c. a trade bought on its own zone record is never zone-exited, even if its exemption is later lost
    Pz["zones"]["exempt"] = {}
    assert SC.check_position({**trade, "zone_cell": True}, indz, wd0, part0, None, px0, Pz, "check", now)["code"] == "HOLD"
    # 14. the book stamp changes when a zone opens or closes, so the next scan re-grades live tickets
    assert SC.book_id({**P0, "zones": {"blocked": ["slide"], "exempt": {}}}) != b0
    # 15. an order past its window is judged on the window alone, and the verdict is an instruction
    T = pd.Timestamp
    hx = pd.date_range("2026-03-01", periods=96, freq="h")                     # window = all of 2026-03-02
    lo = np.full(96, 10.5); lo[30] = 10.2                                      # lowest trade inside the window: 10.2
    hq = {"low": pd.DataFrame({"X": lo}, index=hx), "high": pd.DataFrame({"X": lo + 0.3}, index=hx)}
    al = {"id": "a1", "ticker": "X", "entry": 10.0, "target": 12.0, "stop": 9.0, "status": "placed",
          "valid_from": "2026-03-02T00:00:00Z", "valid_until": "2026-03-03T00:00:00Z"}
    late = T("2026-03-03 00:20")
    fc = SC.check_order(al, wd, None, hq, {"X": 10.5}, late, feed_at=T("2026-03-03 00:11"))
    assert fc["action"] == "cancel" and fc["confirmed"] and fc["filled"] is False and fc["text"].startswith("CANCEL THIS ORDER") and "10.2" in fc["text"], fc
    fc = SC.check_order(al, wd, None, hq, {"X": 10.5}, late, feed_at=T("2026-03-02 23:55"))   # feed has not covered the last minutes: no verdict yet
    assert fc["action"] == "check" and not fc.get("confirmed") and "CANCEL" not in fc["text"], fc
    lo2 = lo.copy(); lo2[60] = 9.8                                             # dipped under the limit only after the window
    hq2 = {"low": pd.DataFrame({"X": lo2}, index=hx), "high": hq["high"]}
    fc = SC.check_order(al, wd, None, hq2, {"X": 10.5}, T("2026-03-04 13:20"), feed_at=T("2026-03-04 13:11"))
    assert fc["action"] == "check" and fc["filled"] is False and "CANCEL THIS ORDER NOW" in fc["text"] and "late" in fc["text"], fc
    fc = SC.check_order({**al, "status": "new"}, wd, None, hq2, {"X": 10.5}, T("2026-03-04 13:20"), feed_at=T("2026-03-04 13:11"))   # 8 Dec 2026:
    assert fc["action"] == "check" and fc["text"].startswith("Only if you placed this order") and "CANCEL THIS ORDER NOW" not in fc["text"], fc   # never marked placed
    lo3 = lo.copy(); lo3[30] = 9.9                                             # traded under the limit inside the window
    fc = SC.check_order(al, wd, None, {"low": pd.DataFrame({"X": lo3}, index=hx), "high": hq["high"]}, {"X": 10.5}, late, feed_at=late)
    assert fc["action"] == "record_fill" and fc["filled"] is True, fc
    lo4 = lo.copy(); lo4[30] = 10.0                                            # touched the limit exactly: nobody can tell from prices
    fc = SC.check_order(al, wd, None, {"low": pd.DataFrame({"X": lo4}, index=hx), "high": hq["high"]}, {"X": 10.5}, late, feed_at=late)
    assert fc["action"] == "check" and fc["filled"] is None, fc
    fc = SC.check_order({**al, "status": "new"}, wd, None, hq, {"X": 10.5}, late, feed_at=late)   # never marked placed: no shouting
    assert fc["action"] == "cancel" and fc["text"].startswith("Expired unfilled"), fc
    di = pd.date_range("2026-03-01", "2026-03-03", freq="D")                   # daily bars only: the window's own day decides
    wdd = {"low": pd.DataFrame({"X": [9.0, 10.2, 9.5]}, index=di), "high": pd.DataFrame({"X": [11.0, 11.0, 11.0]}, index=di)}
    wl = SC.window_lows("X", T("2026-03-02"), T("2026-03-03"), wdd, None, None)
    assert wl["win"] == 10.2 and wl["after"] == 9.5, wl
    fc = SC.check_order(al, wd, None, hq, {"X": 10.5}, T("2026-03-02 13:00"))  # still inside the window: no instruction
    assert fc["window_over"] is False and "action" not in fc and fc["text"].endswith("Still working."), fc
    # 16. strategies that take the same trades are one voice: no agreement bonus between them
    import engine.calibrate as CB
    tr = pd.DataFrame({"strategy": ["A"] * 10 + ["B"] * 9 + ["C"] * 5,
                       "ticker": [f"T{i}" for i in range(10)] + [f"T{i}" for i in range(9)] + ["T0", "X1", "X2", "X3", "X4"],
                       "signal_date": [T("2026-01-01")] * 24})
    gr = CB.nested_groups(tr)
    assert gr["B"] == gr["A"] and gr["C"] == "C", gr
    gg = tr.assign(grade="A+", score=50.0)
    cf = CB.add_confluence(gg, {k: v for k, v in gr.items() if k != v})
    assert int(cf[(cf["ticker"] == "T0")]["confluence"].max()) == 2 and int(cf[(cf["ticker"] == "T5")]["confluence"].max()) == 1
    # 17. a zone whose average trade loses stays blocked even if its win rate edges over 58%
    src = pathlib.Path(CB.__file__).read_text()
    assert 's["avg_ret"] < R["avg"] and (s["win_rate"] < R["win"] or s["avg_ret"] < 0)' in src
    # 18. zone judgements are made on settled trades too: fresh one-day marks can never reopen a zone on their own
    src = pathlib.Path(CB.__file__).read_text()
    assert "settled_mask" in src and "passes(x[settled_mask(x)])" in src and "any(verdicts)" in src
    assert "aside.add((zone" in src and "in aside for z_" in src      # near-miss winners never lift the rest of the book
    # 18b. a zone's record must hold without its best signal days: one or two market-wide bounce days cannot reopen it
    #      (2026-11-30: a washout day's 93 trades turned eight days old and the zone reopened on 67% unseen, 38% without its two best days)
    from engine import calibrate as CAL
    def zframe(unseen_days):
        rows = []
        def day(d, n, wins, up, down):
            for i in range(n):
                rows.append({"signal_date": pd.Timestamp(d), "ticker": f"C{i}", "strategy": "S1", "tier": "core", "grade": "A+", "filled": True, "reason": "signal",
                             "ret": up if i < wins else -down, "score": 70.0, "p": 0.7})
        for k, d in enumerate(pd.bdate_range("2022-01-03", periods=40)):
            day(d, 10, 4 if k % 2 else 5, 0.02, 0.045)                     # training years: 45% wins, losing
        for d, (n, wins, up, down) in zip(pd.bdate_range("2025-01-06", periods=len(unseen_days)), unseen_days):
            day(d, n, wins, up, down)
        gz = pd.DataFrame(rows)
        distz = pd.Series(-0.20, index=pd.DatetimeIndex(sorted(gz["signal_date"].unique())))
        return CAL.apply_zones(gz, {"market": {"btc_dist200": distz}}, {**P0, "split": "2023-01-01"})[1]
    carried = zframe([(5, 2, 0.03, 0.05)] * 10 + [(100, 90, 0.07, 0.03)] * 2 + [(5, 2, 0.03, 0.05)] * 10)      # 22 days, two bounce days carry it
    rz = carried["table"]["slide"]
    assert rz["unseen"]["win_rate"] > 0.66 and rz["unseen"]["avg_ret"] > 0.004 and rz["robust_unseen"]["win_rate"] < 0.5, rz
    assert carried["blocked"] == ["slide"], carried["blocked"]
    broad = zframe([(10, 7, 0.05, 0.03)] * 22)                                                                  # the same zone winning on every unseen day stays open
    assert broad["blocked"] == [] and broad["table"]["slide"]["robust_unseen"]["win_rate"] >= 0.66, broad["table"]["slide"]
    # 18c. a zone exemption must also hold without its best signal days (2026-12-02: the one exempt strategy alerting in the
    #      quiet slide zone won 67% of 510 there, but 53% at -3.6% a trade without its best tenth of days)
    def ex_frame(s2_days):
        rows = []
        def add(sid, d, n, wins, up, down):
            for i in range(n):
                rows.append({"signal_date": pd.Timestamp(d), "ticker": f"{sid}{i}", "strategy": sid, "tier": "core", "grade": "A+", "filled": True, "reason": "signal",
                             "ret": up if i < wins else -down, "score": 70.0, "p": 0.7})
        tr_days, un_days = pd.bdate_range("2022-01-03", periods=40), pd.bdate_range("2025-01-06", periods=22)
        for k, d in enumerate(tr_days):
            add("S1", d, 10, 4 if k % 2 else 5, 0.02, 0.045)
        for k, d in enumerate(un_days):
            add("S1", d, 5, 2, 0.03, 0.05)
        days = list(pd.bdate_range("2022-03-07", periods=30)) + list(pd.bdate_range("2025-03-03", periods=30))
        for d, spec in zip(days, s2_days):
            add("S2", d, *spec)
        gz = pd.DataFrame(rows)
        distz = pd.Series(-0.20, index=pd.DatetimeIndex(sorted(gz["signal_date"].unique())))
        return CAL.apply_zones(gz, {"market": {"btc_dist200": distz}}, {**P0, "split": "2023-01-01"})[1]
    broad_s2 = [(5, 4, 0.05, 0.03)] * 60
    big, good, bad = (40, 38, 0.10, 0.05), (4, 3, 0.03, 0.08), (4, 0, 0.03, 0.08)
    carried_s2 = [big] * 2 + [good, bad] * 11 + [good] * 6 + [big] * 3 + [good, bad] * 10 + [good] * 7     # 68% of 420, 65% of days winning; 48% without its best days
    zb, zc = ex_frame(broad_s2), ex_frame(carried_s2)
    assert zb["blocked"] == ["slide"] and "S2|core" in zb["exempt"]["slide"], zb["exempt"]
    assert zc["blocked"] == ["slide"] and "S2|core" not in (zc["exempt"].get("slide") or {}), zc["exempt"]
    # 18d. the odds alerts show never exceed what comparable odds delivered on unseen data (first 28 live alerts: promised 85%, won 75%)
    om = {"knots": [[0.70, 0.72, 400], [0.78, 0.785, 700], [0.89, 0.81, 600]]}
    assert CAL.calibrated_p(0.66, om) == 0.66 and CAL.calibrated_p(0.75, om) == 0.75 and abs(CAL.calibrated_p(0.89, om) - 0.81) < 1e-9
    assert abs(CAL.calibrated_p(0.95, om) - 0.81) < 1e-9 and CAL.calibrated_p(0.84, om) < 0.80 and CAL.calibrated_p(0.84, {}) == 0.84
    rowsm = []
    for k, d in enumerate(pd.bdate_range("2021-01-04", periods=60)):
        for i in range(10):
            rowsm.append({"signal_date": d, "ticker": f"T{i}", "strategy": "HOT", "condition": "bear_calm", "tier": "core", "filled": True, "reason": "signal", "ret": 0.04 if i < 9 else -0.05})
    for k, d in enumerate(pd.bdate_range("2024-01-08", periods=60)):
        for i in range(10):
            rowsm.append({"signal_date": d, "ticker": f"T{i}", "strategy": "HOT", "condition": "bear_calm", "tier": "core", "filled": True, "reason": "signal", "ret": 0.04 if i < 7 else -0.05})
    om2 = CAL.odds_map(pd.DataFrame(rowsm), "2023-01-01", P0["grading"])
    assert om2["knots"] and om2["knots"][-1][1] == 0.7 and CAL.calibrated_p(0.89, om2) == 0.7, om2
    # 19. the regime is read from the newest bar, and cover respects a blocked zone
    import engine.indicators as II
    dd = pd.date_range("2026-01-01", periods=6, freq="D")
    mkt = pd.DataFrame({"bull": [1, 1, 0, 0, 0, 0], "stress": [0, 1, 1, 1, 0, 0], "btc_dist200": [0.05, 0.02, -0.12, -0.15, -0.16, -0.17]}, index=dd)
    rg = II.regime_now({"market": mkt})
    assert rg["condition"] == "bear_calm" and rg["day_of_stretch"] == 2 and rg["zone"] == "slide" and rg["days_in_zone"] == 4 and rg["previous_condition"] == "Bear-market selloff", rg
    Pc = {"strategies": {"S1": {"enabled": True}, "S2": {"enabled": True}},
          "grade_table": {"S1": {c: {"grade": "A+", "p": 0.7} for c in II.CONDITIONS}, "S2": {"bear_calm": {"grade": "A+", "p": 0.8}}}, "grade_table_wide": {},
          "zones": {"blocked": ["slide"], "exempt": {"slide": {"S2|core": {}}}}}
    cv = II.alert_cover(Pc, "bear_calm", "slide")
    assert set(cv["can_alert"]) == {"S2"} and set(cv["benched_by_zone"]) == {"S1"} and cv["all_weather"] == ["S1"], cv
    assert set(II.alert_cover(Pc, "bear_calm", "bull")["can_alert"]) == {"S1", "S2"}
    # 20. the miner's and hunt's states mean what their names say (2 Dec: "3-down" never fired and "long-wick" compared a
    # fraction with a price range); every state parses and none uses a negative streak or a price-range multiple
    import engine.mine as MN
    ev20 = rules.evaluator(ind)
    for nm, rule in list(MN.COIN.items()) + [(k, v) for k, v in MN.MARKET.items() if v]:
        assert "streak <=" not in rule and "* range" not in rule, (nm, rule)
        ev20.mask(rule)
    assert int(ev20.mask(MN.COIN["3-down"]).values.sum()) > 0, "3-down never fires"
    # 21. the tuner: ids stay valid, a cell is A+ only on the hunt's bar in both periods, and tuned specs validate
    import engine.tune as TU
    for sid in ("R_LOWER_BAND_QUIET_BTC_STRETCHED", "POWER_DAY", "R_" + "X" * 39):
        for en, xn in TU.VARIANTS:
            nid = TU._new_id(sid, TU._code(en, xn))
            assert rules.ID_RE.match(nid), nid
    rows21 = []
    for d in pd.bdate_range("2021-01-04", periods=40):
        for i in range(3):
            rows21.append({"signal_date": d, "tier": "core", "condition": "bear_calm", "ret": 0.02 if i < 2 else -0.01})
    for d in pd.bdate_range("2024-01-08", periods=30):
        for i in range(3):
            rows21.append({"signal_date": d, "tier": "core", "condition": "bear_calm", "ret": 0.02 if i < 2 else -0.01})
            rows21.append({"signal_date": d, "tier": "core", "condition": "bull_calm", "ret": 0.02 if i < 1 else -0.01})
    c21 = TU.cells(pd.DataFrame(rows21), pd.Timestamp("2023-01-01"), pd.Timestamp("2026-03-01"))
    assert c21[("core", "bear_calm")]["aplus"] and not c21[("core", "bull_calm")]["aplus"], {k: v["aplus"] for k, v in c21.items()}
    sp21 = TU._variant({"id": "X1", "conditions": ["rsi2 < 10"], "entry": {"kind": "limit_next", "price": "close"}, "exit": "sma5", "stop": {"atr": 2.5},
                        "target": {"atr": 2.5}, "max_hold": 6, "market_conditions": ["bull_calm"]}, "open", "t0.75/s1.5/4d")
    assert sp21["entry"] == {"kind": "open_next"} and sp21["target"] == {"atr": 0.75} and sp21["stop"] == {"atr": 1.5} and sp21["max_hold"] == 4 and "market_conditions" not in sp21
    # 22. a wider-list strategy ("is_core < 0.5") is judged on its own list: before 2 Dec it had no core trades, so it
    # could never be switched on or graded A+, and the 101 wider-list coins could not have strategies of their own
    import engine.calibrate as CA22
    assert CA22.wide_only({"conditions": ["is_core < 0.5", "rsi2 < 10"]}) and not CA22.wide_only({"conditions": ["is_core > 0.5"]}) and CA22.main_tier({"conditions": []}) == "core"
    rows22 = []
    for per_, start in ((0, "2021-01-04"), (1, "2024-01-08")):
        for d in pd.bdate_range(start, periods=30):
            for i in range(3):
                rows22.append({"signal_date": d, "strategy": "WONLY", "condition": "bear_calm", "tier": "wide", "ret": 0.03 if i < 2 or d.day % 2 else -0.02})
    g22 = pd.DataFrame(rows22).assign(filled=True)
    G22 = {"aplus_win": 0.66, "watch_win": 0.58, "wide_min_n": 40, "wide_min_days": 15, "aplus_day_win": 0.58}
    assert CA22.grade_table_wide(g22, {}, G22)["WONLY"]["bear_calm"]["grade"] != "A+"
    assert CA22.grade_table_wide(g22, {}, G22, own={"WONLY": "2023-01-01"})["WONLY"]["bear_calm"]["grade"] == "A+"
    bad22 = g22.assign(ret=np.where(g22["signal_date"] >= pd.Timestamp("2023-01-01"), -0.01, g22["ret"]))
    assert CA22.grade_table_wide(bad22, {}, G22, own={"WONLY": "2023-01-01"})["WONLY"]["bear_calm"]["grade"] != "A+"
    # 23. promotion puts candidates that win in today's market first (three a run), judged only in the market they were tested in
    import engine.research as RS23
    good23 = {"train": {"trades": 40, "win_rate": 0.8, "avg_ret": 0.02}, "unseen": {"trades": 12, "win_rate": 0.75, "avg_ret": 0.01}}
    bad23 = {"train": {"trades": 40, "win_rate": 0.5, "avg_ret": -0.01}, "unseen": {"trades": 12, "win_rate": 0.5, "avg_ret": -0.01}}
    now23 = {"condition": "bear_calm", "zone": "slide"}
    r_zone = {"fit": {"market_now": now23, "current_condition_and_zone": good23, "current_condition": good23}}
    r_cond = {"fit": {"market_now": {"condition": "bear_calm", "zone": "shallow"}, "current_condition_and_zone": good23, "current_condition": good23}}
    r_bad = {"fit": {"market_now": now23, "current_condition_and_zone": bad23, "current_condition": bad23}}
    r_old = {"fit": {"market_now": {"condition": "bull_calm", "zone": "bull"}, "current_condition_and_zone": good23, "current_condition": good23}}
    r_aw = {"fit": {"market_now": {"condition": "bull_calm", "zone": "bull"}, "kind": "all-weather", "conditions_won": ["bull_calm", "bull_stress", "bear_stress"]}}
    # the user's standing order (3 Dec): every market condition first, then today's market, then the rest
    assert [RS23.today_rank(x, now23) for x in (r_aw, r_zone, r_cond, r_bad, r_old, {})] == [0, 1, 2, 3, 3, 3]
    assert [RS23.seed_rank(s, "bear_calm") for s in ({}, {"market_conditions": ["bull_calm", "bull_stress", "bear_calm"]}, {"market_conditions": ["bear_calm"]},
                                                     {"market_conditions": ["bull_calm"]})] == [0, 0, 1, 2]
    # 24. the strategy book is one document: promotion stops before it passes the safety line, and the review warns first
    assert RS23.BOOK_WARN_KB < RS23.BOOK_MAX_KB <= 230 and RS23.book_kb({"x": "a" * (RS23.BOOK_MAX_KB * 1024)}) > RS23.BOOK_MAX_KB
    import engine.learn as LN24
    assert LN24.DOC_WARN_KB <= 200 and LN24.BOOK_WARN_KB == RS23.BOOK_WARN_KB
    # 25. a candidate whose A+ trades lose money without their best days in a Bitcoin zone is barred from that zone
    # (or held back if its whole record fails), so it can never drag a zone down for the whole book (2 Dec: tuned washout)
    rows25 = []
    for k, d in enumerate(pd.bdate_range("2022-01-03", periods=60)):
        for i in range(4):
            rows25.append({"signal_date": d, "tier": "core", "condition": "bear_stress", "ret": 0.03 if i < 3 else -0.02, "filled": True, "reason": "target"})
    big = pd.bdate_range("2024-01-08", periods=6)
    for d in big:
        for i in range(40):
            rows25.append({"signal_date": d, "tier": "core", "condition": "bear_stress", "ret": (0.08 if d == big[0] else (0.01 if i < 20 else -0.03)), "filled": True, "reason": "target"})
    tr25 = pd.DataFrame(rows25)
    zone25 = pd.Series(-0.05, index=pd.bdate_range("2021-01-01", "2025-12-31"))
    zone25[zone25.index < pd.Timestamp("2023-01-01")] = 0.05
    why25, bad25, all25 = RS23.crowded(tr25, {"bear_stress": {"grade": "A+"}}, {}, zone25)
    assert why25 and bad25 == [("core", "shallow")] and not all25, (why25, bad25, all25)
    assert RS23.crowded(tr25, {"bear_stress": {"grade": "A"}}, {}, zone25)[0] is None      # only A+ trades count
    assert RS23.crowded(tr25.assign(tier="wide"), {"bear_stress": {"grade": "A+"}}, {}, zone25)[0] is None   # a core cell's grade does not judge wider-list trades
    # the danger-zone rule exactly: a profitable record at 57% wins is not barred (3 Dec: the first audit barred one)
    tr25b = pd.DataFrame([{"signal_date": d, "tier": "core", "condition": "bear_stress", "ret": (0.05 if i < 57 else -0.03), "filled": True, "reason": "target"}
                          for d in pd.bdate_range("2022-01-03", periods=10) for i in range(100)])
    assert RS23.crowded(tr25b, {"bear_stress": {"grade": "A+"}}, {}, zone25)[0] is None
    assert RS23.strip_bars(RS23.without_zones({"conditions": ["rsi2 < 10"]}, [("core", "slide"), ("wide", "bull")], ["wide"]), ["core|slide", "wide|bull", "wide|all"]) == {"conditions": ["rsi2 < 10"]}
    # 27. the zone audit after 3 Dec. A standing bar is lifted only on evidence: its held-back A+ trades are judged (40+ settled) and pass the rule
    recs_b = RS23.zone_records(tr25b, {("core", "bear_stress")}, zone25)
    assert {(r["tier"], r["zone"]): r["fails"] for r in recs_b} == {("core", None): False, ("core", "bull"): False}, recs_b
    assert RS23.lifts(["core|bull", "core|slide"], recs_b) == ["core|bull"]                    # judged and passing: lifted; no trades to judge: stays
    recs_f = RS23.zone_records(tr25, {("core", "bear_stress")}, zone25)
    assert RS23.lifts(["core|shallow"], recs_f) == [] and any(r["fails"] and r["zone"] == "shallow" for r in recs_f)    # still failing: stays
    assert RS23.lifts(["core|bull"], RS23.zone_records(tr25b.head(30), {("core", "bear_stress")}, zone25)) == []      # too few trades: stays
    assert RS23.zone_records(tr25b, set(), zone25) == [] and RS23.lifts([], recs_b) == []
    # the honest checks' served view: a trade in a blocked zone counts only for a strategy exempt there on that list
    t25s = pd.DataFrame({"signal_date": [pd.Timestamp("2022-06-01"), pd.Timestamp("2024-06-03"), pd.Timestamp("2024-06-03"), pd.Timestamp("2024-06-03")],
                         "strategy": ["A", "A", "B", "B"], "tier": ["core", "core", "core", "wide"]})
    assert CAL.unblocked(t25s, {"market": {"btc_dist200": zone25}}, {"blocked": ["shallow"], "exempt": {"shallow": {"B|core": {}}}}).tolist() == [True, False, True, False]
    sp25 = RS23.without_zones({"conditions": ["rsi2 < 10"]}, [("core", "shallow"), ("wide", "deep"), ("core", "bull")], ["wide"])
    assert sp25["conditions"] == ["rsi2 < 10", "is_core > 0.5", "is_core < 0.5 or btc_dist200 <= -0.1 or btc_dist200 > 0.0", "is_core > 0.5 or btc_dist200 > -0.35",
                                  "is_core < 0.5 or btc_dist200 <= 0.0"], sp25
    for c25 in sp25["conditions"][1:]:
        rules.evaluator(ind).mask(c25)
    # 26. records that grow without end are stored in parts (3 Dec 2026, the owner: "handle the limit issue so nothing gets
    # capped"): the strategy book, the backtest report and the lessons registry round-trip exactly (order included), no
    # document passes the part size however large the book grows, finished lesson parts are never rewritten, a partial
    # record is refused, parts are written before the main document that names them, old unnamed parts are cleaned up,
    # a small record is written whole, a large one goes into parts by itself (4 Dec 2026, test 37), and the files a
    # run copies into its state between steps are always the whole record
    from engine import book as BK26
    import engine.lessons as LS26
    BK26.STORED_IN_PARTS.clear()
    s26 = pathlib.Path(tempfile.mkdtemp())

    def apply26(writes, st):          # what the database holds after a batch of writes
        for x in writes:
            if x["op"] == "delete":
                (st / x["collection"] / f"{x['doc_id']}.json").unlink()
                continue
            (st / x["collection"]).mkdir(parents=True, exist_ok=True)
            shutil.copy(x["file_path"], st / x["collection"] / f"{x['doc_id']}.json")
    big26 = {"rev": 7, "split": "2023-01-01", "zones": {"blocked": ["slide"]},
             "strategies": {f"R_S{i:04d}": {"enabled": i % 3 > 0, "params": {"k": i}} for i in range(900)},
             "custom": {f"R_S{i:04d}": {"spec": {"id": f"R_S{i:04d}", "about": "x" * 900, "conditions": ["rsi2 < 10"]}} for i in range(899, -1, -1)},
             "grade_table": {f"R_S{i:04d}": {"bull_calm": {"p": 0.7, "grade": "A+"}} for i in range(0, 900, 2)}, "grade_table_wide": {}}
    small26 = {"strategies": {"A": {"label": "a"}}, "grading": {"a": 1}}
    wb26 = BK26.write_docs(s26 / "o0", [("strategy", "params", big26)])          # never migrated, but far over the split size: in parts by itself
    assert [x["doc_id"] for x in wb26][-1] == "params" and len(wb26) > 1 and BK26.kb(big26) > RS23.BOOK_MAX_KB and RS23.book_kb(big26) < RS23.BOOK_MAX_KB
    BK26.STORED_IN_PARTS["strategy/params"] = {}                                   # the migration (book repack) puts it in parts
    w26 = BK26.write_docs(s26 / "o1", [("strategy", "params", big26), ("strategy", "backtest", small26),
                                       ("learning", "lessons", {"id": "lessons", "items": [{"n": i + 1, "lesson": "y" * 700} for i in range(600)]})])
    ids26 = [x["doc_id"] for x in w26]
    assert ids26.index("params") > max(i for i, d in enumerate(ids26) if d.startswith("params~"))                # parts first
    assert "backtest" in ids26 and not any(d.startswith("backtest~") for d in ids26)                             # small and never stored in parts: whole, as before
    assert json.loads((s26 / "o1" / "docs" / "strategy" / "backtest.json").read_text()) == small26
    assert all(BK26.kb(json.loads(pathlib.Path(x["file_path"]).read_text())) <= 256 * 0.6 for x in w26)        # every document far under 256 KB
    whole26 = json.loads((s26 / "o1" / "docs" / "strategy" / "params.json").read_text())                       # the run's own copy is the whole book
    assert {k: v for k, v in whole26.items() if k != "_parts"} == big26 and whole26["_parts"]["ids"]
    db26 = s26 / "db"
    apply26(w26, db26)
    assert json.loads((db26 / "strategy" / "params.json").read_text())["parts"]["buckets"] > BK26.MIN_BUCKETS
    BK26.STORED_IN_PARTS.clear()
    S26 = PF.load_state(db26)
    assert json.dumps(S26["params"]) == json.dumps(big26)                                     # exact, key order included
    assert [i["n"] for i in S26["learning"]["lessons"]["items"]] == list(range(1, 601))
    assert "strategy/params" in BK26.STORED_IN_PARTS and "learning/lessons" in BK26.STORED_IN_PARTS
    lp26 = json.loads((db26 / "learning" / "lessons.json").read_text())
    assert lp26["parts"]["ids"] and len(lp26["items"]) < 600 and BK26.kb(lp26) <= BK26.TAIL_KB + 1
    r26 = LS26.add(db26, s26 / "ls", "operations", "A new lesson " + "z" * 3000, "test 26")
    assert r26["added"] and r26["count"] == 601
    nw26 = json.loads((s26 / "ls" / "writes.json").read_text())
    assert not any(x["doc_id"] in lp26["parts"]["ids"] for x in nw26)                          # finished lesson parts are never rewritten
    run26 = s26 / "run_state"                                                                  # a run copies the engine's docs/ files into its state
    shutil.copytree(db26, run26)
    for f in (s26 / "ls" / "docs" / "learning").glob("*.json"):
        shutil.copy(f, run26 / "learning" / f.name)
    BK26.STORED_IN_PARTS.clear()
    assert PF.load_state(run26)["learning"]["lessons"]["items"][-1]["n"] == 601 and "learning/lessons" in BK26.STORED_IN_PARTS
    apply26(nw26, db26)
    BK26.STORED_IN_PARTS.clear()
    assert PF.load_state(db26)["learning"]["lessons"]["items"][-1]["n"] == 601
    w26b = BK26.write_docs(s26 / "o2", [("strategy", "params", {**S26["params"], "rev": 8})])   # the next write: all new part ids
    assert not ({x["doc_id"] for x in w26b} & {x["doc_id"] for x in w26} - {"params"})
    apply26(w26b, db26)
    BK26.STORED_IN_PARTS.clear()
    assert PF.load_state(db26)["params"]["rev"] == 8
    small_book26 = {"rev": 9, "strategies": {"A": {"enabled": True}}, "custom": {}}           # a small book stored in parts stays in parts
    w26c = BK26.write_docs(s26 / "o3", [("strategy", "params", small_book26)])
    assert any(x["doc_id"].startswith("params~") for x in w26c)
    apply26(w26c, db26)
    BK26.STORED_IN_PARTS.clear()
    assert json.dumps(PF.load_state(db26)["params"]) == json.dumps(small_book26)
    g26 = BK26.gc(db26, s26 / "gc", now="2099-01-01T00:00:00Z")
    gw26 = json.loads((s26 / "gc" / "writes.json").read_text())
    assert {x["doc_id"] for x in gw26} == {x["doc_id"] for x in w26 + w26b if x["doc_id"].startswith("params~")}
    assert all(x["op"] == "delete" and x["if_version"] == 1 for x in gw26) and not g26["problems"]
    assert BK26.gc(db26, s26 / "gc2")["deletes"] == 0                                         # parts newer than the grace period are kept
    apply26(gw26, db26)
    BK26.STORED_IN_PARTS.clear()
    assert json.dumps(PF.load_state(db26)["params"]) == json.dumps(small_book26)
    (db26 / "strategy" / f"{json.loads((db26 / 'strategy' / 'params.json').read_text())['parts']['ids'][0]}.json").unlink()
    try:
        PF.load_state(db26)
        raise AssertionError("a partial book was loaded")
    except BK26.BookIncomplete:
        pass
    assert BK26.gc(db26, s26 / "gc3")["problems"]
    BK26.STORED_IN_PARTS.clear()
    BK26.STORED_IN_PARTS["strategy/params"] = {}
    assert RS23.book_kb(big26) <= BK26.PART_KB + 1 < RS23.BOOK_MAX_KB                           # once in parts the brake no longer caps how many strategies the book holds
    BK26.STORED_IN_PARTS.clear()
    assert RS23.book_kb(small26) == BK26.kb(small26)                                            # a whole book is measured whole
    pretty26 = s26 / "cap" / "strategy"
    pretty26.mkdir(parents=True)
    (pretty26 / "params.json").write_text(json.dumps(big26, indent=2))
    assert LN24.capacity(s26 / "cap")["collections"]["strategy"]["kb"] == round(BK26.kb(big26))   # measured as stored, not as pretty-printed
    BK26.STORED_IN_PARTS.clear()
    # 28. the payoff rule (3 Dec 2026, after the ALIGN ticket: +6.8% at its target against -49.4% at its stop on 67% odds).
    import engine.backtest as BT28, engine.hunt as HU28
    be28 = BT28.breakeven(0.00267, 0.00137, 0.00288, 0.005, 0.005, 0.009)
    assert 0.87 < be28 < 0.89, be28                                             # that ticket needed 88% wins to break even
    assert BT28.breakeven(100, 80, 120, 0.005, 0.005, 0.009) < 0.56 and BT28.breakeven(100, 80, 100.5, 0.005, 0.005, 0.009) == 1.0   # a target that earns nothing after fees
    # a) cells: 75% wins on a 0.5 ATR target with a 3 ATR stop is not A+; the same record on a 2 ATR target is
    def tr28(be, r):
        return pd.DataFrame([{"strategy": "S28", "condition": "bear_calm", "tier": "core", "signal_date": d, "ret": (0.04 if i % 4 else -0.05), "filled": True,
                              "reason": "target" if i % 4 else "time", "be": be, "r_mult": r, "target": 1.1, "limit": 1.0, "fill": 1.0, "stop": 0.9, "rs_pct": 0.5} for d in pd.bdate_range("2021-01-04", periods=40, freq="15B") for i in range(4)])
    G28 = S.DEFAULT_PARAMS["grading"]
    bad28, good28 = (CAL.grade_table(tr28(b_, r_), "2023-01-01", G28) for b_, r_ in ((0.88, 0.04), (0.55, 0.2)))
    cb28, cg28 = bad28["S28"]["bear_calm"], good28["S28"]["bear_calm"]
    assert cb28["grade"] == "A+" and cb28["payoff"] is False and cb28["be"] == 0.88 and cg28["payoff"] is True and cg28["r"] == 0.2, (cb28, cg28)
    # b) the zone test reads win-rate grades; only afterwards does the cell drop to the watchlist, keeping what it was
    CAL.payoff_grades(bad28); CAL.payoff_grades(good28)
    assert cb28["grade"] == "A" and cb28["grade_win"] == "A+" and cg28["grade"] == "A+" and "grade_win" not in cg28
    g28 = CAL.apply_grades(tr28(0.88, 0.04), good28).assign(zone="bull")
    assert set(CAL.regrade(g28, bad28)["grade"]) == {"A"} and set(CAL.regrade(g28, good28)["grade"]) == {"A+"} and "zone" in CAL.regrade(g28, bad28)
    # c) odds are never counted above what such odds delivered on unseen data: a 90% record cannot carry a ticket that needs 86%
    assert CAL.payoff_fields(tr28(0.86, 0.05), 0.90, G28)["payoff"] is False and CAL.payoff_fields(tr28(0.80, 0.05), 0.90, G28)["payoff"] is True
    assert CAL.payoff_fields(tr28(0.86, 0.05), 0.90, {**G28, "payoff_rule": False})["payoff"] is True
    # d) the hunt and the tuner search only plans that can pay for their stop, and never accept a win rate under a plan's breakeven
    pl28 = HU28.plans("all")
    assert all(HU28.plan_breakeven(v) <= HU28.P_CAP for v in pl28.values()) and not any("s3/3d" in k or "t0.75/s3" in k for k in pl28)
    assert HU28.plan_breakeven({"entry": {"kind": "limit_next"}, "target": {"atr": 0.5}, "stop": {"atr": 3.0}}) > 0.88
    assert all(x in HU28.EXITS_ for _, x in TU.VARIANTS if x != "own") and all(x in HU28.EXITS_ for v in HU28.FAST.values() for x in v)
    c28 = TU.cells(tr28(0.88, 0.04).assign(signal_date=lambda d: d["signal_date"]), pd.Timestamp("2023-01-01"), pd.Timestamp("2030-01-01"))
    assert c28[("core", "bear_calm")]["breakeven"] == 0.88 and not c28[("core", "bear_calm")]["aplus"]
    # e) the simulated trades carry the breakeven, and the optional book-wide stop cap moves the stop and nothing else
    pl_e = rules.build_plan({"id": "T28", "conditions": ["rsi2 < 20"], "entry": {"kind": "limit_next", "price": "close"}, "stop": {"atr": 3.0}, "target": {"atr": 0.5}, "exit": "none", "max_hold": 3},
                            ind, P, I.base_masks(ind), {}, name="T28")
    t_e = BT28.done(BT28.simulate(pl_e, ind, P["costs"]))
    assert len(t_e) and pl_e["stop_cap_atr"] is None and t_e["be"].between(0.8, 1.0).all(), t_e["be"].describe()
    pl_c = rules.build_plan({"id": "T28", "conditions": ["rsi2 < 20"], "entry": {"kind": "limit_next", "price": "close"}, "stop": {"atr": 3.0}, "target": {"atr": 0.5}, "exit": "none", "max_hold": 3},
                            ind, {**P, "risk": {**P["risk"], "stop_cap_atr": 2.0}}, I.base_masks(ind), {}, name="T28")
    t_c = BT28.done(BT28.simulate(pl_c, ind, P["costs"]))
    m28 = t_e.merge(t_c, on=["t", "j"], suffixes=("", "_c"))
    assert pl_c["stop_cap_atr"] == 2.0 and len(m28) == len(t_e) and (m28["stop_c"] >= m28["stop"] - 1e-12).all() and (m28["stop_c"] > m28["stop"]).any() and (m28["target_c"] == m28["target"]).all()
    # f) a research idea whose A+ cells all fail the rule is reported so (and set to watch by the test); one that clears it is not
    pr28 = RS23.payoff_report(tr28(0.88, 0.04).assign(strategy="R_T28"), {"market_conditions": []}, {"id": "R_T28", "conditions": ["is_core > 0.5"]}, P)
    assert pr28["aplus_cells"] == 1 and pr28["aplus_cells_with_payoff"] == 0 and "set to watch" in pr28["text"], pr28
    assert RS23.payoff_report(tr28(0.55, 0.2).assign(strategy="R_T28"), {"market_conditions": []}, {"id": "R_T28", "conditions": ["is_core > 0.5"]}, P)["aplus_cells_with_payoff"] == 1
    # 29. the calm-coin rule (3 Dec 2026): an A+ setup on a coin moving under 8% a day drops to A, after the zones are judged
    g29 = CAL.apply_grades(tr28(0.55, 0.2), good28).assign(zone="bull", atr_pct=[0.05, 0.12] * 80)
    r29 = CAL.regrade(g29, good28, None, G28)
    assert G28["min_atr_pct"] == 0.08 and (r29.loc[r29["atr_pct"] < 0.08, "grade"] == "A").all() and (r29.loc[r29["atr_pct"] >= 0.08, "grade"] == "A+").all()
    assert (CAL.regrade(g29, good28, None, {**G28, "min_atr_pct": None})["grade"] == "A+").all() and not CAL.calm_coin(g29.drop(columns=["atr_pct"]), G28).any()
    # 30. the quiet-day rule (3 Dec 2026): setups on days when one to three coins qualify won 70% in training and 58% on
    # unseen data and lost money without their best days; the rule is derived from the book's own record by the
    # danger-zone standard.
    rng30 = np.random.default_rng(30)
    def day30(d, coins, win_p, strat="S30", tier="core"):
        return [{"signal_date": d, "ticker": f"C{i}", "strategy": strat, "tier": tier, "grade": "A+", "filled": True, "reason": "target",
                 "ret": (0.03 if rng30.random() < win_p else -0.06)} for i in range(coins)]
    rows30 = []
    for k, d in enumerate(pd.bdate_range("2021-01-04", periods=260, freq="5B")):          # 2021 to 2025: both periods
        rows30 += day30(d, 2, 0.45) if k % 2 == 0 else day30(d, 12, 0.85)                 # lone days lose, broad days win
        if k % 2 == 0:
            rows30 += day30(d + pd.Timedelta(days=1), 1, 0.9, strat="X30")                 # a strategy with its own record on quiet days
    g30 = pd.DataFrame(rows30)
    P30 = {"split": "2023-01-01", "grading": S.DEFAULT_PARAMS["grading"]}
    o30, i30 = CAL.apply_breadth(g30, P30)
    assert i30["min_coins"] == 4 and list(i30["exempt"]) == ["X30|core"] and i30["bands"][0]["quiet"] and len(i30["bands"]) == 2 and not i30["bands"][1]["quiet"], i30
    nd30 = g30["signal_date"].map(CAL.day_coins(g30))
    assert (o30.loc[(nd30 < 4) & (g30["strategy"] == "S30"), "grade"] == "A").all() and (o30.loc[nd30 >= 4, "grade"] == "A+").all()
    assert (o30.loc[g30["strategy"] == "X30", "grade"] == "A+").all() and i30["blocked_setups"] == int(((nd30 < 4) & (g30["strategy"] == "S30")).sum())
    # quiet days that win are left alone, and so is a book with the rule switched off or with too little to judge
    gw30 = g30.assign(ret=np.where(g30["strategy"] == "S30", 0.03, g30["ret"]))
    assert CAL.apply_breadth(gw30, P30)[1]["min_coins"] is None and (CAL.apply_breadth(gw30, P30)[0]["grade"] == "A+").all()
    assert CAL.apply_breadth(g30, {**P30, "grading": {**P30["grading"], "breadth_rule": False}})[1]["min_coins"] is None
    assert CAL.apply_breadth(g30.head(60), P30)[1]["min_coins"] is None
    # the scan applies the saved number to today's setups: under it, A+ drops to A unless exempt; at or over it, nothing moves
    mk30 = lambda n: {f"C{i}": {"grade": "A+", "strategy": "S30" if i else "X30", "tier": "core"} for i in range(n)}
    Pb30 = {"breadth": {"min_coins": 4, "exempt": {"X30|core": {}}}, "grading": P30["grading"]}
    b3 = mk30(3); n3, q3 = SC.quiet_day(b3, Pb30)
    assert n3 == 3 and q3 == ["C1", "C2"] and b3["C0"]["grade"] == "A+" and b3["C1"]["grade"] == "A" and b3["C1"]["quiet_blocked"] is True
    b4 = mk30(4); assert SC.quiet_day(b4, Pb30) == (4, []) and all(e["grade"] == "A+" for e in b4.values())
    b1 = mk30(2); assert SC.quiet_day(b1, {"grading": P30["grading"]}) == (2, []) and SC.quiet_day(mk30(2), {**Pb30, "grading": {**P30["grading"], "breadth_rule": False}}) == (2, [])
    # a coin whose top setup comes from a strategy without a quiet-day record is served through the strategy that has one,
    # as the backtest does (it regrades setup by setup and keeps the best one left); on a broad day nothing is swapped
    b5 = {"C0": {"grade": "A+", "strategy": "S30", "tier": "core", "score": 9}, "C1": {"grade": "A+", "strategy": "S30", "tier": "core", "score": 8}}
    own5 = {"C0": {"grade": "A+", "strategy": "X30", "tier": "core", "score": 5}}
    n5, q5 = SC.quiet_day(b5, Pb30, own5)
    assert n5 == 2 and q5 == ["C1"] and b5["C0"]["strategy"] == "X30" and b5["C0"]["grade"] == "A+" and b5["C1"]["grade"] == "A", (n5, q5, b5)
    b6 = {f"C{i}": {"grade": "A+", "strategy": "S30", "tier": "core", "score": 9} for i in range(4)}
    assert SC.quiet_day(b6, Pb30, own5) == (4, []) and b6["C0"]["strategy"] == "S30"
    # an idea's quiet-day record is reported against the book's own setups (research test)
    a30 = pd.DataFrame([{"strategy": "R_Q30", "condition": "bear_calm", "tier": "core", "signal_date": d, "ticker": f"Q{i}", "ret": (0.04 if (k + i) % 5 else -0.05), "filled": True,
                         "reason": "target", "be": 0.55, "r_mult": 0.2, "target": 1.1, "limit": 1.0, "fill": 1.0, "stop": 0.9, "rs_pct": 0.5, "atr_pct": 0.12}
                        for k, d in enumerate(pd.bdate_range("2021-01-04", periods=120, freq="10B")) for i in range(2)])
    sv30 = pd.DataFrame({"ticker": ["Z1"], "signal_date": [a30["signal_date"].iloc[0]], "strategy": ["S"], "tier": ["core"]})
    q30 = RS23.quiet_report(a30, {"market_conditions": []}, {"id": "R_Q30", "conditions": ["is_core > 0.5"]}, {**P, "breadth": {"min_coins": 4, "exempt": {}}}, sv30)
    assert q30["min_coins"] == 4 and q30["share"] == 1.0 and q30["train"]["n"] + q30["unseen"]["n"] == len(a30) and q30["own_record"] is True and "Quiet days" in q30["text"], q30
    assert RS23.quiet_report(a30, {"market_conditions": []}, {"id": "R_Q30", "conditions": ["is_core > 0.5"]}, P, sv30)["text"] == ""          # no number saved yet: nothing to report
    # 31. zone bars written into a rule without a record (2 and 3 Dec) are read back from the exact text of the bar
    sp31 = RS23.without_zones({"conditions": ["rsi2 < 10"]}, [("core", "slide"), ("wide", "bull")])
    assert RS23.infer_bars(sp31) == ["core|slide", "wide|bull"] and RS23.strip_bars(sp31, RS23.infer_bars(sp31)) == {"conditions": ["rsi2 < 10"]}
    assert RS23.infer_bars({"conditions": ["rsi2 < 10", "is_core < 0.5"]}) == [] and RS23.infer_bars({}) == []
    # 32. the hunt's overlap counts only setups the book would send (3 Dec 2026): until then any live signal counted, so a
    # lead the research test measured at 56% the book's own was listed by the hunt as 87% and ranked last
    P32 = S.load_params(None)
    plans32 = S.all_plans(ind, P32)
    raw32 = np.zeros(ind["close"].shape, dtype=bool)
    for pl in plans32.values():
        raw32 |= np.asarray(pl["mask"].values, dtype=bool)
    def widen32(m):
        w = m.copy()
        for k in (1, 2):
            w[k:] |= m[:-k]; w[:-k] |= m[k:]
        return w
    bare32 = {**P32, "grade_table": {}, "grade_table_wide": {}, "zones": {}, "breadth": {}, "grading": {**P32["grading"], "min_atr_pct": None}}
    assert raw32.any() and (MN.book_mask(ind, bare32) == widen32(raw32)).all()                  # no grades saved yet: every live signal, as before
    conds32 = ("bull_calm", "bull_stress", "bear_calm", "bear_stress")
    grade32 = lambda g: {sid: {c: {"grade": g, "p": 0.7} for c in conds32} for sid in plans32}
    allA32 = {**bare32, "grade_table": grade32("A+"), "grade_table_wide": grade32("A+")}
    known32 = np.isin(np.asarray(I.condition_series(ind["market"]).reindex(ind["close"].index).values, dtype=object), conds32)[:, None]
    raw32 = raw32 & known32                              # a day without a market condition has no grade, so nothing is sent on it
    assert raw32.any() and (MN.book_mask(ind, allA32) == widen32(raw32)).all()
    assert not MN.book_mask(ind, {**bare32, "grade_table": grade32("A"), "grade_table_wide": grade32("A")}).any()       # graded A: nothing is sent
    core32 = MN.book_mask(ind, {**bare32, "grade_table": grade32("A+"), "grade_table_wide": grade32("A")})
    assert (core32 == widen32(raw32 & (np.asarray(ind["is_core"].values, dtype=float) > 0.5))).all()                   # each coin list by its own table
    zones32 = {"blocked": ["bull", "shallow", "slide", "deep"], "exempt": {}}
    assert not MN.book_mask(ind, {**allA32, "zones": zones32}).any()                                                    # benched by a danger zone
    one32 = next(sid for sid, pl in plans32.items() if np.asarray(pl["mask"].values, dtype=bool).any())
    ex32 = MN.book_mask(ind, {**allA32, "zones": {"blocked": zones32["blocked"], "exempt": {z: {f"{one32}|core": {}, f"{one32}|wide": {}} for z in zones32["blocked"]}}})
    assert (ex32 == widen32(np.asarray(plans32[one32]["mask"].values, dtype=bool) & known32)).all()                     # unless the strategy is exempt there
    assert not MN.book_mask(ind, {**allA32, "breadth": {"min_coins": 10 ** 6, "exempt": {}}}).any()                     # held back by the quiet-day rule
    assert (MN.book_mask(ind, {**allA32, "breadth": {"min_coins": 10 ** 6, "exempt": {f"{one32}|core": {}, f"{one32}|wide": {}}}}) == ex32).all()
    assert (MN.book_mask(ind, {**allA32, "breadth": {"min_coins": 1, "exempt": {}}}) == widen32(raw32)).all()
    calm32 = MN.book_mask(ind, {**allA32, "grading": {**P32["grading"], "min_atr_pct": 0.08}})
    assert (calm32 == widen32(raw32 & (np.asarray(ind["atr_pct"].values, dtype=float) >= 0.08))).all()                  # calm coins are not sent
    # 34. grade-A top-ups (4 Dec 2026): the nightly test measures exactly what the scanner would send (never a setup a
    # serve rule holds back, never a ticket that cannot pay for its stop, never a calm coin) and takes the passing rule
    # with the highest win rate, then the larger average trade; before, it took the lowest passing floor and counted
    # held-back A+ setups as its first candidates
    rng34 = np.random.default_rng(34)
    rows34 = []
    for k, d in enumerate(pd.bdate_range("2024-01-01", periods=160)):
        base34 = {"signal_date": d, "grade": "A", "filled": True, "reason": "target", "strategy": "S34", "tier": "core", "be": 0.55, "atr_pct": 0.12, "held_back": False, "r_mult": 0.1, "held": 3}
        if k % 4:                                                                               # three days in four: a good grade-A setup
            rows34.append({**base34, "ticker": "GOOD", "p": 0.70, "score": 75.0, "ret": 0.04 if rng34.random() < 0.85 else -0.05})
        rows34.append({**base34, "ticker": "LOW", "p": 0.60, "score": 64.0, "ret": 0.04 if rng34.random() < 0.40 else -0.05})
        rows34.append({**base34, "ticker": "HELD", "p": 0.80, "score": 90.0, "ret": -0.06, "held_back": True})          # A+ by its record, held back by a rule
        rows34.append({**base34, "ticker": "NOPAY", "p": 0.69, "score": 74.0, "ret": -0.06, "be": 0.88})           # cannot pay for its stop
        rows34.append({**base34, "ticker": "CALM", "p": 0.69, "score": 74.5, "ret": -0.06, "atr_pct": 0.05})       # a calm coin
    g34 = pd.DataFrame(rows34)
    G34 = S.DEFAULT_PARAMS["grading"]
    ok34 = CAL.topup_ok(g34, 0.58, G34)
    assert set(g34.loc[ok34, "ticker"]) == {"GOOD", "LOW"} and set(g34.loc[CAL.topup_ok(g34, 0.62, G34), "ticker"]) == {"GOOD"}
    tu34 = CAL.calibrate_topups(g34, "2024-01-01", 5, G34)
    by34 = {r["floor"]: r for r in tu34["tried"]}
    assert tu34["ok"] and by34[0.58]["passed"] and by34[0.62]["passed"] and by34[0.62]["win_rate"] > by34[0.58]["win_rate"], tu34["tried"]
    assert tu34["floor"] == 0.62 and tu34["win_rate"] == by34[0.62]["win_rate"], tu34          # win rate first: not the lowest passing floor
    lose34 = CAL.calibrate_topups(g34.assign(ret=-0.02), "2024-01-01", 5, G34)
    assert lose34["ok"] is False and "best won" in lose34["note"]
    # 35. the quiet-day number is saved with what it was judged on, and the account has to bear it out (4 Dec 2026: the
    # first live number was 13, the top of the search, against 4 on the rehearsal book, and nothing was saved to judge it by:
    # no band records in reach, no account replay at any other number)
    b35 = i30["bands"][0]
    assert b35["failed_on"] and b35["left_out"] == {"exempt": 1, "set_aside": 0} and b35["whole_band"]["trades"] > b35["all"]["trades"], b35     # the exempt strategy is in the band, not in its test
    assert i30["top_of_search"] is False and [r["coins"] for r in i30["beyond"]] == ["6 to 8", "9 to 12", "13 to 16", "17 to 20", "21 to 30"]   # measured, never applied
    g35 = g30.assign(score=50.0, p=0.7, r_mult=0.2, held=3, fill=1.0, stop=0.8, exit_date=g30["signal_date"] + pd.Timedelta(days=3))
    P35 = {**P30, "risk": {"max_open_positions": 8, "risk_pct": 2.0, "max_position_pct": 30.0}}
    sw35 = CAL.breadth_sweep(g35, P35, 5, in_force=4)
    by35 = {r["min_coins"]: r for r in sw35}
    assert [r["min_coins"] for r in sw35] == list(CAL.BREADTH_SWEEP) and by35[4]["in_force"] and not by35[0]["in_force"] and by35[0]["held_back"] == 0
    assert by35[4]["held_back"] == i30["blocked_setups"] and by35[4]["exempt"] == 1 and by35[4]["setups"]["trades"] + i30["blocked_setups"] == by35[0]["setups"]["trades"]
    assert by35[4]["unseen"]["win_rate"] > by35[0]["unseen"]["win_rate"] and by35[4]["training"]["win_rate"] > by35[0]["training"]["win_rate"]   # the lone days lose: without them the account wins more often
    assert by35[4]["weeks_at_min_52"] <= by35[0]["weeks_at_min_52"] and by35[4]["weeks_at_min"] <= by35[0]["weeks_at_min"]
    assert CAL.account_check(sw35, 4) == {"from_bands": 4, "stands": 4, "passed": True} and CAL.account_check(sw35, None)["stands"] is None
    f35 = [{"min_coins": 0, "unseen": {"win_rate": 0.70, "end_capital": 5000}, "training": {"win_rate": 0.75, "end_capital": 4000}},
           {"min_coins": 4, "unseen": {"win_rate": 0.72, "end_capital": 5100}, "training": {"win_rate": 0.76, "end_capital": 3900}},          # more winners in both periods: stands
           {"min_coins": 6, "unseen": {"win_rate": 0.73, "end_capital": 4900}, "training": {"win_rate": 0.77, "end_capital": 3900}},          # more winners, less money in both periods
           {"min_coins": 9, "unseen": {"win_rate": 0.74, "end_capital": 5200}, "training": {"win_rate": 0.74, "end_capital": 4100}},          # the training years win less often
           {"min_coins": 13, "unseen": {"win_rate": 0.76, "end_capital": 5300}, "training": {"win_rate": 0.75, "end_capital": 4200}}]         # the training years no better than no rule
    c35 = CAL.account_check(f35, 13)
    assert c35["passed"] is False and c35["stands"] == 4 and "4 is the highest" in c35["note"], c35
    assert CAL.account_check(f35, 4)["passed"] and CAL.account_check(f35, 6) == {**CAL.account_check(f35, 6), "passed": False, "stands": 4}
    none35 = CAL.account_check([f35[0], {**f35[1], "training": {"win_rate": 0.75, "end_capital": 3900}}, f35[4]], 13)
    assert none35["stands"] is None and "no number is in force" in none35["note"]
    o35, c0 = CAL.apply_breadth(g30, P30, max_k=0)                                             # the account check can hold the number down: nothing is cut,
    assert c0["min_coins"] is None and c0["bands"] == [] and len(c0["beyond"]) == 7 and (o35["grade"] == "A+").all()     # and the bands are still measured
    assert CAL.apply_breadth(g30, P30, max_k=4)[1]["min_coins"] == 4
    # the top-up what-if: only setups the quiet-day rule alone holds back, never in force, with the account beside it
    rows35 = []
    for k, d in enumerate(pd.bdate_range("2024-01-01", periods=120)):
        base35 = {"signal_date": d, "filled": True, "reason": "target", "strategy": "S35", "tier": "core", "be": 0.55, "atr_pct": 0.12, "r_mult": 0.1, "held": 3, "fill": 1.0, "stop": 0.8,
                  "exit_date": d + pd.Timedelta(days=2), "score": 70.0}
        rows35.append({**base35, "ticker": "QUIET", "grade": "A", "p": 0.72, "held_back": True, "quiet_only": True, "day_coins": 2 if k % 2 else 5,
                       "ret": 0.04 if (k % 2 == 0 and k % 20) else -0.05})                  # lone days lose; with company nine in ten win
        rows35.append({**base35, "ticker": "ZONED", "grade": "A", "p": 0.80, "score": 90.0, "held_back": True, "quiet_only": False, "day_coins": 5, "ret": -0.06})      # held back by a zone: never a top-up
        rows35.append({**base35, "ticker": "PLAIN", "grade": "A", "p": 0.70, "score": 80.0, "held_back": False, "quiet_only": False, "day_coins": 5, "ret": -0.06})     # an ordinary grade-A setup: not this pool
    w35 = CAL.topup_what_if([pd.DataFrame(rows35)], "2024-01-01", 5, G34, 13, P35["risk"])
    r35 = {r["day_coins_from"]: r for r in w35["rows"]}
    assert w35["in_force"] is False and sorted(r35) == [1, 4, 6, 9] and r35[1]["trades"] == 120 and r35[1]["win_rate"] == 0.45 and not r35[1]["passed"]
    assert r35[4]["trades"] == 60 and r35[4]["win_rate"] == 0.9 and r35[4]["passed"] and r35[6]["trades"] == 0 and "from 4 coins" in w35["note"], w35      # only the days with 4+ coins
    assert CAL.topup_passes({"trades": 50, "win_rate": 0.9, "avg_ret": 0.03, "profit_factor": None, "day_win_rate": 0.9}) and not CAL.topup_passes({"trades": 50, "win_rate": 0.9, "avg_ret": 0.03, "profit_factor": 1.1, "day_win_rate": 0.9})
    assert w35["account_without"] == {"trades": 0} and r35[4]["account_with"]["trades"] == 60 and r35[4]["account_with"]["end_capital"] > 1500
    assert CAL.topup_what_if([pd.DataFrame(rows35)], "2024-01-01", 5, G34, None)["rows"] == [] and [r["day_coins_from"] for r in CAL.topup_what_if([pd.DataFrame(rows35)], "2024-01-01", 5, G34, 4)["rows"]] == [1]
    # 36. an idea is judged by the trades the book would let it send (4 Dec 2026). With a quiet-day number in force its
    # setups on quiet days go to the watchlist unless it has a quiet-day record of its own, so they are not new trades:
    # counted as new they would have made nearly every idea a candidate the night the live number reached 13
    days36 = pd.bdate_range("2022-01-03", periods=100, freq="5B")
    tr36 = pd.DataFrame([{"ticker": f"N{i}", "signal_date": d, "filled": True, "ret": 0.02} for d in days36 for i in range(2)])       # 200 trades of the idea
    counts36 = pd.Series({d: (20 if k % 4 == 0 else 2) for k, d in enumerate(days36)})                                           # one day in four is a busy day
    sv36 = pd.DataFrame({"ticker": ["N0"] * 25, "signal_date": list(days36[::4]), "strategy": ["S"] * 25, "tier": ["core"] * 25})  # the book sends N0 on the busy days
    ov_all36, how_all36 = RS23.sendable_overlap(tr36, sv36, {"text": ""})                                                          # no number in force: every trade counts
    assert how_all36["judged_on"] == "all trades" and abs(ov_all36 - 0.125) < 1e-9 and RS23.overlap_text(ov_all36, how_all36).startswith("overlap with the trades the live book sends 12%")
    q36 = {"min_coins": 13, "own_record": False, "_counts": counts36}
    ov36, how36 = RS23.sendable_overlap(tr36, sv36, q36)
    assert how36 == {"min_coins": 13, "judged_on": "busy days", "trades": 50, "all_trades": 200, "overlap_all": 0.125} and abs(ov36 - 0.5) < 1e-9     # half of what it could send is the book's already
    assert "counted on its 50 trades" in RS23.overlap_text(ov36, how36)
    ov_own36, how_own36 = RS23.sendable_overlap(tr36, sv36, {**q36, "own_record": True})
    assert how_own36["judged_on"] == "all trades" and abs(ov_own36 - 0.125) < 1e-9                                                 # a quiet-day record of its own: its quiet-day setups are new setups
    few36 = RS23.sendable_overlap(tr36[tr36["signal_date"].isin(days36[:40])], sv36, q36)                                           # 10 busy days x 2 coins: 20 trades it could send
    assert few36[0] == 1.0 and few36[1]["too_few"] is True and few36[1]["trades"] == 20 and "too few to judge" in RS23.overlap_text(*few36)
    spec36 = tr36.assign(condition=np.where(tr36["ticker"] == "N0", "bull_calm", "bear_calm"))                                      # a specialist: only its own market counts
    ov_sp36, how_sp36 = RS23.sendable_overlap(spec36, sv36, {"text": ""}, ["bull_calm"])
    assert how_sp36["trades"] == 100 and abs(ov_sp36 - 0.25) < 1e-9 and RS23.sendable_overlap(spec36, sv36, {"text": ""}, [])[1]["trades"] == 200
    assert isinstance(q30.get("_counts"), pd.Series) and q30["own_lists"] == ["core"]           # the quiet-day record is the calibration's own test, one coin list at a time
    lose30 = RS23.quiet_report(a30.assign(ret=np.where(np.arange(len(a30)) % 3 == 0, 0.04, -0.03)), {"market_conditions": []}, {"id": "R_Q30", "conditions": ["is_core > 0.5"]},
                               {**P, "breadth": {"min_coins": 4, "exempt": {}}}, sv30)
    assert lose30.get("own_record") is not True
    # a run that updates one alert twice keeps both updates
    wr, od = [], pathlib.Path(tempfile.mkdtemp())
    SC._write(od, wr, "update", "alerts", "a1", {"win_pct": 67}); SC._write(od, wr, "update", "alerts", "a1", {"expiry": {"action": "cancel"}})
    assert len(wr) == 1 and json.loads(pathlib.Path(wr[0]["file_path"]).read_text()) == {"win_pct": 67, "expiry": {"action": "cancel"}}
    # 37. no record waits for a migration again (4 Dec 2026, the owner: "fix this and make sure it never happens again").
    # On 3 Dec the strategy book and the backtest report were left whole until a repack that needed the owner's go, and
    # by 4 Dec they were 160 and 158 KB of the 256 KB one document may hold while only a research run's book check said
    # so. Now every record with a layout goes into parts by itself on the first write over book.SPLIT_AT_KB and stays
    # there, a small one is written whole, and the nightly size check (learn.capacity, a red alarm in the review) reports a
    # record left whole over that size, a main document or a part over book.MAIN_WARN_KB, and a record with a part missing
    from engine import book as BK37
    import engine.learn as LN37
    BK37.STORED_IN_PARTS.clear()
    s37 = pathlib.Path(tempfile.mkdtemp())
    grow37 = {"rev": 1, "strategies": {f"R_G{i:03d}": {"enabled": True, "params": {"k": i}} for i in range(40)}, "custom": {}, "grade_table": {}, "grade_table_wide": {}}
    assert BK37.kb(grow37) < BK37.SPLIT_AT_KB
    w37a = BK37.write_docs(s37 / "a", [("strategy", "params", grow37)])                               # small and never in parts: whole
    assert [x["doc_id"] for x in w37a] == ["params"]
    grow37["custom"] = {f"R_G{i:03d}": {"spec": {"id": f"R_G{i:03d}", "about": "w" * 3000}} for i in range(40)}   # the book grows past the split size
    assert BK37.kb(grow37) > BK37.SPLIT_AT_KB
    w37b = BK37.write_docs(s37 / "b", [("strategy", "params", grow37), ("strategy", "backtest", {"strategies": {f"R_G{i:03d}": {"t": "v" * 3000} for i in range(40)}})])
    ids37 = [x["doc_id"] for x in w37b]
    assert ids37.index("params") > max(i for i, d in enumerate(ids37) if d.startswith("params~")) and any(d.startswith("backtest~") for d in ids37)
    assert all(BK37.kb(json.loads(pathlib.Path(x["file_path"]).read_text())) < BK37.SPLIT_AT_KB for x in w37b)
    db37 = s37 / "db"
    for x in w37b:
        (db37 / x["collection"]).mkdir(parents=True, exist_ok=True)
        shutil.copy(x["file_path"], db37 / x["collection"] / f"{x['doc_id']}.json")
    BK37.STORED_IN_PARTS.clear()
    assert json.dumps(PF.load_state(db37)["params"]) == json.dumps(grow37)                              # reads back exactly
    small37 = {**grow37, "custom": {}}                                                                  # stored in parts, it stays in parts when small
    assert BK37.kb(small37) < BK37.SPLIT_AT_KB and len(BK37.write_docs(s37 / "c", [("strategy", "params", small37)])) > 1
    assert BK37.check(db37)["ok"] and BK37.check(db37)["problems"] == [] and not [w_ for w_ in LN37.capacity(db37)["warnings"] if "Records in parts" in w_]
    whole37 = s37 / "whole"                                                                             # a record someone wrote whole over the split size
    (whole37 / "strategy").mkdir(parents=True)
    (whole37 / "strategy" / "params.json").write_text(json.dumps({"id": "params", **grow37}))
    BK37.STORED_IN_PARTS.clear()
    cw37 = [w_ for w_ in LN37.capacity(whole37)["warnings"] if w_.startswith("Records in parts")]
    assert len(cw37) == 1 and "in one document" in cw37[0] and "repack" in cw37[0]
    torn37 = s37 / "torn"                                                                               # a part missing from the export
    shutil.copytree(db37, torn37)
    next(f for f in (torn37 / "strategy").glob("params~*.json")).unlink()
    BK37.STORED_IN_PARTS.clear()
    assert any("not in the export" in w_ for w_ in LN37.capacity(torn37)["warnings"])
    fat37 = s37 / "fat"                                                                                 # a main document past its size
    shutil.copytree(db37, fat37)
    mf37 = json.loads((fat37 / "strategy" / "params.json").read_text()); mf37["notes"] = "n" * (BK37.MAIN_WARN_KB * 1024)
    (fat37 / "strategy" / "params.json").write_text(json.dumps(mf37))
    BK37.STORED_IN_PARTS.clear()
    assert any("the main document is" in w_ for w_ in LN37.capacity(fat37)["warnings"])
    BK37.STORED_IN_PARTS.clear()
    # 38. a candidate joins the book only if the account is better for it and its tickets can be traded (4 Dec 2026, the
    # owner: "use the data ... to determine what's the best decision to drive the most optimal results"). Promotion had
    # no account check: the hunt lead promoted on 4 Dec cost the account 0.7 points of win rate in training and changed
    # nothing on unseen data, and five standing-order designs whose bids filled 5 to 8% of the time passed every test,
    # because the backtest and the replay see filled trades only while each unfilled ticket holds cash on Coinbase
    import engine.research as RS38
    rp = lambda tw, tc, uw, uc: {"training_only": {"win_rate": tw, "end_capital": tc}, "unseen_only": {"win_rate": uw, "end_capital": uc}}
    base38 = rp(0.7787, 8640, 0.7078, 9826)                                                       # the live book without the hunt lead
    assert RS38.account_verdict(base38, rp(0.7714, 8144, 0.7078, 9806))[0] is False               # the hunt lead: -0.7 points in training
    assert "training years" in RS38.account_verdict(base38, rp(0.7714, 8144, 0.7078, 9806))[1]
    base38b = rp(0.7721, 8017, 0.7059, 9540)                                                      # without the parabolic-runner bid
    assert RS38.account_verdict(base38b, rp(0.7714, 8144, 0.7078, 9806))[0] is True               # -0.07 and +0.19 points, more money in both: kept
    base38c = rp(0.7714, 8144, 0.7078, 9806)                                                      # the book as it stands
    assert RS38.account_verdict(base38c, rp(0.7714, 8138, 0.7065, 9747))[0] is False              # upper-band cascade bid: no better anywhere
    assert RS38.account_verdict(base38c, rp(0.7571, 8490, 0.6963, 8784))[0] is False              # danger-zone cascade bid: loses win rate
    assert RS38.account_verdict(base38c, rp(0.7800, 8000, 0.7120, 9500))[0] is True               # higher win rate in both periods: win rate first
    assert RS38.account_verdict(base38c, {})[0] is False and RS38.account_verdict({}, base38c)[0] is False
    assert 0 < RS38.MIN_FILL_RATE <= 0.25                                                          # the live book's lowest A+ fill rate was about 30% on 4 Dec
    P38 = S.load_params(None)
    w38 = pathlib.Path(tempfile.mkdtemp())
    make(w38 / "data")
    ind38 = I.compute(D.load_daily(w38 / "data")[0], None, min_dv=P38["universe"]["min_dv"])
    b38 = I.base_masks(ind38)
    spec38 = {"id": "R_T38", "label": "t", "universe": "all", "conditions": ["rsi2 < 20"], "entry": {"kind": "limit_next", "price": "close - {k}*atr10"},
              "stop": {"atr": 1.5}, "target": {"atr": 1}, "exit": "none", "max_hold": 4, "valid_days": 3, "params": {"k": 0.3}, "grid": {}}
    cells38 = {c: {"grade": "A+"} for c in ("bull_calm", "bull_stress", "bear_calm", "bear_stress")}
    near38 = RS38.fill_report(spec38, {"k": 0.3}, [], cells38, {}, ind38, P38, b38)
    deep38 = RS38.fill_report(spec38, {"k": 6.0}, [], cells38, {}, ind38, P38, b38)               # a bid six ATR under the close: a standing order
    assert near38["signals"] > 50 and abs(near38["signals"] - deep38["signals"]) < 0.01 * near38["signals"] and near38["fill_rate"] >= RS38.MIN_FILL_RATE > deep38["fill_rate"], (near38, deep38)
    assert RS38.fill_report(spec38, {"k": 0.3}, [], {}, {}, ind38, P38, b38)["fill_rate"] is None  # no A+ cell: nothing it would send
    # 39. an order an earlier scan sent for the same window holds its slot and its cash (5 Dec 2026). The daily-close scan
    # of 5 Dec funded six new tickets on top of the six funded pre-close orders still resting (fourteen orders for eight
    # slots), because funds() counts filled trades only; and it listed six A+ tickets sent with no free slot as orders
    # that "should have filled". Only a ticket funded when sent, or marked placed, is the owner's order.
    w39 = pathlib.Path(tempfile.mkdtemp())
    make(w39 / "data")
    wl39 = D.load_daily(w39 / "data")[0]
    vf39 = wl39["close"].index[-1] + pd.Timedelta(days=1)
    now39 = vf39 + pd.Timedelta(minutes=12)
    st39 = w39 / "state"
    for c_ in ("strategy", "alerts", "trades"):
        (st39 / c_).mkdir(parents=True)
    last39 = lambda tk: float(wl39["close"][tk].iloc[-1])
    real_find39 = SC.find_entries
    new39 = [f"C{i:02d}" for i in range(6)]
    SC.find_entries = lambda ind, P, uni, cond, paused: ([entry(tk, 90 - i, price=0.6 * last39(tk)) for i, tk in enumerate(new39)], [])
    iso39 = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")

    def ticket39(tk, funded=True, status="new", until=None, limit=None):
        return {"id": f"{vf39.strftime('%Y%m%d')}-{tk}-PRE", "type": "entry", "ticker": tk, "strategy": "PRE", "status": status, "funded": funded,
                "also_qualified": not funded, "preclose": True, "entry": limit or 0.6 * last39(tk), "stop": 0.3 * last39(tk), "target": 3 * last39(tk),
                "qty": 1.0, "total_cost": 100.0, "entry_kind": "limit_next", "valid_from": iso39(vf39), "valid_until": iso39(until or vf39 + pd.Timedelta(days=1))}
    for tk in ("C20", "C21"):                                                      # two positions already open
        (st39 / "trades" / f"t{tk}.json").write_text(json.dumps({"id": f"t{tk}", "ticker": tk, "status": "open", "entry_price": last39(tk), "qty": 100.0 / last39(tk),   # $100 each, whatever the day's prices
                                                                  "stop": 0.5 * last39(tk), "target": 3 * last39(tk), "hold_max_days": 6, "dyn_exit": "none",
                                                                  "entry_at": iso39(vf39 - pd.Timedelta(days=1)), "strategy": "PRE"}))
    resting39 = [f"C{i:02d}" for i in range(10, 16)]
    for tk in resting39:                                                           # six funded pre-close orders, still resting
        (st39 / "alerts" / f"{tk}.json").write_text(json.dumps(ticket39(tk)))
    (st39 / "alerts" / "old.json").write_text(json.dumps({**ticket39("C16", until=vf39), "id": "old"}))          # yesterday's window: holds nothing
    (st39 / "alerts" / "C17.json").write_text(json.dumps(ticket39("C17", funded=False, limit=2.0 * last39("C17"))))  # extras that traded through
    (st39 / "alerts" / "C18.json").write_text(json.dumps(ticket39("C18", funded=False, limit=2.0 * last39("C18"))))
    (st39 / "alerts" / "C19.json").write_text(json.dumps({**ticket39("C19", funded=False, limit=2.0 * last39("C19"), until=vf39),   # an extra whose window
                                                          "id": "C19-old", "valid_from": iso39(vf39 - pd.Timedelta(days=1))}))       # ended at the close: not counted (7 Dec)
    try:
        SC.run("close", w39 / "data", st39, w39 / "o1", now39)
        j39 = json.loads((w39 / "o1" / "scan.json").read_text())
        assert len(j39["entries"]) == 6 and not any(e["funded"] for e in j39["entries"]), [e["funded"] for e in j39["entries"]]
        assert j39["scan"]["funds"]["held_orders"]["count"] == 6 and j39["scan"]["funds"]["held_orders"]["cost"] == 600.0
        assert any("still rest in this window" in n_ for n_ in j39["scan"]["notes"])
        dg39 = j39["scan"]["digest"]
        assert j39["scan"]["counts"]["fills_likely"] == 0 and "likely filled" not in j39["scan"]["headline"]
        your39 = dg39.split("YOUR OTHER ORDERS", 1)[1].split("\n\n", 1)[0] if "YOUR OTHER ORDERS" in dg39 else ""
        assert "C17" not in your39 and "C18" not in your39 and "C10" in your39, your39
        assert "EXTRA A+ TICKETS, NOT YOUR ORDERS: 2 tickets" in dg39 and "C17, C18" in dg39, dg39
        # three of the resting orders skipped by the owner: their slots come back, in rank order
        for tk in resting39[:3]:
            (st39 / "alerts" / f"{tk}.json").write_text(json.dumps({**ticket39(tk), "status": "skipped"}))
        # an extra the owner did place is the owner's order: its fill is reported
        (st39 / "alerts" / "C17.json").write_text(json.dumps(ticket39("C17", funded=False, status="placed", limit=2.0 * last39("C17"))))
        SC.run("close", w39 / "data", st39, w39 / "o2", now39)
        j39 = json.loads((w39 / "o2" / "scan.json").read_text())
        assert [e["ticker"] for e in j39["entries"] if e["funded"]] == new39[:2], [(e["ticker"], e["funded"]) for e in j39["entries"]]   # 8 - 2 open - 3 resting - C17 placed
        assert j39["scan"]["funds"]["held_orders"]["count"] == 4 and j39["scan"]["counts"]["fills_likely"] == 1
        assert "EXTRA A+ TICKETS, NOT YOUR ORDERS: 1 ticket" in j39["scan"]["digest"]
    finally:
        SC.find_entries = real_find39
    # 40. the quiet-day search covers 13 to 16 coins too (5 Dec 2026): the account at 17 beat 13 in both periods with more
    # money at the end in both, the test set on 4 Dec for widening the search one band at a time
    import engine.calibrate as CAL40
    assert CAL40.BREADTH_BANDS[-1] == (13, 17) and CAL40.BREADTH_BEYOND == ((17, 21), (21, 31)) and 17 in CAL40.BREADTH_SWEEP and 21 in CAL40.BREADTH_SWEEP
    rng40 = np.random.default_rng(40)
    rows40 = []
    for k, d in enumerate(pd.bdate_range("2021-01-04", periods=600, freq="2B")):
        n_, p_ = ((2, 0.45), (5, 0.45), (7, 0.45), (10, 0.45), (14, 0.45), (24, 0.85))[k % 6]   # every band to 16 coins loses; broad days win
        rows40 += [{"signal_date": d, "ticker": f"C{i}", "strategy": "S40", "tier": "core", "grade": "A+", "filled": True, "reason": "target",
                    "ret": (0.03 if rng40.random() < p_ else -0.06)} for i in range(n_)]
    g40 = pd.DataFrame(rows40)
    o40, i40 = CAL40.apply_breadth(g40, {"split": "2023-01-01", "grading": S.DEFAULT_PARAMS["grading"]})
    assert i40["min_coins"] == 17 and i40["top_of_search"] and len(i40["bands"]) == 5 and all(b_["quiet"] for b_ in i40["bands"]), [b_["coins"] for b_ in i40["bands"]]
    assert [r["coins"] for r in i40["beyond"]] == ["17 to 20", "21 to 30"]
    nd40 = g40["signal_date"].map(CAL40.day_coins(g40))
    assert (o40.loc[nd40 < 17, "grade"] == "A").all() and (o40.loc[nd40 >= 17, "grade"] == "A+").all()
    sw40 = [{"min_coins": 0, "unseen": {"win_rate": 0.640, "end_capital": 5479}, "training": {"win_rate": 0.735, "end_capital": 8970}},
            {"min_coins": 13, "unseen": {"win_rate": 0.709, "end_capital": 9797}, "training": {"win_rate": 0.779, "end_capital": 8640}},
            {"min_coins": 17, "unseen": {"win_rate": 0.716, "end_capital": 9897}, "training": {"win_rate": 0.794, "end_capital": 10463}}]   # the live figures of 5 Dec
    assert CAL40.account_check(sw40, 17) == {"from_bands": 17, "stands": 17, "passed": True}
    sw40b = sw40[:2] + [{**sw40[2], "training": {"win_rate": 0.730, "end_capital": 10463}}]          # 17 no better than no rule in training
    c40 = CAL40.account_check(sw40b, 17)
    assert c40["passed"] is False and c40["stands"] == 13 and "13 is the highest" in c40["note"], c40
    # 41. a ticket that ends as the new window begins does not block the coin's next pre-close ticket, unless the owner
    # placed it (6 Dec 2026): the pre-close scan of 5 Dec sent 2 setups instead of 31, because the coins' 4 Dec tickets
    # were still open until the close; the other 29 came after the close.
    w41 = pathlib.Path(tempfile.mkdtemp())
    make(w41 / "data")
    now41 = pd.Timestamp.now(tz="UTC").tz_localize(None).normalize() + pd.Timedelta(hours=23, minutes=8)   # UTC: this machine runs on Pacific time
    mj41 = json.loads((w41 / "data" / "meta.json").read_text())
    mj41["generated_utc"] = (now41 - pd.Timedelta(minutes=6)).tz_localize("UTC").isoformat()
    (w41 / "data" / "meta.json").write_text(json.dumps(mj41))
    wf41 = D.load_daily(w41 / "data", drop_partial=False)[0]
    vf41 = wf41["close"].index[-1] + pd.Timedelta(days=1)
    st41 = w41 / "state"
    for c_ in ("strategy", "alerts"):
        (st41 / c_).mkdir(parents=True)
    l41 = lambda tk: float(wf41["close"][tk].iloc[-1])
    i41 = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    def old41(tk, status="new", funded=True, until=vf41):
        return {"id": f"old-{tk}", "type": "entry", "ticker": tk, "strategy": "OLD", "status": status, "funded": funded, "also_qualified": not funded,
                "entry": 0.5 * l41(tk), "stop": 0.25 * l41(tk), "target": 3 * l41(tk), "qty": 1.0, "total_cost": 50.0, "entry_kind": "limit_next",
                "valid_from": i41(vf41 - pd.Timedelta(days=1)), "valid_until": i41(until)}
    for a_ in (old41("C00"), old41("C01", status="placed"), old41("C02", funded=False), old41("C03", until=vf41 + pd.Timedelta(days=1))):
        (st41 / "alerts" / f"{a_['id']}.json").write_text(json.dumps(a_))
    real_find41 = SC.find_entries
    SC.find_entries = lambda ind, P, uni, cond, paused: ([entry(f"C0{i}", 90 - i, price=0.6 * l41(f"C0{i}")) for i in range(5)], [])
    try:
        SC.run("check", w41 / "data", st41, w41 / "o", now41)                    # the 23:00 UTC check run is the pre-close scan
        j41 = json.loads((w41 / "o" / "scan.json").read_text())
        assert j41["scan"]["mode"] == "preclose", j41["scan"]["mode"]
        assert sorted(e["ticker"] for e in j41["entries"]) == ["C00", "C02", "C04"], [e["ticker"] for e in j41["entries"]]
        assert j41["scan"]["funds"]["held_orders"]["count"] == 1                 # C03 still rests into the new window; C00 and C01 end at the close
    finally:
        SC.find_entries = real_find41
    # 42. part documents are sent from files whose names hold only letters, digits, '.', '_' and '-' (7 Dec 2026: the
    # platform refused the night's recalibration write as coming from files with "an unusually spelled path"; the part
    # files were named after their ids, which carry '~'). The ids in writes.json are unchanged.
    import re
    import engine.book as BK42
    s42 = pathlib.Path(tempfile.mkdtemp())
    big42 = {"strategies": {f"R_{i:04d}": {"label": "x" * 400, "grid": list(range(60))} for i in range(400)}, "grading": {"a": 1}}
    w42 = BK42.write_docs(s42 / "o", [("strategy", "params", big42)])
    assert len(w42) > 1 and any("~" in x["doc_id"] for x in w42) and w42[-1]["doc_id"] == "params"
    assert all(re.fullmatch(r"[A-Za-z0-9._-]+\.json", pathlib.Path(x["file_path"]).name) for x in w42), [pathlib.Path(x["file_path"]).name for x in w42]
    assert len({x["file_path"] for x in w42}) == len(w42)                                   # one file per document
    db42 = s42 / "db"
    for x in w42:                                                                            # sent as the task sends them: by doc_id, from file_path
        (db42 / x["collection"]).mkdir(parents=True, exist_ok=True)
        shutil.copy(x["file_path"], db42 / x["collection"] / f"{x['doc_id']}.json")
    BK42.STORED_IN_PARTS.clear()
    assert json.dumps(PF.load_state(db42)["params"]) == json.dumps(big42)
    BK42.STORED_IN_PARTS.clear()
    # 43. a tie in the account replay does not earn a place, and the two promotions of 7 Dec are retired with the engine
    # (8 Dec 2026): R_OWN1207B_BTC_SLIDE_NO_RELIEF joined on an identical replay; R_OWN1208_EIGHT_CLOSE_SLIDE_DANGER_ZONE on an
    # unseen record read before its length was chosen
    import engine.research as RS43
    rp43 = lambda w1, c1, w2, c2: {"training_only": {"win_rate": w1, "end_capital": c1}, "unseen_only": {"win_rate": w2, "end_capital": c2}}
    b43 = rp43(0.7937, 10463, 0.7178, 10611)
    ok43, why43 = RS43.account_verdict(b43, rp43(0.7937, 10463, 0.7178, 10611))
    assert ok43 is False and "same with and without it" in why43, why43
    assert RS43.account_verdict(b43, rp43(0.7937, 10463, 0.7178, 10720))[0] is True                 # 1%+ more money in one period, no less in the other (9 Dec: was 0.1%)
    assert RS43.account_verdict(b43, rp43(0.7937, 10463, 0.7178, 10612))[0] is False                # $1 is not more money
    ok43b, why43b = RS43.account_verdict(rp43(0.8091, 10808, 0.7188, 11240), rp43(0.8091, 10808, 0.7188, 11268))   # 9 Dec: R_OWN1208B_FEAR_PERSISTS_WASHED_CORE's
    assert ok43b is False and "barely better" in why43b, why43b                                       # +0.25% on unseen data alone is a near-tie
    assert RS43.account_verdict(rp43(0.8081, 10517, 0.7181, 10982), rp43(0.8091, 10808, 0.7188, 11240))[0] is True   # the 8 Dec tuned weekend dip still passes
    assert RS43.account_verdict(b43, rp43(0.7955, 11413, 0.7190, 11035))[0] is True                 # 7 Dec's eight-close design passed on money
    shipped43 = json.loads((ROOT / "engine" / "params.json").read_text())["retired"]
    assert {"R_OWN1208_EIGHT_CLOSE_SLIDE_DANGER_ZONE", "R_OWN1207B_BTC_SLIDE_NO_RELIEF"} <= set(shipped43)
    from engine import strategies as S43
    P43 = S43.load_params({"custom": {"R_OWN1207B_BTC_SLIDE_NO_RELIEF": {"spec": {"id": "R_OWN1207B_BTC_SLIDE_NO_RELIEF"}}},   # the live book of 8 Dec:
                           "strategies": {"R_OWN1207B_BTC_SLIDE_NO_RELIEF": {"enabled": True}}})                                 # no retired list of its own
    assert "R_OWN1207B_BTC_SLIDE_NO_RELIEF" in P43["retired"] and "R_OWN1207B_BTC_SLIDE_NO_RELIEF" not in S43.all_specs(P43)          # stops at the next scan
    assert S43.build("R_OWN1207B_BTC_SLIDE_NO_RELIEF", {}, P43) is None

    # 44. a retired strategy still in the stored book is never counted as able to alert (9 Dec 2026: the 8 Dec review's
    # cover list named R_OWN1208_EIGHT_CLOSE_SLIDE_DANGER_ZONE among three strategies able to alert where two could, and the
    # close scan's zone note listed it as exempt), and the four promotions of 8 Dec judged by plan rule 23 are retired
    shipped44 = json.loads((ROOT / "engine" / "params.json").read_text())["retired"]
    gone44 = {"R_OWN1208B_FEAR_SEVEN_CLOSES_WASHED_CORE", "R_OWN1208B_FEAR_PERSISTS_WASHED_CORE",
              "R_OWN1208B_WIDE_EIGHT_CLOSE_SLIDE", "R_HUNT1208_WIDE_2WK_DROP_BEATS_BTC_FEAR"}
    assert gone44 <= set(shipped44) and all("plan rule 23" in shipped44[k] for k in gone44)
    assert "R_TUNED_HUNT_WEEKEND_DIP_ABOVE_20D__OPH5" not in shipped44                       # held on a holdout no choice saw (85% of 39): kept
    cell44 = {"bear_stress": {"grade": "A+", "p": 0.9}}
    P44 = S43.load_params({"strategies": {"R_OWN1208B_FEAR_SEVEN_CLOSES_WASHED_CORE": {"enabled": True}, "R_FLUSH_WITH_MARKET": {"enabled": True},
                                          "R_RUNNER_WEEK_CRASH_ABOVE_LOWS": {"enabled": True, "market_conditions": ["bear_stress"]}},
                           "grade_table": {"R_OWN1208B_FEAR_SEVEN_CLOSES_WASHED_CORE": cell44, "R_FLUSH_WITH_MARKET": cell44, "R_RUNNER_WEEK_CRASH_ABOVE_LOWS": cell44},
                           "zones": {"blocked": ["slide"], "exempt": {"slide": {"R_OWN1208B_FEAR_SEVEN_CLOSES_WASHED_CORE|core": {}, "R_RUNNER_WEEK_CRASH_ABOVE_LOWS|core": {}}}}})
    cov44 = I.alert_cover(P44, "bear_stress", "slide")
    assert set(cov44["can_alert"]) == {"R_RUNNER_WEEK_CRASH_ABOVE_LOWS"}, cov44["can_alert"]
    assert set(cov44["benched_by_zone"]) == {"R_FLUSH_WITH_MARKET"}, cov44["benched_by_zone"]
    assert "R_OWN1208B_FEAR_SEVEN_CLOSES_WASHED_CORE" not in cov44["aplus_conditions_by_strategy"]
    assert S43.live_exemptions(P44, "slide") == ["R_RUNNER_WEEK_CRASH_ABOVE_LOWS|core"]
    assert S43.retired_ids(P44) >= gone44 and S43.retired_ids(None) == set()
    src44 = (ROOT / "engine" / "scan.py").read_text()
    assert "sid not in gone" in src44 and src44.count("S.live_exemptions(P,") >= 2           # the active list and both zone notes read through it

    # 45. every danger zone through the account, as served and flipped (roadmap 25, 9 Dec 2026): a report the nightly
    # figures carry, never a decision. The serve rules run in the calibration's order: zones (exemptions kept), the
    # payoff and calm-coin rules, then the quiet-day number in force with its exemptions, coins counted after the zones
    import engine.calibrate as CA45
    T45 = pd.Timestamp
    rows45 = [("2023-03-01", "A", "X1", 0.12), ("2023-03-01", "EX", "X2", 0.12), ("2023-03-02", "A", "X3", 0.12),
              ("2025-03-01", "A", "X4", 0.12), ("2025-03-01", "A", "X5", 0.12), ("2025-03-01", "EX", "X6", 0.12),
              ("2025-03-02", "A", "X7", 0.12), ("2025-03-02", "A", "X8", 0.03)]                     # X8: a calm coin, never A+
    g45 = pd.DataFrame([{"signal_date": T45(d), "strategy": s, "ticker": t, "atr_pct": a, "tier": "core", "grade": "A+", "condition": "bear_stress",
                         "filled": True, "ret": 0.05, "score": 1.0, "p": 0.8} for d, s, t, a in rows45])
    ind45 = {"market": pd.DataFrame({"btc_dist200": [-0.2, 0.1, -0.2, 0.1]}, index=pd.to_datetime(["2023-03-01", "2023-03-02", "2025-03-01", "2025-03-02"]))}
    P45 = {"grading": {"min_atr_pct": 0.08}, "risk": {"max_open_positions": 8, "risk_pct": 2.0, "max_position_pct": 30.0}, "split": "2024-01-01"}
    z45 = {"blocked": ["slide"], "exempt": {"slide": {"EX|core": {}}}}
    tab45 = {"A": {"bear_stress": {"grade": "A+"}}, "EX": {"bear_stress": {"grade": "A+"}}}
    real_port45 = CA45.bt.portfolio
    CA45.bt.portfolio = lambda x, *a, **k: {"trades": int(len(x)), "win_rate": 1.0 if len(x) else None, "end_capital": 1500.0 + 100 * len(x), "cagr": 0.0, "max_dd": 0.0}
    try:
        n45 = lambda a: (a["training"]["trades"], a["unseen"]["trades"])
        zw45 = {r["zone"]: r for r in CA45.zone_what_if(g45, ind45, P45, z45, tab45, {}, {"min_coins": None})}
        assert set(zw45) == {"slide", "bull"}                                          # zones with no A+ setups are left out
        assert n45(zw45["slide"]["as_served"]) == (2, 2) and n45(zw45["slide"]["opened"]) == (3, 4)     # the exempt strategy kept, the calm coin never counted
        assert n45(zw45["bull"]["closed"]) == (1, 1) and "opened" not in zw45["bull"] and zw45["slide"]["exempt"] == 1
        so45 = zw45["slide"]["zone_setups_open"]
        assert (so45["training"]["trades"], so45["training"]["days"], so45["unseen"]["trades"]) == (2, 1, 3)
        assert (zw45["slide"]["zone_setups_served"]["training"]["trades"], zw45["slide"]["zone_setups_served"]["unseen"]["trades"]) == (1, 1)
        q45 = {r["zone"]: r for r in CA45.zone_what_if(g45, ind45, P45, z45, tab45, {}, {"min_coins": 2, "exempt": {"EX|core": {}}})}
        assert n45(q45["slide"]["as_served"]) == (1, 1) and n45(q45["slide"]["opened"]) == (2, 3)     # opening the zone turns quiet days busy
        fig45 = CA45.figures_doc({"grading": {"zone_what_if": list(zw45.values())}}, {})[2]
        line45 = [l for l in fig45["insights"] if l.startswith("Danger zones through the account")]
        assert line45 and "opened to every strategy" in line45[0] and "closed to all" in line45[0] and fig45["figures"]["zone_what_if"]
        fail45 = CA45.figures_doc({"grading": {"zone_what_if": [{"error": "ValueError: x"}]}}, {})[2]
        assert any("the report failed tonight" in l for l in fail45["insights"])
    finally:
        CA45.bt.portfolio = real_port45
    src45 = (ROOT / "engine" / "calibrate.py").read_text()
    assert 'grading["zone_what_if"] = zone_what_if(g0, ind, P, zones, table, table_w, breadth)' in src45 and "as_served_matches" in src45

    # 46. no task may ever retype a database document (9 Dec 2026): the platform has begun replacing Artifact and
    # ArtifactData with tools that pass every document through the conversation (a db_list of the strategy book came
    # back as about 1 MB of inline text, saved nowhere). Every task prompt opens with the safe-mode guard, and the old
    # fallback ("what db_list / db_query / db_get return you save yourself as ...") is gone for good.
    gen46 = ROOT / "ops" / "generated"
    for name46 in ("scan.md", "learning.md", "weekly.md", "research.md", "maintain.md", "monthly.md"):
        t46 = (gen46 / name46).read_text()
        assert "SAFE MODE" in t46 and "never copy text out of a tool result" in t46, name46
        assert "save yourself as" not in t46 and "takes the document's JSON inline" not in t46, name46
        assert t46.index("SAFE MODE") < t46.index("1. Setup"), name46                 # the guard comes before any step
        assert "-safemode" in t46 and "PushNotification" in t46, name46

    # 47. (10 Dec 2026) the states screen shows the training years only, and promotion refuses a candidate that brings a
    # retired strategy's signal back under a new id (R_OWN1209B_SENTIMENT_PINNED_WASHED_CORE passed the check twice).
    import engine.research as RS47
    import pandas as pd47
    xa47 = pd47.DataFrame({"ret": [0.05, -0.02, 0.03], "signal_date": pd47.to_datetime(["2024-01-01", "2024-01-02", "2024-01-02"])})
    row47 = RS47.states_row("s", "x > 1", xa47, xa47.groupby("signal_date")["ret"].mean())
    assert not any(k.startswith("oos") or "unseen" in k for k in row47), row47
    assert "unseen data is hidden" in RS47.STATES_HOW_TO_READ
    st47 = RS47.states_standouts([{**row47, "train_win": 0.7, "train_avg": 0.01, "train_day_win": 0.6, "train_days": 20},
                                  {**row47, "state": "few days", "train_win": 0.9, "train_avg": 0.02, "train_day_win": 0.9, "train_days": 3}])
    assert [r["train_days"] for r in st47] == [20]                                   # a state on a few days is not a standout
    src47 = (ROOT / "engine" / "research.py").read_text()
    body47 = src47[src47.index("def cmd_states("):src47.index("BOOK_MAX_KB = ")]
    assert "oos_win" not in body47 and '"oos"' not in body47 and "unseen_hidden" in body47
    ret47 = {"OLD": {(f"C{i}", i) for i in range(30)}, "TINY": {("Z", 1)}}
    assert RS47.revives_retired({(f"C{i}", i) for i in range(40)}, ret47) == ("OLD", 1.0)      # a superset of a retired signal
    assert RS47.revives_retired({(f"C{i}", i) for i in range(20)}, ret47) is None              # two thirds of it is not
    assert RS47.revives_retired({("Z", 1)}, ret47) is None                                     # too few signals to judge
    assert "rev = revives_retired(" in src47 and src47.index("rev = revives_retired(") < src47.index("acct_trial = rep_bt")
    assert 'trial["confluence_groups"] = dict(P_bt.get("confluence_groups") or {})' in src47
    import json as json47
    ret_ids47 = json47.loads((ROOT / "engine" / "params.json").read_text())["retired"]
    assert "R_OWN1209B_SENTIMENT_PINNED_WASHED_CORE" in ret_ids47
    print("regression tests passed")


if __name__ == "__main__":
    main()
