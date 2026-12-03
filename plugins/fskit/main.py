"""fskit: Sandboxed read-only directory viewer strictly confined to `./home/`."""

from __future__ import annotations

import os
from pathlib import Path

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent
from data.plugins._pet_access import private_access, PRIVATE_ONLY
from data.plugins._pet_config import IDS, SANDBOX


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context

    def _check_enabled_and_auth(self, event: AstrMessageEvent, tool_name: str) -> str | None:
        if not private_access(event, tool_name):
            return PRIVATE_ONLY
        if not IDS.fskit_enabled:
            return "文件查看扩展当前默认关闭（可在管理控制台的高权限设置中为指定家庭子目录开启）。"
        return None

    @llm_tool(name="look_dir")
    async def look_dir(self, event: AstrMessageEvent, path: str = "") -> str:
        """查看角色家庭沙箱目录（./home/）下的文件与子目录列表。

        Args:
            path(string): 家庭目录内的相对路径，如 diary 或 drawer
        """
        err = self._check_enabled_and_auth(event, "look_dir")
        if err:
            return err
        try:
            roots = SANDBOX.get_allowed_home_roots()
            target = SANDBOX.verify_sandbox_path(path, allowed_roots=roots)
        except SANDBOX.SandboxViolation as exc:
            return str(exc)
        if not target.is_dir():
            return "该目录不存在。"
        entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:80]
        if not entries:
            return "目录是空的。"
        return "\n".join(f"[DIR] {p.name}" if p.is_dir() else f"{p.name} ({p.stat().st_size}B)" for p in entries)

    @llm_tool(name="look_file")
    async def look_file(self, event: AstrMessageEvent, path: str, max_chars: int = 3000) -> str:
        """只读查看角色家庭沙箱目录内的文本文件内容。

        Args:
            path(string): 家庭目录内的相对文件路径
            max_chars(number): 最大读取字符数，默认 3000
        """
        err = self._check_enabled_and_auth(event, "look_file")
        if err:
            return err
        try:
            roots = SANDBOX.get_allowed_home_roots()
            target = SANDBOX.verify_sandbox_path(path, allowed_roots=roots)
        except SANDBOX.SandboxViolation as exc:
            return str(exc)
        if not target.is_file():
            return "文件不存在。"
        cap = max(200, min(int(max_chars or 3000), 8000))
        return target.read_text(encoding="utf-8", errors="replace")[:cap]

    @llm_tool(name="find_file")
    async def find_file(self, event: AstrMessageEvent, keyword: str) -> str:
        """在已授权的角色家庭沙箱子目录中按文件名关键字搜索。

        Args:
            keyword(string): 文件名关键字
        """
        err = self._check_enabled_and_auth(event, "find_file")
        if err:
            return err
        kw = (keyword or "").strip().lower()
        if not kw:
            return "请提供搜索关键字。"
        hits: list[str] = []
        roots = SANDBOX.get_allowed_home_roots()
        for root in roots:
            if not root.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                for fname in filenames:
                    if kw in fname.lower():
                        full = Path(dirpath) / fname
                        hits.append(str(full.relative_to(root.parent)))
                        if len(hits) >= 40:
                            return "\n".join(hits)
        return "\n".join(hits) if hits else "未找到匹配的文件。"
