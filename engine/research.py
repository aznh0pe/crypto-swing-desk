"""Strategy research: test new ideas honestly, find the market and coin states where a trade wins,
and promote what passes. Ideas are JSON rule specs (see rules.py), so none of this needs code changes.

  python -m engine.research next    --state S --out O               what to test next + everything already known
  python -m engine.research test    --spec F --data D --state S --out O
  python -m engine.research states  --spec F --data D --out O      where does this simple trade win? (design aid)
  python -m engine.research promote --data D --state S --out O     put passing candidates into the live book
  python -m engine.research archive --state S --out O              pack old rejected ideas into monthly archive documents
"""
from __future__ import annotations

import argparse
import json
import pathlib

import numpy as np
import pandas as pd

from . import backtest as bt
from . import calibrate as C
from . import indicators as I
from . import rules, strategies as S
from .portfolio import load_state

HERE = pathlib.Path(__file__).resolve().parent
STATE_FEATURES = ["rsi2", "rsi14", "atr_pct", "dist20", "dist50", "dist200", "dd90", "rs_pct", "rs30_pct", "vol_ratio", "ret7", "ret30",
                  "adx14", "btc_dist200", "btc_dist50", "btc_ret7", "btc_ret30", "btc_vol_ratio", "btc_rsi14", "breadth50", "breadth200", "alt_ret7", "fng",
                  "washed", "flush7", "up7", "dv30"]


def seeds() -> list:
    out = []
    for f in sorted(HERE.glob("research_seed*.json")):
        out += json.loads(f.read_text())
    return out


def payoff_board(P: dict) -> dict:
    """The desk's own findings as building material (3 Dec 2026): which live designs earn the most for what they risk,
    and which win often but lost their A+ to the payoff rule. The first are worth extending to other market conditions
    and coin lists; the second are tuning jobs (a larger target or a closer stop)."""
    rows = []
    for tier, tab in (("core", P.get("grade_table") or {}), ("wide", P.get("grade_table_wide") or {})):
        for sid, cells in tab.items():
            if not (P.get("strategies", {}).get(sid) or {}).get("enabled"):
                continue
            for c, cell in (cells or {}).items():
                if cell.get("r") is None or "A+" not in (cell.get("grade"), cell.get("grade_win")):
                    continue
                rows.append({"strategy": sid, "list": tier, "condition": c, "win_odds": cell.get("p"), "earned_per_unit_risked": cell["r"], "breakeven": cell.get("be"),
                             "trades": cell.get("n"), "a_plus": cell.get("grade") == "A+"})
    rows.sort(key=lambda x: -x["earned_per_unit_risked"])
    live = [x for x in rows if x["a_plus"]]
    return {"best_paid": live[:10], "thinnest_paid": live[-6:] if len(live) > 16 else [], "dropped_by_payoff_rule": [x for x in rows if not x["a_plus"]][:25],
            "how_to_read": ("earned_per_unit_risked: what a trade in that cell earned for each unit risked at its stop, the measure the account grows by. best_paid: designs to build on "
                            "(same trigger family and exit, taken to a condition or coin list where the book is thin). dropped_by_payoff_rule: they win often but their target is too small "
                            "for their stop (win_odds under breakeven, odds counted up to 83%): tuning jobs, never A+ as they stand.")}


def seed_rank(seed: dict, condition: str | None) -> int:
    """Backlog order: 0 = an idea for every market condition (no market-condition limit, or three or more of the four),
    1 = an idea that trades today's market condition, 2 = the rest."""
    mc = list(seed.get("market_conditions") or [])
    if not mc or len(mc) >= 3:
        return 0
    return 1 if condition and condition in mc else 2


def cmd_next(state_dir, out_dir, data_dir=None) -> dict:
    st = load_state(state_dir)
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tested = {k: v for k, v in st["research"].items()}
    P = S.load_params(st["params"])
    known = set(tested) | set(S.all_specs(P))
    todo = [s for s in seeds() if s["id"] not in known]
    table, live_conds = P.get("grade_table") or {}, {}
    for c in I.CONDITIONS:
        live_conds[c] = [s for s, t in table.items() if (t.get(c) or {}).get("grade") == "A+" and P["strategies"].get(s, {}).get("enabled")
                         and (not P["strategies"][s].get("market_conditions") or c in P["strategies"][s]["market_conditions"])]
    thin = [c for c in I.CONDITIONS if not live_conds[c]]
    fam = {}
    for v in list(tested.values()) + list(S.builtin_specs().values()):
        f = v.get("family") or (v.get("spec") or {}).get("family") or "Other"
        fam[f] = fam.get(f, 0) + 1
    # Two standing priorities, in this order: (1) the market as it is today, (2) strategies that hold in every condition.
    lab = lambda sid: (S.all_specs(P).get(sid) or {}).get("label", sid)
    market_now, cover = None, None
    focus = ""
    if data_dir:
        ind, _, _, _ = C.load_ind(data_dir, P)
        market_now = I.regime_now(ind)
        cover = I.alert_cover(P, market_now["condition"], market_now["zone"])
        waits = S.waiting_on_market(P, ind, cover["can_alert"])          # their own market-wide conditions must hold on the newest bar too (4 Dec 2026)
        can = {k: v for k, v in cover["can_alert"].items() if k not in waits}
        fg = "not available" if market_now.get("fear_greed") is None else f"{market_now['fear_greed']:.0f}"
        aw = cover["all_weather"]
        focus += ("PRIORITY 1, every market condition (tested first, every day): "
                  + (f"{len(aw)} live strategies grade A+ in three or more of the four conditions ({', '.join(lab(s_) for s_ in aw)}). " if aw else "no live strategy grades A+ in three or more of the four conditions; every one is a specialist. ")
                  + "A+ strategies per condition (core list): " + ", ".join(f"{k} {v}" for k, v in cover["aplus_strategies_per_condition"].items()) + ". "
                  "Today's first two own designs, from two different trigger families, aim at a trade that wins in at least three of the four conditions in both periods (the test's \"fit\" block counts them); "
                  "an idea that only wins in one condition is a specialist and is judged under priority 2 or on the thinnest condition. ")
        focus += (f"PRIORITY 2, the market today ({market_now['bar_date']} close): {market_now['label']}, day {market_now['day_of_stretch']} of this stretch"
                  + (f" (before it: {market_now['previous_condition']})" if market_now.get("previous_condition") else "")
                  + f"; {market_now['zone_label']} (day {market_now['days_in_zone']} in that zone); Bitcoin {100 * (market_now['btc_7d'] or 0):+.1f}% in 7 days, "
                  f"{100 * (market_now['breadth_above_50d'] or 0):.0f}% of core coins above their 50-day, fear and greed {fg}. "
                  + ("Able to send an A+ alert in exactly this market: " + "; ".join(f"{lab(s_)} ({', '.join(f'{t_} {100 * p_:.0f}%' for t_, p_ in v.items())})" for s_, v in sorted(can.items())) + ". "
                     if can else "NOTHING in the live book can send an A+ alert in exactly this market. ")
                  + ("A+ here but waiting on a market condition of their own, so silent today: " + "; ".join(f"{lab(s_)} (needs {w_})" for s_, w_ in sorted(waits.items())) + ". " if waits else "")
                  + ("A+ for this condition but benched by the danger zone (no record of their own in it): " + ", ".join(sorted(lab(s_) for s_ in cover["benched_by_zone"])) + ". " if cover["benched_by_zone"] else "")
                  + "Today's third own design is written for this market: its condition, its zone and where the stretch stands (first days, late, just ended). "
                    "Judge it on its record in this market in the training years and on unseen data, win rate first, average trade second. "
                    "If the lessons already show this exact state has no edge, say so in the journal and test the nearest state that has not been tried; never lower the bar to fill a quiet day. ")
    focus += ("No A+ strategy trades in: " + ", ".join(I.CONDITION_LABEL[c] for c in thin) + ". Design for those conditions first." if thin else
              "Every market condition has at least one A+ strategy on paper. Raise the win rate: look for a filter or a new trigger that beats the weakest A+ cell.")
    pace = (st["learning"].get("stats") or {}).get("pace") or {}
    if pace:
        focus += (f" Weekly pace: {pace.get('this_week', 0)} A+ setups sent this week against a pace of {pace.get('pace')} by today (minimum {pace.get('min_week')} a week); "
                  f"{pace.get('short_weeks', 0)} of the last {pace.get('weeks', 4)} weeks fell short." + (" The desk needs more genuine A+ setups in quiet weeks: prefer triggers that fire on days when the live book is silent." if pace.get("short_weeks") else ""))
    br = P.get("breadth") or {}
    if br.get("min_coins"):       # 4 Dec 2026: with a quiet-day number in force, only one kind of idea adds setups in a quiet week
        own_q = sorted({lab(k.split("|")[0]) for k in (br.get("exempt") or {}) if k.split("|")[0] not in S.retired_ids(P)})
        focus += (f" The quiet-day rule: a setup is sent only on a day when {int(br['min_coins'])} or more coins have an A+ setup, because on quieter days the account does better keeping its slots; "
                  f"on such days only strategies with a quiet-day record of their own are sent ({', '.join(own_q) or 'none yet'}). So a new idea adds setups in a quiet week only if its own record "
                  "on quiet days clears the A+ bar: the test reports it (quiet_days.own_record) and counts overlap only on the trades the rule would let the idea send, and the hunt lists leads "
                  "with such a record first. Design for that record (a trigger that fires when few coins are falling, judged by its quiet-day wins in both periods); an idea whose new trades "
                  "all come on quiet days without that record changes nothing the desk sends, and the test sets it to watch.")
    zs = P.get("zones") or {}
    if zs.get("blocked"):
        focus += (" Danger zones (where the A+ book as a whole loses, so only strategies with their own A+ record there are sent): "
                  + "; ".join(f"{I.ZONE_LABEL[z]} (open there: {', '.join(S.live_exemptions(P, z)) or 'nothing yet'})" for z in zs["blocked"])
                  + ". A strategy written for such a zone (put the zone in its conditions with btc_dist200) earns its place automatically at the next calibration if it clears the A+ bar there on 40+ trades over 15+ days in both periods; "
                    "on 2026-11-17 some 170 entry, exit and coin-state combinations were screened for the 10-35% zone and none won 60% in both periods except deep market-wide flushes on core coins, so look for a different kind of trigger, and test core and wider-list coins apart. ")
    focus += (" What is already known (see lessons): dip-buying only clears the bar in stressed markets or when Bitcoin is surging; plain dips, range lows, deep resting bids, streaks and rebound-confirmation entries all failed in calm bull and quiet bear markets at 0.5%/0.9% fees. "
              "New quiet-market ideas should use a different trigger family or a much larger edge per trade; lower fees also move calm-bull dips over the bar.")
    # the backlog in the user's standing order (3 Dec 2026): ideas for every market condition first, then ideas for
    # today's market, then the rest; within each group the order they were filed in
    todo = sorted(todo, key=lambda s: seed_rank(s, (market_now or {}).get("condition")))
    seed = todo[0] if todo else None
    if seed:
        (out / "seed_spec.json").write_text(json.dumps(seed, indent=1))
    res = {"next_seed": seed["id"] if seed else None, "spec_file": str((out / "seed_spec.json").resolve()) if seed else None,
           "backlog_left": [s["id"] for s in todo[1:]], "payoff_board": payoff_board(P), **digest(st, out),
           "families_covered": fam, "a_plus_by_condition": live_conds, "market_now": market_now, "cover": cover, "focus": focus, "fields": sorted(rules.FRAME_NAMES), "market_fields": sorted(rules.MARKET_NAMES)}
    (out / "next.json").write_text(json.dumps(res, indent=1))
    return res


RECENT_DAYS = 21          # ideas tested this recently are listed one by one in the digest
LESSON_DAYS = 30          # lessons this recent are always shown, consolidated or not


def _idea(k, v, cut=None) -> dict:
    d = {"id": k, "label": v.get("label") or (v.get("spec") or {}).get("label"), "family": v.get("family") or (v.get("spec") or {}).get("family"),
         "verdict": v.get("verdict"), "summary": v.get("summary"), "tested_at": str(v.get("tested_at") or "")[:10]}
    if cut and d["summary"] and len(d["summary"]) > cut:
        d["summary"] = d["summary"][:cut].rstrip() + "..."
    return d


def digest(st: dict, out: pathlib.Path, today: str | None = None) -> dict:
    """What a research run is shown of the desk's memory. The record grows every day with no end date, so the run gets
    a digest that stays the same size: the principles (lessons consolidated each month), the lessons not yet
    consolidated, every idea still open, the ideas of the last three weeks and counts for everything older. Nothing is
    dropped: the full lists are written next to it (tested_all.json, lessons_all.json) to search before designing."""
    now = pd.Timestamp(today or C.now_iso()[:10])
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    tested = st.get("research") or {}
    full = [_idea(k, v) for k, v in sorted(tested.items())]
    (out / "tested_all.json").write_text(json.dumps(full, indent=0))
    recent_cut = str((now - pd.Timedelta(days=RECENT_DAYS)).date())
    by_fam = {}
    for d in full:
        f = by_fam.setdefault(d["family"] or "Other", {})
        f[d["verdict"] or "unknown"] = f.get(d["verdict"] or "unknown", 0) + 1
    open_ = [_idea(k, v, 220) for k, v in sorted(tested.items()) if v.get("verdict") in ("candidate", "watch")]
    recent = [_idea(k, v, 220) for k, v in sorted(tested.items()) if str(v.get("tested_at") or "")[:10] >= recent_cut and v.get("verdict") not in ("candidate", "watch")]
    reg = (st["learning"].get("lessons") or {}).get("items", [])
    (out / "lessons_all.json").write_text(json.dumps(reg, indent=0))
    pr = st["learning"].get("principles") or {}
    through, lesson_cut = int(pr.get("consolidated_through") or 0), str((now - pd.Timedelta(days=LESSON_DAYS)).date())
    shown = [{"n": i.get("n"), "date": i.get("date"), "topic": i.get("topic"), "lesson": i.get("lesson")} for i in reg
             if int(i.get("n") or 0) > through or str(i.get("date") or "") >= lesson_cut]
    return {"tested": {"count": len(full), "by_family": by_fam, "open": open_, "recent": recent,
                       "all_file": str((out / "tested_all.json").resolve()),
                       "how": f"Every idea ever tested is in all_file (one line each: id, label, family, verdict, summary). Listed here: every candidate and watch idea, and the ideas of the last {RECENT_DAYS} days. "
                              "Before designing, grep all_file for your trigger's key words so no idea is tested twice; the test also refuses exact duplicates."},
            "principles": pr.get("items") or [],
            "lessons": shown,
            "lessons_note": f"{len(reg)} lessons kept for good; shown here: the {len(shown)} not yet consolidated into the principles or from the last {LESSON_DAYS} days. "
                            f"The full registry with its evidence is in {str((out / 'lessons_all.json').resolve())}: grep it for the state or trigger you are about to test."}


ARCHIVE_AFTER = {"rejected": 14, "redundant": 14, "watch": 90}     # days after the test; candidates and live strategies are never archived
ARCHIVE_CHUNK = 400                                                # ideas per archive document


def archive(state_dir, out_dir, today: str | None = None) -> dict:
    """Pack old rejected, redundant and stale watch ideas into monthly archive documents and list their own documents
    for deletion. The archive line keeps the idea's id, label, family, verdict, summary, test date and rule signature,
    so the duplicate check and the digest still know it; the complete original (the idea's whole document with its
    rule and every result, and its research_results documents) goes into vault documents first (engine/vault.py,
    4 Dec 2026: until then only the archive line would have been kept). Writes: out/writes.json (vault documents, then
    archive documents) and out/deletes.json (documents to delete AFTER the writes are confirmed saved; only documents a
    vault document holds are ever listed)."""
    from . import vault
    st = load_state(state_dir)
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    now = pd.Timestamp(today or C.now_iso()[:10])
    P = S.load_params(st["params"])
    keep = set(S.all_specs(P)) | set(P.get("custom") or {})
    move = []
    for k, v in st["research"].items():
        days = ARCHIVE_AFTER.get(v.get("verdict"))
        ts = str(v.get("tested_at") or "")[:10]
        if v.get("archived") or days is None or k in keep or not ts or pd.Timestamp(ts) > now - pd.Timedelta(days=days):
            continue
        move.append({**_idea(k, v, 300), "signature": v.get("signature") or (rules.signature(v["spec"]) if v.get("spec") else None),
                     "own_design": "own design" in str(((v.get("spec") or {}).get("source") or {}).get("title") or "").lower()})
    ids = {it["id"] for it in move}
    originals = {}
    for it in move:
        originals.setdefault(it["tested_at"][:7], []).append(("research", it["id"], st["research"][it["id"]]))
        originals[it["tested_at"][:7]] += [("research_results", k, r) for k, r in sorted(st["results"].items()) if r.get("idea") == it["id"]]
    stamp = str(now.date()).replace("-", "")
    vdocs = [v for m in sorted(originals) for v in vault.pack("research", m, stamp, originals[m], C.now_iso())]
    safe = vault.held(vdocs)
    months = {}
    for d in st["research_archives"].values():
        months.setdefault(str(d.get("month")), []).extend(d.get("items") or [])
    for it in move:
        months.setdefault(it["tested_at"][:7], []).append(it)
    docs, touched = [], {it["tested_at"][:7] for it in move}
    for m in sorted(touched):
        items = sorted({i["id"]: i for i in months[m]}.values(), key=lambda i: (i["tested_at"], i["id"]))
        for c in range(0, len(items), ARCHIVE_CHUNK):
            did = f"_archive-{m}" + (f"-{c // ARCHIVE_CHUNK + 1}" if c else "")
            docs.append(("research", did, {"id": did, "archive": True, "month": m, "items": items[c:c + ARCHIVE_CHUNK], "count": len(items[c:c + ARCHIVE_CHUNK]), "updated_at": C.now_iso()}))
    deletes = [{"collection": "research", "doc_id": i} for i in sorted(ids)]
    deletes += [{"collection": "research_results", "doc_id": k} for k, r in sorted(st["results"].items()) if r.get("idea") in ids]
    deletes = [d for d in deletes if f"{d['collection']}/{d['doc_id']}" in safe]          # never without its complete original in the vault
    docs = vdocs + docs
    if docs:
        C.write_docs_coll(out, docs)
    else:
        (out / "writes.json").write_text("[]")
    (out / "deletes.json").write_text(json.dumps(deletes, indent=1))
    res = {"archived": len(move), "archive_docs": [d[1] for d in docs if d[0] == "research"], "vault_docs": [d[1] for d in vdocs], "lossless": True, "deletes": len(deletes), "kept_live": len(st["research"]) - len([1 for v in st["research"].values() if v.get("archived")]) - len(move),
           "archived_total": sum(len(v) for v in months.values())}
    (out / "archive_report.json").write_text(json.dumps(res, indent=1))
    return res


def served_trades(ind: dict, P: dict) -> pd.DataFrame:
    """The trades the live book actually sends: each enabled strategy inside its market conditions, graded A+ for its
    condition and coin tier, and not blocked by a danger zone unless the strategy has its own exemption there. Until
    2 Dec 2026 an idea was called redundant when ANY live strategy took the same trade, even one benched in that zone or
    graded below A+ in that market, so ideas that win exactly where the book is silent were thrown out."""
    table, tw = P.get("grade_table") or {}, P.get("grade_table_wide") or {}
    zs = P.get("zones") or {}
    blocked, exempt = set(zs.get("blocked") or []), zs.get("exempt") or {}
    dist = ind["market"]["btc_dist200"]
    frames = []
    for sid, plan in S.all_plans(ind, P).items():
        try:
            t = bt.simulate(plan, ind, P["costs"], manage=P.get("manage"))      # every setup, filled or not: a day's coin count is made of setups
        except Exception:
            continue
        if t.empty:
            continue
        mc = (P["strategies"].get(sid) or {}).get("market_conditions")
        if mc:
            t = t[t["condition"].isin(mc)]
        if table or tw:
            t = C.apply_grades(t, table, tw)
            t = t[t["grade"] == "A+"]
        if blocked and len(t):
            z = [I.zone_of(x) for x in dist.reindex(pd.to_datetime(t["signal_date"])).values]
            t = t[[(zz not in blocked) or (f"{sid}|{tr_}" in (exempt.get(zz) or {})) for zz, tr_ in zip(z, t["tier"])]]
        if len(t):
            t = t[~C.calm_coin(t, P.get("grading") or {})]                       # the calm-coin rule (3 Dec 2026)
        frames.append(t)
    cols = ["ticker", "signal_date", "strategy", "tier"]
    setups = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=cols)
    out = bt.done(setups)[cols].reset_index(drop=True) if len(setups) else pd.DataFrame(columns=cols)
    br = P.get("breadth") or {}
    if br.get("min_coins") and len(out):                                            # the quiet-day rule: lone setups are not sent
        nd = out["signal_date"].map(setups.groupby("signal_date")["ticker"].nunique())
        keep = (nd >= int(br["min_coins"])) | pd.Series([f"{s}|{t_}" in (br.get("exempt") or {}) for s, t_ in zip(out["strategy"], out["tier"])], index=out.index)
        out = out[keep].copy()
        out.attrs["pre_cut"] = setups[["ticker", "signal_date"]].copy()   # the book's A+ setups before the quiet-day cut: what a day's coin count is made of
    return out


def overlap(tr: pd.DataFrame, live: pd.DataFrame) -> float:
    """Share of this idea's filled trades that a live strategy already takes (same coin, signal within 2 days)."""
    t = bt.done(tr)
    if t.empty or live.empty:
        return 0.0
    keys = set()
    for tk, d in zip(live["ticker"], live["signal_date"]):
        for k in range(-2, 3):
            keys.add((tk, d + pd.Timedelta(days=k)))
    return float(np.mean([(tk, d) in keys for tk, d in zip(t["ticker"], t["signal_date"])]))


def fit_report(tr: pd.DataFrame, ind: dict, P: dict) -> dict:
    """How an idea fits the desk's two standing priorities, on core-list trades: its record in the market as it is
    today (same condition, and same condition and Bitcoin zone), and in how many of the four market conditions it wins
    in both periods. A condition counts as won with 58%+ wins and a +0.4% average trade on 15+ trades in the training
    years and 8+ on unseen data."""
    now = I.regime_now(ind)
    G, cut = P["grading"], pd.Timestamp(P["split"])
    tier_ = "wide" if tr is not None and len(tr) and "tier" in tr and (tr["tier"] == "wide").all() else "core"     # a wider-list strategy is judged on its own list
    t = bt.done(C.tier_of(tr, tier_)) if tr is not None and len(tr) else pd.DataFrame(columns=["ret", "signal_date", "condition"])
    if len(t):
        t = t.assign(zone=t["signal_date"].map(ind["market"]["btc_dist200"]).map(I.zone_of))
    def st(x):
        return {"trades": int(len(x)), "days": int(x["signal_date"].nunique()) if len(x) else 0, "win_rate": round(float((x["ret"] > 0).mean()), 3) if len(x) else None,
                "avg_ret": round(float(x["ret"].mean()), 4) if len(x) else None}
    def both(x):
        return {"train": st(x[x["signal_date"] < cut]), "unseen": st(x[x["signal_date"] >= cut])}
    won = lambda b: bool(b["train"]["trades"] >= 15 and b["unseen"]["trades"] >= 8 and min(b["train"]["win_rate"], b["unseen"]["win_rate"]) >= G["watch_win"]
                         and min(b["train"]["avg_ret"], b["unseen"]["avg_ret"]) > 0.004)
    per = {c: both(t[t["condition"] == c]) if len(t) else both(t) for c in I.CONDITIONS}
    wins = [c for c in I.CONDITIONS if won(per[c])]
    cur = per[now["condition"]]
    curz = both(t[(t["condition"] == now["condition"]) & (t["zone"] == now["zone"])]) if len(t) else both(t)
    kind = ("all-weather" if len(wins) >= 3 else "current market" if won(curz) or (won(cur) and now["zone"] == "bull") else "specialist" if wins else "none")
    pc = lambda b: (f"{100 * b['train']['win_rate']:.0f}% of {b['train']['trades']} in training, " if b["train"]["trades"] else "no training trades, ") + (f"{100 * b['unseen']['win_rate']:.0f}% of {b['unseen']['trades']} unseen" if b["unseen"]["trades"] else "no unseen trades")
    text = (f"Fit: in today's market ({now['label']}, {now['zone_label']}) {pc(curz)}; in {now['label']} overall {pc(cur)}. "
            f"Wins in {len(wins)} of 4 market conditions in both periods" + (f" ({', '.join(I.CONDITION_LABEL[c] for c in wins)})" if wins else "") + f": {kind}.")
    return {"kind": kind, "market_now": {k: now[k] for k in ("bar_date", "condition", "label", "zone", "zone_label")}, "current_condition": cur, "current_condition_and_zone": curz,
            "by_condition": per, "conditions_won": wins, "wins_current_market": bool(won(curz)), "text": text}


def payoff_report(tr: pd.DataFrame, ev: dict, spec: dict, P: dict) -> dict:
    """What an idea's trades offer for what they risk (3 Dec 2026, the payoff rule): the win rate its tickets need to
    break even after fees if every loser ran to its stop, what a trade earned per unit risked, and whether any of its
    A+ cells clears the rule. An idea that wins often but whose A+ cells all fail it is not a candidate."""
    t = tr[tr["condition"].isin(ev["market_conditions"])] if ev.get("market_conditions") and len(tr) else tr
    sid = spec["id"]
    cells = C.grade_table(C.tier_of(t, "core"), P["split"], P["grading"]).get(sid, {}) if len(t) else {}
    cells_w = C.grade_table_wide(C.tier_of(t, "wide"), {sid: cells}, P["grading"], own={sid: P["split"]} if C.wide_only(spec) else None).get(sid, {}) if len(t) else {}
    allc = list(cells.values()) + list(cells_w.values())
    ap = [c for c in allc if c.get("grade") == "A+"]
    ok = [c for c in ap if c.get("payoff") is not False]
    d = bt.done(t) if len(t) else t
    be = float(d["be"].median()) if len(d) and "be" in d and d["be"].notna().any() else None
    r_ = float(d["r_mult"].mean()) if len(d) and d["r_mult"].notna().any() else None
    w = float((d["ret"] > 0).mean()) if len(d) else None
    if be is None:
        text = ""
    else:
        text = (f"Payoff: its tickets need {100 * be:.0f}% wins to break even if every loser ran to the stop (it wins {100 * w:.0f}%) and a trade earned {r_:+.2f} of its risk."
                + ("" if not ap else f" {len(ok)} of its {len(ap)} A+ cells clear the payoff rule." if ok else
                   " None of its A+ cells clears the payoff rule (odds counted up to 83%): it needs a larger target or a closer stop, so it is set to watch."))
    return {"breakeven": None if be is None else round(be, 3), "avg_r": None if r_ is None else round(r_, 3), "aplus_cells": len(ap), "aplus_cells_with_payoff": len(ok), "text": text}


def quiet_report(tr: pd.DataFrame, ev: dict, spec: dict, P: dict, served: pd.DataFrame) -> dict:
    """An idea's A+ record on quiet days (3 Dec 2026, the quiet-day rule): days when fewer coins have an A+ setup,
    the book's and the idea's together, than the rule asks for. Setups on such days are held back unless the strategy's
    own quiet-day record clears the full A+ bar, so an idea meant for quiet markets is judged by exactly this record."""
    br = P.get("breadth") or {}
    K = int(br.get("min_coins") or 0)
    if not K or not len(tr):
        return {"text": ""}
    t = tr[tr["condition"].isin(ev["market_conditions"])] if ev.get("market_conditions") else tr
    sid = spec["id"]
    cells = C.grade_table(C.tier_of(t, "core"), P["split"], P["grading"])
    cells_w = C.grade_table_wide(C.tier_of(t, "wide"), cells, P["grading"], own={sid: P["split"]} if C.wide_only(spec) else None)
    C.payoff_grades(cells); C.payoff_grades(cells_w)
    setups = C.regrade(C.apply_grades(t, cells, cells_w), cells, cells_w, P["grading"])
    setups = setups[setups["grade"] == "A+"]             # its A+ setups, filled or not: a day's coin count is made of setups
    pre = served.attrs.get("pre_cut") if hasattr(served, "attrs") else None
    base = pre if pre is not None else served[["ticker", "signal_date"]]
    both = pd.concat([base, setups[["ticker", "signal_date"]]], ignore_index=True)
    counts = both.groupby("signal_date")["ticker"].nunique()                                  # coins with an A+ setup each day, the book's and the idea's together
    a = bt.done(setups)
    if not len(a):
        return {"text": "", "min_coins": K, "own_record": False, "_counts": counts}
    nd = a["signal_date"].map(counts).fillna(0)
    q = a[nd < K]
    cut = pd.Timestamp(P["split"])
    qa, qb = q[q["signal_date"] < cut], q[q["signal_date"] >= cut]
    f = lambda x: f"{100 * float((x['ret'] > 0).mean()):.0f}% of {len(x)}" if len(x) else "no trades"
    share = len(q) / len(a)
    # Its own quiet-day record is judged by the calibration's own test (calibrate.quiet_record, 4 Dec 2026), one coin
    # list at a time, so "a record of its own" here means the alerts will really be kept. Until then a looser test
    # stood here (66% of 40+ trades), and an idea could be told it had a record that the calibration would then refuse.
    settled = C.settled_trades(pd.to_datetime(pd.Series([both["signal_date"].max(), tr["signal_date"].max()])).max())    # the last signal the test can see
    own = sorted(tier for tier, x in q.groupby("tier") if C.quiet_record(x, 0.5, cut, P["grading"], settled)[0] == "exempt") if len(q) else []
    ok = bool(own)
    text = (f"Quiet days (fewer than {K} coins with an A+ setup, where the quiet-day rule holds setups back): {100 * share:.0f}% of its A+ trades; there it won {f(qa)} in training and {f(qb)} unseen"
            + (f", a record of its own ({' and '.join(own)} list) that keeps its alerts on such days." if ok
               else "; without a quiet-day record of its own (the full A+ bar on 40+ trades over 15+ days, both periods, still winning without its best tenth of days) those setups go to the watchlist."))
    return {"min_coins": K, "share": round(share, 3), "train": {"n": int(len(qa)), "win": round(float((qa["ret"] > 0).mean()), 3) if len(qa) else None},
            "unseen": {"n": int(len(qb)), "win": round(float((qb["ret"] > 0).mean()), 3) if len(qb) else None}, "own_record": ok, "own_lists": own, "text": text, "_counts": counts}


SENDABLE_MIN = 40        # an idea needs this many trades the book would let it send before its overlap means anything


def sendable_overlap(tr: pd.DataFrame, served: pd.DataFrame, quiet: dict, conditions: list | None = None) -> tuple[float, dict]:
    """Overlap with the book, counted on the trades the book would let this idea send (4 Dec 2026).

    With a quiet-day number in force, a setup on a day when fewer coins qualify goes to the watchlist unless the
    strategy has a quiet-day record of its own. Such trades are not new trades. Counted as new, they make every idea
    look unlike the book the moment the number rises: at 13 on the live book the book sends nothing on most days, so
    nearly any idea would measure under 70% overlap, be promoted, and then alert no more often than before, while the
    strategy book grew. So an idea without its own quiet-day record is measured on its busy-day trades only, and needs
    SENDABLE_MIN of them to be judged at all. For the same reason a specialist is measured only in the market conditions
    it would trade (`conditions`): until 4 Dec its trades everywhere else, which it never sends, counted as new.
    Returns (overlap, how it was measured)."""
    if conditions and "condition" in tr:
        tr = tr[tr["condition"].isin(conditions)]
    d = bt.done(tr)
    ov_all = overlap(tr, served)
    K, counts = int(quiet.get("min_coins") or 0), quiet.get("_counts")
    if not K or counts is None or quiet.get("own_record") or not len(d):
        return ov_all, {"min_coins": K or None, "judged_on": "all trades", "trades": int(len(d)), "overlap_all": round(ov_all, 3)}
    busy = d[d["signal_date"].map(counts).fillna(0) >= K]
    how = {"min_coins": K, "judged_on": "busy days", "trades": int(len(busy)), "all_trades": int(len(d)), "overlap_all": round(ov_all, 3)}
    if len(busy) < SENDABLE_MIN:
        return 1.0, {**how, "too_few": True}
    return overlap(busy, served), how


def overlap_text(ov: float, how: dict) -> str:
    if how.get("too_few"):
        return (f"only {how['trades']} of its {how['all_trades']} trades come on days the quiet-day rule lets the book trade ({how['min_coins']}+ coins with an A+ setup), "
                "too few to judge it by, and it has no quiet-day record of its own: the rest would go to the watchlist.")
    if how.get("judged_on") == "busy days":
        return (f"overlap with the trades the live book sends {100 * ov:.0f}%, counted on its {how['trades']} trades on days the quiet-day rule lets the book trade "
                f"({how['min_coins']}+ coins; over all {how['all_trades']} of its trades it reads {100 * how['overlap_all']:.0f}%, but its quiet-day setups would go to the watchlist).")
    return f"overlap with the trades the live book sends {100 * ov:.0f}%."


def cmd_test(spec_file, data_dir, state_dir, out_dir) -> dict:
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    spec = json.loads(pathlib.Path(spec_file).read_text())
    errs = rules.validate(spec)
    st = load_state(state_dir)
    P = S.load_params(st["params"])
    sig = rules.signature(spec)
    known = {**{k: (v.get("signature") or (rules.signature(v["spec"]) if v.get("spec") else None)) for k, v in st["research"].items()},
             **{k: rules.signature(v) for k, v in S.all_specs(P).items()}}
    for k, v in known.items():
        if v and k != spec.get("id") and v == sig:
            errs.append(f"same rules as {k}: change the idea, not the name")
    if spec.get("id") in st["research"]:
        errs.append(f"{spec.get('id')} is already in the research log: give a variant its own id")
    if spec.get("id") in S.builtin_specs():
        errs.append("that id belongs to a built-in strategy")
    if errs:
        res = {"ok": False, "errors": errs}
        print(json.dumps(res, indent=1))
        return res
    ind, w, part, meta = C.load_ind(data_dir, P)
    b = I.base_masks(ind)
    r = C.evaluate(spec, ind, P, b)
    tr = r.pop("_trades")
    served = served_trades(ind, P)
    quiet = quiet_report(tr, r, spec, P, served)
    ov, how = sendable_overlap(tr, served, quiet, r.get("market_conditions"))     # redundant only against trades the book actually sends, counted on the trades it would let this idea send
    quiet.pop("_counts", None)
    tr_n, te = r["train"], r["oos"]
    if r["enabled"] and how.get("too_few"):
        verdict = "watch"                 # passes, but nearly all of its trades come on quiet days, where it has no record of its own
    elif r["enabled"] and ov < 0.7:
        verdict = "candidate"
    elif r["enabled"]:
        verdict = "redundant"
    elif (tr_n.get("win_rate") or 0) >= 0.55 and (tr_n.get("profit_factor") or 0) >= 1.15 and (te.get("profit_factor") or 0) >= 1.0:
        verdict = "watch"
    else:
        verdict = "rejected"
    fit = fit_report(tr, ind, P)
    pay = payoff_report(tr, r, spec, P)
    if verdict == "candidate" and pay["aplus_cells"] and not pay["aplus_cells_with_payoff"]:
        verdict = "watch"                 # wins often, but its target is too small for its stop: a job for a variant or the tuner, not for the book
    f = lambda s: f"{100 * s['win_rate']:.0f}% of {s['trades']} (PF {s.get('profit_factor')}, avg {100 * s['avg_ret']:+.1f}%)" if s.get("trades") else "no trades"
    wd = r.get("wide") or {}
    summary = (f"Training {f(tr_n)}; unseen {f(te)}; " + (f"wider list {f(wd)}; " if wd.get("trades") else "")
               + f"{overlap_text(ov, how)} {r['reason']} {pay['text']} {quiet['text']} {fit['text']}")
    rid = spec["id"]
    doc = {"id": rid, "spec": spec, "signature": sig, "about": spec.get("about"), "verdict": verdict, "summary": summary, "tested_at": C.now_iso(), "family": spec.get("family"),
           "payoff": {k: v for k, v in pay.items() if k != "text"}, "quiet_days": {k: v for k, v in quiet.items() if k != "text"}, "sendable": how,
           "label": spec.get("label"), "params": r["params"], "market_conditions": r["market_conditions"], "mode": r["mode"],
           "fit": fit, "source": spec.get("source"), "own_design": "own design" in str((spec.get("source") or {}).get("title", "")).lower()}
    result = {"id": f"{rid}-{C.now_iso()[:10]}", "idea": rid, "tested_at": C.now_iso(), "verdict": verdict, "overlap": round(ov, 3), "sendable": how,
              **{k: r[k] for k in ("label", "family", "params", "enabled", "mode", "market_conditions", "reason", "checks", "train", "oos", "by_condition", "yearly", "rules")}}
    C.write_docs_coll(out, [("research", rid, doc), ("research_results", result["id"], result)])
    res = {"ok": True, "id": rid, "verdict": verdict, "summary": summary, "fit": fit, "by_condition": r["by_condition"], "params": r["params"], "yearly": r["yearly"]}
    (out / "result.json").write_text(json.dumps(C.clean(res), indent=1))
    print(json.dumps(C.clean(res), indent=1))
    return res


STATES_HOW_TO_READ = ("Training years only: unseen data is hidden so a design built from this screen still gets a fresh test. A state is worth "
                      "a design only if it wins by trade AND by signal day on many separate days. Write the design down (the 'rule' text as a "
                      "condition) before you test it, test it once, and do not reshape it after reading its unseen result.")


def states_row(name: str, rule: str, xa: pd.DataFrame, da: pd.Series) -> dict:
    """One state's training-years record (no unseen field, ever: regression test 47)."""
    return {"state": name, "rule": rule, "train_n": int(len(xa)), "train_win": round(float((xa["ret"] > 0).mean()), 3), "train_avg": round(float(xa["ret"].mean()), 4),
            "train_days": int(len(da)), "train_day_win": round(float((da > 0).mean()), 3)}


def states_standouts(rows: list) -> list:
    """States that win in the training years by trade and by signal day, on 15+ separate days."""
    return sorted([r for r in rows if r["train_win"] >= 0.64 and r["train_avg"] > 0.004 and r["train_day_win"] >= 0.58 and r["train_days"] >= 15],
                  key=lambda r: (-r["train_win"], -r["train_days"]))


def revives_retired(cand_sigs: set, retired_sigs: dict, share: float = 0.9, min_n: int = 20):
    """A candidate that holds 90%+ of a retired strategy's (coin, day) signals brings that signal back under a new id
    (10 Dec 2026: R_OWN1209B_SENTIMENT_PINNED_WASHED_CORE held every signal of the retired
    R_OWN1208B_FEAR_SEVEN_CLOSES_WASHED_CORE and passed the promotion check twice). Returns (retired id, share) or None."""
    best = None
    for rid, rs in retired_sigs.items():
        if len(rs) < min_n:
            continue
        sh = len(cand_sigs & rs) / len(rs)
        if sh >= share and (best is None or sh > best[1]):
            best = (rid, round(sh, 3))
    return best


def cmd_states(spec_file, data_dir, out_dir) -> dict:
    """Bucket a simple trade's results by market and coin state, in the TRAINING YEARS ONLY (10 Dec 2026, lessons 178
    and 186: a design read from a screen that showed unseen results has no fresh unseen record, and three strategies
    built that way were retired on 9 Dec). Unseen data is never shown here; the design meets it once, in the test."""
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    spec = json.loads(pathlib.Path(spec_file).read_text())
    errs = rules.validate(spec)
    if errs:
        print(json.dumps({"ok": False, "errors": errs}))
        return {"ok": False}
    P = S.load_params(None)
    ind, *_ = C.load_ind(data_dir, P)
    plan = rules.build_plan(spec, ind, P, I.base_masks(ind), name=spec["id"])
    t = bt.done(bt.simulate(plan, ind, P["costs"], manage=P.get("manage")))
    if t.empty:
        print(json.dumps({"ok": True, "trades": 0}))
        return {"ok": True, "trades": 0}
    cut = pd.Timestamp(P["split"])
    a, o = t[t["signal_date"] < cut], t[t["signal_date"] >= cut]
    rows = []

    def add(name, rule, ma, mo=None):
        xa = a[ma]
        if len(xa) < 25:
            return
        da = xa.groupby("signal_date")["ret"].mean()
        rows.append(states_row(name, rule, xa, da))
    for c in I.CONDITIONS:
        add(I.CONDITION_LABEL[c], f'market_conditions: ["{c}"]', a["condition"] == c)
    add("Core list coins", "is_core > 0.5", a["tier"] == "core")
    add("Wider list coins", "is_core < 0.5", a["tier"] == "wide")
    for f in STATE_FEATURES:
        if f not in t or t[f].notna().sum() < 60:
            continue
        qs = a[f].quantile([0.2, 0.4, 0.6, 0.8]).values
        edges = [-np.inf, *qs, np.inf]
        for lo, hi in zip(edges[:-1], edges[1:]):
            name = f"{f} " + (f"<= {hi:.4g}" if not np.isfinite(lo) else f"> {lo:.4g}" if not np.isfinite(hi) else f"{lo:.4g} to {hi:.4g}")
            rule = (f"{f} <= {hi:.4g}" if not np.isfinite(lo) else f"{f} > {lo:.4g}" if not np.isfinite(hi) else f"{f} > {lo:.4g} and {f} <= {hi:.4g}")
            add(name, rule, (a[f] > lo) & (a[f] <= hi))
    base = {"train": bt.stats(a), "unseen": "hidden: the design meets unseen data once, in the test"}
    stand = states_standouts(rows)
    res = {"ok": True, "base": base, "standouts": stand[:15], "states": rows, "unseen_hidden": True,
           "how_to_read": STATES_HOW_TO_READ}
    (out / "states.json").write_text(json.dumps(C.clean(res), indent=1))
    print(json.dumps(C.clean({"base": {k: {x: v.get(x) for x in ("trades", "win_rate", "avg_ret", "profit_factor")} for k, v in base.items()}, "standouts": stand[:15], "n_states": len(rows)}), indent=1))
    return res


BOOK_MAX_KB = C.BOOK_MAX_KB   # no single document of the strategy book may pass this; promotion stops before one could
BOOK_WARN_KB = 150       # the nightly review warns from here (learn.capacity; book.MAIN_WARN_KB since 4 Dec 2026)


def book_kb(P: dict) -> float:
    """The largest single document the book would be stored as. Since 3 Dec 2026 the book is stored in parts
    (engine/book.py) that split again as it grows, so the brake no longer caps how many strategies it holds."""
    from . import book
    return book.largest_kb("strategy", "params", C.clean(P))


def today_rank(r: dict, now: dict) -> int:
    """Promotion order, the user's standing priority (set right on 3 Dec 2026; from 2 Dec today's market had come
    first): at most three candidates join the book a run, so 0 = strategies that win in three or more of the four
    market conditions in both periods, 1 = strategies that win in today's condition and Bitcoin zone, 2 = today's
    condition, 3 = the rest; each group oldest first. The today's-market ranks are judged from the idea's own test and
    only while the market is still the one it was tested in; an all-weather record does not depend on the day."""
    f = r.get("fit") or {}
    if f.get("kind") == "all-weather" or len(f.get("conditions_won") or []) >= 3:
        return 0
    m = f.get("market_now") or {}
    if m.get("condition") != now.get("condition"):
        return 3

    def good(x):
        a, b = (x or {}).get("train") or {}, (x or {}).get("unseen") or {}
        return bool(a.get("trades", 0) >= 10 and b.get("trades", 0) >= 5 and (a.get("win_rate") or 0) >= 0.66 and (b.get("win_rate") or 0) >= 0.66
                    and (a.get("avg_ret") or 0) > 0.004 and (b.get("avg_ret") or 0) > 0)
    if m.get("zone") == now.get("zone") and good(f.get("current_condition_and_zone")):
        return 1
    return 2 if good(f.get("current_condition")) else 3


CROWD = dict(drop=0.10, win=0.58, avg=0.004, min_n=40)   # the danger-zone rule: no real edge = under +0.4% a trade and either a loss or under 58% wins


def _aplus(cells: dict, cells_w: dict) -> set:
    return {("core", c) for c, v in (cells or {}).items() if v.get("grade") == "A+"} | {("wide", c) for c, v in (cells_w or {}).items() if v.get("grade") == "A+"}


def zone_records(tr: pd.DataFrame, ap: set, zone: pd.Series | None = None) -> list:
    """The record of a strategy's A+ trades (ap = its A+ (list, condition) cells) without their best tenth of signal
    days, on each coin list as a whole (zone None) and in every Bitcoin zone, wherever there are 40+ settled trades.
    "fails" is the danger-zone rule: no real edge = under +0.4% a trade and either a loss or under 58% wins."""
    if not ap or tr is None or not len(tr):
        return []
    x = bt.done(tr[[(t, c) in ap for t, c in zip(tr["tier"], tr["condition"])]])
    if "reason" in x:
        x = x[x["reason"] != "mark"]
    last = zone.index[-1] if zone is not None and len(zone) else (x["signal_date"].max() if len(x) else None)
    if last is not None:
        x = x[x["signal_date"] <= pd.Timestamp(last) - pd.Timedelta(days=7)]          # settled trades, as the zone test reads them
    if len(x) < CROWD["min_n"]:
        return []
    zx = x["signal_date"].map(zone).map(lambda v: I.zone_of(v) if pd.notna(v) else None) if zone is not None else pd.Series(None, index=x.index)
    out = []
    for tier, gt in x.groupby("tier"):
        groups = [(None, gt)] + [(z, g) for z, g in gt.groupby(zx.loc[gt.index]) if z is not None]
        for z, g in groups:
            if len(g) < CROWD["min_n"]:
                continue
            y = C.without_best_days(g, CROWD["drop"])
            if not len(y):
                continue
            w, a = float((y["ret"] > 0).mean()), float(y["ret"].mean())
            out.append({"tier": tier, "zone": z, "n": int(len(g)), "days": int(g["signal_date"].nunique()), "win": w, "avg": a,
                        "fails": bool(a < CROWD["avg"] and (a <= 0 or w < CROWD["win"]))})          # exactly the danger-zone rule (calibrate.ZONE_RULE)
    return out


def crowded(tr: pd.DataFrame, cells: dict, cells_w: dict, zone: pd.Series | None = None) -> tuple:
    """A strategy's A+ trades must still win and make money without their best tenth of signal days, on each coin list
    (core, wider) as a whole and in every Bitcoin zone where it trades often (40+ settled trades): the test the danger
    zones and their exemptions use, judged the same way (per list, settled trades only). On 2 Dec 2026 a tuned
    Whole-Market Washout won 72-75% in both periods, but in the 0-10% zone its 1,027 A+ trades came on 11 days and lost
    1.1% a trade without the best of them; in a test recalibration that blocked the zone for the whole book.
    Returns (reason or None, failing (list, zone) pairs, lists whose whole A+ record fails)."""
    bad, whole, why = [], [], []
    for r in zone_records(tr, _aplus(cells, cells_w), zone):
        if not r["fails"]:
            continue
        tier, z = r["tier"], r["zone"]
        (whole.append(tier) if z is None else bad.append((tier, z)))
        where = f"the {'core' if tier == 'core' else 'wider'} list" + ("" if z is None else f" in the {I.ZONE_LABEL.get(z, z)} zone")
        why.append(f"on {where} its A+ trades ({r['n']} on {r['days']} days) win {100 * r['win']:.0f}% at {100 * r['avg']:+.2f}% a trade "
                   f"without their best tenth of days (no real edge: under +{100 * CROWD['avg']:.1f}% a trade and a loss or under {100 * CROWD['win']:.0f}% wins)")
    if not (bad or whole):
        return None, [], []
    return "; ".join(why), [p for p in bad if p[0] not in whole], whole


def lifts(pair_bars: list, recs: list) -> list:
    """The standing zone bars that can be lifted: only those whose held-back A+ trades are judged (40+ settled trades)
    and pass the danger-zone rule. A bar with too few trades to judge stays: a bar is lifted on evidence, never for the
    lack of it (3 Dec 2026: the first re-derivation would have lifted Whole-Market Washout's bar in the zone where it
    won 30% at -8.8% a trade, because a list whose whole record failed was not read zone by zone)."""
    ok = {f"{r['tier']}|{r['zone']}" for r in recs if r["zone"] is not None and not r["fails"]}
    return sorted(x for x in (pair_bars or []) if x in ok)


def without_zones(spec: dict, bad: list, whole: list | None = None) -> dict:
    """The same spec, barred from each (coin list, Bitcoin zone) where its trades fail, and from a whole coin list
    whose record fails; one condition each, on btc_dist200 and is_core (zone_of: lo < d <= hi)."""
    lim = {z[0]: (z[1], z[2]) for z in I.ZONES}
    conds = list(spec.get("conditions") or [])
    other = {"core": "is_core < 0.5", "wide": "is_core > 0.5"}
    for tier in whole or []:
        conds.append(other[tier])
    for tier, z in bad:
        lo, hi = lim[z]
        out_ = f"btc_dist200 > {hi}" if z == "deep" else f"btc_dist200 <= {lo}" if z == "bull" else f"btc_dist200 <= {lo} or btc_dist200 > {hi}"
        conds.append(f"{other[tier]} or {out_}")
    return {**spec, "conditions": conds}

def infer_bars(spec: dict) -> list:
    """Zone bars written into a rule without a record. On 2 and 3 Dec 2026 a promotion that barred a candidate from a
    zone appended the bar's condition and kept no note of it, so the audit could neither lift it nor tell it from the
    rule itself. A bar is recognised by the exact condition without_zones writes for one (list, zone) pair; a
    whole-list bar cannot be told from a rule that is simply limited to one list, so only pairs are read back."""
    conds = list((spec or {}).get("conditions") or [])
    found = []
    for tier in ("core", "wide"):
        for name, *_ in I.ZONES:
            c = without_zones({"conditions": []}, [(tier, name)])["conditions"]
            if len(c) == 1 and c[0] in conds:
                found.append(f"{tier}|{name}")
    return sorted(found)


def strip_bars(spec: dict, zone_bars: list | None) -> dict:
    """The rule without the zone bars recorded for it (each bar is one condition appended by without_zones)."""
    if not zone_bars:
        return spec
    pairs = [tuple(x.split("|")) for x in zone_bars if not x.endswith("|all")]
    whole = [x.split("|")[0] for x in zone_bars if x.endswith("|all")]
    added = without_zones({"conditions": []}, pairs, whole)["conditions"]
    conds = list(spec.get("conditions") or [])
    for c in added:
        if c in conds:
            conds.remove(c)
    return {**spec, "conditions": conds}



MIN_FILL_RATE = 0.20       # a candidate's A+ bids must fill at least this often (4 Dec 2026; the live book's lowest is about 30%)
ACCOUNT_WIN_TOL = 0.0025   # the account check forgives a win-rate change this small (about two trades in 800)
ACCOUNT_GAIN_MIN = 0.01    # passing on money needs this much more end capital in at least one period (9 Dec 2026; 0.1% on 8 Dec)


def fill_report(spec: dict, params: dict, market_conditions: list, cells: dict, cells_w: dict, ind: dict, P: dict, b: dict) -> dict:
    """How often a candidate's A+ tickets fill, and how many coins it flags on a signal day (4 Dec 2026). The backtest
    and the account replay see filled trades only, but every A+ ticket is an order the owner places, and on Coinbase a
    resting buy holds its cash until it fills or expires. Five standing-order designs of 4 Dec passed every test with
    bids that filled 5 to 8% of the time and a median of 4 to 30 coins a signal day: replayed with the cash those
    bids hold, none of them made the account better."""
    sp = {**spec, "params": {**(spec.get("params") or {}), **(params or {})}, "grid": {}}
    t = bt.simulate(rules.build_plan(sp, ind, P, b, name=spec["id"]), ind, P["costs"], include_unfilled=True)
    if not len(t):
        return {"signals": 0, "fill_rate": None, "per_day_median": 0}
    if market_conditions:
        t = t[t["condition"].isin(market_conditions)]
    grade = {("core", c): (v or {}).get("grade") for c, v in (cells or {}).items()}
    grade.update({("wide", c): (v or {}).get("grade") for c, v in (cells_w or {}).items()})
    t = t[[grade.get((x, c)) == "A+" for x, c in zip(t["tier"], t["condition"])]]
    if not len(t):
        return {"signals": 0, "fill_rate": None, "per_day_median": 0}
    return {"signals": int(len(t)), "fill_rate": round(float(t["filled"].mean()), 3),
            "per_day_median": float(t.groupby("signal_date")["ticker"].nunique().median())}


def account_verdict(base: dict, trial: dict, tol: float = ACCOUNT_WIN_TOL) -> tuple[bool, str]:
    """The account check every candidate passes before it joins the book (4 Dec 2026; operating rules 9 and 16, lesson
    109: the account replay is the third test). `base` and `trial` are the recalibration's account_replay without and
    with the candidate ({"training_only": {...}, "unseen_only": {...}}). Win rate first: it may not cost the account
    more than `tol` of win rate in either period; and it has to earn its place: a higher win rate in both periods, or
    no less end capital in both. On 4 Dec the hunt lead promoted that morning cost 0.7 points in training and changed
    nothing on unseen data, and four of five standing-order designs lost win rate or money in both periods."""
    per = (("training_only", "training years"), ("unseen_only", "unseen data"))
    try:
        wb = {k: float(base[k]["win_rate"]) for k, _ in per}; wt = {k: float(trial[k]["win_rate"]) for k, _ in per}
        cb = {k: float(base[k]["end_capital"]) for k, _ in per}; ct = {k: float(trial[k]["end_capital"]) for k, _ in per}
    except (KeyError, TypeError, ValueError):
        return False, "the account replay could not be read, so it waits for the next run"
    fig = "; ".join(f"{lbl} {100 * wb[k]:.2f}% and ${cb[k]:,.0f} without it, {100 * wt[k]:.2f}% and ${ct[k]:,.0f} with it" for k, lbl in per)
    lost = [lbl for k, lbl in per if wt[k] < wb[k] - tol]
    if lost:
        return False, f"the account replay wins less often with it on {' and '.join(lost)} ({fig})"
    # 8 Dec 2026: no less end capital in both periods earns a place only with more in at least one of them. A tie is
    # not a reason: R_OWN1207B_BTC_SLIDE_NO_RELIEF was promoted on 7 Dec with the replay identical with and without it,
    # because the zone blocked all but one new coin-day of its record. 9 Dec 2026: "more" is ACCOUNT_GAIN_MIN (1%), not
    # 0.1%: R_OWN1208B_FEAR_PERSISTS_WASHED_CORE passed on 8 Dec with the training years identical to the dollar and
    # $28 (+0.25%) more on unseen data at the same win rate, less than one trade's worth: a near-tie adds only size and noise.
    if all(wt[k] >= wb[k] + tol for k, _ in per) or (all(ct[k] >= cb[k] for k, _ in per) and any(ct[k] >= cb[k] * (1 + ACCOUNT_GAIN_MIN) for k, _ in per)):
        return True, f"the account replay is no worse with it ({fig})"
    if all(abs(ct[k] - cb[k]) < 0.001 * max(cb[k], 1.0) and abs(wt[k] - wb[k]) < tol for k, _ in per):
        return False, f"the account replay is the same with and without it: it adds no trade the account would take ({fig})"
    if all(ct[k] >= cb[k] for k, _ in per):
        return False, (f"the account replay is barely better with it: under {100 * ACCOUNT_GAIN_MIN:.0f}% more end capital in either period and no higher win rate in both, "
                       f"less than a trade's worth ({fig})")
    return False, f"the account replay is no better with it in either period ({fig})"


def cmd_promote(data_dir, state_dir, out_dir, account_check: bool = True) -> dict:
    """Candidates join the live book: parameters, market conditions and their win-odds cells are added to strategy/params."""
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    st = load_state(state_dir)
    P = S.load_params(st["params"])
    cands = [r for r in st["research"].values() if r.get("verdict") == "candidate" and r.get("spec") and r["id"] not in (P.get("custom") or {})
             and r["id"] not in (P.get("retired") or {})]        # a retired strategy never comes back through the side door
    if not cands:
        res = {"promoted": [], "note": "No new candidate waiting for promotion."}
        print(json.dumps(res))
        return res
    ind, *_ = C.load_ind(data_dir, P)
    b, promoted, notes = I.base_masks(ind), [], []
    now = I.regime_now(ind)
    held_docs = []
    acct = {"base": None} if account_check else None      # the account replay without the candidate, worked out once
    ret_sigs = None                                        # retired strategies' signals, worked out once (revives_retired)
    for r in sorted(cands, key=lambda r: (today_rank(r, now), str(r.get('tested_at')))):
        if len(promoted) >= 3:
            break
        ev = C.evaluate(r["spec"], ind, P, b)
        tr = ev.pop("_trades")
        if not ev["enabled"]:
            notes.append(f"{r['id']}: no longer passes on today's data ({ev['reason']})")
            continue
        if ev["market_conditions"]:
            tr = tr[tr["condition"].isin(ev["market_conditions"])]
        cells = C.grade_table(C.tier_of(tr, "core"), P["split"], P["grading"]).get(r["id"], {})
        cells_w = C.grade_table_wide(C.tier_of(tr, "wide"), {r["id"]: cells}, P["grading"], own={r["id"]: P["split"]} if C.wide_only(r["spec"]) else None).get(r["id"], {})
        if not any(c.get("grade") in ("A+", "A") for c in (list(cells.values()) + (list(cells_w.values()) if C.wide_only(r["spec"]) else []))):
            notes.append(f"{r['id']}: passes the bar but none of its condition cells grades A or A+, so it would never alert")
            continue
        C.payoff_grades({r["id"]: cells}); C.payoff_grades({r["id"]: cells_w})         # the payoff rule (3 Dec 2026), as the calibration applies it
        allc = list(cells.values()) + list(cells_w.values())
        if any(c.get("grade_win") == "A+" for c in allc) and not any(c.get("grade") == "A+" for c in allc):
            bes = [c["be"] for c in allc if c.get("grade_win") == "A+" and c.get("be") is not None]
            why = (f"its A+ cells win often but none clears the payoff rule: its tickets need about {100 * min(bes):.0f}% wins to break even if every loser ran to the stop" if bes
                   else "none of its A+ cells clears the payoff rule")
            notes.append(f"{r['id']}: held back, {why}; set to watch (a larger target or a closer stop can bring it back through the tuner).")
            held_docs.append(("research", r["id"], {**r, "verdict": "watch", "promotion_hold": why, "promotion_hold_at": C.now_iso()}))
            continue
        zs = ind["market"]["btc_dist200"]
        base_spec = r["spec"]
        crowd, bad_zones, whole = crowded(tr, cells, cells_w, zs)
        all_bad = bool(whole) and set(whole) >= set(tr["tier"].unique())
        if crowd and not all_bad:
            # bar it from the lists and zones where it fails and judge it again; it joins only if it still passes everything
            spec2 = without_zones(r["spec"], bad_zones, whole)
            ev2 = C.evaluate(spec2, ind, P, b)
            tr2 = ev2.pop("_trades")
            if ev2["enabled"]:
                if ev2["market_conditions"]:
                    tr2 = tr2[tr2["condition"].isin(ev2["market_conditions"])]
                cells2 = C.grade_table(C.tier_of(tr2, "core"), P["split"], P["grading"]).get(r["id"], {})
                cells_w2 = C.grade_table_wide(C.tier_of(tr2, "wide"), {r["id"]: cells2}, P["grading"], own={r["id"]: P["split"]} if C.wide_only(spec2) else None).get(r["id"], {})
                C.payoff_grades({r["id"]: cells2}); C.payoff_grades({r["id"]: cells_w2})
                c2, _, _ = crowded(tr2, cells2, cells_w2, zs)
                if c2 is None and any(c.get("grade") in ("A+", "A") for c in (list(cells2.values()) + list(cells_w2.values()))):
                    notes.append(f"{r['id']}: barred where it fails ({crowd}); without those trades the strategy still passes every check.")
                    r = {**r, "spec": spec2, "_zone_bars": [f"{t}|{z}" for t, z in bad_zones] + [f"{t}|all" for t in whole]}
                    ev, tr, cells, cells_w, crowd = ev2, tr2, cells2, cells_w2, None
        if crowd:
            notes.append(f"{r['id']}: held back, {crowd}, so it would drag that record down for the whole book; set to watch, so it is re-tested at the weekly recalibration and never blocks the queue.")
            held_docs.append(("research", r["id"], {**r, "verdict": "watch", "promotion_hold": crowd, "promotion_hold_at": C.now_iso()}))
            continue
        if ret_sigs is None:
            ret_sigs = {}
            for rid in (P.get("retired") or {}):
                spec_r = ((st["research"].get(rid) or {}).get("spec") or ((P.get("custom") or {}).get(rid) or {}).get("spec"))
                if not spec_r:
                    continue
                try:
                    evr = C.evaluate(spec_r, ind, P, b)
                    trr = evr.pop("_trades")
                    if evr.get("market_conditions") and len(trr):
                        trr = trr[trr["condition"].isin(evr["market_conditions"])]
                    ret_sigs[rid] = set(zip(trr["ticker"], trr["signal_date"])) if len(trr) else set()
                except Exception:
                    continue
        rev = revives_retired(set(zip(tr["ticker"], tr["signal_date"])), ret_sigs)
        if rev:
            why = (f"its signals hold {100 * rev[1]:.0f}% of the retired {rev[0]}'s, so promoting it would bring a retired signal back under a new id "
                   "(a fresh form needs prices no design choice has seen, plan rule 23)")
            notes.append(f"{r['id']}: held back, {why}; set to watch.")
            held_docs.append(("research", r["id"], {**r, "verdict": "watch", "promotion_hold": why, "promotion_hold_at": C.now_iso(), "revives": rev[0]}))
            continue
        fr = fill_report(r["spec"], ev["params"], ev["market_conditions"], cells, cells_w, ind, P, b)
        if fr["fill_rate"] is not None and fr["fill_rate"] < MIN_FILL_RATE:
            why = (f"its A+ bids fill {100 * fr['fill_rate']:.0f}% of the time ({fr['signals']} signals, a median {fr['per_day_median']:g} coins a signal day), under "
                   f"{100 * MIN_FILL_RATE:.0f}%: every unfilled ticket holds the account's cash while it rests, which the backtest cannot see")
            notes.append(f"{r['id']}: held back, {why}; set to watch.")
            held_docs.append(("research", r["id"], {**r, "verdict": "watch", "promotion_hold": why, "promotion_hold_at": C.now_iso(), "fill": fr}))
            continue
        trial = json.loads(json.dumps(P, default=str))
        trial.setdefault("custom", {})[r["id"]] = {"spec": r["spec"], "promoted_at": C.now_iso(), **({"zone_bars": r["_zone_bars"], "base_spec": base_spec} if r.get("_zone_bars") else {})}
        trial["strategies"][r["id"]] = {"enabled": True, "params": ev["params"], "market_conditions": ev["market_conditions"], "mode": ev["mode"]}
        trial.setdefault("grade_table", {})[r["id"]] = cells
        trial.setdefault("grade_table_wide", {})[r["id"]] = cells_w
        if acct is not None:
            if acct.get("base") is None:
                acct["base"] = C.run_backtest(data_dir, P)[1].get("grading", {}).get("account_replay")
            P_bt, rep_bt = C.run_backtest(data_dir, trial)
            acct_trial = rep_bt.get("grading", {}).get("account_replay")
            # the replay regroups agreeing strategies (calibrate.nested_groups); the promoted book carries the same groups,
            # so a candidate nested in a live strategy never earns the two-strategy bonus before the next recalibration
            trial["confluence_groups"] = dict(P_bt.get("confluence_groups") or {})
            ok_acct, why_acct = account_verdict(acct["base"] or {}, acct_trial or {})
            if not ok_acct:
                notes.append(f"{r['id']}: held back, {why_acct}; set to watch.")
                held_docs.append(("research", r["id"], {**r, "verdict": "watch", "promotion_hold": why_acct, "promotion_hold_at": C.now_iso(), "fill": fr}))
                continue
            notes.append(f"{r['id']}: {why_acct}.")
        kb = book_kb(trial)
        if kb > BOOK_MAX_KB:
            notes.append(f"{r['id']}: passes, but one document of the strategy book would grow to {kb:.0f} KB, over the {BOOK_MAX_KB} KB safety line, "
                         "so promotion waits until another of its growing keys is stored in parts (engine/book.py LAYOUT); the candidate keeps its place in the queue.")
            break
        P = trial
        promoted.append(r["id"])
        if acct is not None:
            acct["base"] = acct_trial            # the next candidate is judged against the book with this one in it
        aplus_ = [c for c, v in cells.items() if v.get("grade") == "A+"] + [f"{c} (wider list)" for c, v in cells_w.items() if v.get("grade") == "A+"]
        notes.append(f"{r['id']} promoted: {ev['reason']} A+ in: " + (", ".join(aplus_) or "none yet (watchlist grade)"))
    res = {"promoted": promoted, "held_back": [d[1] for d in held_docs], "note": " ".join(notes) or "No candidate passed today."}
    docs = list(held_docs)
    if promoted:
        P["rev"] = int(P.get("rev", 0)) + 1
        docs.append(("strategy", "params", P))
    if docs:
        C.write_docs_coll(out, docs)
    (out / "promote_report.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return res


def cmd_audit(data_dir, state_dir, out_dir) -> dict:
    """Every promoted strategy is held to the danger-zone rule list by list and zone by zone, every run. Where its A+
    trades have no real edge without their best tenth of signal days in a Bitcoin zone (40+ settled trades; under
    +0.4% a trade and either a loss or under 58% wins), it is barred from that zone on that coin list, so no strategy
    can drag a zone down for the whole book. A standing bar is judged again every run on the trades it holds back and
    lifted when they pass the same rule (never for lack of trades). A list whose whole A+ record fails is named for the
    review, never switched off here (the recalibration and the paper grading own that)."""
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    st = load_state(state_dir)
    P = S.load_params(st["params"])
    ind, *_ = C.load_ind(data_dir, P)
    b = I.base_masks(ind)
    zs = ind["market"]["btc_dist200"]
    barred, unbarred, flagged, rows, noted = [], [], [], [], []
    for sid, c in sorted((P.get("custom") or {}).items()):
        rec = (P.get("strategies") or {}).get(sid) or {}
        if not rec.get("enabled"):
            continue
        spec = (c or {}).get("spec") or c
        recorded = sorted((c or {}).get("zone_bars") or [])
        inferred = [] if recorded else infer_bars(spec)                                  # bars of 2-3 Dec that were never recorded
        old_bars = recorded or inferred
        keep_whole = [x.split("|")[0] for x in old_bars if x.endswith("|all")]          # a whole-list bar set at promotion stays
        pair_bars = [x for x in old_bars if not x.endswith("|all")]
        base = (c or {}).get("base_spec") or strip_bars(spec, old_bars)                 # the rule before any zone bar
        cells, cells_w = (P.get("grade_table") or {}).get(sid, {}), (P.get("grade_table_wide") or {}).get(sid, {})

        def trades(sp):
            plan = rules.build_plan({k: v for k, v in sp.items() if k != "market_conditions"}, ind, P, b, rec.get("params") or spec.get("params") or {}, name=sid)
            t = bt.done(bt.simulate(plan, ind, P["costs"], manage=P.get("manage")))
            return t[t["condition"].isin(rec["market_conditions"])] if rec.get("market_conditions") and len(t) else t
        try:
            tr = trades(spec)                                                           # the rule as it trades today, bars included
            why, bad, whole = crowded(tr, cells, cells_w, zs)                           # pairs that fail now, read as at promotion
            lift = []
            if pair_bars:
                held_spec = without_zones(base, [], keep_whole)                         # with the trades the pair bars hold back
                held = trades(held_spec)
                if len(held):
                    cb = C.grade_table(C.tier_of(held, "core"), P["split"], P["grading"]).get(sid, {})
                    cwb = C.grade_table_wide(C.tier_of(held, "wide"), {sid: cb}, P["grading"], own={sid: P["split"]} if C.wide_only(held_spec) else None).get(sid, {})
                    lift = lifts(pair_bars, zone_records(held, _aplus(cells, cells_w) | _aplus(cb, cwb), zs))   # A+ with or without the bars
        except Exception as e:
            rows.append({"id": sid, "error": str(e)})
            continue
        if whole:
            flagged.append({"id": sid, "lists": whole, "why": why})          # reported, never switched off here
        bars = sorted((set(old_bars) - set(lift)) | {f"{t}|{z}" for t, z in bad})
        if bars == old_bars:
            if inferred:                                                                 # nothing to change, but now on record
                P["custom"][sid] = {**c, "zone_bars": bars, "base_spec": base, "zone_bars_at": C.now_iso()}
                noted.append({"id": sid, "zones": bars})
            continue
        new = without_zones(base, [tuple(x.split("|")) for x in bars if not x.endswith("|all")], keep_whole)
        entry = {**c, "spec": new, "zone_bars_at": C.now_iso()}
        if bars:
            entry.update({"zone_bars": bars, "base_spec": base})
        else:
            entry.pop("zone_bars", None)
            entry.pop("base_spec", None)
        P["custom"][sid] = entry
        added, lifted = sorted(set(bars) - set(old_bars)), sorted(set(old_bars) - set(bars))
        if added:
            barred.append({"id": sid, "zones": added, "why": why})
        if lifted:
            unbarred.append({"id": sid, "zones": lifted})
    res = {"barred": barred, "unbarred": unbarred, "flagged": flagged, "errors": [r for r in rows if r.get("error")],
           "note": (f"{len(barred)} strategies barred from zones where their A+ trades fail without their best days: "
                    + "; ".join(f"{x['id']} ({', '.join(x['zones'])})" for x in barred) if barred else "No strategy fails in any Bitcoin zone.")
           + (f" Bars lifted (the trades they held back pass the danger-zone rule): "
              + "; ".join(f"{x['id']} ({', '.join(x['zones'])})" for x in unbarred) + "." if unbarred else "")
           + (f" Bars found in rules and put on record (set at promotion on 2 or 3 Dec, judged like any bar from now on): "
              + "; ".join(f"{x['id']} ({', '.join(x['zones'])})" for x in noted) + "." if noted else "")
           + (f" Whole record fails without its best days: {', '.join(x['id'] for x in flagged)}." if flagged else ""),
           "recorded": noted}
    if barred or unbarred or noted:
        P["rev"] = int(P.get("rev", 0)) + 1
        C.write_docs_coll(out, [("strategy", "params", P)])
    (out / "audit.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return res


SERVED_SINCE = "2026-12-02T05:00:00Z"      # from this engine on, redundancy is judged against served trades only


def cmd_rejudge(data_dir, state_dir, out_dir, limit: int = 15) -> dict:
    """Ideas called redundant before 2 Dec 2026 were judged against every live strategy's trades, including trades the
    book never sends (cells below A+, danger zones). Re-judge them against the trades the book actually sends, once each:
    an idea that passed every live-trading check and now overlaps under 70% becomes a candidate for promotion."""
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    st = load_state(state_dir)
    P = S.load_params(st["params"])
    todo = sorted((k for k, v in st["research"].items() if v.get("verdict") == "redundant" and v.get("spec") and not v.get("rejudged_at")
                   and str(v.get("tested_at") or "") < SERVED_SINCE), key=lambda k: str(st["research"][k].get("tested_at")), reverse=True)[:limit]
    if not todo:
        res = {"ok": True, "rejudged": [], "note": "No idea waits for a re-judgement."}
        print(json.dumps(res, indent=1))
        return res
    ind, w, part, meta = C.load_ind(data_dir, P)
    b = I.base_masks(ind)
    served = served_trades(ind, P)
    docs, rows = [], []
    for rid in todo:
        d = dict(st["research"][rid])
        try:
            r = C.evaluate(d["spec"], ind, P, b)
        except Exception as e:
            rows.append({"id": rid, "error": str(e)})
            continue
        tr = r.pop("_trades")
        quiet = quiet_report(tr, r, d["spec"], P, served)
        ov, how = sendable_overlap(tr, served, quiet, r.get("market_conditions"))          # as the test measures it (4 Dec 2026): only trades the book would let it send
        quiet.pop("_counts", None)
        verdict = "watch" if r["enabled"] and how.get("too_few") else "candidate" if r["enabled"] and ov < 0.7 else "redundant" if r["enabled"] else d.get("verdict")
        if not r["enabled"]:
            verdict = "watch" if (r["train"].get("win_rate") or 0) >= 0.55 and (r["train"].get("profit_factor") or 0) >= 1.15 and (r["oos"].get("profit_factor") or 0) >= 1.0 else "rejected"
        note = (f"Re-judged {C.now_iso()[:10]} against the trades the live book actually sends: {overlap_text(ov, how)} "
                + ("Now a candidate." if verdict == "candidate" else f"Verdict {verdict}."))
        d.update({"verdict": verdict, "rejudged_at": C.now_iso(), "rejudge_note": note, "previous_verdict": "redundant", "sendable": how,
                  "quiet_days": {k: v for k, v in quiet.items() if k != "text"},
                  "summary": (str(d.get("summary") or "") + " " + note).strip(), "params": r["params"], "market_conditions": r["market_conditions"]})
        docs.append(("research", rid, d))
        rows.append({"id": rid, "verdict": verdict, "overlap": round(ov, 3), "enabled": r["enabled"]})
    C.write_docs_coll(out, docs)
    res = {"ok": True, "rejudged": rows, "left": max(0, len([k for k, v in st["research"].items() if v.get("verdict") == "redundant" and v.get("spec")
                                                            and not v.get("rejudged_at") and str(v.get("tested_at") or "") < SERVED_SINCE]) - len(todo))}
    (out / "rejudge.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["next", "test", "states", "promote", "archive", "rejudge", "audit"])
    ap.add_argument("--spec")
    ap.add_argument("--data")
    ap.add_argument("--state", default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.cmd == "next":
        print(json.dumps(cmd_next(a.state, a.out, a.data), indent=1))
    elif a.cmd == "test":
        cmd_test(a.spec, a.data, a.state, a.out)
    elif a.cmd == "states":
        cmd_states(a.spec, a.data, a.out)
    elif a.cmd == "archive":
        print(json.dumps(archive(a.state, a.out), indent=1))
    elif a.cmd == "rejudge":
        cmd_rejudge(a.data, a.state, a.out)
    elif a.cmd == "audit":
        cmd_audit(a.data, a.state, a.out)
    else:
        cmd_promote(a.data, a.state, a.out)


if __name__ == "__main__":
    main()
