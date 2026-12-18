"""sieve v0.2：历史过筛（每天 15:00 自动跑，写入史库）。

- 手动：工具 `sieve_history(scope, apply)` —— 默认 dry，只看不写；
- 自动：每天 15:00（电脑常开的时段）筛最近 80 条，写入 `data\\memory\\history.jsonl`；
- 史条目与记忆同 schema，带 origin=history；去重键 = who + said；
- 只写史库，不进上下文（注入是 M2d 的事）。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import datetime as dt
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from data.plugins._jingjing_access import OWNER_ORIGIN

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from data.plugins._jingjing_access import OWNER, PRIVATE_ONLY, private_access, qq_private

DB = str(PATHS.astrbot_data / "data_v4.db")
HIST = str(PATHS.astrbot_data / "memory/history.jsonl")
STATE = str(PATHS.astrbot_data / "memory/sieve_state.json")
RUN_AT = "15:00"
FORGET = str(Path(__file__).resolve().parents[1] / "memory" / "forget.py")     # 每天筛完顺手跑一次遗忘检查
PYTHON = BINS.python
BATCH = 40
MAX_KEEP = 8
DEFAULT_SCOPE = 80
MAX_SCOPE = 120
WINDOW = 128000
SEDIMENT_RATIO = 0.4
SEDIMENT_COOLDOWN = 2 * 3600
SEDIMENT_LOG = str(PATHS.astrbot_data / "memory/sediment.log")

# 原始流水：每轮对话落一行，append-only，永不截断。
# 这是筛子的新数据源——conversations 只保 40 轮、platform_message_history 不含私聊，
# 靠它们取数必丢（10-29 23:16 那场讨论就是这么丢的）。
RAW = str(PATHS.astrbot_data / "memory/raw_turns.jsonl")
RAW_CURSOR = str(PATHS.astrbot_data / "memory/raw_cursor.json")

NOISE = re.compile(r"<system_reminder>.*?</system_reminder>", re.S)
EMOJI = re.compile(r"^\[(Image|Face|Poke|Video|Record)\]", re.I)
STOPWORDS = {"嗯", "哦", "啊", "哈哈", "?", "？", "好", "行", "。", "..", "..."}

PROMPT = (
    "下面是一段聊天记录，每行「说话人(QQ号) | 内容」。\n"
    "只挑出「值得长期记住」的句子，规则：\n"
    "- fact：事实（谁是什么、关系、约定、数字、日期）\n"
    "- event：重要事件（谁做了/要做什么）\n"
    "- lesson：她自己说的心里话、感悟\n"
    "不要挑：寒暄、斗嘴、表情、指令、重复、玩笑话。\n"
    "每条输出一行 JSON（不要解释）：\n"
    '{"who":"QQ号（照抄括号里那串数字，别填名字）","said":"原话","kind":"fact|event|lesson","text":"一句话转述，20字以内"}\n'
    "没有值得记的就输出 []。最多 %d 条。\n\n" % MAX_KEEP
)


def _clean(text: str) -> str:
    t = NOISE.sub("", text or "")
    t = re.split(r"\n<system_reminder", t)[0]
    return t.strip()


def _exists(who: str, said: str) -> bool:
    if not os.path.isfile(HIST):
        return False
    key = (said or "").strip()[:60]
    try:
        with io.open(HIST, encoding="utf-8") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if str(r.get("who")) == str(who) and (r.get("said") or "")[:60] == key:
                    return True
    except Exception:
        pass
    return False



def _est(text) -> int:
    """中文按字估算 token，够用于阈值判断。"""
    if not text:
        return 0
    cn = sum(1 for ch in str(text) if "\u4e00" <= ch <= "\u9fff")
    other = len(str(text)) - cn
    return int(cn * 0.6 + other / 4)


def _name2id():
    """从历史表里建 昵称→QQ号 的对照。"""
    m = {}
    try:
        con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True, timeout=5)
        for name, sid in con.execute(
            "select distinct sender_name, sender_id from platform_message_history"
        ):
            if name and sid and str(sid).isdigit():
                m[str(name)] = str(sid)
        con.close()
    except Exception:
        pass
    return m


def _norm_who(who: str) -> str:
    w = (who or "").strip()
    if not w:
        return ""
    if w.isdigit():
        return w
    if w in ("我", "她") or w in IDS.self_labels:
        return IDS.bot_qq
    # 2026-10-31 补：之前漏了「他」——流水里用户那条的说话人写的就是「他」，
    # 于是筛出来的 who 就成了字符串「他」，星图上单独多出一个扇区。
    if w in ("他", "主人", "爹", "老爹", IDS.owner_name):
        return IDS.owner_qq
    m = _name2id()
    if w in m:
        return m[w]
    for k, sid in m.items():
        if w in k or k in w:
            return sid
    return w


CAP = 300
OLD = str(PATHS.astrbot_data / "memory/history_old.jsonl")
_MEM_DIR = str(PATHS.astrbot_data / "memory")
if _MEM_DIR not in sys.path:
    sys.path.insert(0, _MEM_DIR)
from _memory_io import append_jsonl_durable, atomic_write_jsonl, memory_lock


def _enforce_cap() -> int:
    """史库超 CAP 条时，把最老的非 pin 条目挪进 history_old.jsonl（归档，不删）。"""
    try:
        if not os.path.isfile(HIST):
            return 0
        with memory_lock(HIST):
            rows = []
            with io.open(HIST, encoding="utf-8") as hf:
                for line in hf:
                    line = line.strip()
                    if line:
                        try:
                            rows.append(json.loads(line))
                        except Exception:
                            continue
            if len(rows) <= CAP:
                return 0
            pins = [r for r in rows if r.get("pin")]
            rest = [r for r in rows if not r.get("pin")]
            overflow = len(rows) - CAP
            moved = rest[:overflow]
            keep = pins + rest[overflow:]
            keep.sort(key=lambda r: str(r.get("t", "")))
            append_jsonl_durable(OLD, moved)
            atomic_write_jsonl(HIST, keep)
            return len(moved)
    except Exception:
        return 0

class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        self._task = None
        try:
            os.makedirs(os.path.dirname(HIST), exist_ok=True)
        except Exception:
            pass
        self._sieving = False
        self._last_sediment = 0.0


    # ---------- 原始流水：每轮落一行，永不截断 ----------
    @staticmethod
    def _now() -> str:
        return time.strftime("%Y-%m-%d %H:%M")

    def _owner_sid(self) -> str:
        return IDS.owner_qq

    def _append_raw(self, umo: str, user: str, bot: str) -> None:
        """把这一轮写进原始流水。user / bot 任一为空也照写，丢一半比全丢强。"""
        try:
            rec = {
                "t": self._now(),
                "umo": umo,
                "turn_id": uuid.uuid4().hex,
                "who": self._owner_sid(),
                "user": (user or "")[:600],
                "bot": (bot or "")[:600],
            }
            with memory_lock(RAW, timeout=1):
                append_jsonl_durable(RAW, [rec])
        except Exception:
            pass

    @filter.on_llm_response()
    async def raw_capture(self, event: AstrMessageEvent, resp) -> None:
        """每轮回复后，把「他说了什么 + 她答了什么」落进流水。"""
        try:
            umo = getattr(event, "unified_msg_origin", "") or ""
            if not qq_private(event, (OWNER,)):
                return
            user = getattr(event, "_sieve_said", "")
            event._sieve_said = ""
            bot = getattr(resp, "completion_text", "") or ""
            if user or bot:
                self._append_raw(umo, user, bot)
        except Exception:
            pass

    # ---------- 定时 ----------
    async def initialize(self) -> None:
        self._task = asyncio.create_task(self._daily_loop())

    async def terminate(self) -> None:
        task = getattr(self, "_task", None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    @filter.on_llm_request()
    async def sediment_check(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """输入估算到窗口 40% 就补筛一次（沉淀），2 小时最多一次。"""
        try:
            # 最前面记下这轮用户说的话——后面的 return 都不能挡它，
            # 否则那句用户输入就永远进不了流水。
            umo = getattr(event, "unified_msg_origin", "") or ""
            if not qq_private(event, (OWNER,)):
                return
            said = _clean(getattr(req, "prompt", "") or "")
            event._sieve_said = said

            if self._sieving:
                return
            if time.time() - self._last_sediment < SEDIMENT_COOLDOWN:
                return
            sp = req.system_prompt or ""
            est = _est(sp) + sum(_est(c if isinstance(c, str) else str(c)) for c in (req.contexts or []))
            if est < int(WINDOW * SEDIMENT_RATIO):
                return
            self._sieving = True
            asyncio.create_task(self._do_sediment(event, est))
        except Exception:
            pass

    async def _do_sediment(self, event, est: int) -> None:
        try:
            msg = await self._run(MAX_SCOPE, apply=True, event=event, auto=True)
            line = "%s  沉淀触发（est=%d）→ %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), est, msg.split("：")[0] if msg else "跳过")
            with io.open(SEDIMENT_LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
        finally:
            self._sieving = False
            self._last_sediment = time.time()

    async def _daily_loop(self) -> None:
        await asyncio.sleep(120)
        while True:
            try:
                now = dt.datetime.now()
                hh, mm = [int(x) for x in RUN_AT.split(":")]
                target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if now >= target:
                    last = ""
                    if os.path.isfile(STATE):
                        try:
                            last = json.load(io.open(STATE, encoding="utf-8")).get("last", "")
                        except Exception:
                            last = ""
                    if last != now.strftime("%Y-%m-%d"):
                        await self._run(DEFAULT_SCOPE, apply=True, event=self._auto_event(), auto=True)
                        try:
                            json.dump({"last": now.strftime("%Y-%m-%d")},
                                      io.open(STATE, "w", encoding="utf-8"))
                        except Exception:
                            pass
                        await self._forget_check()
                        if dt.date.today().weekday() == 6:      # 周日顺手记一行 M6
                            await self._weekly_check()
                    target += dt.timedelta(days=1)
                wait = max(60.0, (target - dt.datetime.now()).total_seconds())
                await asyncio.sleep(min(wait, 3600))
            except Exception:
                await asyncio.sleep(600)

    async def _forget_check(self) -> None:
        """筛完顺手跑一次遗忘：先预演，真有该归档的才真跑。"""
        if not (os.path.isfile(FORGET) and os.path.isfile(PYTHON)):
            return
        try:
            probe = await asyncio.to_thread(
                subprocess.run, [PYTHON, FORGET],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=90)
            text = (probe.stdout or "") + (probe.stderr or "")
            nums = [int(x) for x in re.findall(r"归档 (\d+)", text)]
            if nums and all(n == 0 for n in nums):
                return          # 没有该归档的，一个字节都不动
            await asyncio.to_thread(
                subprocess.run, [PYTHON, FORGET, "--apply"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=90)
        except Exception:
            pass

    async def _weekly_check(self) -> None:
        """每周日记一行 M6：记忆/史库/归档/筛子/角色 surface。"""
        script = ""
        if not (os.path.isfile(script) and os.path.isfile(PYTHON)):
            return
        try:
            await asyncio.to_thread(
                subprocess.run, [PYTHON, script],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=60)
        except Exception:
            pass

    def _auto_event(self):
        """自动跑时没有真实事件，用主人私聊的 umo 取 provider。"""

        class _Auto:
            unified_msg_origin = IDS.owner_origin

        return _Auto()

    # ---------- 取数 ----------
    def _raw_cursor(self) -> int:
        try:
            if os.path.isfile(RAW_CURSOR):
                with io.open(RAW_CURSOR, encoding="utf-8") as stream:
                    return int(json.load(stream).get("cursor", 0))
        except Exception:
            pass
        return 0

    def _set_raw_cursor(self, n: int) -> None:
        try:
            with io.open(RAW_CURSOR, "w", encoding="utf-8") as stream:
                json.dump({"cursor": n}, stream)
        except Exception:
            pass

    def _raw_lines(self):
        """读整条流水，返回 (行列表, 总行数)。游标是行号，append-only 所以稳。"""
        rows = []
        if not os.path.isfile(RAW):
            return rows, 0
        try:
            with io.open(RAW, encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except Exception:
                        continue
        except Exception:
            pass
        return rows, len(rows)

    @staticmethod
    def _raw_to_lines(rows):
        """流水行 → 筛子要的 (speaker, sid, text)，一条记录里人和 bot 各算一条。"""
        out = []
        for r in rows:
            who = str(r.get("who") or "")
            u = _clean(r.get("user") or "")
            b = _clean(r.get("bot") or "")
            if u:
                out.append(("他", who, u))
            if b:
                out.append(("我", IDS.bot_qq, b))
        return out

    def _recent_lines(self, limit: int):
        lines = []
        con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True, timeout=5)
        for sname, sid, content in con.execute(
            "select sender_name, sender_id, content from platform_message_history "
            "order by created_at desc limit ?", (limit,)
        ):
            try:
                payload = json.loads(content)
            except Exception:
                continue
            segs = (payload or {}).get("message") or []
            text = "".join(
                s.get("text", "") for s in segs
                if isinstance(s, dict) and s.get("type") in ("plain", "text")
            )
            text = _clean(text)
            if not text or EMOJI.match(text) or (len(text) <= 2 and text in STOPWORDS):
                continue
            speaker = "我" if str(sid) == IDS.bot_qq else (sname or sid)
            lines.append((speaker, str(sid), text))
        con.close()
        return lines

    @staticmethod
    def _parse(reply: str):
        out = []
        for line in reply.splitlines():
            line = line.strip().lstrip("- ").strip()
            if not line.startswith("{"):
                continue
            obj = None
            try:
                obj = json.loads(line)
            except Exception:
                cut = line[: line.rfind("}") + 1]
                try:
                    obj = json.loads(cut)
                except Exception:
                    continue
            if isinstance(obj, dict) and obj.get("said"):
                out.append(obj)
        return out

    # ---------- 主流程 ----------
    async def _run(self, scope: int, apply: bool, event, auto: bool = False) -> str:
        if event is None:
            return "没事件，跳过。"

        # 优先筛原始流水（游标增量，绝不漏）；流水是空的才退回老数据源
        rows, total = self._raw_lines()
        cursor = self._raw_cursor()
        new_cursor = cursor
        if total > cursor:
            pairs = [(line, row) for row in rows[cursor:] if isinstance(row, dict)
                     for line in self._raw_to_lines([row])]
            lines = [line for line, _ in pairs]
            new_cursor = total
            source = "流水"
        else:
            lines = self._recent_lines(scope)
            source = "消息表"
        if not lines:
            return "没有新内容要筛。"
        chunks = [lines[i:i + BATCH] for i in range(0, len(lines), BATCH)]
        provider = None
        try:
            provider = self.context.get_using_provider(umo=event.unified_msg_origin)
        except Exception:
            provider = None
        if provider is None:
            return "拿不到模型，过不了筛。"

        kept = []
        for index, chunk in enumerate(chunks):
            # 带上 QQ 号：只给名字的话，模型会把「他」照抄成 who
            body = "\n".join("%s(%s) | %s" % (sp, sid or "?", tx) for sp, sid, tx in chunk)
            try:
                resp = await provider.text_chat(prompt=PROMPT + body, contexts=[])
                reply = getattr(resp, "completion_text", "") or ""
            except Exception as e:
                return "模型调用失败：%s" % e
            for item in self._parse(reply):
                # 模型只提议内容，来源和编号全部由本地重算。
                item.pop("_source", None)
                if source == "流水":
                    speaker = str(item.get("who", "")).strip()
                    quote = item.get("said")
                    matches = [(line, row) for line, row in pairs[index*BATCH:(index+1)*BATCH]
                               if speaker == line[1] and isinstance(quote, str)
                               and 0 < len(quote.strip()) <= len(quote) <= 120 and quote in line[2]]
                    if len(matches) == 1:
                        line, row = matches[0]
                        if (row.get("umo") == OWNER_ORIGIN and str(row.get("who")) == OWNER
                                and row.get("turn_id")):
                            item["_source"] = dict(source_origin=OWNER_ORIGIN, source_time=row.get("t"),
                                source_turn=row["turn_id"], source_role="user" if line[0]=="他" else "bot")
                kept.append(item)

        if not kept:
            if apply and new_cursor > cursor:
                self._set_raw_cursor(new_cursor)      # 这批判过、没值得记的，游标照样前进，别反复嚼
            return "筛完了，没有值得记的。"

        written = 0
        if apply:
            ts = time.strftime("%Y-%m-%d %H:%M")
            with memory_lock(HIST, timeout=1):
                for k in kept[:MAX_KEEP]:
                    who = _norm_who(str(k.get("who") or ""))
                    said = (k.get("said") or "")[:120]
                    if not said or _exists(who, said):
                        continue
                    rec = {
                        "t": ts,
                        "kind": k.get("kind") if k.get("kind") in ("fact", "event", "lesson") else "event",
                        "origin": "history",
                        "who": who,
                        "subject": who,
                        "said": said,
                        "text": (k.get("text") or said)[:60],
                        "src": "群聊/私聊历史 · 筛子 %s（%s %d 轮）" % (ts, source, len(lines)),
                        "feel": "",
                        "refs": 0,
                        "superseded_by": None,
                        "pin": False,
                        "unverified": not who,
                    }
                    rec.update(entry_id=uuid.uuid4().hex, source_kind=source)
                    rec.update(k.get("_source", {}))
                    append_jsonl_durable(HIST, [rec])
                    written += 1

        if apply:
            moved = _enforce_cap()
            if moved:
                written = max(0, written - moved)
            if new_cursor > cursor:
                self._set_raw_cursor(new_cursor)
        head = "筛出 %d 条" % len(kept)
        head += ("，写进史库 %d 条" % written) if apply else "（dry，未写入）"
        body = "\n".join(
            "- [%s] %s：%s → %s" % (k.get("kind", "?"), k.get("who", "?"),
                                    (k.get("said") or "")[:34], k.get("text", ""))
            for k in kept[:MAX_KEEP]
        )
        return head + "：\n" + body

    @llm_tool(name="sieve_history")
    async def sieve_history(self, event: AstrMessageEvent, scope: str = "80", apply: str = "no") -> str:
        """在主人私聊把最近的历史过筛，挑出值得记的。默认试跑。

        Args:
            scope(string): 看最近多少条，默认 80，最多 120
            apply(string): 填 yes 才真的写进史库；默认 no（试跑）
        """
        if not private_access(event):
            return PRIVATE_ONLY
        try:
            limit = max(20, min(int(scope or DEFAULT_SCOPE), MAX_SCOPE))
        except Exception:
            limit = DEFAULT_SCOPE
        return await self._run(limit, apply=(str(apply).lower() in ("yes", "true", "1", "y")), event=event)
