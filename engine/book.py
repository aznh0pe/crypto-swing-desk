"""Records that grow without end are stored in parts (3 Dec 2026; roadmap items 3 and 5a).

One database document has to stay well under the platform's 256 KB limit, but three records grow with every day the
desk runs: the strategy book (strategy/params), the backtest report (strategy/backtest) and the lessons registry
(learning/lessons). Each is one small main document plus as many part documents as it needs, so none of them can ever
be capped and nothing has to be trimmed to fit:

* maps: the per-strategy maps (params: custom, grade_table, grade_table_wide, strategies; backtest: strategies) are
  spread over buckets by a stable hash of the strategy id. The bucket count starts at MIN_BUCKETS and doubles whenever
  one bucket would pass PART_KB, so the book holds any number of strategies. Every write of the book writes all of
  its parts afresh. Each part keeps the position of its entries, so the merged book has exactly the original order.
* list: a list that only ever grows (the registry's lessons, never trimmed) keeps its newest entries in the main
  document; once they pass TAIL_KB the oldest of them move into a new part, which never changes again.

A part's id is "<main id>~<stamp>~p<NN>" (maps) or "<main id>~<stamp>~c<NNN>" (list), with a stamp unique to the
write: a part is always a new document (written with no version pin) and can never collide with one left behind by a
write that failed half way. The main document names its parts ("parts": {"ids": [...]}) and is written after them,
so a reader sees either the old record with all of its parts or the new one with all of its own. Readers merge the
parts (portfolio.load_collection; the dashboard does the same) and refuse a record with a part missing.

A record moves into parts by itself the first time it is written larger than SPLIT_AT_KB (4 Dec 2026; before that
only the lessons registry did, and the strategy book and backtest report waited for a migration, `repack`, that sat
unrun while they grew to 160 KB), and once in parts it stays in parts. A small record is written whole. The engine's own files are always whole: out/docs/<collection>/<id>.json is the whole
record (marked "_parts" when it lives in parts), which is what a run copies into its state between steps, and the
database writes (parts, then main) are sent from out/db/ by writes.json.

Parts that no main document names any more are deleted by `gc` (the nightly review), once they are GRACE_HOURS old.

  python -m engine.book check --state STATE          every record merges, and the size of every document
  python -m engine.book gc --state STATE --out OUT   deletes for parts no main document names (writes.json, gc.json)
  python -m engine.book repack --state STATE --out OUT   rewrite the three records in parts (migration, repair)
"""
from __future__ import annotations

import argparse
import json
import pathlib
import secrets
import zlib
from datetime import datetime, timezone

LAYOUT = {("strategy", "params"): {"kind": "maps", "keys": ["custom", "grade_table", "grade_table_wide", "strategies"]},
          ("strategy", "backtest"): {"kind": "maps", "keys": ["strategies"]},
          ("learning", "lessons"): {"kind": "list", "key": "items"}}
MIN_BUCKETS = 8          # parts per mapped record to start with (doubles as the record grows)
MAX_BUCKETS = 4096
PART_KB = 96             # no part of a mapped record grows past this (the platform limit is 256 KB a document)
TAIL_KB = 100            # the newest entries of a list stay in the main document up to this size...
CHUNK_KB = 90            # ...then the oldest of them move into a new part of about this size
MAIN_WARN_KB = 150       # a main document or a part over this is reported as a problem by `check` (the nightly size check raises it)
GRACE_HOURS = 6          # an unnamed part is kept this long, so a write sent in two calls is never cut in half
SPLIT_AT_KB = 100        # any record with a layout moves into parts by itself once a write would pass this (the limit is 256 KB)

# Records this run found stored in parts ("<collection>/<id>" -> what their parts hold), filled by merge() as the state is
# loaded. A record that was stored in parts is written in parts again; one that was not is written whole only while it
# stays under SPLIT_AT_KB.
STORED_IN_PARTS: dict = {}


class BookIncomplete(RuntimeError):
    """A main document names a part that is not in the export: never run on a partial record."""


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def kb(x) -> float:
    return len(json.dumps(x, separators=(",", ":"), default=str).encode()) / 1024


def is_part(did, doc) -> bool:
    return isinstance(doc, dict) and "~" in str(did) and bool(doc.get("part_of")) and ("maps" in doc or "items" in doc)


def is_main(doc) -> bool:
    pi = doc.get("parts") if isinstance(doc, dict) else None
    return isinstance(pi, dict) and pi.get("kind") in ("maps", "list") and isinstance(pi.get("ids"), list)


def new_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + secrets.token_hex(2)


def _bucket(key, nb: int) -> int:
    return zlib.crc32(str(key).encode()) % nb


def pack(coll: str, did: str, doc, stamp: str | None = None) -> list:
    """[(collection, doc_id, document)] to write, parts first and the main document last. A document without a
    layout is returned unchanged."""
    lay = LAYOUT.get((coll, did))
    if not lay or not isinstance(doc, dict):
        return [(coll, did, doc)]
    stamp, now = stamp or new_stamp(), now_iso()
    prev = doc.get("_parts") or STORED_IN_PARTS.get(f"{coll}/{did}") or {}
    main = {k: v for k, v in doc.items() if k not in ("parts", "_parts")}
    order = list(main)                       # the record's own key order, restored on merge
    out = []
    if lay["kind"] == "maps":
        keys = [k for k in lay["keys"] if isinstance(main.get(k), dict)]
        maps = {k: main.pop(k) for k in keys}
        nb = MIN_BUCKETS
        while True:
            buckets = [{"maps": {}, "pos": {}} for _ in range(nb)]
            for k in keys:
                for i, (sid, v) in enumerate(maps[k].items()):
                    b = buckets[_bucket(sid, nb)]
                    b["maps"].setdefault(k, {})[sid] = v
                    b["pos"].setdefault(k, []).append(i)
            if nb >= MAX_BUCKETS or max(kb(b) for b in buckets) <= PART_KB:
                break
            nb *= 2
        ids = []
        for i, b in enumerate(buckets):
            if not b["maps"]:
                continue
            pid = f"{did}~{stamp}~p{i:02d}"
            out.append((coll, pid, {"id": pid, "part_of": did, "part": i, "maps": b["maps"], "pos": b["pos"], "created_at": now}))
            ids.append(pid)
        main["parts"] = {"kind": "maps", "keys": keys, "ids": ids, "buckets": nb, "count": {k: len(maps[k]) for k in keys}, "order": order, "packed_at": now}
    else:
        key = lay["key"]
        items = list(main.get(key) or [])
        ids, done = list(prev.get("ids") or []), int(prev.get("in_parts") or 0)
        if done > len(items):            # the list never shrinks; if it ever does, lay it out again from the start
            ids, done = [], 0
        tail, k = items[done:], len(ids)
        while kb(tail) > TAIL_KB and len(tail) > 1:
            take, size = 0, 0.0
            while take < len(tail) - 1 and size < CHUNK_KB:
                size += kb(tail[take])
                take += 1
            chunk, tail = tail[:take], tail[take:]
            pid = f"{did}~{stamp}~c{k:03d}"
            out.append((coll, pid, {"id": pid, "part_of": did, "part": k, "first": done, "items": chunk, "created_at": now}))
            ids.append(pid)
            done += len(chunk)
            k += 1
        main[key] = tail
        main["parts"] = {"kind": "list", "key": key, "ids": ids, "in_parts": done, "count": len(items), "packed_at": now}
    out.append((coll, did, main))
    return out


def merge(docs: dict, where: str = "") -> dict:
    """{doc_id: document} of one collection -> the same with every record merged from its parts and the parts left out.
    Raises BookIncomplete when a main document names a part that is not there or the counts disagree."""
    parts = {k: d for k, d in docs.items() if is_part(k, d)}
    out = {}
    for did, d in docs.items():
        if did in parts:
            continue
        if not is_main(d):
            if isinstance(d, dict) and isinstance(d.get("_parts"), dict):   # a whole local copy of a record stored in parts
                STORED_IN_PARTS[f"{where}/{did}"] = {k: v for k, v in d["_parts"].items() if k in ("ids", "in_parts")}
                d = {k: v for k, v in d.items() if k != "_parts"}
            out[did] = d
            continue
        pi = d["parts"]
        missing = [p for p in pi["ids"] if p not in parts]
        if missing:
            raise BookIncomplete(f"{where}/{did} names {len(missing)} part(s) that are not in the export ({', '.join(missing[:3])}). "
                                 f"Export the whole {where or 'collection'} collection again, paging until there is no cursor; never run on a partial record.")
        m = {k: v for k, v in d.items() if k != "parts"}
        if pi["kind"] == "list":
            key = pi.get("key") or "items"
            old = []
            for p in pi["ids"]:
                old += list(parts[p].get("items") or [])
            m[key] = old + list(d.get(key) or [])
            if len(old) != int(pi.get("in_parts") or 0) or len(m[key]) != int(pi.get("count") or 0):
                raise BookIncomplete(f"{where}/{did}: its parts hold {len(old)} entries and the whole list {len(m[key])}, but it names "
                                     f"{pi.get('in_parts')} and {pi.get('count')}. Export the collection again; never run on a partial record.")
            STORED_IN_PARTS[f"{where}/{did}"] = {"ids": list(pi["ids"]), "in_parts": len(old)}
        else:
            got = {k: [] for k in pi.get("keys") or []}
            for p in pi["ids"]:
                pos = parts[p].get("pos") or {}
                for k, mp in (parts[p].get("maps") or {}).items():
                    ps = pos.get(k) or []
                    for j, (sid, v) in enumerate(mp.items()):
                        got.setdefault(k, []).append((ps[j] if j < len(ps) else 10 ** 9, sid, v))
            for k, rows in got.items():
                m[k] = {sid: v for _, sid, v in sorted(rows, key=lambda r: r[0])}
            for k, n in (pi.get("count") or {}).items():
                if len(m.get(k) or {}) != int(n):
                    raise BookIncomplete(f"{where}/{did}: its parts hold {len(m.get(k) or {})} entries of {k}, but it names {n}. "
                                         f"Export the collection again; never run on a partial record.")
            if pi.get("order"):
                m = {**{k: m[k] for k in pi["order"] if k in m}, **{k: v for k, v in m.items() if k not in pi["order"]}}
            STORED_IN_PARTS[f"{where}/{did}"] = {}
        out[did] = m
    return out


def in_parts(coll: str, did: str, doc) -> bool:
    """Is this record written in parts? Yes when it has a layout and was stored in parts already, or once it would be
    larger than SPLIT_AT_KB whole, whatever its kind. Since 4 Dec 2026 no record waits for a migration: on 3 Dec the
    strategy book and the backtest report were left whole until a `repack` that needed the owner's go, and by 4 Dec they
    had grown to 160 and 158 KB of the 256 KB a document may hold. Every task prompt has handled parts since 3 Dec 20:55
    UTC (whole-collection exports, writes.json sent in order), so a record can go into parts on any write."""
    if (coll, did) not in LAYOUT or not isinstance(doc, dict):
        return False
    return f"{coll}/{did}" in STORED_IN_PARTS or kb(doc) > SPLIT_AT_KB


def file_name(did: str) -> str:
    """The name of the file a document is sent from: letters, digits, '.', '_' and '-' only (7 Dec 2026). The platform
    refused the 7 Dec 00:40 UTC recalibration's whole write of 19 documents as coming from files with "an unusually
    spelled path"; the 16 part files were named after their ids, which carry '~'. The document id in writes.json is
    unchanged; only the file on disk is named this way ('~' becomes '.')."""
    import re
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(did).replace("~", "."))


def write_docs(out, docs: list, clean=None) -> list:
    """docs = [(collection, doc_id, data)]. Writes the list of database writes as out/writes.json.

    out/docs/<collection>/<id>.json is always the whole record, as the engine works with it: that is what a run copies
    into its state before the next step. A record written in parts sends its part documents and then its main document
    from out/db/<collection>/ (the order of writes.json), and its whole copy under out/docs/ carries a "_parts" marker,
    so the next step that loads it knows the record lives in parts and which finished parts it already has."""
    out = pathlib.Path(out)
    writes = []
    for coll, did, doc in docs:
        doc = clean(doc) if clean else doc
        f = out / "docs" / coll / f"{did}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        if not in_parts(coll, did, doc):
            f.write_text(json.dumps({k: v for k, v in doc.items() if k != "_parts"} if isinstance(doc, dict) else doc, separators=(",", ":"), default=str))
            writes.append({"op": "set", "collection": coll, "doc_id": did, "file_path": str(f.resolve())})
            continue
        packed = pack(coll, did, doc)
        for c2, d2, x in packed:
            g = out / "db" / c2 / f"{file_name(d2)}.json"
            g.parent.mkdir(parents=True, exist_ok=True)
            g.write_text(json.dumps(x, separators=(",", ":"), default=str))
            writes.append({"op": "set", "collection": c2, "doc_id": d2, "file_path": str(g.resolve())})
        pi = packed[-1][2]["parts"]
        whole = {k: v for k, v in doc.items() if k != "_parts"}
        whole["_parts"] = {"kind": pi["kind"], "ids": pi["ids"], "in_parts": pi.get("in_parts", 0)}
        f.write_text(json.dumps(whole, separators=(",", ":"), default=str))
    (out / "writes.json").write_text(json.dumps(writes, indent=1))
    return writes


def largest_kb(coll: str, did: str, doc) -> float:
    """The largest single document this record would be stored as (the size brake's measure)."""
    if not in_parts(coll, did, doc):
        return kb(doc)
    return max(kb(x) for _, _, x in pack(coll, did, doc, stamp="size"))


def _raw(state_dir, coll) -> dict:
    from .portfolio import load_collection
    return {k: v["doc"] for k, v in load_collection(state_dir, coll, merge=False).items()}


def check(state_dir) -> dict:
    res = {"ok": True, "records": {}, "problems": []}
    for coll in sorted({c for c, _ in LAYOUT}):
        raw = _raw(state_dir, coll)
        try:
            merged = merge(raw, coll)
        except BookIncomplete as e:
            res["ok"] = False
            res["problems"].append(str(e))
            continue
        for (c, did), lay in LAYOUT.items():
            if c != coll or did not in raw:
                continue
            m, d = merged[did], raw[did]
            pi = d.get("parts") if is_main(d) else None
            if not pi and kb(d) > SPLIT_AT_KB:
                res["problems"].append(f"{c}/{did} is {kb(d):.0f} KB in one document, over the {SPLIT_AT_KB} KB at which the engine stores it in parts: "
                                       f"something wrote it whole. Run python3 -m engine.book repack on a whole export of {c} and send its writes.json in order.")
            for p_ in (pi or {}).get("ids", []):
                if p_ in raw and kb(raw[p_]) > MAIN_WARN_KB:
                    res["problems"].append(f"{c}/{did}: its part {p_} is {kb(raw[p_]):.0f} KB, over {MAIN_WARN_KB} KB; parts should stay near {PART_KB} KB (engine/book.py).")
            res["records"][f"{c}/{did}"] = {"in_parts": bool(pi), "parts": len(pi["ids"]) if pi else 0, "main_kb": round(kb(d), 1),
                                            "largest_part_kb": round(max([kb(raw[p]) for p in (pi or {}).get("ids", [])] or [0]), 1),
                                            "whole_kb": round(kb({k: v for k, v in m.items() if k != "_parts"}), 1),
                                            "entries": ({k: len(m.get(k) or {}) for k in lay["keys"]} if lay["kind"] == "maps" else len(m.get(lay["key"]) or []))}
            if kb(d) > MAIN_WARN_KB:
                res["problems"].append(f"{c}/{did}: the main document is {kb(d):.0f} KB; move another of its growing keys into parts (engine/book.py LAYOUT).")
    return res


def gc(state_dir, out_dir, grace_hours: float = GRACE_HOURS, now: str | None = None) -> dict:
    """Deletes for part documents no main document names any more (left by earlier writes), once they are grace_hours
    old. Parts are never changed after they are written, so every delete is pinned to version 1."""
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    t_now = datetime.strptime(now or now_iso(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    deletes, kept, problems = [], 0, []
    for coll in sorted({c for c, _ in LAYOUT}):
        raw = _raw(state_dir, coll)
        named = set()
        for did, d in raw.items():
            if is_main(d) and not is_part(did, d):
                named |= set(d["parts"]["ids"])
                miss = [p for p in d["parts"]["ids"] if p not in raw]
                if miss:
                    problems.append(f"{coll}/{did} names {len(miss)} part(s) that do not exist ({', '.join(miss[:3])}): the record is incomplete.")
        for did, d in sorted(raw.items()):
            if not is_part(did, d) or did in named:
                continue
            try:
                age = (t_now - datetime.strptime(str(d.get("created_at")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() / 3600
            except Exception:
                age = grace_hours            # no readable time: old enough
            if age >= grace_hours:
                deletes.append({"op": "delete", "collection": coll, "doc_id": did, "if_version": 1})
            else:
                kept += 1
    res = {"deletes": len(deletes), "kept_recent": kept, "problems": problems,
           "note": f"{len(deletes)} part document(s) no record names any more, deleted; {kept} newer than {grace_hours:g} hours kept until the next run."}
    if deletes:
        (out / "writes.json").write_text(json.dumps(deletes, indent=1))
    (out / "gc.json").write_text(json.dumps(res, indent=1))
    return res


def repack(state_dir, out_dir) -> dict:
    """Rewrite strategy/params, strategy/backtest and learning/lessons in parts from a whole export (the 3 Dec 2026
    migration, or a repair). Pin each main document to its exported version when writing; parts are new documents."""
    from .portfolio import load_collection
    docs = []
    for (coll, did) in LAYOUT:
        col = load_collection(state_dir, coll)
        if did in col:
            STORED_IN_PARTS.setdefault(f"{coll}/{did}", {})
            docs.append((coll, did, col[did]["doc"]))
    writes = write_docs(out_dir, docs)
    return {"writes": len(writes), "records": [f"{c}/{d}" for c, d, _ in docs]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "gc", "repack"])
    ap.add_argument("--state", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--grace-hours", type=float, default=GRACE_HOURS)
    a = ap.parse_args()
    if a.cmd == "check":
        print(json.dumps(check(a.state), indent=1))
    elif not a.out:
        ap.error("--out is required for gc and repack")
    elif a.cmd == "gc":
        print(json.dumps(gc(a.state, a.out, a.grace_hours), indent=1))
    else:
        print(json.dumps(repack(a.state, a.out), indent=1))
