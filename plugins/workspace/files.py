"""Read text through the two fixed local roots."""

from __future__ import annotations

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path, PureWindowsPath

import regex

from .windows_io import (
    APPEND, ATTRIBUTES, OPEN_ALWAYS, READ, UnsafePath, guard_directory,
    native_path, open_checked,
)


MAX_FILE = 2 * 1024 * 1024
MAX_REPLY = 8191
MAX_LINES = 200
MAX_HITS = 50
MAX_SEARCH_FILES = 1000
MAX_ENTRIES = 4000
MAX_SECONDS = 5
DRAWER_SUFFIXES = frozenset((".md", ".txt"))
TIME_ZONE = timezone(timedelta(hours=8))
DENY_PATHS = SANDBOX.get_core_deny_paths()
DENY_NAMES = frozenset((
    "auth.json", "cookie.json", "cookies.json", "credentials.json",
    "cmd_config.json", "memories.jsonl", ".git", ".ssh", "system32", "drivers",
))
DENY_SUFFIXES = frozenset((".key", ".pem", ".p12", ".pfx", ".kdbx"))
BINARY_SUFFIXES = frozenset((
    ".exe", ".dll", ".sys", ".db", ".sqlite", ".sqlite3", ".zip", ".7z", ".jar",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".mp3", ".wav", ".mp4",
    ".docx", ".xlsx", ".pyc", ".bin",
))
BINARY_CONTROL = re.compile(rb"[\x00-\x08\x0e-\x1a\x1c-\x1f]")
REFUSAL = "这个路径不在允许访问的工作区或抽屉内，或属于受保护的文件。"
AUDIT_WARNING = "审计记录失败。"


class Rejected(Exception):
    """An error whose message is safe to return to the owner."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def deny() -> Rejected:
    return Rejected("protected_path", REFUSAL)


def excluded(name: str) -> bool:
    lower = name.casefold()
    return (
        lower in DENY_NAMES or lower in (".env", "_drawer.log")
        or lower.startswith((".env.", "data_v4.db", ".workspace-write-"))
        or PureWindowsPath(lower).suffix in DENY_SUFFIXES
    )


def check_component(name: str) -> None:
    if (name == ".." or name.startswith("~") or os.path.isreserved(name) or excluded(name)
            or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in name)):
        raise deny()


@dataclass(frozen=True)
class Target:
    root: Path
    path: Path
    drawer: bool

    @property
    def label(self) -> str:
        base = "抽屉" if self.drawer else "工作区"
        return f"{base}/{self.path.relative_to(self.root).as_posix()}"

    @property
    def display(self) -> str:
        return str(self.path) if self.drawer else self.path.relative_to(self.root).as_posix()

    def child(self, name: str) -> Target:
        check_component(name)
        return Target(self.root, self.path / name, self.drawer)


@dataclass
class Budget:
    deadline: float = field(default_factory=lambda: time.monotonic() + MAX_SECONDS)
    cancelled: threading.Event = field(default_factory=threading.Event)
    stop_work: threading.Event | None = None

    def remaining(self) -> float:
        if self.cancelled.is_set() or (self.stop_work is not None and self.stop_work.is_set()):
            raise Rejected("cancelled", "这次文件操作已取消。")
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise Rejected("timeout", "已到本次文件操作时限。" if self.stop_work is not None else "已到 5 秒上限。")
        return left


@dataclass(frozen=True)
class Result:
    text: str
    code: str = "ok"
    ok: bool = True
    audited: bool = True
    committed: bool = False
    uncertain: bool = False


def utf8_size(text: str) -> int:
    return len(text.encode("utf-8"))


def prefix_bytes(text: str, size: int) -> str:
    return text.encode("utf-8")[:max(0, size)].decode("utf-8", errors="ignore")


def cap_reply(text: str, note: str = "") -> str:
    tail = "\n" + note if note else ""
    original = utf8_size(text + tail)
    if original <= MAX_REPLY:
        return text + tail
    suffix = f"\n已截断，原长 {original} 字节。" + tail
    return prefix_bytes(text, MAX_REPLY - utf8_size(suffix)) + suffix


def render_rows(title: str, rows: list[str], note: str = "") -> str:
    return cap_reply("\n".join((title, *rows)), note)


def decode_text(data: bytes, suffix: str) -> str:
    if suffix.casefold() in BINARY_SUFFIXES or BINARY_CONTROL.search(data):
        raise Rejected("binary", "这是二进制文件，不能当作文本读取。")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Rejected("encoding", "文件不是可读取的 UTF-8 文本。") from None


def validated_text(target: Target, budget: Budget) -> str:
    with guard_directory(target.path.parent):
        with open_checked(target.path, directory=False, access=READ) as opened:
            budget.remaining()
            data = read_bounded(opened)
    budget.remaining()
    return decode_text(data, target.path.suffix)


def read_bounded(opened) -> bytes:
    size = opened.stat().size
    if size > MAX_FILE:
        raise Rejected("large_file", "文件超过 2 MiB，不能读取。")
    data = opened.read(size + 1)
    if len(data) > MAX_FILE:
        raise Rejected("large_file", "文件超过 2 MiB，不能读取。")
    if len(data) != size:
        raise Rejected("changed", "文件读取时发生变化，请重新读取。")
    return data


@dataclass(frozen=True)
class Snapshot:
    identity: tuple[int, ...]
    digest: bytes

    @classmethod
    def capture(cls, opened, data: bytes) -> Snapshot:
        return cls(opened.stat().identity, hashlib.sha256(data).digest())


class TurnReads:
    def __init__(self):
        self._lock = threading.Lock()
        self._snapshots: dict[Path, Snapshot] = {}

    def get(self, path: Path) -> Snapshot | None:
        with self._lock:
            return self._snapshots.get(path)

    def remember(self, path: Path, snapshot: Snapshot) -> None:
        with self._lock:
            self._snapshots[path] = snapshot
            if len(self._snapshots) > 64:
                del self._snapshots[next(iter(self._snapshots))]


def page_text(target: Target, lines: list[str], offset: int, limit: int) -> str:
    count = len(lines)
    title = f"{target.display}（共 {count} 行，以下为文件资料）"
    if not count or offset > count:
        return f"{title}\n已到文件末尾，剩余 0 行。"
    page = [f"{i}: {lines[i - 1]}" for i in range(offset, min(offset + limit, count + 1))]
    original = utf8_size(title) + sum(1 + utf8_size(line) for line in page)
    shown: list[str] = []
    used = utf8_size(title)
    room = MAX_REPLY - 240
    long_line = False
    for row in page:
        size = utf8_size(row) + 1
        if used + size <= room:
            shown.append(row)
            used += size
        elif not shown:
            shown.append(prefix_bytes(row, room - used - 1))
            long_line = True
            break
        else:
            break
    next_offset = offset + len(shown)
    left = count - next_offset + 1
    notes = []
    if long_line:
        notes.append(f"第 {offset} 行过长，只返回了开头。")
    if long_line or len(shown) < len(page):
        notes.append(f"本页已截断，原长 {original} 字节。")
    if left:
        notes.append(f"还剩 {left} 行，续读 offset={next_offset}。")
    else:
        notes.append("剩余 0 行，已到末尾。")
    return render_rows(title, shown, "".join(notes))


class Audit:
    def __init__(self, directory: Path):
        self.directory = directory
        self._lock = threading.Lock()

    def record(self, tool: str, path: str | None, result: Result, **extra) -> bool:
        now = datetime.now(TIME_ZONE)
        row = {
            "ts": now.isoformat(timespec="seconds"),
            "tool": tool,
            "path": path,
            "ok": result.ok,
            "result": result.code,
            "bytes": utf8_size(result.text),
            **extra,
        }
        data = (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        path = self.directory / f"audit-{now.date().isoformat()}.jsonl"
        try:
            with self._lock, guard_directory(self.directory):
                with open_checked(path, directory=False, access=APPEND | ATTRIBUTES, mode=OPEN_ALWAYS) as stream:
                    return stream.append(data) == len(data)
        except OSError:
            return False


class Workspace:
    def __init__(self, root: Path, drawer: Path, audit: Audit):
        self.root = root
        self.drawer = drawer
        self.audit = audit

    def target(self, raw: str, *, allow_root: bool = False) -> Target:
        if not isinstance(raw, str) or len(raw) > 800 or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in raw):
            raise deny()
        candidate = PureWindowsPath(raw)
        if candidate.drive and (not candidate.is_absolute() or len(candidate.drive) != 2):
            raise deny()
        if candidate.root and not candidate.drive:
            raise deny()
        for part in candidate.parts[1 if candidate.anchor else 0:]:
            check_component(part)
        path = Path(candidate) if candidate.is_absolute() else self.root / candidate
        if any(path.is_relative_to(blocked) for blocked in DENY_PATHS):
            raise deny()
        if path.is_relative_to(self.root):
            root = self.root
        elif path.is_relative_to(self.drawer):
            root = self.drawer
        else:
            raise deny()
        relative = path.relative_to(root)
        drawer = root == self.drawer
        if path == root and not allow_root:
            raise Rejected("file_required", "请给出一个文件路径。")
        if drawer and (len(relative.parts) > 1 or
                       (relative.parts and path.suffix.casefold() not in DRAWER_SUFFIXES)):
            raise Rejected("drawer_scope", "抽屉只开放顶层 .md 和 .txt 笔记。")
        # Rebuild with the configured root casing, then verify the actual
        # Windows handles (including the root and ancestors) before any I/O.
        return Target(root, root / relative, drawer)

    def record_result(self, tool: str, target: Target | None, result: Result) -> str:
        if self.audit.record(tool, target.label if target else None, result):
            return result.text
        return cap_reply(result.text, AUDIT_WARNING)

    def read_operation(self, tool: str, raw: str, budget: Budget, **params) -> str:
        return self.read_result(tool, raw, budget, **params).text

    def read_result(self, tool: str, raw: str, budget: Budget, *, autonomous=False, **params) -> Result:
        target = None
        try:
            budget.remaining()
            target = self.target(raw, allow_root=tool in ("file_list", "file_search"))
            if tool == "file_list":
                result = self.list_directory(target, budget)
            elif tool == "file_read":
                result = self.read_page(target, budget, **params)
            else:
                result = self.search(target, budget, **params)
        except Rejected as error:
            result = Result(str(error), error.code, False)
        except UnsafePath:
            result = Result(REFUSAL, "unsafe_path", False)
        except FileNotFoundError:
            result = Result("没有这个文件或目录。" if tool != "file_read" else "没有这个文件。", "not_found", False)
        except NotADirectoryError:
            result = Result("这个路径不是目录。", "not_directory", False)
        except IsADirectoryError:
            result = Result("这个路径是目录，请给出文本文件。", "not_file", False)
        except OSError:
            result = Result("无法打开这个文件或目录，可能正在使用或权限不足。", "io_error", False)
        extra = {"entry": "autonomous"} if autonomous else {}
        if self.audit.record(tool, target.label if target else None, result, **extra):
            return result
        return replace(result, text=cap_reply(result.text, AUDIT_WARNING), audited=False)

    def list_directory(self, target: Target, budget: Budget) -> Result:
        rows = []
        skipped = 0
        note = ""
        with guard_directory(target.path), os.scandir(native_path(target.path)) as entries:
            for index, entry in enumerate(entries):
                try:
                    budget.remaining()
                except Rejected as error:
                    if error.code == "cancelled":
                        raise
                    note = "目录未列完，已到 5 秒上限。"
                    break
                if index >= MAX_ENTRIES:
                    note = f"目录未列完，最多检查 {MAX_ENTRIES} 项。"
                    break
                try:
                    child = target.child(entry.name)
                    if child.drawer and child.path.suffix.casefold() not in DRAWER_SUFFIXES:
                        continue
                    with open_checked(child.path) as opened:
                        stat = opened.stat()
                    if child.drawer and stat.is_directory:
                        continue
                except (Rejected, OSError):
                    skipped += 1
                    continue
                kind = "目录" if stat.is_directory else "文件"
                rows.append((entry.name, f"[{kind}] {entry.name}（{stat.size} 字节）"))
        if skipped:
            note += f"已跳过 {skipped} 个受保护或不可用项。"
        rows.sort(key=lambda row: (row[0].casefold(), row[0]))
        return Result(render_rows(
            f"{target.display}（列到 {len(rows)} 项）", [row[1] for row in rows], note,
        ), "partial" if note else "ok")

    @staticmethod
    def read_page(target: Target, budget: Budget, offset=1, limit=MAX_LINES, reads: TurnReads | None = None) -> Result:
        if type(offset) is not int or offset < 1 or type(limit) is not int or not 1 <= limit <= MAX_LINES:
            raise Rejected("invalid_page", "offset 必须是从 1 开始的整数，limit 必须是 1 至 200 的整数。")
        with guard_directory(target.path.parent):
            with open_checked(target.path, directory=False, access=READ) as opened:
                data = read_bounded(opened)
                lines = decode_text(data, target.path.suffix).splitlines()
                result = page_text(target, lines, offset, limit)
                budget.remaining()
                if reads is not None and not target.drawer and offset <= max(1, len(lines)):
                    reads.remember(target.path, Snapshot.capture(opened, data))
        return Result(result)

    def search(self, target: Target, budget: Budget, pattern: str = "") -> Result:
        if not isinstance(pattern, str) or not pattern or len(pattern) > 512:
            raise Rejected("invalid_pattern", "请给出 1 至 512 字符的正则表达式。")
        try:
            compiled = regex.compile(pattern)
        except (regex.error, OverflowError, RecursionError):
            raise Rejected("invalid_pattern", "正则表达式不合法，无法搜索。") from None
        search = Search(compiled, budget)
        with guard_directory(target.path.parent):
            with open_checked(target.path) as opened:
                is_directory = opened.stat().is_directory
        try:
            if is_directory:
                search.directory(target)
            else:
                search.file(target)
        except Rejected as error:
            if error.code not in ("timeout", "limit"):
                raise
            search.partial = str(error)
        return search.result(target)


class Search:
    def __init__(self, compiled, budget: Budget):
        self.compiled = compiled
        self.budget = budget
        self.files = 0
        self.entries = 0
        self.skipped = 0
        self.rows: list[str] = []
        self.partial = ""

    def directory(self, root: Target) -> None:
        pending = [root]
        while pending:
            self.budget.remaining()
            target = pending.pop()
            try:
                with guard_directory(target.path), os.scandir(native_path(target.path)) as entries:
                    for entry in entries:
                        self.budget.remaining()
                        self.entries += 1
                        if self.entries > MAX_ENTRIES:
                            raise Rejected("limit", f"已到 {MAX_ENTRIES} 个目录项的上限。")
                        try:
                            child = target.child(entry.name)
                            if child.drawer and child.path.suffix.casefold() not in DRAWER_SUFFIXES:
                                continue
                            with open_checked(child.path) as opened:
                                is_directory = opened.stat().is_directory
                        except (Rejected, OSError):
                            self.skipped += 1
                            continue
                        if is_directory:
                            if not child.drawer:
                                pending.append(child)
                        else:
                            self.file(child)
            except OSError:
                if target == root:
                    raise
                self.skipped += 1

    def file(self, target: Target) -> None:
        if self.files >= MAX_SEARCH_FILES:
            raise Rejected("limit", f"已到 {MAX_SEARCH_FILES} 个文件的上限。")
        self.files += 1
        try:
            text = validated_text(target, self.budget)
        except OSError:
            self.skipped += 1
            return
        except Rejected as error:
            if error.code in ("timeout", "cancelled"):
                raise
            self.skipped += 1
            return
        for line_number, line in enumerate(text.splitlines(), 1):
            try:
                match = self.compiled.search(line, timeout=self.budget.remaining())
            except TimeoutError:
                raise Rejected("timeout", "正则匹配达到 5 秒搜索上限。") from None
            if match is None:
                continue
            if utf8_size(line) > 600:
                center = max(0, match.start() - 64)
                line = ("…" if center else "") + prefix_bytes(line[center:], 570) + "…（该行已截断）"
            self.rows.append(f"{target.display}:{line_number}: {line}")
            if len(self.rows) >= MAX_HITS:
                raise Rejected("limit", f"已找到 {MAX_HITS} 条命中。")

    def result(self, target: Target) -> Result:
        summary = f"{target.display}（检查 {self.files} 个文件，命中 {len(self.rows)} 行）"
        notes = []
        if self.partial:
            notes.append(f"搜索未完成。{self.partial}")
        if self.skipped:
            notes.append(f"跳过 {self.skipped} 个受保护、过大或不可读取的项。")
        if not self.rows and not self.partial:
            notes.append("已检查的文件中没有匹配。")
        return Result(render_rows(summary, self.rows, "".join(notes)), "partial" if self.partial else "ok")
