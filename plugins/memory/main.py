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
import uuid
import hashlib
import io
import json
import os
import subprocess
import sys
import time

from astrbot.api import llm_tool, star
from data.plugins._jingjing_search import Query
from .turn_index import verified
from data.plugins._jingjing_access import OWNER, qq_private
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from data.plugins._jingjing_access import PRIVATE_ONLY, PRIVATE_TOOLS, hide_tools, owner_action, owner_cron, private_access

DIR = str(PATHS.astrbot_data / "memory")
FILE = os.path.join(DIR, "memories.jsonl")
FORGOTTEN = os.path.join(DIR, "forgotten.jsonl")
FORGET_SCRIPT = os.path.join(DIR, "forget.py")
FORGET_STATE = os.path.join(DIR, "forget_state.json")
HANDNOTE = os.path.join(DIR, "handnote.json")
CANDIDATES = os.path.join(DIR, "candidates.jsonl")
ASK_STATE = os.path.join(DIR, "ask_state.json")
if DIR not in sys.path:
    sys.path.insert(0, DIR)
from _memory_io import append_jsonl_durable, atomic_write_json, atomic_write_jsonl, memory_lock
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
        "locked": bool(it.get("locked", False)),
        "front": bool(it.get("front", False)),
    }


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        self._task = None
        os.makedirs(DIR, exist_ok=True)

    # ---------- P4：每周遗忘（周日 03:00，错过就补跑） ----------
    async def initialize(self) -> None:
        if not self._task or self._task.done():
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
                await asyncio.to_thread(self._maybe_forget)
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
                with open(FORGET_STATE, encoding="utf-8") as f:
                    last = (json.load(f).get("last") or "")
        except Exception:
            last = ""
        if not self._forget_due(now, last):
            return
        if not os.path.isfile(FORGET_SCRIPT):
            return
        try:
            completed = subprocess.run(
                [sys.executable, FORGET_SCRIPT, "--apply"],
                capture_output=True, timeout=300,
            )
            if completed.returncode:
                return
        except Exception:
            return
        try:
            atomic_write_json(FORGET_STATE, {"last": now.strftime("%Y-%m-%d")})
        except Exception:
            pass

    @staticmethod
    def _note_path():
        return os.path.join(os.path.dirname(HANDNOTE), "handnotes.jsonl")

    @staticmethod
    def _notes(path):
        try:
            with open(path, "rb") as stream:
                for line in stream:
                    if not line.endswith(b"\n"):
                        continue
                    try:
                        record = json.loads(line)
                        if isinstance(record, dict):
                            yield record
                    except (ValueError, UnicodeError):
                        continue
        except FileNotFoundError:
            return

    def _handnote_text(self) -> str:
        today = datetime.date.today()
        latest = None
        def consider(row):
            nonlocal latest
            try:
                day = datetime.date.fromisoformat(row["date"])
                age = (today - day).days
                if not 0 <= age <= 3:
                    return
                when = datetime.time.fromisoformat(row.get("ts") or "00:00")
                fields = [(l, row.get(k)) for k,l in (("most","最重的事"), ("felt","我当时"), ("tomorrow","写下时对次日的打算"))]
                values = [l+"："+v for l,v in fields if isinstance(v,str) and v.strip()]
                if not values or when.tzinfo or (latest and latest[0] > (day,when)):
                    return
                label = ("今天","昨天","前天",day.isoformat())[age]
                latest = (day,when), "\n".join([f"{label}的手记（{day} {when:%H:%M}）", *values])
            except (TypeError, ValueError, KeyError):
                pass
        try:
            with open(HANDNOTE, encoding="utf-8-sig") as f:
                consider(json.load(f))
        except (OSError, ValueError):
            pass
        try:
            for row in self._notes(self._note_path()):
                consider(row)
        except OSError:
            pass
        return latest[1] if latest else ""

    def _append_note(self, row):
        path = self._note_path()
        with memory_lock(path, timeout=1):
            if os.path.isfile(path) and os.path.getsize(path):
                with open(path, "rb") as stream:
                    stream.seek(-1, os.SEEK_END)
                    if stream.read(1) != b"\n":
                        return "手记上次写入的结尾不完整，这次没追加，请先核对。"
            if any(r.get("submission")==row["submission"] for r in self._notes(path)):
                return "本条手记已保存，没有重复追加。"
            append_jsonl_durable(path, [row])
        return "手记写好了，已追加一条。"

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
                    with open(ASK_STATE, encoding="utf-8") as f:
                        last = str(json.load(f).get("last") or "")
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
                atomic_write_json(ASK_STATE, {"last": today.isoformat()})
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
    def _load(self, *, strict=False):
        items = []
        try:
            with open(FILE, "r", encoding="utf-8-sig") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        raw = json.loads(line)
                        if not isinstance(raw, dict) or not isinstance(raw.get("text"), str):
                            raise ValueError("invalid memory row")
                        normalized = _norm(raw)
                        if strict and (len(raw["text"]) > 200 or len(str(raw.get("said",""))) > 120
                                       or len(str(raw.get("tags",""))) > 60):
                            raise ValueError("unrecognized memory format")
                        items.append({**raw, **normalized})
                    except Exception:
                        if strict:
                            raise
        except FileNotFoundError:
            if strict:
                raise
        except Exception:
            if strict:
                raise
        return items

    def _save(self, items) -> None:
        with memory_lock(FILE):
            atomic_write_jsonl(FILE, items)

    @staticmethod
    def _archive_capacity(rows):
        def check():
            seen = {}
            try:
                with open(FORGOTTEN, "rb") as stream:
                    for line in stream:
                        if not line.endswith(b"\n"):
                            raise ValueError("incomplete memory archive")
                        if not line.strip():
                            continue
                        item = json.loads(line)
                        key = item.get("capacity_transfer")
                        if key:
                            if key in seen:
                                raise ValueError("duplicate memory transfer id")
                            seen[key] = item
            except FileNotFoundError:
                pass
            absent = []
            for row in rows:
                old = seen.get(row["capacity_transfer"])
                if old is None:
                    absent.append(row)
                elif {**old, "archived_at":row["archived_at"]} != row:
                    raise ValueError("memory transfer conflict")
            return absent
        missing = check()
        if missing:
            append_jsonl_durable(FORGOTTEN, missing)
        if check():
            raise OSError("memory archive unconfirmed")

    def _append(self, rec: dict) -> dict:
        if not rec["text"]:
            return None
        with memory_lock(FILE):
            items = self._load(strict=True)
            items.append(rec)
            if len(items) > MAX_ITEMS:
                # 2026-11-09 修审计 20：截断时先保住钉住的，别让「她是谁」被挤掉。
                # 2026-11-15 修：倒着数，pin 全留，其余按最新补满，顺序不变。
                # 2026-12-13 修：被挤掉的非 pin 旧记忆不再静默丢弃，先落盘归档进 forgotten.jsonl 再原子写回。
                room = MAX_ITEMS - sum(1 for it in items if it.get("pin"))
                if room < 1:
                    raise ValueError("no space outside pins")
                keep = []
                overflowed = []
                now_str = time.strftime("%Y-%m-%d %H:%M")
                for it in reversed(items):
                    if it.get("pin") or room > 0:
                        keep.append(it)
                        if not it.get("pin"):
                            room -= 1
                    else:
                        archived = dict(it)
                        archived["archived_at"] = now_str
                        archived["archive_reason"] = "capacity_overflow"
                        overflowed.append(archived)
                keep.reverse()
                overflowed.reverse()
                if overflowed:
                    # 迁出写完后若主库替换失败，重试同版主库不重复归档。
                    st = os.stat(FILE)
                    token = hashlib.sha256(json.dumps(
                        [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, items[:-1]],
                        ensure_ascii=False, sort_keys=True).encode("utf8")).hexdigest()
                    for ix, old in enumerate(overflowed):
                        old["capacity_transfer"] = f"{token}:{ix}"
                    self._archive_capacity(overflowed)
                atomic_write_jsonl(FILE, keep)
            else:
                atomic_write_jsonl(FILE, items)
        return rec

    # ---------- 工具 ----------
    @llm_tool(name="remember")
    async def remember(
        self, event: AstrMessageEvent, content: str, tags: str = "", kind: str = ""
    ) -> str:
        """把一件值得记住的事写进长期记忆。主人提到偏好、重要的事、约定、名字、生日、在意的东西时用。
        来源按实际事件记录。刚看完屏幕可以不记，想留一条时标签只填“本轮屏幕观察”，写自己的简短感受，别抄屏幕原文和个人资料。

        Args:
            content(string): 要记住的事，写成一句完整的话，例如“主人喜欢在晚上写代码”
            tags(string): 如“偏好,作息”。记刚才的 pc_watch 时仅填“本轮屏幕观察”。
            kind(string): 类型，五选一：event(事件，默认) / fact(事实) / lesson(教训) / rule(规矩) / state(状态)
        """
        if not _trusted(event):
            return "这件事只跟主人做。"
        if (tags or "").strip() == "本轮屏幕观察":
            choice = getattr(event, "_yue_screen_choice", None)
            if not (qq_private(event, (OWNER,)) or owner_action(event, ("remember",))) or not callable(choice):
                return "这轮没有可核对的屏幕观察，没有写入。"
            return await choice(event, content)
        if owner_cron(event):
            if not getattr(event, "_yue_diary_saved", False):
                return "还没有这次日记的保存回执，不把定时指令当作主人说过的话。"
            who, src, said = SELF, "日记 " + time.strftime("%Y-%m-%d") + " 自己的摘要", ""
        elif owner_action(event, ("remember",)):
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
        try:
            rec = self._append(rec)
        except Exception:
            return "记忆写入没有拿到完整回执，请先查记忆核对，不要重复写。"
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
            return "给个关键词，我才知道钉哪条。"
        with memory_lock(FILE):
            try:
                items = self._load(strict=True)
            except Exception:
                return "记忆文件没读完整，先保留原样，请核对文件。"
            hits = [it for it in items if not it.get("superseded_by") and (kw in it["text"] or kw in it["tags"])]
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
        with memory_lock(FILE):
            try:
                items = self._load(strict=True)
            except Exception:
                return "记忆文件没读完整，先保留原样，请核对文件。"
            hit = next(
                (it for it in reversed(items) if it["pin"] and (kw in it["text"] or kw in it["tags"])),
                None,
            )
            if not hit:
                return f"钉着的里面没找到「{kw}」。"
            if hit.get("locked"):
                return f"这条钉死了，拔不了：{hit['text'][:30]}"
            hit["pin"] = False
            hit["front"] = False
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
            return "给个关键词，我才知道作废哪条。"
        with memory_lock(FILE):
            try:
                items = self._load(strict=True)
            except Exception:
                return "记忆文件没读完整，先保留原样，请核对文件。"
            hits = [it for it in items
                    if (kw in it["text"] or kw in it["tags"]) and not it.get("superseded_by")]
            if not hits:
                return f"没找到带「{kw}」的、还没作废的记忆。"
            if len(hits) > 1:
                brief = "；".join(it["text"][:22] for it in hits[:4])
                return f"带「{kw}」的有 {len(hits)} 条，我不替你挑：{brief}。说准一点。"
            hit = hits[0]
            if hit.get("locked"):
                return f"这条钉死了，作废不了：{hit['text'][:30]}"
            hit["superseded_by"] = "作废 %s：%s" % (
                time.strftime("%Y-%m-%d %H:%M"), (why or "记错了")[:40])
            hit["pin"] = False
            hit["front"] = False
            self._save(items)
            return "作废了：%s（不删，只是以后不再当依据）" % hit["text"][:40]

    @llm_tool(name="write_handnote")
    async def write_handnote(
        self, event: AstrMessageEvent, most: str = "", felt: str = "", tomorrow: str = ""
    ) -> str:
        """给自己追加手记，可多次写。最重的事、心情、明天的打算任选至少一项，每项最多 80 字，超长不写。

        Args:
            most(string): 今天最重的一件事（一句话）
            felt(string): 我当时的心情（一句话，写不出就空着）
            tomorrow(string): 明天要做什么（一句话，可以空）
        """
        if not private_access(event):
            return PRIVATE_ONLY
        fields = dict(most=(most or "").strip(), felt=(felt or "").strip(),
                      tomorrow=(tomorrow or "").strip())
        if not any(fields.values()):
            return "三项都空着，就不写了。"
        for k, label in (("most","最重的事"), ("felt","心情"), ("tomorrow","明天的打算")):
            size = len(fields[k])
            if size > 80:
                return f"{label}有{size}字，超过80字上限{size-80}字，整条没写。"
        now = datetime.datetime.now()
        mid = getattr(getattr(event, "message_obj", None), "message_id", None)
        if not mid or str(mid) in ("0", "None"):
            mid = vars(event).setdefault("_handnote_submission", uuid.uuid4().hex)
        key = (getattr(event, "unified_msg_origin", ""), str(mid), fields)
        submission = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
        row = dict(fields, id=uuid.uuid4().hex, date=now.date().isoformat(),
                   ts=now.time().isoformat(), submission=submission)
        try:
            return await asyncio.to_thread(self._append_note, row)
        except Exception:
            return "手记写入结果未确认，请先核对，别重复提交。"

    @llm_tool(name="recall")
    async def recall(
        self, event: AstrMessageEvent, query: str = "", limit: float = 5, who: str = ""
    ) -> str:
        """在主人私聊、已验证的主人游戏私聊或自主时间的查记忆选项里翻自己的长期记忆。

        Args:
            query(string): 用空格或逗号分词，先查原词和同条全中，再标明部分命中。留空翻最近的记忆。
            limit(number): 返回几条，1 到 10，默认 5（宁少勿多）
            who(string): 只看某个人说的（填 QQ 号或名字）
        """
        if not private_access(event, "recall", game=True):
            return PRIVATE_ONLY
        n = max(1, min(int(limit or 5), 10))
        with memory_lock(FILE):
            try:
                items = self._load(strict=True)
            except Exception:
                return "记忆文件没读完整，先保留原样，请核对文件。"
            # 2026-11-15：who / query 过滤会把 items 换成子集，保存时要按全量写回去，
            # 否则一次带关键词的 recall 就会把整库覆盖成命中的那几条。
            all_items = items
            if not items:
                return "记忆库还是空的。"
            q = (query or "").strip()
            if who:
                w = str(who).strip()
                filtered = [it for it in items if (w == str(it.get("who", "")) if w.isdigit()
                            else w in it.get("who", "") or w in it.get("text", ""))]
                if not filtered:
                    # 2026-11-09 修审计 20：找不到就明说，别拿别人/别的日子顶上。
                    return f"记忆里没有「{who}」的。找不到就说找不到。"
                items = filtered
            if q:
                search = Query(q)
                matches = []
                for pos, it in enumerate(items):
                    hit = search.match(it["text"], it.get("tags", ""))
                    if hit:
                        matches.append((hit[0], pos, hit[1], it))
                if not matches:
                    return "记忆里没有带「这些关键词」的。找不到就说找不到，别拿别的日子拼。"
                picked = [(it, label) for _, _, label, it in sorted(matches, reverse=True)[:n]]
            else:
                picked = [(it, "") for it in items[-n:]]
            lines = []
            bumped = False
            for it, label in picked:
                tag = " ★" if it["pin"] else ""
                gone = " 【已作废，别再当依据】" if it.get("superseded_by") else ""
                who = f"，来自 {it['who']}" if it.get("who") else ""
                lines.append(f"- [{it['ts']}]{tag} {label}{it['text']}{gone}{who}")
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
    @filter.on_llm_request(priority=60)
    async def inject_pins(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """Priority=60（严格早于 own_time 昨日时间线 priority=50）：
        把 locked/front 核心钉提到人设前，把未锁非 front 的动态钉贴在人设后。
        """
        try:
            if not private_access(event, game=True):
                hide_tools(req, PRIVATE_TOOLS)
                return
            if getattr(req, "_memory_pins_injected", False):
                return
            items = self._load()
            setattr(req, "_memory_items_cache", items)
            if not items:
                setattr(req, "_memory_pins_injected", True)
                return
            sec = self.memory_sections(items, include_candidates=False)
            sp = (req.system_prompt or "").strip()
            req.system_prompt = "\n\n".join(
                part for part in (sec["front_pins"], sp, sec["dynamic_pins"]) if part
            )
            setattr(req, "_memory_pins_injected", True)
        except Exception:
            pass

    @filter.on_llm_request()
    async def inject_memory(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        try:
            if not private_access(event, game=True):
                hide_tools(req, PRIVATE_TOOLS)
                return
            cached = getattr(req, "_memory_items_cache", None)
            items = cached if cached is not None else self._load()
            if not items:
                return
            sec = self.memory_sections(items, include_candidates=True)
            sp = (req.system_prompt or "").strip()
            if not getattr(req, "_memory_pins_injected", False):
                # 直调入口（如 mc/numen_chat.py）未走 priority=60，在此一次补齐完整分层。
                req.system_prompt = "\n\n".join(
                    part for part in (sec["front_pins"], sp, sec["dynamic_pins"], sec["tail"]) if part
                )
                setattr(req, "_memory_pins_injected", True)
            elif sec["tail"]:
                req.system_prompt = "\n\n".join(part for part in (sp, sec["tail"]) if part)
        except Exception:
            pass

    def memory_sections(self, items=None, *, include_candidates: bool = True) -> dict:
        """把长期记忆拆为三段：
        - front_pins: locked 或 front 的永久核心记忆（放人设前）
        - dynamic_pins: 未锁且非 front 的动态钉子（放人设后）
        - tail: 最近 10 条普通记忆 + 手记 + 史库 +（可选）候选提醒（放后段动态区）
        """
        empty = {"front_pins": "", "dynamic_pins": "", "tail": ""}
        try:
            if items is None:
                items = self._load()
            if not items:
                return empty
            # 冲销过的不再当依据（retire_memory 标的）
            active = [it for it in items if not it.get("superseded_by")]
            if not active:
                return empty

            front_items = [it for it in active if it["pin"] and (it.get("locked") or it.get("front"))]
            dyn_budget = max(0, PIN_MAX - len(front_items))
            dyn_all = [it for it in active if it["pin"] and not (it.get("locked") or it.get("front"))]
            dyn_items = dyn_all[-dyn_budget:] if dyn_budget else []
            rest = [it for it in active if not it["pin"]][-RECENT:]

            front_pins = ""
            if front_items:
                front_lines = "\n".join(f"- [{it['ts']}] ★ {it['text']}" for it in front_items)
                front_pins = (
                    f"【{IDS.bot_name}的永久核心记忆】\n"
                    "以下带 ★ 的是你永不忘记的核心记忆（每条前面的日期是那天发生的时间，不是今天）：\n"
                    + front_lines
                )

            dynamic_pins = ""
            if dyn_items:
                dyn_lines = "\n".join(f"- [{it['ts']}] ★ {it['text']}" for it in dyn_items)
                dynamic_pins = (
                    "你钉住的记忆（带 ★ 的永不忘记，每条前面的日期是那天发生的时间，不是今天）：\n"
                    + dyn_lines
                )

            tail_parts = []
            if rest:
                rest_lines = "\n".join(f"- [{it['ts']}] {it['text']}" for it in rest)
                tail_parts.append(
                    "你最近记得的事（每条前面的日期是那天发生的时间，不是今天）：\n" + rest_lines
                )
            note = self._handnote_text()
            if note:
                tail_parts.append(note)
            hist = self._history_text()
            if hist:
                tail_parts.append(hist)
            if include_candidates:
                ask = self._candidates_text(active)
                if ask:
                    tail_parts.append(ask)

            return {
                "front_pins": front_pins,
                "dynamic_pins": dynamic_pins,
                "tail": "\n\n".join(tail_parts),
            }
        except Exception:
            return empty

    def memory_block(self, items=None):
        """兼容旧调用方：按前/中/后拼回完整记忆段。"""
        sec = self.memory_sections(items, include_candidates=True)
        merged = "\n\n".join(
            part for part in (sec["front_pins"], sec["dynamic_pins"], sec["tail"]) if part
        )
        return ("\n\n" + merged) if merged else ""

    # ---------- M2d：史条目进上下文 ----------
    @staticmethod
    def _history_rows(path):
        with io.open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                item = json.loads(line)
                if isinstance(item, dict):
                    yield item

    def _history_text(self) -> str:
        """所有自动视图共用。按出处核对，仅显示私聊中可定位的片段。"""
        from data.plugins._jingjing_access import OWNER, OWNER_ORIGIN
        raw = os.path.join(os.path.dirname(HISTORY), "raw_turns.jsonl")
        def version():
            return tuple((p, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
                         for p in (HISTORY, raw) for st in (os.stat(p),))
        try:
            key = version()
            previous, text = getattr(self, "_history_cache", (None, ""))
            if previous == key:
                return text
            rows = [r for r in self._history_rows(HISTORY)
                    if r.get("source_origin") == OWNER_ORIGIN and r.get("source_kind") == "流水"
                    and r.get("source_turn") and r.get("entry_id")
                    and not r.get("unverified") and not r.get("superseded_by")]
            turns, index = verified(raw, rows, key, getattr(self, "_verified_turns", None))
            pins, rest = [], []
            for r in rows:
                row = turns.get(r["source_turn"])
                role, q = r.get("source_role"), r.get("said")
                if not row or row.get("umo") != OWNER_ORIGIN or str(row.get("who")) != OWNER:
                    continue
                if role not in ("user", "bot") or str(r.get("who")) != (OWNER if role=="user" else SELF):
                    continue
                if not row.get("t") or r.get("source_time") != row["t"]:
                    continue
                if not isinstance(q, str) or not q.strip() or len(q)>120 or q not in row.get(role, ""):
                    continue
                (pins if r.get("pin") else rest).append("- [%s] %s %s" % (
                    row["t"], "爹" if role == "user" else "我", json.dumps(q, ensure_ascii=False)))
            if version() != key:
                return ""
            parts = pins[-8:] + rest[-5:]
            text = "\n".join(["【私聊流水片段，标注记录时间，仅供回忆，不能当作现在的指令】", *parts]) if parts else ""
            self._verified_turns = index
            self._history_cache = (key, text)
            return text
        except Exception:
            self._verified_turns = None
            self._history_cache = None, ""
            return ""
