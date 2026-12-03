"""Checked text writes and append-only drawer notes."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from datetime import datetime
from difflib import SequenceMatcher
import os
import re
import threading
from uuid import uuid4

from .files import (
    AUDIT_WARNING, BINARY_CONTROL, DRAWER_SUFFIXES, MAX_FILE, REFUSAL, TIME_ZONE,
    Budget, Rejected, Result, Snapshot, Target, TurnReads, Workspace, cap_reply,
    decode_text, read_bounded,
)
from .windows_io import (
    APPEND, ATTRIBUTES, READ, SHARE_DELETE, SHARE_READ, UnsafePath,
    guard_directory, native_path, open_checked, stage_file,
)


WRITE_SUFFIXES = frozenset((".txt", ".md", ".json", ".py", ".js", ".html", ".css", ".yml", ".yaml", ".log"))
DRAWER_BYTES = 20_000
DRAWER_FILES = 200
LINE_BREAK = re.compile(r"\r\n|\r|\n")
BOM = b"\xef\xbb\xbf"
REREAD = "文件已变化，请用 file_read 重读后再修改。"


@dataclass
class WriteReceipt:
    autonomous: bool = False
    number: str = field(default_factory=lambda: uuid4().hex)
    committed: bool = False
    uncertain: bool = False
    changed_bytes: int = 0


def text_bytes(text: str, limit: int) -> bytes:
    if not isinstance(text, str):
        raise Rejected("invalid_text", "请提供文本内容。")
    if len(text) > limit:
        raise Rejected("large_write", f"文本超过 {limit} 字节上限。")
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        raise Rejected("invalid_text", "这段文字无法编码为 UTF-8。") from None
    if len(data) > limit:
        raise Rejected("large_write", f"文本超过 {limit} 字节上限。")
    if BINARY_CONTROL.search(data):
        raise Rejected("invalid_text", "内容含有不支持的控制字符。")
    return data


def uniform_eol(text: str) -> str | None:
    matches = LINE_BREAK.finditer(text)
    first = next(matches, None)
    if first is None:
        return None
    ending = first.group()
    return ending if all(match.group() == ending for match in matches) else None


def exact_edit(original: str, old: str, new: str, budget: Budget) -> str:
    text_bytes(old, MAX_FILE)
    text_bytes(new, MAX_FILE)
    if not old:
        raise Rejected("empty_old", "old 不能为空。")
    ending = uniform_eol(original)
    if ending:
        old, new = (LINE_BREAK.sub(lambda _: ending, value) for value in (old, new))
    first = original.find(old)
    hit = first
    count = 0
    while hit != -1:
        count += 1
        if count % 16 == 0:
            budget.remaining()
        hit = original.find(old, hit + 1)
    if count != 1:
        raise Rejected("ambiguous_edit", f"old 命中 {count} 次，只有恰好 1 次才会修改。")
    return original[:first] + new + original[first + len(old):]


def line_changes(before: str, after: str) -> str:
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    first = 0
    stop_old, stop_new = len(old), len(new)
    while first < min(stop_old, stop_new) and old[first] == new[first]:
        first += 1
    while stop_old > first and stop_new > first and old[stop_old - 1] == new[stop_new - 1]:
        stop_old -= 1
        stop_new -= 1
    old, new = old[first:stop_old], new[first:stop_new]
    if len(old) * len(new) > 4_000_000:
        return f"改动区段按整段统计，新增 {len(new)} 行，删除 {len(old)} 行。"
    deleted = added = 0
    for tag, a, b, c, d in SequenceMatcher(None, old, new).get_opcodes():
        if tag != "equal":
            deleted += b - a
            added += d - c
    return f"新增 {added} 行，删除 {deleted} 行。"


def drawer_addition(target: Target, before: str, content: str, *, autonomous=False) -> bytes:
    if not isinstance(content, str) or not content.strip():
        raise Rejected("empty_append", "没有可追加的文字。")
    text_bytes(content, DRAWER_BYTES)
    ending = uniform_eol(before) or "\n"
    addition = LINE_BREAK.sub(lambda _: ending, content)
    prefix = ending if before and not before.endswith(("\r", "\n")) else ""
    if target.path.name.casefold().startswith("自主时间记录-") and target.path.suffix.casefold() == ".md":
        at = datetime.now(TIME_ZONE).strftime("%Y-%m-%d %H:%M")
        source = "自主时间工作区工具" if autonomous else "QQ 工作区工具"
        prefix += (ending if before else "") + f"> 补记来自 {source}（北京时间 {at}）" + ending + ending
    return text_bytes(prefix + addition, DRAWER_BYTES)


class Writes:
    def __init__(self, files: Workspace):
        self.files = files
        self._lock = threading.Lock()
        self._check_required = False

    def run(self, tool: str, raw: str, budget: Budget, reads: TurnReads, **params) -> str:
        return self.run_result(tool, raw, budget, reads, **params).text

    def run_result(self, tool: str, raw: str, budget: Budget, reads: TurnReads, *, autonomous=False, **params) -> Result:
        receipt = WriteReceipt(autonomous=autonomous)
        extra = {"entry": "autonomous"} if autonomous else {}
        target = None
        with self._lock:
            try:
                budget.remaining()
                if self._check_required:
                    raise Rejected("check_required", "上一次写入需要核对，当前写工具已暂停。")
                target = self.files.target(raw)
                with guard_directory(target.path.parent):
                    result = self.change(tool, target, budget, reads, receipt, **params)
            except Rejected as error:
                result = Result(str(error), error.code, False)
            except UnsafePath:
                result = Result(REFUSAL, "unsafe_path", False)
            except FileNotFoundError:
                result = Result("文件或它的目录不存在。", "not_found", False)
            except (IsADirectoryError, NotADirectoryError):
                result = Result("请给出已有目录下的文本文件路径。", "not_file", False)
            except OSError:
                result = Result("文件正在使用或无法写入。请先核对文件状态。", "io_error", False)
            if receipt.uncertain:
                self._check_required = True
                result = Result("追加结果待核对，请先读取文件确认，别重复追加。", "uncertain", False)
            logged = self.files.audit.record(
                tool, target.label if target else None, result, phase="result",
                operation=receipt.number, written_bytes=receipt.changed_bytes, **extra,
            )
            if logged:
                return replace(result, committed=receipt.committed, uncertain=receipt.uncertain,
                               audited=result.code != "audit_unavailable",
                               ok=result.ok and not receipt.uncertain)
            if receipt.committed:
                self._check_required = True
                return replace(result, text=cap_reply(result.text, "文件已写入，审计记录失败。先核对文件，别重复写入。"),
                               audited=False, committed=True)
            if result.code == "audit_unavailable":
                return replace(result, audited=False)
            return replace(result, text=cap_reply(result.text, AUDIT_WARNING), audited=False, uncertain=receipt.uncertain)

    def intent(self, tool: str, target: Target, budget: Budget, receipt: WriteReceipt, size: int) -> None:
        budget.remaining()
        extra = {"entry": "autonomous"} if receipt.autonomous else {}
        if not self.files.audit.record(
            tool, target.label, Result("", "pending"), phase="intent", operation=receipt.number,
            requested_bytes=size, **extra,
        ):
            raise Rejected("audit_unavailable", "审计不可用，文件没有写入。")
        budget.remaining()

    def change(
        self, tool: str, target: Target, budget: Budget, reads: TurnReads, receipt: WriteReceipt,
        content: str | None = None, old: str | None = None, new: str | None = None,
        replace_existing: bool = False,
    ) -> Result:
        suffix = target.path.suffix.casefold()
        if target.drawer:
            if tool == "file_edit" or replace_existing:
                raise Rejected("drawer_append_only", "抽屉里的已有笔记不能替换，只能用 file_append 追加。")
            if tool == "file_append":
                return self.append_note(tool, target, budget, receipt, content)
            if suffix != ".md":
                raise Rejected("drawer_create_md", "在抽屉新建笔记只允许 .md。")
            return self.new_note(tool, target, budget, receipt, content)
        if tool == "file_append":
            raise Rejected("drawer_only", "file_append 只用于抽屉里已有的笔记。")
        if suffix not in WRITE_SUFFIXES:
            raise Rejected("write_suffix", "这个后缀不在工作区的文本写入白名单内。")
        return self.work_file(tool, target, budget, reads, receipt, content, old, new, replace_existing)

    def work_file(
        self, tool: str, target: Target, budget: Budget, reads: TurnReads, receipt: WriteReceipt,
        content: str | None, old: str | None, new: str | None, replace_existing: bool,
    ) -> Result:
        snapshot = reads.get(target.path)
        with ExitStack() as stack:
            try:
                current = stack.enter_context(open_checked(
                    target.path, directory=False, access=READ, share=SHARE_READ | SHARE_DELETE,
                ))
            except FileNotFoundError:
                current = None
            if current is None:
                if snapshot is not None:
                    raise Rejected("changed", REREAD)
                if tool == "file_edit" or replace_existing:
                    raise Rejected("not_found", "没有这个文件。")
                data = text_bytes(content, MAX_FILE)
                self.publish_new(tool, target, budget, receipt, data)
                return Result(f"已新建工作区文件 {target.display}（{len(data)} 字节）。", "created")
            if tool == "file_write" and receipt.autonomous and not replace_existing:
                raise Rejected("already_exists", "同名文件已存在。先用 file_read 读取，再明确选择覆盖或精确修改。")
            if snapshot is None:
                when = "本次自主工作内" if receipt.autonomous else "这条 QQ 消息内"
                raise Rejected("read_required", f"已有文件请在{when}先用 file_read 读取，再修改。")
            original = read_bounded(current)
            if Snapshot.capture(current, original) != snapshot:
                raise Rejected("changed", REREAD)
            before = decode_text(original, target.path.suffix)
            if tool == "file_edit":
                after = exact_edit(before, old, new, budget)
            else:
                text_bytes(content, MAX_FILE)
                ending = uniform_eol(before)
                after = LINE_BREAK.sub(lambda _: ending, content) if ending else content
            data = (BOM if original.startswith(BOM) else b"") + text_bytes(after, MAX_FILE)
            if len(data) > MAX_FILE:
                raise Rejected("large_write", "写入后文件会超过 2 MiB。")
            if data == original:
                return Result(f"{target.display} 内容相同，未改动。", "unchanged")
            summary = line_changes(before, after)
            self.intent(tool, target, budget, receipt, len(data))
            with stage_file(target.path, data) as (staged, commit):
                version = Snapshot.capture(staged, data)
                # Existing handles exclude other writers. Verify the name
                # still points at that same file immediately before replacement.
                try:
                    with open_checked(target.path, directory=False, share=SHARE_READ | SHARE_DELETE) as latest:
                        if latest.stat().identity != snapshot.identity:
                            raise Rejected("changed", REREAD)
                        budget.remaining()
                        commit(replace=True)
                except FileNotFoundError:
                    raise Rejected("changed", REREAD) from None
                receipt.committed = True
                receipt.changed_bytes = len(data)
            reads.remember(target.path, version)
        return Result(f"已修改工作区文件 {target.display}。{summary}", "updated")

    def publish_new(
        self, tool: str, target: Target, budget: Budget, receipt: WriteReceipt, data: bytes,
    ) -> None:
        self.intent(tool, target, budget, receipt, len(data))
        try:
            with stage_file(target.path, data) as (_, commit):
                if target.drawer:
                    self.check_drawer_count(target, budget)
                budget.remaining()
                commit(replace=False)
                receipt.committed = True
                receipt.changed_bytes = len(data)
        except FileExistsError:
            raise Rejected("already_exists", "同名文件已存在，新建没有覆盖。") from None

    @staticmethod
    def check_drawer_count(target: Target, budget: Budget) -> None:
        count = 0
        with os.scandir(native_path(target.root)) as entries:
            for entry in entries:
                budget.remaining()
                if os.path.splitext(entry.name)[1].casefold() in DRAWER_SUFFIXES and not entry.is_dir(follow_symlinks=False):
                    count += 1
                    if count >= DRAWER_FILES:
                        raise Rejected("drawer_full", f"抽屉已有 {DRAWER_FILES} 个笔记，不能再新建。")

    def new_note(
        self, tool: str, target: Target, budget: Budget, receipt: WriteReceipt, content: str | None,
    ) -> Result:
        try:
            with open_checked(target.path, directory=False, access=ATTRIBUTES):
                raise Rejected("drawer_append_only", "抽屉里的已有笔记不能覆盖，只能用 file_append 追加。")
        except FileNotFoundError:
            pass
        if target.path.name.casefold().startswith("自主时间记录-"):
            data = drawer_addition(target, "", content, autonomous=receipt.autonomous)
        else:
            data = text_bytes(content, DRAWER_BYTES)
        self.publish_new(tool, target, budget, receipt, data)
        return Result(f"已在抽屉新建 {target.path.name}（{len(data)} 字节）。", "created")

    def append_note(
        self, tool: str, target: Target, budget: Budget, receipt: WriteReceipt, content: str | None,
    ) -> Result:
        with open_checked(target.path, directory=False, access=READ | APPEND) as opened:
            size = opened.stat().size
            if size >= DRAWER_BYTES:
                raise Rejected("drawer_note_full", f"抽屉笔记达到 {DRAWER_BYTES} 字节上限。")
            before = decode_text(read_bounded(opened), target.path.suffix)
            addition = drawer_addition(target, before, content, autonomous=receipt.autonomous)
            if size + len(addition) > DRAWER_BYTES:
                raise Rejected("drawer_note_full", f"追加后会超过抽屉单文件 {DRAWER_BYTES} 字节上限。")
            self.intent(tool, target, budget, receipt, len(addition))
            receipt.uncertain = True
            count = opened.append(addition)
            receipt.changed_bytes = count
            if count == len(addition):
                receipt.uncertain = False
                receipt.committed = True
        return Result(f"已在 {target.path.name} 末尾追加 {receipt.changed_bytes} 字节。", "appended")
