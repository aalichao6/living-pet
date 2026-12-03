"""Rolling event log. Only confirmed appends become visible to a reader."""
import bisect
from contextlib import contextmanager
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import threading
import time

import regex

BEIJING = timezone(timedelta(hours=8))
TTL = 48 * 3600
DAY_FILE = re.compile(r"\d{4}-\d{2}-\d{2}\.jsonl\Z")
GLYPHS = regex.compile(r"\X")
OWNER = "owner"
SELF = "self"
PLAN = "planner"
OWNER_SUMMARY = "owner:contact"
OWNER_MATERIAL = "owner:material"


def day(stamp):
    return datetime.fromtimestamp(stamp, BEIJING).date().isoformat()


def epoch(value):
    try:
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if isinstance(value, datetime):
            return value.replace(tzinfo=value.tzinfo or BEIJING).timestamp()
        n = float(value)
        return n if math.isfinite(n) else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def glyphs(text):
    return len(GLYPHS.findall(text))


def shorten(text, limit):
    chars = GLYPHS.findall(text)
    if len(chars) <= limit:
        return text
    head = "".join(chars[:max(0, limit-1)])
    if limit > 1 and len(chars) >= limit and chars[limit-1].isdecimal():
        head = re.sub(r"[0-9]+$", "", head)
    return head + ("…" if limit > 0 else "")


def plain(value):
    return " ".join(str(value or "").split())


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()[:32]


def encode(row):
    return (json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def atomic(path, data):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


class Ledger:
    def __init__(self, root, clock=time.time):
        self.root = Path(root)
        self.clock = clock
        self.lock = threading.RLock()
        self.events = self.root / "events"
        self.events.mkdir(parents=True, exist_ok=True)
        self.state_path = self.root / "state.json"
        self.by_id = {}
        self.by_scope = defaultdict(list)
        self.by_round = defaultdict(set)
        self.by_date = defaultdict(set)
        self.deadlines = []
        self.sequence = 0
        self.counters = defaultdict(int)
        self.wake = None
        self.pending = None
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_bytes())
            if not isinstance(self.state.get("enabled"), bool) or not epoch(self.state.get("activated_at")):
                raise ValueError("invalid short-term ledger state")
        else:
            if any(self.events.glob("*.jsonl")):
                raise ValueError("missing activation point")
            self.state = {"enabled": True, "activated_at": clock(), "last_cleanup": None}
            atomic(self.state_path, encode(self.state))
        self.since = epoch(self.state["activated_at"])
        self.enabled = self.state["enabled"]
        self.restore()

    def live(self, stamp, now):
        return self.since <= stamp <= now and now < stamp + TTL

    def _index(self, row):
        ident, stamp = row["id"], row["time"]
        self.sequence = max(self.sequence, int(row.get('seq',0)))
        self.by_id[ident] = row
        bisect.insort(self.by_scope[row["scope"]], (stamp, ident))
        bisect.insort(self.deadlines, (stamp + TTL, ident))
        self.by_date[day(stamp)].add(ident)
        if row.get("round"):
            self.by_round[row["round"]].add(ident)

    def restore(self):
        now = self.clock()
        with self.lock:
            for leftover in self.events.glob("*.jsonl.tmp"):
                if DAY_FILE.fullmatch(leftover.name[:-4]):
                    leftover.unlink()
            for path in sorted(self.events.glob("*.jsonl")):
                if not DAY_FILE.fullmatch(path.name):
                    continue
                if path.stem < day(now-TTL):
                    path.unlink()
                    continue
                keep, dirty = [], False
                with path.open("rb") as f:
                    for line in f:
                        try:
                            row = json.loads(line)
                            t = float(row["time"])
                            if (not self.live(t, now) or day(t) != path.stem or
                                    row["id"] in self.by_id or not isinstance(row["scope"], str)
                                    or row["kind"] not in ("dialogue", "action", "result")
                                    or not isinstance(row["text"], str) or not line.endswith(b"\n")):
                                dirty = True
                                continue
                            self._index(row)
                            keep.append(row)
                        except (ValueError, KeyError, TypeError, OverflowError):
                            dirty = True
                if dirty:
                    self._rewrite(path, keep)
            self._save_cleanup(now)

    @staticmethod
    def _rewrite(path, rows):
        if rows:
            atomic(path, b"".join(encode(row) for row in rows))
        else:
            path.unlink(missing_ok=True)

    def _save_cleanup(self, now):
        self.state["last_cleanup"] = now
        atomic(self.state_path, encode(self.state))

    def put(self, key, at, source, scope, speaker, kind, text, *, round_id="", item="", tool="", target="", stage="", fields=None):
        at = epoch(at)
        if not self.enabled or not self.live(at, self.clock()) or not scope or not text:
            return False
        ident = digest(source, scope, key)
        with self.lock:
            if (ident in self.by_id or (self.pending is not None and ident in self.pending)
                    or not self.live(at, self.clock())):
                return False
            row = dict(id=ident, seq=self.sequence+1, time=at, expires=at+TTL, source=source, scope=scope,
                       actor=speaker, kind=kind, text=shorten(plain(text), 120), round=round_id,
                       item=item, tool=tool, target=target, stage=stage)
            if fields:
                row["fields"] = fields
            if self.pending is not None:
                self.pending[ident] = row
            else:
                self._append_rows([row])
            return True

    @contextmanager
    def receipt(self):
        """One receipt and its audience projections are durable together."""
        with self.lock:
            if self.pending is not None:
                yield
                return
            self.pending = {}
            try:
                yield
                self._append_rows(list(self.pending.values()))
            finally:
                self.pending = None

    def _append_rows(self, rows):
        if not rows:
            return
        # Every producer invocation passes one occurrence timestamp for all of its projections.
        partition = day(rows[0]["time"])
        if any(day(r["time"]) != partition for r in rows):
            raise ValueError("one receipt cannot span multiple file partitions")
        path = self.events / (partition + ".jsonl")
        for index,row in enumerate(rows,1):
            row["seq"] = self.sequence + index
        first = not self.deadlines or min(r["expires"] for r in rows) < self.deadlines[0][0]
        with path.open("a+b") as f:
            f.seek(0, 2)
            offset = f.tell()
            if offset:
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    raise OSError("unconfirmed partial ledger append")
            try:
                f.write(b"".join(encode(row) for row in rows))
                f.flush()
                os.fsync(f.fileno())
            except OSError:
                f.seek(offset)
                f.truncate()
                raise
        for row in rows:
            self._index(row)
        self.counters["appends"] += 1
        if first and self.wake:
            self.wake()

    def scopes(self, audience):
        if audience == OWNER:
            return [SELF, OWNER_SUMMARY, OWNER_MATERIAL, "private:qq:owner"]
        if audience == PLAN:
            return [SELF]
        if isinstance(audience, str) and re.fullmatch(r"(?:private:(?:qq:\d+|bili:\d+:\d+)|public:bili:[0-9a-f]{32})", audience):
            return [audience]
        return []

    def rows(self, audience, *, now=None, exclude=""):
        now = self.clock() if now is None else now
        with self.lock:
            if not self.enabled:
                return []
            result = []
            for scope in self.scopes(audience):
                index = self.by_scope.get(scope, ())
                start = bisect.bisect_right(index, (now-TTL, "\uffff"))
                result.extend(self.by_id[k] for t,k in index[start:] if k != exclude and self.live(t, now))
            return sorted(result, key=lambda r:(r["time"],r.get("seq",0),r["id"]))

    def clean(self):
        with self.lock:
            now = self.clock()
            n = bisect.bisect_right(self.deadlines, (now, "\uffff"))
            if n:
                gone = {ident for _,ident in self.deadlines[:n]}
                touched = {day(self.by_id[k]["time"]) for k in gone}
                # Commit disk changes before removing memory indexes. Reads filter by time even if a rewrite fails.
                for d in touched:
                    live = [self.by_id[k] for k in self.by_date[d] if k not in gone]
                    self._rewrite(self.events / (d+".jsonl"), sorted(live,key=lambda r:(r["time"],r.get("seq",0))))
                scopes = set()
                for k in gone:
                    r = self.by_id.pop(k)
                    scopes.add(r["scope"])
                    self.by_date[day(r["time"])].discard(k)
                    group = r["round"]
                    if group and group in self.by_round:
                        self.by_round[group].discard(k)
                        if not self.by_round[group]:
                            del self.by_round[group]
                for scope in scopes:
                    self.by_scope[scope] = [v for v in self.by_scope[scope] if v[1] not in gone]
                    if not self.by_scope[scope]:
                        del self.by_scope[scope]
                for d in touched:
                    if not self.by_date[d]:
                        del self.by_date[d]
                del self.deadlines[:n]
            self._save_cleanup(now)
            return n

    def wait_seconds(self):
        with self.lock:
            return min(3600, max(0, self.deadlines[0][0] - self.clock())) if self.deadlines else 3600
