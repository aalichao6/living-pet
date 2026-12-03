"""archive：给她一个「忘掉但不丢」的机制。

- 每隔 6 小时检查一次会话；
- 每个会话只保留最近 KEEP_RECENT 条在脑子里（数据库里）；
- 更早的整段搬进 ./runtime/astrbot/data/archive\\YYYY-MM-DD.jsonl；
- 她想起来时可以 search_archive / read_archive 去翻。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import json
import os
import re
import sqlite3
import time

from astrbot.api import llm_tool, star, logger
from astrbot.api.event import AstrMessageEvent
from data.plugins._jingjing_access import PRIVATE_ONLY, dated_file, private_access

DB = str(PATHS.astrbot_data / "data_v4.db")
ARCH = str(PATHS.astrbot_data / "archive")
KEEP_RECENT = 800          # 超出后保留在“脑子里”的条数
TRIGGER_MSGS = 1200        # 超过这么多条才归档（平时不动）
TRIGGER_TOKENS = 120000    # 或者 token 超这个数
OWNER = IDS.owner_qq


def _dated_archives():
    paths = []
    for name in os.listdir(ARCH):
        if name.endswith(".jsonl"):
            try:
                path = dated_file(ARCH, name[:-6], ".jsonl")
            except (OSError, ValueError, RuntimeError):
                continue
            if path.is_file():
                paths.append(path)
    return sorted(paths)


def _text_of(msg) -> str:
    parts = []
    for seg in msg.get("content") or []:
        if not isinstance(seg, dict):
            continue
        if seg.get("type") == "text":
            parts.append(seg.get("text", ""))
    txt = "".join(parts)
    txt = re.sub(r"<system_reminder>.*?</system_reminder>", "", txt, flags=re.S)
    return txt.strip()


def _day_of(msgs) -> str:
    """从消息里的时间戳猜日期，猜不到就用今天。"""
    for m in msgs:
        for seg in m.get("content") or []:
            if isinstance(seg, dict) and seg.get("type") == "text":
                hit = re.search(r"(\d{4}-\d{2}-\d{2}) \d{2}:\d{2}", seg.get("text", ""))
                if hit:
                    return hit.group(1)
    return time.strftime("%Y-%m-%d")


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        self._task = None

    async def initialize(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def terminate(self) -> None:
        task = getattr(self, "_task", None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        await asyncio.sleep(600)
        while True:
            try:
                n = self._trim_all()
                if n:
                    logger.info(f"[archive] 归档了 {n} 条旧消息")
            except Exception as e:
                logger.warning(f"[archive] {e}")
            await asyncio.sleep(6 * 3600)

    # ---------- 归档 ----------
    def _trim_all(self) -> int:
        os.makedirs(ARCH, exist_ok=True)
        con = sqlite3.connect(DB)
        cur = con.cursor()
        rows = cur.execute(
            "select conversation_id, user_id, content from conversations"
        ).fetchall()
        moved = 0
        for cid, uid, content in rows:
            try:
                data = json.loads(content or "[]")
            except Exception:
                continue
            too_many = isinstance(data, list) and len(data) > TRIGGER_MSGS
            if not isinstance(data, list) or not too_many:
                continue
            old, keep = data[:-KEEP_RECENT], data[-KEEP_RECENT:]

            day = _day_of(old)
            path = os.path.join(ARCH, f"{day}.jsonl")
            with open(path, "a", encoding="utf-8") as f:
                for m in old:
                    txt = _text_of(m)
                    if not txt:
                        continue
                    f.write(json.dumps(
                        {"t": time.strftime("%Y-%m-%d %H:%M"), "who": m.get("role", "?"),
                         "text": txt[:1200]},
                        ensure_ascii=False) + "\n")

            cur.execute(
                "update conversations set content = ?, token_usage = 0 where conversation_id = ?",
                (json.dumps(keep, ensure_ascii=False), cid),
            )
            moved += len(old)
        con.commit()
        con.close()
        return moved

    # ---------- 工具 ----------
    @llm_tool(name="search_archive")
    async def search_archive(self, event: AstrMessageEvent, keyword: str, limit: float = 8) -> str:
        """在主人私聊的旧账本里搜索关键词。

        Args:
            keyword(string): 想找的词，比如“表情包”“社团”“生日”
            limit(number): 最多返回几条，默认 8
        """
        if not private_access(event):
            return PRIVATE_ONLY
        kw = (keyword or "").strip()
        if not kw:
            return "给个关键词我才好找。"
        n = max(1, min(int(limit or 8), 20))
        if not os.path.isdir(ARCH):
            return "还没有旧账本。"
        hits = []
        for path in reversed(_dated_archives()):
            with path.open(encoding="utf-8") as f:
                for line in f:
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if kw in d.get("text", ""):
                        hits.append(f"[{d.get('t')}] {d.get('who')}: {d['text'][:80]}")
                        if len(hits) >= n:
                            break
            if len(hits) >= n:
                break
        return "\n".join(hits) if hits else f"旧账本里没有「{kw}」。"

    @llm_tool(name="read_archive")
    async def read_archive(self, event: AstrMessageEvent, day: str = "") -> str:
        """在主人私聊按日期读旧对话。忘了日期可以先用 list_archive。

        Args:
            day(string): 日期，形如 2026-10-22；留空表示最近一天
        """
        if not private_access(event):
            return PRIVATE_ONLY
        if not os.path.isdir(ARCH):
            return "还没有旧账本。"
        target = (day or "").strip()
        files = _dated_archives()
        if target:
            try:
                path = dated_file(ARCH, target, ".jsonl")
            except (OSError, ValueError, RuntimeError):
                return "请用旧账本里可用的 YYYY-MM-DD 日期。"
            if not path.is_file():
                return f"{target} 那天没有记录。可用：{'、'.join(f.stem for f in files[-5:])}"
        else:
            if not files:
                return "旧账本还是空的。"
            path = files[-1]
        out = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                out.append(f"[{d.get('who')}] {d.get('text', '')[:200]}")
                if len(out) >= 40:
                    out.append("……（还有更多）")
                    break
        return "\n".join(out)

    @llm_tool(name="list_archive")
    async def list_archive(self, event: AstrMessageEvent) -> str:
        """在主人私聊查看旧账本的日期和条数。"""
        if not private_access(event):
            return PRIVATE_ONLY
        if not os.path.isdir(ARCH):
            return "还没有旧账本。"
        lines = []
        for path in _dated_archives():
            try:
                with path.open(encoding="utf-8") as f:
                    n = sum(1 for _ in f)
            except Exception:
                n = 0
            lines.append(f"- {path.stem}：{n} 条")
        return "\n".join(lines) if lines else "旧账本还是空的。"
