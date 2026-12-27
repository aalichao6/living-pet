"""只缓存核对所需的元数据和命中片段。原始流水只读，不写辅助索引。"""
import hashlib
import json
import os

def verified(path, rows, key, previous=None):
    required = {}
    for r in rows:
        q = r.get("said")
        if isinstance(q, str) and q.strip() and len(q) <= 120:
            required.setdefault(r["source_turn"], set()).add(q)
    if not required:
        return {}, None
    size = key[1][3]
    dig = hashlib.sha256()
    turns = {}
    with open(path, "rb") as stream:
        if previous:
            old, prefix, ends_line, cached = previous
            if (old[0] == key[0] and old[1][:3] == key[1][:3]
                    and 0 < old[1][3] < size and ends_line):
                left = old[1][3]
                while left:
                    block = stream.read(min(left, 256 * 1024))
                    if not block:
                        raise OSError("short prefix")
                    dig.update(block)
                    left -= len(block)
                if dig.digest() == prefix:
                    turns = cached.copy()
                else:
                    stream.seek(0)
                    dig = hashlib.sha256()
        closed = False
        for raw in stream:
            dig.update(raw)
            closed = raw.endswith(b"\n")
            if not raw.strip():
                continue
            item = json.loads(raw.decode("utf-8"))
            if not isinstance(item, dict):
                continue
            uid = item.get("turn_id")
            if uid not in required:
                continue
            if uid in turns:
                turns[uid] = None
                continue
            hit = {k:item.get(k) for k in ("umo","who","t")}
            for role in ("user","bot"):
                value = item.get(role)
                hit[role] = tuple(q for q in required[uid] if isinstance(value,str) and q in value)
            turns[uid] = hit
        if stream.tell() != size:
            raise OSError("changed during read")
    return turns, (key, dig.digest(), closed, turns)
