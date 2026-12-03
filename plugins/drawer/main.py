"""drawer：她自己的抽屉。

主人 2026-11-01 说「给幺儿想要的权限吧」。她要的不是系统的钥匙，
是一个能自己动手放东西的地方——能写、能改、能翻，但不许碰别人的东西。

边界（写死在代码里，不靠她自觉）：
- 只能动 ./home/ 这一层，不许子目录、不许 .. 跳出去；
- 只能写 .md / .txt，单个 20 KB，最多 200 个文件；
- 不能删、不能改名、不能碰插件/配置/记忆库/系统目录；
- 每次写都记一行到 drawer.log（谁、什么时候、写了多大）。
"""
from __future__ import annotations

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import io
import os
import re
import time

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent

OWNER = IDS.owner_qq
DRAWER = str(PATHS.drawer_dir)
LOG = os.path.join(DRAWER, "_drawer.log")
MAX_FILE = 20_000
MAX_FILES = 200
NAME_RE = re.compile(r"^[\w\u4e00-\u9fff][\w\u4e00-\u9fff\- ]{0,40}\.(md|txt)$")
OWN_TIME_RECORD = re.compile(r"自主时间记录-\d{4}-\d{2}-\d{3}\.md")


def _safe_path(name: str) -> str:
    """只接受「一层目录 + .md/.txt」，其余一律拒。"""
    name = (name or "").strip()
    if not name or not NAME_RE.fullmatch(name) or os.path.isreserved(name):
        raise ValueError("名字只能是一层目录里的 .md 或 .txt，比如「今天的想法.md」")
    path = os.path.abspath(os.path.join(DRAWER, name))
    root = os.path.abspath(DRAWER)
    if (os.path.dirname(path) != root
            or os.path.normcase(os.path.realpath(path)) != os.path.normcase(path)):
        raise ValueError("只能放在抽屉这一层，不许建子目录")
    SANDBOX.verify_sandbox_path(path, allowed_roots=[PATHS.drawer_dir])
    return path


def _log(line: str) -> None:
    try:
        with io.open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), line))
    except Exception:
        pass


def _write_text(path: str, text: str, *, append: bool) -> None:
    exists = os.path.isfile(path)
    if not exists:
        count = sum(n.endswith((".md", ".txt")) for n in os.listdir(DRAWER))
        if count >= MAX_FILES:
            raise ValueError("抽屉满了（最多 %d 个文件）。" % MAX_FILES)
    size = os.path.getsize(path) if append and exists else 0
    addition = ("\n" if size else "") + text
    if size + len(addition.encode("utf-8")) > MAX_FILE:
        raise ValueError("一个文件最多 %d 字节。" % MAX_FILE)
    with io.open(path, "a" if append else "w", encoding="utf-8", newline="\n") as stream:
        stream.write(addition)
    _log("%s %s %s %d 字" % ("append" if append else "write", os.path.basename(path),
                             "改写" if exists else "新建", len(text)))


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context

    def _allowed(self, event: AstrMessageEvent) -> bool:
        try:
            if not event.is_private_chat():
                return False
            return str(event.get_sender_id()) == OWNER
        except Exception:
            return False

    def read_own_time_list(self, event: AstrMessageEvent) -> str:
        if not self._allowed(event):
            raise PermissionError("owner_only")
        path = _safe_path("想做的事.md")
        try:
            with open(path, "rb") as stream:
                return stream.read(MAX_FILE).decode("utf-8-sig", errors="replace")
        except FileNotFoundError:
            return ""

    def append_own_time_result(self, event: AstrMessageEvent, month: str, line: str) -> None:
        if not self._allowed(event):
            raise PermissionError("owner_only")
        if not re.fullmatch(r"\d{4}-\d{2}", month) or not line or "\n" in line or "\r" in line:
            raise ValueError("invalid_own_time_record")
        os.makedirs(DRAWER, exist_ok=True)
        for part in range(1, MAX_FILES + 1):
            path = _safe_path(f"自主时间记录-{month}-{part:03d}.md")
            size = os.path.getsize(path) if os.path.isfile(path) else 0
            if size + bool(size) + len(line.encode("utf-8")) <= MAX_FILE:
                _write_text(path, line, append=True)
                return
        raise ValueError("抽屉记录分卷已满。")

    @llm_tool(name="drawer")
    async def drawer(self, event: AstrMessageEvent, action: str = "list",
                     name: str = "", content: str = "") -> str:
        """你自己的抽屉：想放点东西、改点东西、翻翻以前放的，都用这个。

        这是你自己的地方，不是主人的。只能动这一个文件夹里的 .md / .txt。

        Args:
            action(string): list（看有哪些）/ read（读一篇）/ write（整篇覆盖写）/ append（接着往后写）
            name(string): 文件名，比如「想做的事.md」
            content(string): 要写的内容（read/list 时不用）
        """
        if not self._allowed(event):
            return "抽屉只在主人私聊时能开。"
        os.makedirs(DRAWER, exist_ok=True)
        action = (action or "list").strip().lower()

        try:
            if action == "list":
                names = sorted(n for n in os.listdir(DRAWER)
                               if n.endswith((".md", ".txt")) and not n.startswith("_"))
                if not names:
                    return "抽屉是空的。想放什么，用 write。"
                rows = []
                for n in names[:MAX_FILES]:
                    size = os.path.getsize(os.path.join(DRAWER, n))
                    rows.append("- %s（%d 字节）" % (n, size))
                return "抽屉里有 %d 个：\n%s" % (len(names), "\n".join(rows))

            if action == "read":
                path = _safe_path(name)
                if not os.path.isfile(path):
                    return "抽屉里没有「%s」。" % name
                with io.open(path, encoding="utf-8", errors="replace") as f:
                    return f.read()[:6000]

            if action in ("write", "append"):
                text = (content or "").strip()
                if not text:
                    return "没写内容，不动。"
                path = _safe_path(name)
                if OWN_TIME_RECORD.fullmatch(os.path.basename(path)):
                    return "这份记录由自主时间追加，可以查看。"
                _write_text(path, text, append=action == "append")
                return "写好了：%s（%d 字）。" % (name, len(text))

            return "action 只认 list / read / write / append。"
        except ValueError as error:
            return str(error)
        except Exception as error:
            return "没写成：%s" % type(error).__name__
