"""Weekly maintenance and the monthly report: what keeps the desk healthy with no end date.

  python -m engine.maintain run --data D --state S --out O

Every week: measure how big the records have grown, pack old rejected research into monthly archive documents, and say
whether the lessons are due for consolidation into principles. In the first week of a month it also writes the report
for the month that just ended: real trades, the paper record of every alert, win odds promised against delivered,
research output, the strategy book and Bitcoin as the yardstick. The reports are the desk's long-term scoreboard.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil

import pandas as pd

from . import calibrate as C
from . import data as D
from . import indicators as I
from . import learn as L
from . import portfolio as PF
from . import research as R
from . import strategies as S

CONSOLIDATE_AT = 25       # lessons waiting since the last consolidation


def _rec(rows: list, pnl_key: str | None = None) -> dict:
    n = len(rows)
    if not n:
        return {"n": 0}
    wins = sum(1 for r in rows if (float(r.get(pnl_key) or 0) > 0 if pnl_key else r.get("win")))
    out = {"n": n, "wins": wins, "win_rate": round(wins / n, 3)}
    if pnl_key:
        out["pnl"] = round(sum(float(r.get(pnl_key) or 0) for r in rows), 2)
        out["avg_pct"] = round(sum(float(r.get("pnl_pct") or 0) for r in rows) / n, 2)
    else:
        out["avg_ret"] = round(sum(float(r.get("ret") or 0) for r in rows) / n, 4)
    return out


def _by(rows: list, key: str, pnl_key: str | None = None) -> dict:
    g = {}
    for r in rows:
        g.setdefault(str(r.get(key) or "Manual"), []).append(r)
    return {k: _rec(v, pnl_key) for k, v in sorted(g.items())}


def _odds(rows: list) -> dict | None:
    """Win odds the alerts promised against what they delivered: the honest test of the whole grading system."""
    r = [x for x in rows if x.get("win_pct") is not None]
    if not r:
        return None
    return {"n": len(r), "promised": round(sum(float(x["win_pct"]) for x in r) / len(r) / 100, 3), "delivered": round(sum(1 for x in r if x.get("win")) / len(r), 3)}


def month_report(st: dict, P: dict, month: str, btc: pd.Series | None = None) -> dict:
    """month = "YYYY-MM" (UTC). Everything the desk did and earned in it, next to the record since the start."""
    inm = lambda d: str(d or "")[:7] == month
    closed = [t for t in st["trades"].values() if t.get("status") == "closed" and t.get("exit_at")]
    paper = [r for r in ((st["learning"].get("stats") or {}).get("alerts") or {}).values() if r.get("state") == "closed" and r.get("featured", True)]
    ideas = list(st["research"].values())
    tested = [r for r in ideas if inm(r.get("tested_at"))]
    verdicts = {}
    for r in tested:
        verdicts[r.get("verdict") or "unknown"] = verdicts.get(r.get("verdict") or "unknown", 0) + 1
    promoted = sorted(k for k, v in (P.get("custom") or {}).items() if inm((v or {}).get("promoted_at")))
    table = P.get("grade_table") or {}
    cover = {I.CONDITION_LABEL.get(c, c): sum(1 for s_, t in table.items() if (t.get(c) or {}).get("grade") == "A+" and (P["strategies"].get(s_) or {}).get("enabled")) for c in I.CONDITIONS}
    reg = (st["learning"].get("lessons") or {}).get("items") or []
    pr = st["learning"].get("principles") or {}
    served = [a for a in st["alerts"].values() if a.get("type") == "entry" and a.get("grade", "A+") == "A+" and not a.get("topup") and inm(a.get("signal_date") or a.get("created_at"))]
    f = PF.funds(st)
    rep = {"month": month,
           "live": {"month": _rec([t for t in closed if inm(t["exit_at"])], "pnl"), "all_time": _rec(closed, "pnl"),
                    "by_strategy_month": _by([t for t in closed if inm(t["exit_at"])], "strategy", "pnl"), "by_strategy_all_time": _by(closed, "strategy", "pnl"),
                    "fees_month": round(sum(float(t.get("fee_in") or 0) + float(t.get("fee_out") or 0) for t in closed if inm(t["exit_at"])), 2),
                    "capital": round(float(f.get("capital") or 0), 2), "equity": round(float(f.get("equity") or f.get("capital") or 0), 2), "open_positions": int(f.get("open_count") or 0)},
           "paper": {"month": _rec([r for r in paper if inm(r.get("exit_date"))]), "all_time": _rec(paper),
                     "by_strategy_month": _by([r for r in paper if inm(r.get("exit_date"))], "strategy"), "by_condition_all_time": _by(paper, "condition"),
                     "odds_month": _odds([r for r in paper if inm(r.get("exit_date"))]), "odds_all_time": _odds(paper)},
           "alerts": {"aplus_served_month": len(served), "days_with_alerts": len({str(a.get("signal_date"))[:10] for a in served})},
           "research": {"tested_month": len(tested), "by_verdict_month": verdicts, "own_designs_month": sum(1 for r in tested if r.get("own_design") or "own design" in str(((r.get("spec") or {}).get("source") or {}).get("title") or "").lower()),
                        "promoted_month": promoted, "tested_all_time": len(ideas)},
           "book": {"live_strategies": sum(1 for v in P["strategies"].values() if v.get("enabled")), "aplus_strategies_by_condition": cover, "retired": len(P.get("retired") or {})},
           "lessons": {"added_month": sum(1 for i in reg if inm(i.get("date"))), "total": len(reg), "principles": len(pr.get("items") or []), "consolidated_through": int(pr.get("consolidated_through") or 0)}}
    if btc is not None and len(btc.dropna()):
        b = btc.dropna()
        m = b[[str(d)[:7] == month for d in b.index]]
        prev = b[[str(d)[:7] < month for d in b.index]]
        if len(m) and len(prev):
            rep["bitcoin"] = {"month_pct": round(float(m.iloc[-1] / prev.iloc[-1] - 1) * 100, 1), "close": round(float(m.iloc[-1]), 2)}
    return rep


def _pct(x) -> str:
    return "n/a" if x is None else f"{100 * float(x):.0f}%"


def report_lines(rep: dict) -> list:
    """The report as plain sentences (journal, email and project doc all use these)."""
    lv, pp, rs, bk, ls = rep["live"], rep["paper"], rep["research"], rep["book"], rep["lessons"]
    lm, la, pm, pa = lv["month"], lv["all_time"], pp["month"], pp["all_time"]
    out = [f"Real trades closed in {rep['month']}: " + (f"{lm['wins']} of {lm['n']} won ({_pct(lm['win_rate'])}), net ${lm['pnl']:+,.2f}, average trade {lm['avg_pct']:+.1f}%, fees ${lv['fees_month']:.2f}." if lm["n"] else "none.")
           + (f" Since the start: {la['wins']} of {la['n']} won ({_pct(la['win_rate'])}), net ${la['pnl']:+,.2f}." if la["n"] else "") + f" Trading capital ${lv['capital']:,.2f}, {lv['open_positions']} position(s) open."]
    out.append(f"Paper record of every A+ alert closed in {rep['month']}: " + (f"{pm['wins']} of {pm['n']} won ({_pct(pm['win_rate'])}), average {100 * pm['avg_ret']:+.1f}% after fees." if pm["n"] else "none closed.")
               + (f" Since the start: {pa['wins']} of {pa['n']} won ({_pct(pa['win_rate'])}), average {100 * pa['avg_ret']:+.1f}%." if pa["n"] else ""))
    for label, o in (("this month", pp["odds_month"]), ("since the start", pp["odds_all_time"])):
        if o:
            out.append(f"Win odds promised against delivered, {label}: promised {_pct(o['promised'])}, delivered {_pct(o['delivered'])} on {o['n']} alerts.")
    out.append(f"A+ alerts served in the month: {rep['alerts']['aplus_served_month']} on {rep['alerts']['days_with_alerts']} day(s).")
    if rep.get("bitcoin"):
        out.append(f"Bitcoin over the month: {rep['bitcoin']['month_pct']:+.1f}% (closed at ${rep['bitcoin']['close']:,.0f}).")
    out.append(f"Research: {rs['tested_month']} ideas tested in the month ({', '.join(f'{v} {k}' for k, v in sorted(rs['by_verdict_month'].items())) or 'none'}), {rs['own_designs_month']} of them own designs; "
               f"promoted to the live book: {', '.join(rs['promoted_month']) or 'none'}. {rs['tested_all_time']} ideas tested since the start.")
    out.append(f"Strategy book: {bk['live_strategies']} live strategies; A+ strategies by market condition: " + ", ".join(f"{k} {v}" for k, v in bk["aplus_strategies_by_condition"].items()) + f"; {bk['retired']} retired.")
    out.append(f"Lessons: {ls['added_month']} added in the month, {ls['total']} kept in all, {ls['principles']} principles (lessons consolidated through number {ls['consolidated_through']}).")
    return out


def run(data_dir, state_dir, out_dir, today: str | None = None, force_month: str | None = None) -> dict:
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    st = PF.load_state(state_dir)
    P = S.load_params(st["params"])
    now = pd.Timestamp(today or C.now_iso()[:10])
    docs, res = [], {"today": str(now.date())}
    # 1. the monthly report, in the first week of a month (writing it again in the same week just refreshes it)
    month = force_month or (str((now.replace(day=1) - pd.Timedelta(days=1)).date())[:7] if now.day <= 7 else None)
    if month:
        btc = None
        try:
            w, _, _ = D.load_daily(data_dir)
            btc = w["close"]["BTC"] if "BTC" in w["close"].columns else None
        except Exception:
            pass
        rep = month_report(st, P, month, btc)
        lines = report_lines(rep)
        jid = f"{month}-month"
        docs.append(("journal", jid, {"id": jid, "date": str(now.date()), "created_at": C.now_iso(), "market_label": f"Monthly report, {month}", "insights": lines, "report": rep}))
        (out / "report.md").write_text(f"# Crypto Swing Desk, {month}\n\n" + "\n".join(f"- {x}" for x in lines) + "\n")
        res["monthly"] = {"month": month, "journal_id": jid, "lines": lines, "report_file": str((out / "report.md").resolve())}
    else:
        res["monthly"] = None
    # 2. how big the records are
    res["capacity"] = L.capacity(state_dir)
    # 3. pack old research
    arch = R.archive(state_dir, out / "archive", str(now.date()))
    res["archive"] = arch
    writes = json.loads((out / "archive" / "writes.json").read_text())
    shutil.copy(out / "archive" / "deletes.json", out / "deletes.json")
    # 4. are the lessons due for consolidation?
    reg = (st["learning"].get("lessons") or {}).get("items") or []
    through = int((st["learning"].get("principles") or {}).get("consolidated_through") or 0)
    waiting = [i for i in reg if int(i.get("n") or 0) > through]
    (out / "lessons_waiting.json").write_text(json.dumps(waiting, indent=1))
    (out / "principles_now.json").write_text(json.dumps((st["learning"].get("principles") or {}).get("items") or [], indent=1))
    res["consolidate"] = {"due": len(waiting) >= CONSOLIDATE_AT or (bool(month) and len(waiting) >= 5), "waiting": len(waiting), "through_now": through,
                          "through_next": max([int(i.get("n") or 0) for i in reg] or [0]), "lessons_file": str((out / "lessons_waiting.json").resolve()),
                          "principles_file": str((out / "principles_now.json").resolve())}
    if docs:
        C.write_docs_coll(out, docs)
        writes = json.loads((out / "writes.json").read_text()) + writes
    (out / "writes.json").write_text(json.dumps(writes, indent=1))
    res["writes"] = len(writes)
    res["deletes"] = arch["deletes"]
    (out / "maintain.json").write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--state", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--month", default=None, help="write the report for this month (YYYY-MM) whatever the date")
    a = ap.parse_args()
    print(json.dumps(run(a.data, a.state, a.out, force_month=a.month), indent=1))
