"""工具手册：从人设里搬出来的操作说明（2026-11-08）。

人设只留「能做什么、不许做什么」，怎么按键、参数怎么填，全在
./runtime/astrbot/data/manual.default.md 里。她想查的时候调 read_manual。

边界：
  · 只在跟主人的私聊里能查（手册里有群号这类内部信息）
  · 只读，不写不改
  · 命中最多两节，每节截 1800 字，免得一次塞满上下文
"""
from __future__ import annotations

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
from pathlib import Path

from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register
from astrbot.api import llm_tool

MANUAL = Path(str(PATHS.manual_file))
OWNER = IDS.owner_qq


def _sections(text: str):
    """把「## 标题 + ```text 正文 ```」切成 [(标题, 正文)]。"""
    blocks = []
    title = None
    buf = []
    in_code = False
    for line in text.splitlines():
        if line.startswith("## "):
            if title and title != "目录":
                blocks.append((title, "\n".join(buf).strip()))
            title = line[3:].strip()
            buf = []
            in_code = False
        elif line.startswith("```"):
            in_code = not in_code
        elif title and in_code:
            buf.append(line)
    if title:
        if title != "目录":
            blocks.append((title, "\n".join(buf).strip()))
    return blocks


@register("manual", "Codex", "角色工具手册：工具怎么用，查这里", "1.0.0")
class Manual(Star):
    def __init__(self, context: Context):
        super().__init__(context)

    @staticmethod
    def _owner_only(event: AstrMessageEvent) -> bool:
        return (str(event.get_sender_id()) == OWNER
                and "GroupMessage" not in str(event.get_message_type() or "FriendMessage"))

    @llm_tool(name="read_manual")
    async def read_manual(self, event: AstrMessageEvent, topic: str = "") -> str:
        """查自己的工具手册：某个工具怎么用、按键怎么按、参数怎么填。

        不确定自己会不会某个操作时，先查这里，别凭印象说"我不会"或瞎猜。
        topic 留空 = 列出全部目录。

        Args:
            topic(string): 关键词，例如「语音」「进游戏」「翻旧账」「看视频」
        """
        if not self._owner_only(event):
            return "手册只在跟爹的私聊里查。"
        if not MANUAL.is_file():
            return "手册文件不见了，说一声让爹看看。"
        blocks = _sections(MANUAL.read_text(encoding="utf-8"))
        if not blocks:
            return "手册是空的。"
        key = (topic or "").strip()
        if not key:
            return "手册目录：" + "、".join(title for title, _ in blocks) + "。想查哪一节说个关键词。"
        # 最多两节。先给同名章节，避免「自主时间」被文中提及的两条 B 站说明挤掉。
        hits = [(t, b) for t, b in blocks if key in t]
        hits.extend((t, b) for t, b in blocks if key not in t and key in b)
        if not hits:
            loose = [t for t, _ in blocks if any(ch in t for ch in key)]
            hint = ("；相近的有：" + "、".join(loose[:5])) if loose else ""
            return f"手册里没找到「{key}」{hint}。目录：" + "、".join(t for t, _ in blocks)
        out = []
        for title, body in hits[:2]:
            out.append(f"## {title}\n{body[:1800]}")
        return "\n\n".join(out)

    async def terminate(self):
        return None
