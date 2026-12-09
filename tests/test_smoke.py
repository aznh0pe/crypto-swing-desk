"""End-to-end smoke test on synthetic data: calibrate, scan, review. Run: python3 tests/test_smoke.py"""
import json, pathlib, shutil, subprocess, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.make_synth import make  # noqa: E402

def run(*a):
    r = subprocess.run([sys.executable, "-m", *a], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]
    return r.stdout

def main():
    w = pathlib.Path(tempfile.mkdtemp())
    make(w / "data")
    run("engine.calibrate", "backtest", "--data", str(w / "data"), "--out", str(w / "bt"))
    P = json.loads((w / "bt" / "params.json").read_text())
    assert P["strategies"] and "grade_table" in P
    # the recalibration also writes the night's figures as a small journal document of its own (4 Dec 2026), after the book
    wr0 = json.loads((w / "bt" / "writes.json").read_text())
    assert [x["collection"] for x in wr0] == ["strategy", "strategy", "journal"] and "-figures-" in wr0[2]["doc_id"], wr0
    fig = json.loads(pathlib.Path(wr0[2]["file_path"]).read_text())
    assert fig["kind"] == "figures" and fig["id"] == wr0[2]["doc_id"] and fig["date"] == fig["id"][:10] and fig["market_label"] and len(json.dumps(fig)) < 60_000
    rep = json.loads((w / "bt" / "backtest_report.json").read_text())
    if "breadth" in rep["grading"]:
        assert fig["insights"] and [r["min_coins"] for r in rep["grading"]["breadth"]["sweep"]] == [0, 4, 6, 9, 13, 17, 21, 31]
        assert rep["grading"]["breadth"]["account_check"]["stands"] == rep["grading"]["breadth"]["min_coins"] and "topup_what_if" in rep["pace"]
        assert fig["figures"]["breadth"]["sweep"] == rep["grading"]["breadth"]["sweep"]
    # every danger zone through the account (9 Dec 2026, roadmap 25): the replay it starts from is the night's own
    zw = rep["grading"].get("zone_what_if")
    assert isinstance(zw, list) and not any("error" in r for r in zw), zw
    assert all(r.get("as_served_matches") for r in zw), [(r["zone"], r.get("as_served_matches")) for r in zw]
    assert len(fig["figures"]["zone_what_if"]) == len(zw)
    (w / "state" / "strategy").mkdir(parents=True)
    shutil.copy(w / "bt" / "params.json", w / "state" / "strategy" / "params.json")
    # a retired strategy never returns, even when the research log still lists it as a candidate
    shipped = json.loads((ROOT / "engine" / "params.json").read_text())
    for rid, why in (shipped.get("retired") or {}).items():
        (w / "state" / "research").mkdir(parents=True, exist_ok=True)
        spec = {"id": rid, "label": rid, "family": "t", "about": "t", "universe": "all", "conditions": ["rsi2 < 15"], "entry": {"kind": "limit_next", "price": "close - 0.5*atr10"},
                "stop": {"atr": 2.5}, "target": {"atr": 2.5}, "exit": "sma5", "max_hold": 6, "valid_days": 1, "params": {}, "grid": {}}
        (w / "state" / "research" / f"{rid}.json").write_text(json.dumps({"id": rid, "verdict": "candidate", "spec": spec}))
    if shipped.get("retired"):
        run("engine.calibrate", "backtest", "--data", str(w / "data"), "--state", str(w / "state"), "--out", str(w / "bt2"))
        P2 = json.loads((w / "bt2" / "params.json").read_text())
        assert not (set(shipped["retired"]) & (set(P2["strategies"]) | set(P2.get("custom") or {}))), "a retired strategy came back"
        assert set(shipped["retired"]) <= set(P2.get("retired") or {})
        run("engine.research", "promote", "--data", str(w / "data"), "--state", str(w / "state"), "--out", str(w / "pr"))
        assert not (w / "pr" / "writes.json").exists() or not (set(shipped["retired"]) & set(json.loads((w / "pr" / "docs" / "strategy" / "params.json").read_text()).get("custom") or {}))
    out = json.loads(run("engine.scan", "run", "--mode", "close", "--data", str(w / "data"), "--state", str(w / "state"), "--out", str(w / "scan")))
    assert out["status"] in ("ok", "partial")
    for wr in json.loads((w / "scan" / "writes.json").read_text()):
        assert pathlib.Path(wr["file_path"]).exists() and {"op", "collection", "doc_id"} <= set(wr)
    run("engine.learn", "review", "--data", str(w / "data"), "--state", str(w / "state"), "--out", str(w / "learn"))
    assert (w / "learn" / "journal.json").exists()
    nx = json.loads(run("engine.research", "next", "--state", str(w / "state"), "--out", str(w / "rs")))
    assert "focus" in nx
    # the research test with a quiet-day number in force: what it saves is plain JSON, says how the overlap was counted,
    # and an idea whose setups would all go to the watchlist is never a candidate (4 Dec 2026)
    (w / "stq" / "strategy").mkdir(parents=True)
    (w / "stq" / "strategy" / "params.json").write_text(json.dumps({**P, "breadth": {"min_coins": 10 ** 6, "exempt": {}}}))
    specq = {"id": "R_SMOKE_QUIET", "label": "Smoke test: a dip on drying volume", "family": "t", "about": "t", "universe": "all", "conditions": ["rsi2 < 12", "vol_ratio < 0.9", "dist20 <= -0.04"],
             "entry": {"kind": "limit_next", "price": "close - 0.2*atr10"}, "stop": {"atr": 2.5}, "target": {"atr": 2.0}, "exit": "sma5", "max_hold": 6, "valid_days": 1, "params": {}, "grid": {},
             "source": {"title": "smoke test", "url": "https://github.com/aznh0pe/crypto-swing-desk"}}
    (w / "specq.json").write_text(json.dumps(specq))
    rq = json.loads(run("engine.research", "test", "--spec", str(w / "specq.json"), "--data", str(w / "data"), "--state", str(w / "stq"), "--out", str(w / "rq")))
    assert rq.get("ok"), rq
    dq = json.loads((w / "rq" / "docs" / "research" / "R_SMOKE_QUIET.json").read_text())
    assert dq["verdict"] in ("candidate", "redundant", "watch", "rejected") and dq["sendable"]["judged_on"] in ("all trades", "busy days") and "_counts" not in dq["quiet_days"]
    assert dq["verdict"] != "candidate" or dq["quiet_days"].get("own_record"), dq["summary"]
    # the fee model: a limit buy that exits at its target pays the maker fee twice
    from engine import backtest as bt
    assert abs(((110 * (1 - 0.005)) / (100 * (1 + 0.005)) - 1) - 0.08905) < 1e-4 and bt.DEFAULT_COSTS["maker_pct"] == 0.5
    print("smoke test passed")

if __name__ == "__main__":
    main()
