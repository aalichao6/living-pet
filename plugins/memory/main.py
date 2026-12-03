"""memory v2：三本账里她那一份（P2 落地）。

- 每条记忆必带：谁说的（who）、凭证（src）、原话（said）、类型（kind）、感受（feel，可空）、
  被翻次数（refs）、冲销指向（superseded_by）、pin（永不淘汰）。
- remember 自动填 who/src/said——模型没资格手填身份，来源从事件里取。
- 注入规则：pin（最多 8 条，全带）+ 最近 10 条，替代「最后 15 条」。
- 旧格式条目读入时自动补默认值，兼容不迁移。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import datetime
import io
import json
import os
import subprocess
import sys
import time

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from data.plugins._jingjing_access import PRIVATE_ONLY, PRIVATE_TOOLS, hide_tools, owner_action, private_access

DIR = str(PATHS.astrbot_data / "memory")
FILE = os.path.join(DIR, "memories.jsonl")
FORGET_SCRIPT = os.path.join(DIR, "forget.py")
FORGET_STATE = os.path.join(DIR, "forget_state.json")
HANDNOTE = os.path.join(DIR, "handnote.json")
CANDIDATES = os.path.join(DIR, "candidates.jsonl")
ASK_STATE = os.path.join(DIR, "ask_state.json")
ASK_DAYS = 3      # 2026-11-15：「很久没翻过的那几条还用得到吗」冒一次，隔三天再提
ASK_MAX = 3
ASK_OLD = 30      # 加了超过 30 天还没被处理的候选，不再提（免得永远挂在那儿）
HISTORY = os.path.join(str(PATHS.astrbot_data / "memory"), "history.jsonl")
MAX_ITEMS = 600
PIN_MAX = 17      # 2026-11-15：14 条全占满、她只剩一颗空位，提到 17。
                  # 2026-11-12 原来是 10 条根 + 4 颗空钉给她自己用。

# 2026-11-09 修审计 04：写记忆只认主人和她自己（后台任务用 <BOT_ID> 这个身份）。
SELF = IDS.bot_qq
SELF_SOURCES = {"心跳", "日记", "pc_watch", "bili-public-reading", "web-public-reading"}


def _trusted(event) -> bool:
    if private_access(event, "remember", game=True):
        return True
    try:
        return str(event.get_sender_id()) == SELF and event.get_platform_name() in SELF_SOURCES
    except Exception:
        return False
RECENT = 10
REF_MAX = 10     # 2026-11-15：翻看次数封顶（衰减公式只用到 5，多的留个记录）
KINDS = ("rule", "fact", "lesson", "event", "state")


def _norm(it: dict) -> dict:
    return {
        "ts": str(it.get("ts", "")),
        "text": str(it.get("text", "")).strip()[:200],
        "tags": str(it.get("tags", "")).strip()[:60],
        "kind": it.get("kind", "event") if it.get("kind") in KINDS else "event",
        "who": str(it.get("who", "")),
        "subject": str(it.get("subject", "")) or str(it.get("who", "")),
        "unverified": bool(it.get("unverified", False)),
        "said": str(it.get("said", ""))[:120],
        "src": str(it.get("src", "")),
        "feel": str(it.get("feel", "")),
        "refs": int(it.get("refs", 0) or 0),
        "superseded_by": it.get("superseded_by"),
        "pin": bool(it.get("pin", False)),
    }


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        self._task = None
        os.makedirs(DIR, exist_ok=True)

    # ---------- P4：每周遗忘（周日 03:00，错过就补跑） ----------
    async def initialize(self) -> None:
        self._task = asyncio.create_task(self._forget_loop())

    async def terminate(self) -> None:
        task = getattr(self, "_task", None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _forget_loop(self) -> None:
        await asyncio.sleep(180)
        while True:
            try:
                self._maybe_forget()
            except Exception:
                pass
            await asyncio.sleep(6 * 3600)

    def _forget_due(self, now: datetime.datetime, last: str) -> bool:
        today = now.strftime("%Y-%m-%d")
        if last == today:
            return False
        if not last:
            return True                      # 第一次装，先跑一次
        try:
            last_d = datetime.datetime.strptime(last, "%Y-%m-%d")
        except Exception:
            return True
        if (now - last_d).days >= 7:
            return True                      # 错过就补
        return now.weekday() == 6 and now.hour >= 3   # 周日 03:00 之后

    def _maybe_forget(self) -> None:
        now = datetime.datetime.now()
        last = ""
        try:
            if os.path.isfile(FORGET_STATE):
                last = (json.load(open(FORGET_STATE, encoding="utf-8")).get("last") or "")
        except Exception:
            last = ""
        if not self._forget_due(now, last):
            return
        if not os.path.isfile(FORGET_SCRIPT):
            return
        try:
            subprocess.run(
                [sys.executable, FORGET_SCRIPT, "--apply"],
                capture_output=True, timeout=300,
            )
        except Exception:
            return
        try:
            json.dump({"last": now.strftime("%Y-%m-%d")},
                      open(FORGET_STATE, "w", encoding="utf-8"))
        except Exception:
            pass

    def _handnote_text(self) -> str:
        """读最近三天内写的手记，给注入用。"""
        try:
            if not os.path.isfile(HANDNOTE):
                return ""
            rec = json.load(open(HANDNOTE, encoding="utf-8"))
            day = rec.get("date") or ""
            if not day:
                return ""
            try:
                delta = (datetime.date.today() - datetime.date.fromisoformat(day)).days
            except Exception:
                delta = 0
            if delta < 0 or delta > 3:
                return ""
            lines = ["昨天的手记（%s）" % day]
            if rec.get("most"):
                lines.append("最重的事：%s" % rec["most"])
            if rec.get("felt"):
                lines.append("我当时：%s" % rec["felt"])
            if rec.get("tomorrow"):
                lines.append("明天：%s" % rec["tomorrow"])
            return "\n".join(lines)
        except Exception:
            return ""

    def _candidates_text(self, items) -> str:
        """很久没翻过的旧事，隔几天提一次，让她自己决定钉不钉、留不留。

        2026-11-15：forget.py 原来只把「候选」写进日志，等于没人问。
        """
        try:
            if not os.path.isfile(CANDIDATES):
                return ""
            today = datetime.date.today()
            last = ""
            if os.path.isfile(ASK_STATE):
                try:
                    last = str(json.load(open(ASK_STATE, encoding="utf-8")).get("last") or "")
                except Exception:
                    last = ""
            if last:
                try:
                    if (today - datetime.date.fromisoformat(last)).days < ASK_DAYS:
                        return ""
                except Exception:
                    pass
            live = {it["text"] for it in items if not it["pin"] and not it.get("superseded_by")}
            rows = []
            for line in io.open(CANDIDATES, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if row.get("text") not in live:
                    continue
                try:
                    added = datetime.datetime.strptime(str(row.get("added", "")), "%Y-%m-%d %H:%M")
                    if (datetime.datetime.now() - added).days > ASK_OLD:
                        continue
                except Exception:
                    pass
                rows.append(row)
            rows = rows[-ASK_MAX:]
            if not rows:
                return ""
            try:
                with open(ASK_STATE, "w", encoding="utf-8") as f:
                    json.dump({"last": today.isoformat()}, f)
            except Exception:
                pass
            lines = ["有几件旧事很久没翻过了（日期是当时的天，不是今天）。用得到，"
                     "就把里面一个有分量的话交给 pin_memory 钉住；用不到就不用管，它们会自己淡出去："]
            for row in rows:
                lines.append("- [%s] %s" % (str(row.get("ts", ""))[:10], (row.get("text") or "")[:60]))
            return "\n".join(lines)
        except Exception:
            return ""

    # ---------- 存储 ----------
    def _load(self):
        items = []
        if os.path.exists(FILE):
            try:
                with open(FILE, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            try:
                                items.append(_norm(json.loads(line)))
                            except Exception:
                                pass
            except Exception:
                pass
        return items

    def _save(self, items) -> None:
        with open(FILE, "w", encoding="utf-8") as f:
            for it in items:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")

    def _append(self, rec: dict) -> dict:
        if not rec["text"]:
            return None
        with open(FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        items = self._load()
        if len(items) > MAX_ITEMS:
            # 2026-11-09 修审计 20：截断时先保住钉住的，别让「她是谁」被挤掉。
            # 2026-11-15 修：原来写 (pins + rest)[-MAX_ITEMS:]，pins 排在前面，
            # 一超上限被丢的正好是 pin。改成倒着数：pin 全留，其余按最新补满，
            # 再顺序还原，条目先后不变。
            # pin 由 PIN_MAX（14）硬限，不会超过 MAX_ITEMS，所以这里只让普通条目让位。
            room = MAX_ITEMS - sum(1 for it in items if it.get("pin"))
            keep = []
            for it in reversed(items):
                if it.get("pin") or room > 0:
                    keep.append(it)
                    if not it.get("pin"):
                        room -= 1
            keep.reverse()
            self._save(keep)
        return rec

    # ---------- 工具 ----------
    @llm_tool(name="remember")
    async def remember(
        self, event: AstrMessageEvent, content: str, tags: str = "", kind: str = ""
    ) -> str:
        """把一件值得记住的事写进长期记忆。主人提到偏好、重要的事、约定、名字、生日、在意的东西时用。
        系统会自动记下「谁说的」和「从哪来的」，你不用填，也填不了。

        Args:
            content(string): 要记住的事，写成一句完整的话，例如“主人喜欢在晚上写代码”
            tags(string): 可选标签，逗号分隔，例如“偏好,作息”
            kind(string): 类型，五选一：event(事件，默认) / fact(事实) / lesson(教训) / rule(规矩) / state(状态)
        """
        if not _trusted(event):
            return "这件事只跟主人做。"
        if owner_action(event, ("remember",)):
            who, src, said = SELF, "自主时间 自己的记录", ""
        else:
            who = str(event.get_sender_id())
            src = f"{event.get_platform_name()} {event.get_session_id()}"
            said = (event.message_str or "").strip()[:120]
        if not who or not src:
            return "没有来源，没记。（记一条记忆必须知道是谁说的、从哪来的。）"

        k = (kind or "").strip().lower()
        if k not in KINDS:
            k = "rule" if ("规矩" in (tags or "") or "规矩" in (content or "")) else "event"

        rec = _norm({
            "ts": time.strftime("%Y-%m-%d %H:%M"),
            "text": content,
            "tags": tags,
            "kind": k,
            "who": who,
            "subject": who,          # text 的主语必须等于 who
            "said": said,
            "src": src,
            "unverified": not said,
        })
        rec = self._append(rec)
        if not rec:
            return "没内容，没记。"
        return f"记住了：{rec['text']}"

    @llm_tool(name="pin_memory")
    async def pin_memory(self, event: AstrMessageEvent, keyword: str) -> str:
        """在主人私聊或自主时间把一条记忆钉住（pin），在有权读取的会话里优先带入。

        Args:
            keyword(string): 那条记忆里的关键词，比如“生日”“朋友”
        """
        if not private_access(event, "pin_memory"):
            return PRIVATE_ONLY
        kw = (keyword or "").strip()
        if not kw:
            return "给个关键词，本鱼才知道钉哪条。"
        items = self._load()
        hits = [it for it in items if kw in it["text"] or kw in it["tags"]]
        if not hits:
            return f"没找到带「{kw}」的记忆。"
        # 挑最短的那条：最短的通常最原子，别让日记摘要把关键词抢走
        hit = min(hits, key=lambda it: len(it["text"]))
        if len(hits) > 1:
            others = len(hits) - 1
        else:
            others = 0
        if hit["pin"]:
            return f"这条已经钉着了：{hit['text'][:30]}"
        pins = [it for it in items if it["pin"]]
        if len(pins) >= PIN_MAX:
            return f"钉满了（最多 {PIN_MAX} 条）。要先解掉一条才钉得进去。"
        for it in items:
            if it is hit:
                it["pin"] = True
        self._save(items)
        tail = f"（另外还有 {others} 条也含这个词，没钉）" if others else ""
        return f"钉住了：{hit['text'][:40]}（现在钉了 {len(pins) + 1} 条）{tail}"

    @llm_tool(name="unpin_memory")
    async def unpin_memory(self, event: AstrMessageEvent, keyword: str) -> str:
        """在主人私聊把一条记忆从钉子上解下来。

        Args:
            keyword(string): 那条记忆里的关键词
        """
        if not private_access(event):
            return PRIVATE_ONLY
        kw = (keyword or "").strip()
        if not kw:
            return "给个关键词。"
        items = self._load()
        hit = next(
            (it for it in reversed(items) if it["pin"] and (kw in it["text"] or kw in it["tags"])),
            None,
        )
        if not hit:
            return f"钉着的里面没找到「{kw}」。"
        hit["pin"] = False
        self._save(items)
        return f"解开了：{hit['text'][:40]}"

    @llm_tool(name="retire_memory")
    async def retire_memory(self, event: AstrMessageEvent, keyword: str, why: str = "") -> str:
        """在主人私聊把一条记错的记忆标成作废，以后不再当依据带进上下文。

        找不到唯一的就直接说，不替你猜。冲销是「记账」，不是「涂改」。

        Args:
            keyword(string): 能定位到那条的关键词，越具体越好
            why(string): 为什么作废，一句话
        """
        if not private_access(event):
            return PRIVATE_ONLY
        kw = (keyword or "").strip()
        if not kw:
            return "给个关键词，本鱼才知道作废哪条。"
        items = self._load()
        hits = [it for it in items
                if (kw in it["text"] or kw in it["tags"]) and not it.get("superseded_by")]
        if not hits:
            return f"没找到带「{kw}」的、还没作废的记忆。"
        if len(hits) > 1:
            brief = "；".join(it["text"][:22] for it in hits[:4])
            return f"带「{kw}」的有 {len(hits)} 条，本鱼不替你挑：{brief}。说准一点。"
        hit = hits[0]
        hit["superseded_by"] = "作废 %s：%s" % (
            time.strftime("%Y-%m-%d %H:%M"), (why or "记错了")[:40])
        hit["pin"] = False
        self._save(items)
        return "作废了：%s（不删，只是以后不再当依据）" % hit["text"][:40]

    @llm_tool(name="write_handnote")
    async def write_handnote(
        self, event: AstrMessageEvent, most: str = "", felt: str = "", tomorrow: str = ""
    ) -> str:
        """每天收尾时写手记三行：今天最重的一件事 / 我当时的心情 / 明天要做什么。

        Args:
            most(string): 今天最重的一件事（一句话）
            felt(string): 我当时的心情（一句话，写不出就空着）
            tomorrow(string): 明天要做什么（一句话，可以空）
        """
        if not private_access(event):
            return PRIVATE_ONLY
        most = (most or "").strip()[:80]
        felt = (felt or "").strip()[:80]
        tomorrow = (tomorrow or "").strip()[:80]
        if not (most or felt or tomorrow):
            return "三行都空着，就不写了。"
        rec = {
            "date": time.strftime("%Y-%m-%d"),
            "most": most,
            "felt": felt,
            "tomorrow": tomorrow,
            "ts": time.strftime("%H:%M"),
        }
        try:
            with open(HANDNOTE, "w", encoding="utf-8") as f:
                json.dump(rec, f, ensure_ascii=False)
        except Exception as e:
            return "手记没写进去：%s" % e
        return "手记写好了：%s" % (most or felt or tomorrow)

    @llm_tool(name="recall")
    async def recall(
        self, event: AstrMessageEvent, query: str = "", limit: float = 5, who: str = ""
    ) -> str:
        """在主人私聊、已验证的主人游戏私聊或自主时间的查记忆选项里翻自己的长期记忆。

        Args:
            query(string): 关键词；留空则返回最近的记忆
            limit(number): 返回几条，1 到 10，默认 5（宁少勿多）
            who(string): 只看某个人说的（填 QQ 号或名字）
        """
        if not private_access(event, "recall", game=True):
            return PRIVATE_ONLY
        n = max(1, min(int(limit or 5), 10))
        items = self._load()
        # 2026-11-15：who / query 过滤会把 items 换成子集，保存时要按全量写回去，
        # 否则一次带关键词的 recall 就会把整库覆盖成命中的那几条。
        all_items = items
        if not items:
            return "记忆库还是空的。"
        q = (query or "").strip().lower()
        if who:
            w = str(who).strip()
            filtered = [it for it in items if w in it.get("who", "") or w in it.get("text", "")]
            if not filtered:
                # 2026-11-09 修审计 20：找不到就明说，别拿别人/别的日子顶上。
                return f"记忆里没有「{who}」的。找不到就说找不到。"
            items = filtered
        if q:
            hit = [it for it in items if q in it["text"].lower() or q in it["tags"].lower()]
            if not hit:
                return f"记忆里没有带「{q}」的。找不到就说找不到，别拿别的日子拼。"
            items = hit
        picked = items[-n:]
        lines = []
        bumped = False
        for it in picked:
            tag = " ★" if it["pin"] else ""
            gone = " 【已作废，别再当依据】" if it.get("superseded_by") else ""
            who = f"，来自 {it['who']}" if it.get("who") else ""
            lines.append(f"- [{it['ts']}]{tag} {it['text']}{gone}{who}")
            # 2026-11-15：真被翻出来的才算「翻过」，衰减公式里那个加成才有依据。
            # pin 的不需要（本来就不衰减），冲销过的也不该被加强。
            if not it["pin"] and not it.get("superseded_by"):
                it["refs"] = min(it["refs"] + 1, REF_MAX)
                bumped = True
        if bumped:
            try:
                self._save(all_items)
            except Exception:
                pass
        return "\n".join(lines)

    # ---------- 注入 ----------
    @filter.on_llm_request()
    async def inject_memory(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        try:
            if not private_access(event, game=True):
                hide_tools(req, PRIVATE_TOOLS)
                return
            items = self._load()
            if not items:
                return
            block = self.memory_block(items)
            if block:
                req.system_prompt = (req.system_prompt or "") + block
        except Exception:
            pass

    def memory_block(self, items=None):
        """把她记得的事拼成一段（14 颗钉 + 最近 10 条 + 手记 + 史库 + 候选）。

        2026-11-24：抽成公开方法——自主时间也要带同一份记忆，
        不能让两个地方各写一遍（写两遍就会长歪）。
        """
        try:
            if items is None:
                items = self._load()
            if not items:
                return ""
            # 冲销过的不再当依据（retire_memory 标的）
            items = [it for it in items if not it.get("superseded_by")]
            if not items:
                return ""
            pins = [it for it in items if it["pin"]][-PIN_MAX:]
            rest = [it for it in items if not it["pin"]][-RECENT:]
            picked = pins + rest
            block = "\n".join(
                f"- [{it['ts']}]{' ★' if it['pin'] else ''} {it['text']}" for it in picked
            )
            out = "\n\n你记得的事（每条前面的日期是那天发生的时间，不是今天；带 ★ 的永不忘记，其余是最近的）：\n" + block
            note = self._handnote_text()
            if note:
                out += "\n\n" + note
            hist = self._history_text()
            if hist:
                out += "\n\n" + hist
            ask = self._candidates_text(items)
            if ask:
                out += "\n\n" + ask
            return out
        except Exception:
            return ""

    # ---------- M2d：史条目进上下文 ----------
    def _history_text(self) -> str:
        """pin 史条目压头、最近几条压尾，中间不放弱相关（Lost in the Middle）。"""
        try:
            if not os.path.isfile(HISTORY):
                return ""
            rows = []
            for line in io.open(HISTORY, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
            if not rows:
                return ""
            pins = [r for r in rows if r.get("pin")][-8:]
            rest = [r for r in rows if not r.get("pin")][-5:]
            if not pins and not rest:
                return ""
            lines = ["我记得的旧事（筛出来的，不是原话，要用先 recall_history 核对）："]
            for r in pins:
                lines.append("- ★ [%s] %s" % (str(r.get("t", ""))[:10], r.get("text") or ""))
            for r in rest[:-1] if len(rest) > 1 else []:
                lines.append("- [%s] %s" % (str(r.get("t", ""))[:10], r.get("text") or ""))
            if rest:
                r = rest[-1]
                lines.append("- [%s] %s" % (str(r.get("t", ""))[:10], r.get("text") or ""))
            return "\n".join(lines)
        except Exception:
            return ""
