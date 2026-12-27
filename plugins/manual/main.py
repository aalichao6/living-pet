"""工具手册：从人设里搬出来的操作说明（2026-11-08）。

人设只留「能做什么、不许做什么」，怎么按键、参数怎么填，全在
./runtime/astrbot/data/manual.default.md 里。她想查的时候调 read_manual。

边界：
  · 只给已核验的主人私聊及授权内部任务，自主时间须实际选中 read_manual
  · 只读，不写不改
  · 一次最多两节，每节最多 1800 字，超出时分段，可按目录续查
"""
from __future__ import annotations

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
from pathlib import Path
import re
from data.plugins._jingjing_access import private_access

from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register
from astrbot.api import llm_tool

MANUAL = Path(str(PATHS.manual_file))
# A tool name should open its own instructions before cross references.
_TOPICS = {
    "file_append":"工作区工具", "file_read":"工作区工具", "save_material":"画画与画册",
    "browse_materials":"画画与画册", "browse_album":"画画与画册", "bili_look":"B 站播放",
    "read_manual":"行动、停止", "reply_comment":"QQ 空间", "mark_screen":"指给他看",
    "write_to_mom":"写信", "pc_watch":"陪主人", "remember":"长期记忆",
    "bili_comments":"B 站互动", "bili_explore":"逛 B", "bili_check_inbox":"B 站消息",
    "bili_reply":"B 站互动", "bili_comment":"B 站互动",
    "drawer":"抽屉里的笔记", "workspace_work":"工作区工具", "web_research":"联网搜索",
    "paint_picture":"画画与画册", "start_my_time":"自主时间的开始",
    "send_sticker":"你的表情包", "read_diary":"每天的收尾", "write_diary":"每天的收尾",
    "pin_memory":"长期记忆", "recall":"翻旧账", "room_act":"使用家具",
    "room_activity":"使用家具", "room_status":"房间生活",
}


def _rank(key, title, body):
    k = key.casefold()
    t = title.casefold().strip("：: ")
    if t == k.strip("：: ") or (_TOPICS.get(k) and title.startswith(_TOPICS[k])):
        return 0
    if k in t:
        return 1
    if re.fullmatch(r"[a-z0-9_]+", k):
        return 2 if re.search(r"(?<![a-z0-9_])"+re.escape(k)+r"(?![a-z0-9_])", body.casefold()) else 4
    return 3 if k in body.casefold() else 4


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
    pages = []
    for t, body in blocks:
        part = 1
        while len(body) > 1800:
            cut = body.rfind("\n", 0, 1801)
            if cut < 1:
                cut = 1800
            pages.append((t if part==1 else f"{t}（续{part}）", body[:cut]))
            body = body[cut:].lstrip("\n")
            part += 1
        pages.append((t if part==1 else f"{t}（续{part}）", body))
    return pages


@register("manual", "Codex", "角色工具手册：工具怎么用，查这里", "1.0.0")
class Manual(Star):
    def __init__(self, context: Context):
        super().__init__(context)

    @staticmethod
    def _owner_only(event: AstrMessageEvent) -> bool:
        try:
            return private_access(event, "read_manual")
        except (AttributeError, TypeError, ValueError):
            return False

    @llm_tool(name="read_manual")
    async def read_manual(self, event: AstrMessageEvent, topic: str = "") -> str:
        """查自己的工具手册：某个工具怎么用、按键怎么按、参数怎么填。

        不确定自己会不会某个操作时，先查这里，别凭印象说"我不会"或瞎猜。
        topic 留空 = 列出全部目录。

        Args:
            topic(string): 工具名或关键词，如 pc_watch、reply_comment、写信、翻旧账。留空看目录，按完整标题可读续节。
        """
        if not self._owner_only(event):
            return "手册只在跟爹的私聊里查。"
        if not MANUAL.is_file():
            return "手册文件不见了，说一声让爹看看。"
        try:
            blocks = _sections(MANUAL.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError):
            return "手册文件不见了或未能读完整，稍后再查。"
        if not blocks:
            return "手册是空的。"
        key = (topic or "").strip()
        if not key:
            return "手册目录：" + "、".join(title for title, _ in blocks) + "。想查哪一节说个关键词。"
        ranked = [(_rank(key,t,b), t,b) for t,b in blocks]
        hits = [(t,b) for score,t,b in sorted(ranked,key=lambda x:x[0]) if score<4]
        if not hits:
            loose = [t for t, _ in blocks if any(ch in t for ch in key)]
            hint = ("；相近的有：" + "、".join(loose[:5])) if loose else ""
            return f"手册里没找到「{key}」{hint}。目录：" + "、".join(t for t, _ in blocks)
        out = []
        for title, body in hits[:2]:
            out.append(f"## {title}\n{body}")
        return "\n\n".join(out)

    async def terminate(self):
        return None
