"""The lessons registry: conclusions that outlive any one idea (a measured ceiling, a rule that did not help,
a trap, a state that works). Never trimmed; every research session starts by reading it.

  python -m engine.lessons add --state S --out O --topic T --lesson "..." --evidence "..."
  python -m engine.lessons principles --state S --out O --file F --through N

Lessons arrive every day with no end date, so once a month they are consolidated into principles: each principle states
what a group of lessons established and names the lessons it stands on. The registry itself is never trimmed. Runs read
the principles plus every lesson newer than the last consolidation (research.digest).
"""
from __future__ import annotations

import argparse
import json
import pathlib

from . import book
from .calibrate import now_iso
from .portfolio import load_state

TOPICS = ["strategy design", "grading", "portfolio", "universe", "market conditions", "execution", "operations", "research method"]


def add(state_dir, out_dir, topic: str, lesson: str, evidence: str) -> dict:
    st = load_state(state_dir)
    doc = dict(st["learning"].get("lessons") or {"id": "lessons", "items": []})
    items = list(doc.get("items") or [])
    if any(i.get("lesson", "").strip().lower() == lesson.strip().lower() for i in items):
        return {"added": False, "why": "already recorded", "count": len(items)}
    items.append({"n": len(items) + 1, "date": now_iso()[:10], "topic": topic if topic in TOPICS else "research method", "lesson": lesson.strip(), "evidence": evidence.strip()})
    doc.update({"id": "lessons", "items": items, "updated_at": now_iso()})
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    # Stored in parts once it is large (engine/book.py): the newest lessons in learning/lessons, older ones in parts that
    # never change. writes.json lists any new part first, then learning/lessons; copy every file in out/docs/learning/
    # into the state before adding the next lesson.
    w = book.write_docs(out, [("learning", "lessons", doc)])
    return {"added": True, "count": len(items), "writes": len(w)}


def principles(state_dir, out_dir, file: str, through: int) -> dict:
    """file = a JSON list of {"topic", "principle", "from": [lesson numbers]}: the COMPLETE new set of principles (earlier
    ones revised or kept, new ones added). Every lesson numbered up to `through` must be named by at least one principle,
    so consolidation can never silently drop one."""
    st = load_state(state_dir)
    reg = (st["learning"].get("lessons") or {}).get("items") or []
    nums = {int(i.get("n") or 0) for i in reg}
    try:
        new = json.loads(pathlib.Path(file).read_text())
    except Exception as e:
        return {"saved": False, "why": f"could not read {file}: {e}"}
    problems, covered, items = [], set(), []
    if not isinstance(new, list) or not new:
        return {"saved": False, "why": "the file must hold a non-empty JSON list"}
    for k, p in enumerate(new, 1):
        text, frm = str((p or {}).get("principle") or "").strip(), [int(x) for x in ((p or {}).get("from") or []) if str(x).lstrip("-").isdigit()]
        if len(text) < 20:
            problems.append(f"principle {k} has no text")
        if not frm:
            problems.append(f"principle {k} names no lessons")
        bad = [x for x in frm if x not in nums]
        if bad:
            problems.append(f"principle {k} names lessons that do not exist: {bad}")
        covered |= set(frm)
        items.append({"k": k, "topic": p.get("topic") if p.get("topic") in TOPICS else "research method", "principle": text, "from": sorted(set(frm))})
    through = int(through)
    if through not in nums:
        problems.append(f"--through {through} is not a lesson number (the registry has {len(nums)})")
    left = sorted(n for n in nums if n <= through and n not in covered)
    if left:
        problems.append(f"lessons not covered by any principle: {left}")
    if len(items) > 120:
        problems.append("more than 120 principles: merge related ones (the point is a set a run can read in full)")
    if problems:
        return {"saved": False, "problems": problems}
    doc = {"id": "principles", "items": items, "consolidated_through": through, "lessons_at_consolidation": len(nums), "updated_at": now_iso()}
    out = pathlib.Path(out_dir)
    p = out / "docs" / "learning" / "principles.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc))
    (out / "writes.json").write_text(json.dumps([{"op": "set", "collection": "learning", "doc_id": "principles", "file_path": str(p.resolve())}], indent=1))
    return {"saved": True, "principles": len(items), "consolidated_through": through}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["add", "principles"])
    ap.add_argument("--file", default=None)
    ap.add_argument("--through", type=int, default=0)
    ap.add_argument("--state", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--topic", default="research method")
    ap.add_argument("--lesson", default=None)
    ap.add_argument("--evidence", default="")
    a = ap.parse_args()
    if a.cmd == "principles":
        print(json.dumps(principles(a.state, a.out, a.file, a.through)))
    elif not a.lesson:
        ap.error("--lesson is required for add")
    else:
        print(json.dumps(add(a.state, a.out, a.topic, a.lesson, a.evidence)))
