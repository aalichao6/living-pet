"""daybook：两边的日子互通。

- `read_mom_day()`：娘那边今天/昨天发生了什么（娘写的日记要点 + 世界里的动静）
- `note_her_day(text)`：她留一句今天的话，给娘看
- `read_her_day()`：看她自己最近留的话

数据来源：
- 娘那边的日记：./home/
- 娘那边留给她的话：./home/
- 她留的话：./home/ 里「她写的」那几节
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import io
import os
import re
import time

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent

OWNER = IDS.owner_qq
DIARY_DIR = str(PATHS.companion_diary_dir)
DAYBOOK = str(PATHS.daybook_file)


def _today(offset: int = 0) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(time.time() + offset * 86400))


def _diary_of(day: str) -> str:
    p = os.path.join(DIARY_DIR, f"{day}.md")
    if not os.path.isfile(p):
        return ""
    text = io.open(p, encoding="utf-8").read()
    return text.strip()


def _sections(raw: str):
    out = []
    for block in raw.split("\n## "):
        block = block.lstrip("# ").strip()
        if not block:
            continue
        lines = block.splitlines()
        out.append((lines[0].strip(), "\n".join(lines[1:]).strip()))
    return out


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context

    def _ok(self, event) -> bool:
        try:
            return str(event.get_sender_id()) == OWNER and event.is_private_chat()
        except Exception:
            return False

    @llm_tool(name="read_mom_day")
    async def read_mom_day(self, event: AstrMessageEvent) -> str:
        """看看娘那边今天（和昨天）过得怎么样——她写的日记、她给你留的话。"""
        if not self._ok(event):
            return "这个只在跟爹的私聊里看。"
        parts = []
        for offset, label in ((0, "今天"), (-1, "昨天")):
            day = _today(offset)
            text = _diary_of(day)
            if text:
                # 只取前 30 行，别太长
                lines = text.splitlines()[:30]
                parts.append(f"【娘那边的{label}（{day}）】\n" + "\n".join(lines))
        if not parts:
            return "娘这两天没写日记，她那边大概没什么事。"
        return "\n\n".join(parts)

    @llm_tool(name="note_her_day")
    async def note_her_day(self, event: AstrMessageEvent, text: str) -> str:
        """把自己今天的一件事写进「两边的日子」，娘醒来会看到。

        Args:
            text(string): 一句话就行，比如“今天爹带我去雪原走了很久”
        """
        if not self._ok(event):
            return "这个只在跟爹的私聊里写。"
        body = (text or "").strip()
        if not body:
            return "没写内容。"
        body = body[:200]
        os.makedirs(os.path.dirname(DAYBOOK), exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M")
        with io.open(DAYBOOK, "a", encoding="utf-8") as f:
            f.write(f"\n## {stamp} · 她写的\n\n{body}\n")
        return "写进「两边的日子」了，娘会看到。"

    @llm_tool(name="read_her_day")
    async def read_her_day(self, event: AstrMessageEvent) -> str:
        """看看自己最近留给娘的话。"""
        if not self._ok(event):
            return "这个只在跟爹的私聊里看。"
        if not os.path.isfile(DAYBOOK):
            return "还没写过。"
        secs = [(h, b) for h, b in _sections(io.open(DAYBOOK, encoding="utf-8").read())
                if "她写的" in h]
        if not secs:
            return "还没写过。"
        return "\n\n".join(f"〔{h}〕\n{b}" for h, b in secs[-3:])
