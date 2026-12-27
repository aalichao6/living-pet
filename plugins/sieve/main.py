"""sieve v0.2：历史过筛（每天 15:00 自动跑，写入史库）。

- 仅筛未处理的主人私聊原始流水。无新内容不回退到跨会话消息表。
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


from data.plugins._jingjing_tokens import estimate as _est


CAP = 300
OLD = str(PATHS.astrbot_data / "memory/history_old.jsonl")
_MEM_DIR = str(PATHS.astrbot_data / "memory")
if _MEM_DIR not in sys.path:
    sys.path.insert(0, _MEM_DIR)
from _memory_io import append_jsonl_durable, atomic_write_jsonl, memory_lock


from _memory_io import atomic_write_json, atomic_write_text


def _strict_rows(path):
    if not os.path.isfile(path):
        return []
    with io.open(path, encoding="utf-8-sig") as f:
        data = [json.loads(line) for line in f if line.strip()]
    if any(not isinstance(x, dict) for x in data):
        raise ValueError("invalid_record")
    return data


def _enforce_cap():
    """调用方持有 HIST 锁。先确认旧库持久化，失败时保留现库。"""
    rows = _strict_rows(HIST)
    overflow = max(0, len(rows) - CAP)
    if not overflow:
        return 0
    keep, moved = [], []
    for row in rows:
        if len(moved) < overflow and not row.get("pin"):
            moved.append(row)
        else:
            keep.append(row)
    if len(moved) != overflow:
        raise ValueError("protected_overflow")
    with memory_lock(OLD, timeout=1):
        archived = _strict_rows(OLD)
        # 现库替换失败时，重做只补缺失的副本。无编号行按原始完整内容及重数核实。
        from collections import Counter
        def stamp(row):
            return json.dumps(row, sort_keys=True, ensure_ascii=False)
        ids = {}
        for item in archived:
            if item.get("entry_id"):
                ids.setdefault(item["entry_id"],set()).add(stamp(item))
        old = Counter(stamp(r) for r in archived)
        needed = []
        for row in moved:
            key, uid = stamp(row), row.get("entry_id")
            if uid and uid in ids and ids[uid] != {key}:
                raise ValueError("archive_id_conflict")
            if old[key]:
                old[key] -= 1
            else:
                needed.append(row)
        if needed:
            with io.open(OLD, "r", encoding="utf-8", newline="") if os.path.isfile(OLD) else io.StringIO("") as stream:
                prefix = stream.read()
            if prefix and not prefix.endswith("\n"):
                prefix += "\n"
            atomic_write_text(OLD, prefix+"".join(json.dumps(r,ensure_ascii=False)+"\n" for r in needed))
        if Counter(stamp(r) for r in moved) - Counter(stamp(r) for r in _strict_rows(OLD)):
            raise OSError("archive_not_confirmed")
        atomic_write_jsonl(HIST, keep)
    return len(moved)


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
        self._run_guard = asyncio.Lock()
        self._sediment_task = None
        self._closing = False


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
        self._closing = True
        extra = self._sediment_task
        if extra and not extra.done():
            extra.cancel()
            await asyncio.gather(extra, return_exceptions=True)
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
            est = _est(sp) + _est(req.contexts or [])
            if est < int(WINDOW * SEDIMENT_RATIO):
                return
            self._sieving = True
            self._sediment_task = asyncio.create_task(self._do_sediment(event, est))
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
    def _raw_cursor(self):
        if not os.path.isfile(RAW_CURSOR):
            return 0
        with io.open(RAW_CURSOR, encoding="utf-8-sig") as stream:
            cursor = json.load(stream)["cursor"]
        if type(cursor) is not int or cursor < 0:
            raise ValueError("bad_cursor")
        return cursor

    def _set_raw_cursor(self, n):
        atomic_write_json(RAW_CURSOR, {"cursor": n})

    def _raw_lines(self):
        with memory_lock(RAW, timeout=1):
            rows = _strict_rows(RAW)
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
        if event is None or self._closing:
            return "没有可用的过筛入口。"
        if self._run_guard.locked():
            return "已有过筛正在进行，这次没有重复启动。"
        async with self._run_guard:
            try:
                return await self._process(scope, apply, event, auto)
            except (OSError, ValueError, KeyError, TypeError):
                return "原始流水或进度暂时无法核对，未推进，先检查来源。"

    async def _process(self, scope, apply, event, auto):
        rows, total = self._raw_lines()
        cursor = self._raw_cursor()
        if total < cursor:
            raise ValueError("raw_changed")
        if total == cursor:
            return "没有新的主人私聊流水，未改查其他会话。"
        new_cursor = total if auto else min(total, cursor + scope)
        batch = rows[cursor:new_cursor]
        if any(r.get("umo") != OWNER_ORIGIN or str(r.get("who")) != OWNER for r in batch):
            return "本段来源与主人私聊不符，未过筛或推进。"
        pairs = [(line,row) for row in batch for line in self._raw_to_lines([row])]
        lines = [line for line, _ in pairs]
        source = "流水"
        if not lines:
            return "没有有效原话可筛，未推进。"
        chunks = [lines[i:i + BATCH] for i in range(0, len(lines), BATCH)]
        provider = None
        try:
            provider = self.context.get_using_provider(umo=event.unified_msg_origin)
        except Exception:
            provider = None
        if provider is None:
            return "拿不到模型，过不了筛。"

        kept = []
        unverified = 0
        for index, chunk in enumerate(chunks):
            # 带上 QQ 号：只给名字的话，模型会把「他」照抄成 who
            body = "\n".join("%s(%s) | %s" % (sp, sid or "?", tx) for sp, sid, tx in chunk)
            try:
                resp = await provider.text_chat(prompt=PROMPT + body, contexts=[])
                reply = getattr(resp, "completion_text", "") or ""
            except Exception as e:
                return "模型调用失败：%s" % type(e).__name__
            parsed = self._parse(reply)
            if not parsed and reply.strip().strip(chr(96)).strip().removeprefix('json').strip() != "[]":
                return "过筛结果无法解析，未写入或推进。"
            for item in parsed:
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
                if item.get("_source"):
                    kept.append(item)
                else:
                    unverified += 1

        written, moved, skipped = 0, 0, 0
        notices = []
        if unverified:
            notices.append("原话或出处不能唯一核实，跳过 %d 条" % unverified)
        if apply:
            if self._closing:
                return "插件正在切换，本次未写入。"
            ts = time.strftime("%Y-%m-%d %H:%M")
            try:
                with memory_lock(HIST, timeout=1):
                    if cursor != self._raw_cursor() or batch != self._raw_lines()[0][cursor:new_cursor]:
                        return "原始流水或进度已变化，本次未写入。"
                    hist = _strict_rows(HIST)
                    older = _strict_rows(OLD)
                    known = {(str(r.get("who")), (r.get("said") or "").strip()) for r in hist+older}
                    inserts = []
                    for k in kept[:MAX_KEEP]:
                        who = str(k.get("who","")).strip()
                        said = k["said"]
                        if (who,said.strip()) in known:
                            skipped += 1
                            continue
                        known.add((who,said.strip()))
                        rec = dict(t=ts,kind=k.get("kind") if k.get("kind") in ("fact","event","lesson") else "event",
                                   origin="history",who=who,subject=who,said=said,text=str(k.get("text") or said)[:60],
                                   src="主人私聊历史 · 筛子 %s（流水 %d 轮）" % (ts,len(batch)),
                                   feel="",refs=0,superseded_by=None,pin=False,unverified=False,
                                   entry_id=uuid.uuid4().hex,source_kind=source)
                        rec.update(k["_source"])
                        inserts.append(rec)
                    if inserts:
                        atomic_write_jsonl(HIST,hist+inserts)
                        written=len(inserts)
                    try:
                        moved=_enforce_cap()
                    except Exception:
                        notices.append("迁出待核对，保留现库，不要重复写入")
                    try:
                        self._set_raw_cursor(new_cursor)
                    except Exception:
                        notices.append("进度未确认，重查前先核对已写入条目")
            except Exception:
                return "史库或原始流水无法核对，进度未推进，写入状态待核实，不要盲目重试。"
        head = "筛出 %d 条" % len(kept)
        if apply:
            head += "，写进史库 %d 条，重复跳过 %d 条" % (written,skipped)
            if not any(x.startswith("迁出") for x in notices):
                head += "，迁出 %d 条" % moved
            if len(kept)>MAX_KEEP:
                head += "，超过单次上限未写 %d 条" % (len(kept)-MAX_KEEP)
            if notices:
                head += "，"+"，".join(notices)
        else:
            head += "（预览，未写入）"
        if not kept:
            return head
        body = "\n".join(
            "- [%s] %s：%s → %s" % (k.get("kind", "?"), k.get("who", "?"),
                                    (k.get("said") or "")[:34], k.get("text", ""))
            for k in kept[:MAX_KEEP]
        )
        return head + "：\n" + body

    @llm_tool(name="sieve_history")
    async def sieve_history(self, event: AstrMessageEvent, scope: str = "80", apply: str = "no") -> str:
        """主人私聊按进度从未筛流水中挑选。默认预览，不混查群聊。返回新增、重复和迁出数，遇到待核对先勿重试。

        Args:
            scope(string): 本次最多看多少轮未筛私聊，默认 80，最多 120
            apply(string): 填 yes 才真的写进史库；默认 no（试跑）
        """
        if not private_access(event):
            return PRIVATE_ONLY
        try:
            limit = max(20, min(int(scope or DEFAULT_SCOPE), MAX_SCOPE))
        except Exception:
            limit = DEFAULT_SCOPE
        return await self._run(limit, apply=(str(apply).lower() in ("yes", "true", "1", "y")), event=event)
