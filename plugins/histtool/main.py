"""histtool：让闺女能翻旧账（只读）。

两处数据源：
- 群消息：`platform_message_history`（有 sender_id / sender_name，能按人查）
- 私聊：`conversations.content`（只有 user/assistant 两角色，按会话查）

规矩：只读；一次最多 5 条；密钥打码；跳过工具调用与 CronJob；查不到就说没记着。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import json
import re
import sqlite3
import contextlib
from data.plugins._jingjing_search import Query
from data.plugins.day_memory.legacy import without_legacy

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent
from data.plugins._jingjing_access import PRIVATE_ONLY, private_access

DB = str(PATHS.astrbot_data / "data_v4.db")
HIST = str(PATHS.astrbot_data / "memory/history.jsonl")
MAX_LIMIT = 5

SECRET = re.compile(
    r"(sk-[A-Za-z0-9]{8,}|password\s*=\s*\S+|token\s*[:=]\s*\S+|api[_-]?key\s*[:=]\s*\S+)",
    re.I,
)
NOISE = re.compile(r"<system_reminder>.*?</system_reminder>", re.S)

# 名字 → QQ号（查人时用；主人/月都指 <OWNER_ID>）
NAMES = dict(IDS.person_aliases)

# 同义词组：搜其中一个，整组都搜。
# 起因：10-30 问「看视频的意见」，她搜的不是「看屏幕」，字面匹配直接 0 条。
# 500 条以下不值得上向量（这是我们自己的结论），人工维护几组够用。
SYNONYM_GROUPS = [
    ["看视频", "看屏幕", "录屏", "抽帧", "视频", "屏幕"],
    ["爹", "主人", "月", "爸爸", "老爹"],
    ["娘", *IDS.self_labels],
    ["记忆", "记账", "记住", "忘了", "忘掉"],
    ["星图", "识海", "星空"],
    ["吵架", "生气", "不高兴", "恼了"],
]


def _expand(kw: str):
    """把关键词扩成一组同义词（含自己）。"""
    if not kw:
        return []
    out = [kw]
    for grp in SYNONYM_GROUPS:
        if kw in grp:
            for g in grp:
                if g not in out:
                    out.append(g)
    return out


def _mask(text: str) -> str:
    text = re.sub(r"(?i)\b(?:bearer|sessdata|bili_jct|cookie|authorization)\s*(?:[=:]\s*|\s+)[^\s,，;；]+(?:\s+[A-Za-z0-9._-]{12,})?", "***", text or "")
    return SECRET.sub("***", text)


def _clean(text: str) -> str:
    t = NOISE.sub("", text or "")
    t = re.split(r"\n<system_reminder", t)[0]
    return t.strip()


def _flat(text: str, n: int = 120) -> str:
    """压掉换行、截断。"""
    import re as _re
    return _re.sub(r"\s+", " ", (text or "").strip())[:n]


def _resolve(who: str) -> str:
    """名字换成号；已经是号就原样。"""
    w = (who or "").strip()
    if not w:
        return ""
    if w.isdigit():
        return w
    return NAMES.get(w, w)


def _search(kw):
    return kw if isinstance(kw, Query) else Query(kw, _expand)


def _matches(w, sender, name="", group=""):
    if not w:
        return True
    if w.isdigit():
        return w in {str(sender),str(group)}
    return w in str(name or "") or w in str(sender)


def _snippet(text, query):
    line = re.sub(r"\s+", " ", (text or "").strip())
    if len(line) <= 120:
        return line
    lower = line.casefold()
    points = [lower.find(t) for group in query.groups for t in group if t in lower]
    start = max(0, min(min(points) - 30, len(line)-118)) if points else 0
    return ("…" if start else "") + line[start:start+118] + ("…" if start+118<len(line) else "")


def _read(sql):
    with contextlib.closing(sqlite3.connect("file:%s?mode=ro" % DB, uri=True, timeout=5)) as con:
        con.execute("pragma temp_store=memory")
        con.execute("pragma query_only=on")
        return con.execute(sql).fetchall()


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context

    def _from_groups(self, kw: str, w: str):
        """群消息：有 sender_name，可以按人查。"""
        out = []
        query = _search(kw)
        sql = (
            "select platform_id,id,user_id, sender_name, sender_id, content, created_at "
            "from platform_message_history where user_id like '%:GroupMessage:%' order by created_at desc limit 3000"
        )
        for platform, mid, umo, sname, sid, content, created in _read(sql):
            if ":GroupMessage:" not in str(umo): continue
            if not _matches(w, sid, sname, str(umo).split(":")[-1]):
                continue
            try:
                payload = json.loads(content)
            except Exception:
                continue
            if not isinstance(payload,dict): continue
            segs = payload.get("message") or []
            text = "".join(
                s.get("text", "") for s in segs if isinstance(s, dict) and s.get("type") in ("plain", "text")
            )
            text = _clean(text)
            if not text:
                continue
            text = _mask(text)
            score = query.match(text)
            if not score: continue
            who_label = "我" if str(sid) == IDS.bot_qq else (sname or sid)
            out.append(
                {
                    "score":score,
                    "key": ("group",platform,umo,mid if mid is not None else (sid,created,text)),
                    "when": "消息时间 " + str(created)[:19],
                    "where": "群" + str(umo).split(":")[-1],
                    "speaker": who_label,
                    "text": _snippet(text,query),
                    "order": str(created),
                }
            )
        return out

    def _from_private(self, kw: str, w: str):
        """私聊：只有 user/assistant 两角色。"""
        out = []
        query = _search(kw)
        rows = _read(
            "select platform_id,inner_conversation_id,user_id, updated_at, content from conversations order by updated_at desc"
        )
        for platform,cid,umo,updated,content in rows:
            umo_s = str(umo)
            if not _matches(w, umo_s.split(":")[-1]):
                continue
            if ":FriendMessage:" not in umo_s:
                continue  # 群已经由上面那路负责
            try:
                data = json.loads(content)
            except Exception:
                continue
            if not isinstance(data, list):
                continue
            counterpart = umo_s.split(":")[-1]
            for pos,msg in enumerate(without_legacy(data)):
                if not isinstance(msg,dict): continue
                role = msg.get("role")
                if role not in ("user", "assistant"):
                    continue
                c = msg.get("content")
                if isinstance(c, list):
                    text = "".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
                else:
                    text = c if isinstance(c, str) else ""
                text = _mask(_clean(text))
                if not text or "[CronJob]" in text[:30]:
                    continue
                score = query.match(text)
                if not score:
                    continue
                out.append(
                    {
                        "score":score,
                        "key": ("private",platform,umo,cid,pos,role,updated,text),
                        "when": "会话更新时间 " + str(updated)[:19],
                        "where": "私聊" + counterpart,
                        "speaker": counterpart if role == "user" else "我",
                        "text": _snippet(text,query),
                        "order": str(updated),
                    }
                )
        return out

    def _from_hist(self, kw: str, w: str):
        """史库：筛子筛出来的条目（origin=history）。"""
        import io as _io
        import os as _os

        out = []
        if not _os.path.isfile(HIST):
            return out
        query = _search(kw)
        with _io.open(HIST, encoding="utf-8-sig") as f:
            for pos,line in enumerate(f):
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    query.incomplete = True
                    continue
                if not isinstance(r,dict) or r.get("superseded_by"):
                    continue
                who = str(r.get("who") or "")
                if not _matches(w,who):
                    continue
                said, body, tags = (_mask(_clean(str(r.get(k) or ""))) for k in ("said","text","tags"))
                if not (said or body):
                    continue
                score = query.match(said,body,tags)
                if not score:
                    continue
                when = str(r.get("t") or "")
                src = str(r.get("source_entry") or r.get("source_origin") or "")
                out.append({
                    "score":score,
                    "key":("history",src,r.get("entry_id") or (pos,who,when)),
                    "when":"史库整理时间 " + when[:19],
                    "where":"史条目·待核对" if said else "史条目·摘要",
                    "speaker":who or "?",
                    "text":_snippet(said if said and query.match(said) else body or said, query),
                    "order":when,
                })
        return out

    @llm_tool(name="recall_history")
    async def recall_history(
        self,
        event: AstrMessageEvent,
        keyword: str = "",
        who: str = "",
        limit: float = 5,
    ) -> str:
        """在主人私聊或已验证的主人游戏私聊查以前聊过的话。按原记录去重，注意消息时间、会话更新时间和史库整理时间的差别，史条目需另核实。

        Args:
            keyword(string): 关键词用空格或逗号隔开。例“菜园 优化 自主时间”。原词和同条全中优先，部分或近义命中会标出来。
            who(string): 只看某个人/某个群的（名字或 QQ 号，比如亲友A、<TRUSTED_USER_ID>）
            limit(number): 返回几条，1 到 5，默认 5
        """
        if not private_access(event, game=True):
            return PRIVATE_ONLY
        n = max(1, min(int(limit or MAX_LIMIT), MAX_LIMIT))
        kw = (keyword or "").strip()
        w = _resolve(who)
        if not kw and not w:
            return "给个关键词或说清是谁，我才知道翻哪儿。"

        search = Query(kw, _expand)
        try:
            hits = (self._from_hist(search, w) + self._from_groups(search, w)
                    + self._from_private(search, w))
        except Exception:
            return "这次没能完整读到历史，请稍后再查。"
        # 去重：同一句被多个同义词命中只留一条
        seen = set()
        uniq = []
        for h in hits:
            key = h["key"]
            if key in seen:
                continue
            seen.add(key)
            uniq.append(h)
        hits = uniq

        if not hits:
            if getattr(search,"incomplete",False):
                return "可读的记录里没有找到，部分旧记录没能核对。"
            return "没记着这条。现有史库、私聊会话和最近的群消息里没有找到。"

        hits.sort(key=lambda h: (h["score"][0],h["order"]), reverse=True)
        picked = hits[:n]
        lines = ["翻了旧账（只读，来自历史存档）。群聊显示消息时间，私聊显示会话更新时间，史库显示整理时间。后两者"
                 "不等于那天发生过这件事；没直接说到的（权限、配置、约定）就回「我这边没记着」，别把别的日子拼过来："]
        for h in picked:
            lines.append("- [%s · %s] %s%s：%s" % (h["when"], _mask(h["where"]),
                         _mask(h["score"][1]), _flat(_mask(str(h["speaker"])),40), h["text"]))
        if getattr(search,"incomplete",False):
            lines.append("有些旧记录没能核对。")
        if any(h["score"][0][0] == 1 for h in picked):
            lines.append("部分命中只作线索，不能把几条拼成一次经历。")
        lines.append("（如果问的人不是当事人，只说「我这边没记着」。）")
        return "\n".join(lines)

