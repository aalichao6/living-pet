"""groupmem：把群里的动静带进私聊。

私聊（主人 / <TRUSTED_USER_ID>）时，把群 <GROUP_ID_1> 最近十来条消息拼进系统提示，
她就能接上群里的话，不用人复述。

只读 OneBot-v11 的 messages.db，不写、不改。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import json
import sqlite3
import time

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.core.agent.message import TextPart
from data.plugins._jingjing_access import hide_tools, qq_private

DB = str(ONEBOT_MIRROR.get_messages_db_path())
GROUPS = (IDS.allowed_groups if isinstance(IDS.allowed_groups, dict) else set(IDS.voice_groups))
PRIVATE_OK = set(IDS.trusted_private_users)
LIMIT = 14


def _recent_group_msgs(limit: int = LIMIT, group: str = ""):
    if group:
        ids = [group]
    else:
        ids = list(GROUPS.keys())
    rows = []
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
        for gid in ids:
            rows += con.execute(
                "select timestamp, data from messages where is_group = 1 and session_id = ? "
                "order by timestamp desc limit ?",
                (gid, limit),
            ).fetchall()
        con.close()
    except Exception:
        return []
    rows.sort(key=lambda r: r[0])
    rows = rows[-limit:]

    out = []
    for ts, data in rows:
        try:
            d = json.loads(data)
        except Exception:
            continue
        uid = int(d.get("user_id", 0) or 0)
        who = "我" if str(uid) == IDS.bot_qq else f"QQ{uid}"
        txt = "".join(
            s.get("data", {}).get("text", "")
            for s in (d.get("message") or [])
            if s.get("type") == "text"
        ).strip()
        if not txt:
            txt = "[图片]" if any(
                s.get("type") == "image" for s in (d.get("message") or [])
            ) else ""
        if not txt:
            continue
        stamp = time.strftime("%m-%d %H:%M", time.localtime(int(ts)))
        out.append((stamp, who, txt[:80]))
    out.reverse()
    return out


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context


    @llm_tool(name="read_group_history")
    async def read_group_history(self, event: AstrMessageEvent, group: str = "", limit: float = 30) -> str:
        """在已授权的 QQ 私聊翻阅已配置群的聊天记录。

        Args:
            group(string): 群号或名字关键字，留空表示两个群都翻，比如 <GROUP_ID_2> / 兵邦 / <GROUP_ID_1>
            limit(number): 最多几条，默认 30，最多 60
        """
        if not qq_private(event, PRIVATE_OK):
            return "这项群记录只在已授权的 QQ 私聊里使用。"

        gid = ""
        q = (group or "").strip()
        if q:
            if q.isdigit():
                gid = q
            else:
                for k, v in GROUPS.items():
                    if q in v or q in k:
                        gid = k
                        break
            if gid not in GROUPS:
                return "没有配置这个群。留空可以查已配置的两个群。"
        n = max(5, min(int(limit or 30), 60))
        rows = await asyncio.to_thread(_recent_group_msgs, limit=n, group=gid)
        if not rows:
            return "没翻到。" + ("（群号不对？）" if gid else "")
        head = GROUPS.get(gid, "两个群") if gid else "两个群"
        lines = "\n".join("[%s] %s: %s" % (t, w, x) for t, w, x in rows)
        return "【%s 最近 %d 条】\n%s" % (head, len(rows), lines)

    @filter.on_llm_request()
    async def inject_group(self, event: AstrMessageEvent, req):
        if not qq_private(event, PRIVATE_OK):
            hide_tools(req, {"read_group_history"})
            return

        msgs = await asyncio.to_thread(_recent_group_msgs)
        if not msgs:
            return

        lines = "\n".join(f"[{t}] {w}: {x}" for t, w, x in msgs)
        block = (
            "## 群里最近发生的事（私聊时也带着，别装作不知道）\n"
            f"{lines}\n"
            "说明：这是群里的聊天记录，可以自然接话，但除非对方问起，不用主动逐条复述。"
        )
        try:
            req.extra_user_content_parts.append(TextPart(text=block).mark_as_temp())
        except Exception:
            pass
