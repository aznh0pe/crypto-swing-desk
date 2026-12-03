"""The vault: the complete original of every document the desk packs away, kept for good.

Archiving keeps the live records small. An old rejected idea or an old daily journal is reduced to a few lines in a
monthly archive document that every run reads. Until 4 Dec 2026 those few lines were all that would have been kept:
the rule of a rejected idea, its results in each market condition and the full text of an old journal would have been
deleted with the original. The owner's standing instruction is that nothing is ever lost, so the complete original of
every document on a delete list is first written, compressed, into a vault document, and only documents that are in a
vault document may be deleted (maintain.run enforces it).

Vault documents live in their own collection ("vault"), which no page and no daily run loads, are written once and
never changed, and hold at most about 150 KB each. Cold storage moves old ones out of the live database.

  python -m engine.vault read --state STATE --id <collection>/<doc id>     the document exactly as it was
  python -m engine.vault list --state STATE                                 what every vault document holds
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import pathlib

COLLECTION = "vault"
MAX_KB = 150                  # of stored text (base64) per vault document; the database's limit is 256 KB a document
ENCODING = "json+gzip+base64"


def _encode(items: list) -> tuple[str, str, int]:
    raw = json.dumps(items, sort_keys=True, separators=(",", ":"), default=str).encode()
    return base64.b64encode(gzip.compress(raw, 9, mtime=0)).decode(), hashlib.sha256(raw).hexdigest(), len(raw)


def unpack(doc: dict) -> list:
    """[(collection, doc_id, data)] exactly as packed. Refuses a document whose content does not match its checksum."""
    raw = gzip.decompress(base64.b64decode(doc["data"]))
    if hashlib.sha256(raw).hexdigest() != doc.get("sha256"):
        raise ValueError(f"vault document {doc.get('id')} does not match its checksum")
    return [(i["collection"], i["id"], i["data"]) for i in json.loads(raw)]


def pack(kind: str, month: str, stamp: str, docs: list, made_at: str, max_kb: float = MAX_KB) -> list:
    """docs = [(collection, doc_id, data)] -> [(COLLECTION, vault_doc_id, vault_doc)]. Splits until every vault document
    fits, checks that each one reads back exactly what went in, and names them <kind>-<month>-<stamp>-<nn>, so a later
    run never touches an earlier run's documents and a repeated run on the same day writes the same documents again."""
    items = [{"collection": c, "id": str(i), "data": d} for c, i, d in docs]
    chunks, todo = [], [items] if items else []
    while todo:
        part = todo.pop(0)
        data, sha, n = _encode(part)
        if len(data) > max_kb * 1024 and len(part) > 1:
            todo[:0] = [part[:len(part) // 2], part[len(part) // 2:]]
            continue
        chunks.append((part, data, sha, n))
    out = []
    for k, (part, data, sha, n) in enumerate(chunks, 1):
        did = f"{kind}-{month}-{stamp}-{k:02d}"
        doc = {"id": did, "vault": True, "kind": kind, "month": month, "made_at": made_at, "encoding": ENCODING, "count": len(part),
               "holds": [f"{i['collection']}/{i['id']}" for i in part], "raw_bytes": n, "sha256": sha, "data": data}
        back = unpack(doc)
        if [(c, i, json.dumps(d, sort_keys=True, default=str)) for c, i, d in back] != [(i["collection"], i["id"], json.dumps(i["data"], sort_keys=True, default=str)) for i in part]:
            raise ValueError(f"vault document {did} did not read back what was packed")
        out.append((COLLECTION, did, doc))
    return out


def held(vault_docs: list) -> set:
    """{"<collection>/<doc id>"} of everything these vault documents hold."""
    return {h for _, _, d in vault_docs for h in d["holds"]}


def _load(state_dir) -> list:
    p = pathlib.Path(state_dir) / COLLECTION
    out = []
    for f in sorted(p.glob("*.json")) if p.is_dir() else []:
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        d = d.get("data") if isinstance(d.get("data"), dict) and "vault" in d["data"] else d      # tolerate an export wrapper
        if isinstance(d, dict) and d.get("vault"):
            out.append(d)
    return out


def read(state_dir, path: str):
    for d in _load(state_dir):
        if path in (d.get("holds") or []):
            for c, i, data in unpack(d):
                if f"{c}/{i}" == path:
                    return data
    return None


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["read", "list"])
    ap.add_argument("--state", required=True)
    ap.add_argument("--id", default=None)
    a = ap.parse_args()
    if a.cmd == "list":
        print(json.dumps([{k: d.get(k) for k in ("id", "kind", "month", "made_at", "count", "raw_bytes", "holds")} for d in _load(a.state)], indent=1))
    else:
        print(json.dumps(read(a.state, a.id), indent=1))
