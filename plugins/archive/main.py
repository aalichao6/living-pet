"""archive：给她一个「忘掉但不丢」的机制。

- 每隔 6 小时检查一次会话；
- 每个会话只保留最近 KEEP_RECENT 条在脑子里（数据库里）；
- 新归档按来源及会话保留在 archive 下的 segments-v2.sqlite，旧日文件只读；
- 她想起来时可以 search_archive / read_archive 去翻。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import contextlib
import hashlib
from data.plugins._jingjing_access import OWNER_ORIGIN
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
OWNER = IDS.owner_qq


def _dated_archives():
    paths = []
    if not os.path.isdir(ARCH):
        return []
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
    """Only show conversational text to the model. Preserve the full original in storage."""
    if not isinstance(msg,dict) or msg.get("role") not in ("user","assistant"):
        return ""
    content=msg.get("content")
    if isinstance(content,str):
        txt=content
    elif isinstance(content,list):
        txt="".join(x if isinstance(x,str) else str(x.get("text","")) if isinstance(x,dict) and x.get("type") in ("text","input_text","output_text") else "" for x in content)
    else:
        return ""
    txt=re.sub(r"<system_reminder>.*?</system_reminder>", "", txt, flags=re.S).strip()
    if txt == "Output your last task result below." or txt.startswith("[CronJob]"):
        return ""
    return re.sub(r"data:[^,\s]{1,120};base64,[A-Za-z0-9+/=_-]+","[附件]",txt)


def _day_of(msgs):
    for m in msgs:
        stamp=m.get("timestamp") if isinstance(m,dict) else None
        if isinstance(stamp,(float,int)) and 1e9 < stamp < 1e13:
            return time.strftime("%Y-%m-%d",time.localtime(stamp/1000 if stamp>1e11 else stamp))
        if isinstance(stamp,str):
            try:
                return time.strftime("%Y-%m-%d",time.strptime(stamp[:10],"%Y-%m-%d"))
            except ValueError:
                pass
    return time.strftime("%Y-%m-%d")


def _journal():
    return os.path.join(ARCH,"segments-v2.sqlite")


def _json(data):
    return json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False)


def _key(data):
    return hashlib.sha256(_json(data).encode("utf-8")).hexdigest()


def _split(data):
    # Never leave orphaned tool results at the head of an active chat.
    if not isinstance(data,list) or len(data)<=TRIGGER_MSGS or not all(isinstance(m,dict) for m in data):
        return 0
    for i in range(len(data)-KEEP_RECENT,0,-1):
        if data[i].get("role")=="user" and (_text_of(data[i]) or isinstance(data[i].get("content"),list)):
            return i
    return 0


def _ready(db):
    db.execute("pragma synchronous=FULL")
    db.execute("pragma temp_store=MEMORY")
    db.execute("""create table if not exists segments (
        origin text not null,cid text not null,segment text not null,day text not null,
        body text not null,tail text not null,stamp text not null,confirmed integer not null default 0,
        primary key(origin,cid,segment))""")
    db.commit()


def _confirm(db,identity):
    with db:
        db.execute("update segments set confirmed=1 where origin=? and cid=? and segment=?",identity)


def _trim_one(conn,store,cid,uid,rev,original):
    data=json.loads(original or "[]")
    cut=_split(data)
    if not cut and not store.execute("select 1 from segments where origin=? and cid=? and confirmed=0",(uid,cid)).fetchone():
        return 0
    conn.execute("begin immediate")
    try:
        live=conn.execute("select user_id,updated_at,content from conversations where conversation_id=?",(cid,)).fetchone()
        if live!=(uid,rev,original):
            return 0
        pending=store.execute("select segment,body,tail from segments where origin=? and cid=? and confirmed=0",(uid,cid)).fetchall()
        for key,payload,tail in pending:
            older=json.loads(payload)
            if not older or _key(older)!=key or not isinstance(data,list):
                return 0
            count,tail_hash=json.loads(tail)
            if data[:len(older)]==older:
                # Crash before source commit. Source is intact; reuse exactly this boundary.
                if not cut or len(older)>cut:
                    return 0
                cut=len(older)
            elif len(data)>=count and _key(data[:count])==tail_hash:
                _confirm(store,(uid,cid,key))
            else:
                logger.warning("[archive] 上轮进度无法核对，保留现有会话与待核对副本。")
                return 0
        if not cut:
            return 0
        old,keep=data[:cut],data[cut:]
        # Quarantine old synthetic/temporary content in place, never copy it to a new archive.
        for rec in old:
            text=rec.get("content")
            if ((isinstance(text,str) and (text=="Output your last task result below." or text.startswith("[CronJob]")))
                    or any(marker in _json(rec) for marker in ("<<<day_memory:", "<<<end day_memory>>>","## 对方发的表情","【最近24小时行动流水"))):
                return 0
        key=_key(old)
        ident=(uid,cid,key)
        body=_json(old)
        tail=_json([len(keep),_key(keep)])
        # Persist a complete recoverable copy before touching the source database.
        with store:
            store.execute("""insert into segments(origin,cid,segment,day,body,tail,stamp)
                values(?,?,?,?,?,?,?) on conflict(origin,cid,segment) do update set tail=excluded.tail
                where confirmed=0""",(*ident,_day_of(old),body,tail,time.strftime("%Y-%m-%d %H:%M")))
        copy=store.execute("select body,tail,confirmed from segments where origin=? and cid=? and segment=?",ident).fetchone()
        if copy!=(body,tail,0) or json.loads(copy[0])+keep!=data:
            return 0
        upd=conn.execute("""update conversations set content=?,token_usage=0,updated_at=STRFTIME('%Y-%m-%d %H:%M:%f','now')
            where conversation_id=? and user_id=? and updated_at is ? and content=?""",(_json(keep),cid,uid,rev,original))
        if upd.rowcount!=1:
            return 0
        conn.commit()
        _confirm(store,ident)
        return cut
    finally:
        if conn.in_transaction:
            conn.rollback()


def _owner_rows(target=""):
    # Historical files lack a conversation ID. Keep them recognisable as legacy records.
    for path in _dated_archives():
        if target and path.stem!=target:
            continue
        with path.open(encoding="utf-8-sig") as f:
            for line in f:
                try:
                    x=json.loads(line)
                    if not isinstance(x,dict) or x.get("origin") not in (None,OWNER_ORIGIN):
                        continue
                    t=str(x.get("text",""))
                    if t:
                        yield path.stem,"旧档·来源未标明",str(x.get("who","?")),t
                except (ValueError,TypeError):
                    continue
    if not os.path.isfile(_journal()):
        return
    from pathlib import Path
    with contextlib.closing(sqlite3.connect(Path(_journal()).as_uri()+"?mode=ro",uri=True,timeout=1)) as store:
        rows=store.execute("""select day,cid,body,segment from segments
           where origin=? and confirmed=1 and (?='' or day=?) order by day,stamp,rowid""",(OWNER_ORIGIN,target,target))
        for day,cid,payload,key in rows:
            records=json.loads(payload)
            if _key(records)!=key:
                raise ValueError("archive_changed")
            for row in records:
                text=_text_of(row)
                if text:
                    yield day,"主人私聊·"+cid[:8],row.get("role","?"),text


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
                n = await asyncio.to_thread(self._trim_all)
                if n:
                    logger.info(f"[archive] 归档了 {n} 条旧消息")
            except Exception as e:
                logger.warning(f"[archive] {e}")
            await asyncio.sleep(6 * 3600)

    # ---------- 归档 ----------
    def _trim_all(self) -> int:
        if not os.path.isfile(DB):
            return 0
        with contextlib.closing(sqlite3.connect(DB,timeout=1)) as conn:
            conn.execute("pragma temp_store=MEMORY")
            items=conn.execute("select conversation_id,user_id,updated_at,content from conversations").fetchall()
            if not os.path.isfile(_journal()):
                def eligible(x):
                    try:
                        return bool(_split(json.loads(x or "[]")))
                    except (ValueError,TypeError):
                        return False
                if not any(eligible(x) for _,_,_,x in items):
                    return 0
                os.makedirs(ARCH,exist_ok=True)
            with contextlib.closing(sqlite3.connect(_journal(),timeout=1)) as store:
                _ready(store)
                count=0
                for cid,uid,rev,original in items:
                    if not cid or not uid:
                        continue
                    try:
                        count+=_trim_one(conn,store,cid,uid,rev,original)
                    except Exception as exc:
                        logger.warning("[archive] 归档有待核对的会话，已保留可恢复记录 (%s)",type(exc).__name__)
                return count

    def _view(self,mode,kw="",n=8,day="",offset=1):
        try:
            from collections import Counter,deque
            if mode=="list":
                counts=Counter(d for d,_,_,_ in _owner_rows())
                return "\n".join(f"{d} · {counts[d]} 条" for d in sorted(counts)[-60:]) or "还没有旧账本。"
            if mode=="search":
                hits=deque(maxlen=n)
                for d,source,who,text in _owner_rows():
                    pos=text.find(kw)
                    if pos!=-1:
                        begin=max(0,pos-30)
                        hits.append(f"[{d} {source}] {who} {text[begin:begin+110]}")
                return "\n".join(reversed(hits)) or "旧账本中没找到这段文字。"
            if not day:
                day=max((d for d,_,_,_ in _owner_rows()),default="")
            if not day:
                return "还没有旧账本。"
            out=[]
            for idx,(_,source,who,text) in enumerate(_owner_rows(day),1):
                if idx<offset:
                    continue
                if len(out)>=30:
                    out.append(f"还有更多，从第 {idx} 条续读。")
                    break
                out.append(f"#{idx} [{source} · {who}] {text[:200]}"+("（节选）" if len(text)>200 else ""))
            return "\n".join(out) or "这个日期或起点没有可读的旧记录。"
        except (OSError,ValueError,sqlite3.Error):
            return "旧账本暂时无法核对，保留原记录。"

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
        return await asyncio.to_thread(self._view,"search",kw,n)

    @llm_tool(name="read_archive")
    async def read_archive(self, event: AstrMessageEvent, day: str = "", offset: float = 1) -> str:
        """在主人私聊按日期读旧对话。忘了日期可以先用 list_archive。

        Args:
            day(string): 账本日期 YYYY-MM-DD，缺原始时间时按归档日。旧档来源未标明时请勿当作主人原话。
            offset(number): 从第几条开始读，默认 1
        """
        if not private_access(event):
            return PRIVATE_ONLY
        target=(day or "").strip()
        if target:
            try:
                dated_file(ARCH,target,".jsonl")
            except (OSError,ValueError,RuntimeError):
                return "请用 YYYY-MM-DD 日期。"
        return await asyncio.to_thread(self._view,"read",day=target,offset=max(1,int(offset or 1)))

    @llm_tool(name="list_archive")
    async def list_archive(self, event: AstrMessageEvent) -> str:
        """在主人私聊查看旧账本的日期和条数。"""
        if not private_access(event):
            return PRIVATE_ONLY
        return await asyncio.to_thread(self._view,"list")
