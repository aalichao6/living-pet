"""Read-only projections from the existing QQ chat and active AstrBot tasks."""
import json
import sys
import time

from data.plugins._pet_config import IDS
from data.plugins._jingjing_access import OWNER_ORIGIN
from data.plugins._jingjing_clock import clean_qq_history, with_clock_prompt

def plugin(context,name):
    meta=context.get_registered_star(name)
    return getattr(meta,"star_cls",None) if getattr(meta,"activated",False) else None

def running(task):
    return task is not None and not task.done() and not task.cancelling()

class DeskReceipt:
    """A synchronous letter write can finish between two browser polls."""
    def __init__(self):
        self.last_row=None
        self.checked=None
        self.until=0
        self.kind=None

    def sample(self,context):
        own=plugin(context,"own_time")
        journal=getattr(own,"journal",None)
        recent=journal.state.get("recent",[]) if journal else []
        row=recent[-1] if recent else None
        now=time.monotonic()
        if row is not self.last_row:
            self.kind=None
            if self.checked is not None and now-self.checked<6 and row and row.get("status")=="done":
                self.kind={"给娘写信":"letter_done","在工作区做东西":"work_done"}.get(row.get("label"))
                self.until=now+8
        self.last_row,self.checked=row,now
        return self.kind if now<self.until else None

def activity(context):
    bili=plugin(context,"bili")
    own=plugin(context,"own_time")
    active=getattr(own,"_activity",None)
    valid=(active and running(own.task) and not own.stopping and not own.journal_failed)
    tool=getattr(getattr(active,"choice",None),"tool","") if valid else ""
    if bili and running(bili.task) and bili.current:
        record=bili.current
        if record.get("status")=="playing":
            play=record.get("playback") or {}
            if play.get("status")=="playing" and play.get("played_this",0)>0:
                return "watching"
            if play.get("status")=="opening":
                return "opening"
        elif record.get("status")=="running" and (record.get("origin") or tool in ("bili_browse","bili_continue")):
            return "browsing"
    return {"workspace_work":"working","write_to_mom":"letter","bili_browse":"browsing",
            "bili_continue":"browsing"}.get(tool,"idle")

def history(conversation):
    rows=getattr(conversation,"history",None) or []
    if isinstance(rows,str):
        rows=json.loads(rows)
    return rows if isinstance(rows,list) else []

def contexts(rows,turns):
    entries=[]
    for i,item in enumerate(clean_qq_history(rows[-24:]),max(0,len(rows)-24)+1):
        if not isinstance(item,dict) or item.get("role") not in ("user","assistant"):
            continue
        content=item.get("content")
        if isinstance(content,list):
            content="\n".join(p["text"] for p in content if isinstance(p,dict) and p.get("type") in
                              ("text","input_text","output_text") and isinstance(p.get("text"),str))
        if isinstance(content,str) and content.strip():
            entries.append((i,0,{"role":item["role"],"content":"[QQ] "+content[:1600]}))
    for order,t in enumerate(turns[-5:],1):
        for role in ("user","assistant"):
            entries.append((min(t["after"],len(rows)),order,{"role":role,"content":"[房间] "+t[role]}))
    return [e[2] for e in sorted(entries,key=lambda e:e[:2])[-24:]]

async def conversation(context):
    manager=context.conversation_manager
    cid=await manager.get_curr_conversation_id(OWNER_ORIGIN)
    conv=await manager.get_conversation(OWNER_ORIGIN,cid) if cid else None
    if not cid or conv is None:
        raise LookupError(f"请先和{IDS.bot_name}在 QQ 私聊一句，建立当前会话。")
    return cid,conv

def memory_snapshot(memory):
    # The existing injection hook also schedules pin reminders. Read its normalized rows
    # directly so visiting the room never consumes reminders or increments recall counts.
    limits=sys.modules[type(memory).__module__]
    items=[v for v in memory._load() if not v.get("superseded_by")]
    selected=([v for v in items if v["pin"]][-limits.PIN_MAX:]
              +[v for v in items if not v["pin"]][-limits.RECENT:])
    return "\n".join([*(f"- [{v['ts']}] {v['text']}" for v in selected),
                      memory._handnote_text(),memory._history_text()]).strip()

def memory_parts(memory):
    build_sec=getattr(memory,"memory_sections",None)
    if callable(build_sec):
        try:
            res=build_sec(include_candidates=False)
            if isinstance(res,dict):
                return {"front_pins":str(res.get("front_pins") or "").strip(),
                        "dynamic_pins":str(res.get("dynamic_pins") or "").strip(),
                        "tail":str(res.get("tail") or "").strip()}
        except Exception:
            pass
    return {"front_pins":"","dynamic_pins":"","tail":memory_snapshot(memory)}

async def respond(context,conv,turns,message,activity_name):
    memory=plugin(context,"memory")
    provider=await context.get_using_provider_async(OWNER_ORIGIN)
    _,persona,_,_=await context.persona_manager.resolve_selected_persona(
        umo=OWNER_ORIGIN,conversation_persona_id=conv.persona_id,platform_name="aiocqhttp",
        provider_settings=context.get_config(OWNER_ORIGIN).get("provider_settings",{}))
    if not memory or not persona or not provider:
        raise LookupError("当前 QQ 人设、聊天模型或记忆服务尚未就绪。")
    descriptions={"watching":"B站播放器已确认实播","opening":"正在打开播放器","browsing":"正在浏览B站",
                  "working":"正在工作区做东西","letter":"正在写信","idle":"在屋里自由活动"}
    mem=memory_parts(memory)
    room_intro=("你和同一个主人正在海底观景屋私聊。近期QQ和房间对话带有来源标记。"
                "旧对话只用于接话。本入口只聊天。当前活动："+descriptions.get(activity_name,"在屋里自由活动")+"。")
    prompt="\n\n".join(part for part in (
        mem["front_pins"],persona["prompt"],mem["dynamic_pins"],room_intro,mem["tail"]) if part)
    reply=await provider.text_chat(prompt=message,contexts=contexts(history(conv),turns),
                                   system_prompt=with_clock_prompt(prompt),func_tool=None,request_max_retries=1)
    text=(getattr(reply,"completion_text","") or "").strip()
    if getattr(reply,"role","assistant")!="assistant" or not text:
        raise RuntimeError("模型没有返回可展示的文字。")
    return text[:4000]

