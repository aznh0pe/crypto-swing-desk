"""Weekly maintenance and the monthly report: what keeps the desk healthy with no end date.

  python -m engine.maintain run    --data D --state S --out O [--db-docs N --db-bytes B --db-max-docs M --db-max-bytes X]
  python -m engine.maintain report --data D --state S --out O [--month YYYY-MM]

run (weekly): measure how big the records have grown and how long the database lasts at the present rate, pack old
rejected research and old daily journals into monthly archive documents, and say whether the lessons are due for
consolidation into principles. report (on the 1st of a month): the report for the month that just ended: real trades,
the paper record of every alert, win odds promised against delivered, research output, the strategy book and Bitcoin
as the yardstick. The reports are the desk's long-term scoreboard and are kept for good.
"""
from __future__ import annotations

import argparse
import json
import pathlib

import pandas as pd

from . import calibrate as C
from . import data as D
from . import indicators as I
from . import learn as L
from . import portfolio as PF
from . import research as R
from . import strategies as S

CONSOLIDATE_AT = 25       # lessons waiting since the last consolidation
JOURNAL_KEEP_DAYS = 90    # daily journals older than this are packed into monthly archive documents
JOURNAL_CHUNK = 45        # journal entries per archive document
USE_WARN = 0.5            # warn when the database is this full
RUNWAY_WARN_MONTHS = 12   # or when it would be 70% full within this many months at the present rate
DB_MAX_DOCS, DB_MAX_BYTES = 25_000, 100_000_000     # the database's limits (as reported on 29 Nov 2026), used when a run cannot read them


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


def report(data_dir, state_dir, out_dir, month: str | None = None, today: str | None = None) -> dict:
    """The report for one month (default: the month before today's). Run on the 1st; running it again refreshes it."""
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    st = PF.load_state(state_dir)
    P = S.load_params(st["params"])
    now = pd.Timestamp(today or C.now_iso()[:10])
    month = month or str((now.replace(day=1) - pd.Timedelta(days=1)).date())[:7]
    btc = None
    try:
        w, _, _ = D.load_daily(data_dir)
        btc = w["close"]["BTC"] if "BTC" in w["close"].columns else None
    except Exception:
        pass
    rep = month_report(st, P, month, btc)
    lines = report_lines(rep)
    jid = f"{month}-month"
    C.write_docs_coll(out, [("journal", jid, {"id": jid, "date": str(now.date()), "created_at": C.now_iso(), "market_label": f"Monthly report, {month}", "insights": lines, "report": rep})])
    (out / "report.md").write_text(f"# Crypto Swing Desk, {month}\n\n" + "\n".join(f"- {x}" for x in lines) + "\n")
    res = {"month": month, "journal_id": jid, "lines": lines, "report_file": str((out / "report.md").resolve())}
    (out / "report.json").write_text(json.dumps(res, indent=1))
    return res


JOURNAL_FIELDS = ["id", "date", "created_at", "market_label", "market_condition", "notes", "improvement", "lessons", "promotion", "changes", "issues", "live", "pace"]


def archive_journal(st: dict, out: pathlib.Path, now: pd.Timestamp) -> dict:
    """Daily journals older than JOURNAL_KEEP_DAYS are packed into monthly archive documents (journal/_archive-YYYY-MM).
    The archive entry is the short form every run reads (notes, improvement, lessons, promotion, changes, issues, each
    research verdict, the first insights). The complete journal document goes into vault documents first
    (engine/vault.py, 4 Dec 2026: until then only the short form would have been kept), and only a journal the vault
    holds is listed for deletion. Monthly reports are never archived."""
    from . import vault
    cut = now - pd.Timedelta(days=JOURNAL_KEEP_DAYS)
    live = {k: j for k, j in st["journal"].items() if not j.get("archive")}
    months, moved, originals = {}, [], {}
    for j in st["journal"].values():
        if j.get("archive"):
            months.setdefault(str(j.get("month")), []).extend(j.get("items") or [])
    for k, j in sorted(live.items()):
        day = str(j.get("date") or "")[:10]
        if not day or str(k).endswith("-month") or pd.Timestamp(day) > cut:
            continue
        e = {f: j[f] for f in JOURNAL_FIELDS if j.get(f) not in (None, "", [], {})}
        e["insights"] = list(j.get("insights") or [])[:4]
        e["research"] = [x if isinstance(x, str) else {"id": x.get("id"), "label": x.get("label"), "verdict": x.get("verdict"), "summary": str(x.get("summary") or "")[:200]} for x in (j.get("research") or [])]
        months.setdefault(day[:7], []).append(e)
        moved.append((k, day[:7]))
        originals.setdefault(day[:7], []).append(("journal", k, j))
    docs = []
    for m in sorted({m for _, m in moved}):
        items = sorted({i["id"]: i for i in months[m]}.values(), key=lambda i: (str(i.get("date")), str(i["id"])))
        for c in range(0, len(items), JOURNAL_CHUNK):
            did = f"_archive-{m}" + (f"-{c // JOURNAL_CHUNK + 1}" if c else "")
            part = items[c:c + JOURNAL_CHUNK]
            docs.append(("journal", did, {"id": did, "archive": True, "month": m, "date": str(part[-1].get("date"))[:10], "market_label": f"Archive, {m}", "items": part, "count": len(part), "updated_at": C.now_iso()}))
    stamp = str(now.date()).replace("-", "")
    vdocs = [v for m in sorted(originals) for v in vault.pack("journal", m, stamp, originals[m], C.now_iso())]
    safe = vault.held(vdocs)
    return {"docs": vdocs + docs, "deletes": [{"collection": "journal", "doc_id": k} for k, _ in moved if f"journal/{k}" in safe], "archived": len(moved),
            "archive_docs": [d[1] for d in docs], "vault_docs": [d[1] for d in vdocs]}


def database(st: dict, now: pd.Timestamp, docs_n=None, bytes_n=None, max_docs=None, max_bytes=None, estimated: bool = False) -> tuple:
    """The whole database against its limits, logged every week, with the months left at the present rate of growth."""
    log = dict(st["learning"].get("capacity_log") or {"id": "capacity_log", "items": []})
    items = [i for i in (log.get("items") or []) if i.get("date") != str(now.date())]
    if docs_n is None or bytes_n is None:
        return None, {"known": False, "note": "The run could not read the database's usage this week."}
    items.append({"date": str(now.date()), "documents": int(docs_n), "bytes": int(bytes_n), **({"estimated": True} if estimated else {})})
    items = sorted(items, key=lambda i: i["date"])              # every week is kept: about 8 KB a year
    log.update({"id": "capacity_log", "items": items, "max_documents": max_docs, "max_bytes": max_bytes, "updated_at": C.now_iso()})
    res = {"known": True, "documents": int(docs_n), "bytes": int(bytes_n), "max_documents": max_docs, "max_bytes": max_bytes, "warnings": []}
    base = next((i for i in items if pd.Timestamp(i["date"]) >= now - pd.Timedelta(days=92)), items[0])
    days = max(1, (now - pd.Timestamp(base["date"])).days)
    for key, used, cap, label in (("documents", docs_n, max_docs, "documents"), ("bytes", bytes_n, max_bytes, "storage")):
        if not cap:
            continue
        share = used / cap
        res[f"{key}_used"] = round(share, 4)
        grow = (used - base[key]) / days * 30.4 if len(items) > 1 and base["date"] != str(now.date()) else None
        res[f"{key}_per_month"] = None if grow is None else round(grow)
        months = None if not grow or grow <= 0 else round(max(0.0, 0.7 * cap - used) / grow, 1)
        res[f"{key}_months_to_70pct"] = months
        if share >= USE_WARN:
            res["warnings"].append(f"The database is {share:.0%} full on {label} ({used:,} of {cap:,}): open the Crypto Swing Desk chat to move old records to the next storage tier.")
        elif months is not None and months < RUNWAY_WARN_MONTHS and days >= 28:
            res["warnings"].append(f"At the present rate the database reaches 70% of its {label} limit in about {months} months ({used:,} of {cap:,} now): open the Crypto Swing Desk chat to plan the next storage tier.")
    return log, res


def run(data_dir, state_dir, out_dir, today: str | None = None, usage: dict | None = None) -> dict:
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    st = PF.load_state(state_dir)
    now = pd.Timestamp(today or C.now_iso()[:10])
    docs, res = [], {"today": str(now.date())}
    # 1. how big the records are, and how long the database lasts
    res["capacity"] = L.capacity(state_dir)
    u, est = dict(usage or {}), False
    if (u.get("docs") is None or u.get("bytes") is None) and res["capacity"]["collections"]:
        # the run could not read the database's own usage figures: count what it exported instead, so the weekly log never has a gap
        u.update({"docs": sum(c["docs"] for c in res["capacity"]["collections"].values()), "bytes": res["capacity"]["exported_kb"] * 1024})
        est = True
    log, res["database"] = database(st, now, u.get("docs"), u.get("bytes"), u.get("max_docs") or DB_MAX_DOCS, u.get("max_bytes") or DB_MAX_BYTES, est)
    if est:
        res["database"].update({"estimated": True, "note": "Counted from this run's export because the database's own usage figures could not be read: scans are not exported by this run, so they are not in the count."})
    if log:
        docs.append(("learning", "capacity_log", log))
    # 2. pack old daily journals
    ja = archive_journal(st, out, now)
    docs += ja["docs"]
    res["journal_archive"] = {k: ja[k] for k in ("archived", "archive_docs", "vault_docs")}
    # 3. pack old research
    arch = R.archive(state_dir, out / "archive", str(now.date()))
    res["archive"] = arch
    writes = json.loads((out / "archive" / "writes.json").read_text())
    (out / "deletes.json").write_text(json.dumps(json.loads((out / "archive" / "deletes.json").read_text()) + ja["deletes"], indent=1))
    # 4. are the lessons due for consolidation?
    reg = (st["learning"].get("lessons") or {}).get("items") or []
    through = int((st["learning"].get("principles") or {}).get("consolidated_through") or 0)
    waiting = [i for i in reg if int(i.get("n") or 0) > through]
    (out / "lessons_waiting.json").write_text(json.dumps(waiting, indent=1))
    (out / "principles_now.json").write_text(json.dumps((st["learning"].get("principles") or {}).get("items") or [], indent=1))
    res["consolidate"] = {"due": len(waiting) >= CONSOLIDATE_AT or (now.day <= 7 and len(waiting) >= 5), "waiting": len(waiting), "through_now": through,
                          "through_next": max([int(i.get("n") or 0) for i in reg] or [0]), "lessons_file": str((out / "lessons_waiting.json").resolve()),
                          "principles_file": str((out / "principles_now.json").resolve())}
    # A weekly copy of the strategy book and the backtest report as they stand (4 Dec 2026). Both are overwritten every
    # night, so without it last week's grades, zones and results could not be read back; the journals keep only the
    # headline figures. Complete and compressed, in the vault (about 40 KB a week).
    from . import vault
    strat = PF.load_collection(state_dir, "strategy")
    snap = [("strategy", k, strat[k]["doc"]) for k in ("params", "backtest") if isinstance((strat.get(k) or {}).get("doc"), dict)]
    snaps = vault.pack("book", str(now.date())[:7], str(now.date()).replace("-", ""), snap, C.now_iso()) if snap else []
    docs += snaps
    res["book_snapshot"] = {"vault_docs": [d[1] for d in snaps], "holds": [f"{c}/{i}" for c, i, _ in snap]}
    if docs:
        C.write_docs_coll(out, docs)
        writes = json.loads((out / "writes.json").read_text()) + writes
    (out / "writes.json").write_text(json.dumps(writes, indent=1))
    res["writes"] = len(writes)
    res["deletes"] = arch["deletes"] + len(ja["deletes"])
    res["confirm_before_deleting"] = ([f"vault/{d}" for d in arch.get("vault_docs", []) + ja["vault_docs"]]
                                      + [f"research/{d}" for d in arch["archive_docs"]] + [f"journal/{d}" for d in ja["archive_docs"]])
    # Nothing is ever lost: a document may be deleted only after its complete original is in a vault document that the
    # run has confirmed saved. "lossless" tells the run that this engine works that way; a run on an engine that does
    # not say so deletes nothing.
    res["lossless"] = True
    res["vault"] = {"documents": len(arch.get("vault_docs", [])) + len(ja["vault_docs"]) + len(snaps), "holds": res["deletes"] + len(snap)}
    (out / "maintain.json").write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "report"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--state", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--month", default=None, help="report: the month to report on (YYYY-MM); default is last month")
    for k in ("docs", "bytes", "max-docs", "max-bytes"):
        ap.add_argument(f"--db-{k}", type=int, default=None)
    a = ap.parse_args()
    if a.cmd == "report":
        print(json.dumps(report(a.data, a.state, a.out, a.month), indent=1))
    else:
        print(json.dumps(run(a.data, a.state, a.out, usage={"docs": a.db_docs, "bytes": a.db_bytes, "max_docs": a.db_max_docs, "max_bytes": a.db_max_bytes}), indent=1))
