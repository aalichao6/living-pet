"""First release: genuine QQ private events and the autonomous/Bilibili receipt feeds."""
import asyncio
from collections.abc import Mapping
import logging
from pathlib import Path
import time

from astrbot.api import star
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import Plain
from astrbot.api.provider import ProviderRequest
from astrbot.core.utils.astrbot_path import get_astrbot_data_path
from data.plugins import _jingjing_short as bus
from data.plugins._jingjing_access import OWNER as OWNER_ID, qq_private
from data.plugins.own_time.actions import TOOLS
from .capture import Capture
from .ledger import Ledger, OWNER
from .wire import TransportLogFilter

logger=logging.getLogger(__name__)


_missing_notes={}


def note_missing(event,uid,missing):
    """认人失败时留一行痕迹：只在疑似主人私聊时记，同一组缺失十分钟最多一条。"""
    if uid!=OWNER_ID and uid!="?": return
    key=",".join(missing)
    now=time.monotonic()
    if now-_missing_notes.get(key,0.0)<600.0: return
    _missing_notes[key]=now
    try: origin=getattr(event,"unified_msg_origin","?")
    except Exception: origin="?"
    logger.warning("短记认人失败｜疑似主人私聊但缺条件：%s｜uid=%s｜origin=%s",key,uid,origin)


def identity(event):
    try:
        r=event.message_obj.raw_message
        uid=str(event.get_sender_id())
        missing=[]
        if not uid.isdecimal(): missing.append("uid_not_decimal")
        if not isinstance(r,Mapping):
            missing.append("raw_not_mapping")
        else:
            pt=r.get("post_type")
            # notice/request/meta_event 是非消息事件，本来就不归这里管，静默跳过。
            if pt in ("notice","request","meta_event"): return None
            if pt!="message": missing.append("post_type="+repr(pt))
            if r.get("message_type")!="private": missing.append("message_type="+repr(r.get("message_type")))
            if str(r.get("user_id"))!=uid: missing.append("user_id_mismatch")
            if not str(r.get("message_id","")).lstrip("-").isdecimal(): missing.append("message_id_not_numeric")
            if not r.get("time"): missing.append("no_time")
        if not qq_private(event,(uid,)): missing.append("qq_private_false")
        if missing:
            note_missing(event,uid,missing)
            return None
        return uid,str(r["message_id"]),r["time"]
    except (AttributeError,ValueError,TypeError,KeyError) as exc:
        note_missing(event,"?",["exception:"+type(exc).__name__])
        return None


def content(parts):
    parts=parts or ()
    text=" ".join(p.text for p in parts if isinstance(p,Plain) and p.text.strip())
    labels={"Image":"图片","Record":"语音","Video":"视频","File":"文件","Face":"表情","Reply":"转发"}
    kind=next((labels[type(p).__name__] for p in parts if type(p).__name__ in labels),"")
    return text,kind


class Main(star.Star):
    def __init__(self,context):
        super().__init__(context)
        self.store=self.capture=self.task=None
        self.filters=[]
        self._daily_release=self._summary_release=None

    async def initialize(self):
        if self.task is not None and not self.task.done():
            return
        try:
            from .cron_guard import install
            if self._daily_release is None:
                self._daily_release = install(self.context, lambda: self.store)
            from .legacy import protect_summary
            if self._summary_release is None:
                self._summary_release = protect_summary()
            logging.getLogger("astrbot").info("YUE_DAILY isolated jobs + summary filter attached")
        except Exception as exc:
            logging.getLogger("astrbot").error("YUE_DAILY install failed [%s]",type(exc).__name__)
        try:
            self.store=Ledger(Path(get_astrbot_data_path())/"day_memory")
            self.capture=Capture(self.store,OWNER_ID,{k:v.label for k,v in TOOLS.items()})
            self.changed=asyncio.Event()
            self.store.wake=self.changed.set
            filt=TransportLogFilter()
            for name in ("openai._base_client","openai._response","httpx","httpcore.http11","httpcore.connection"):
                log=logging.getLogger(name)
                log.addFilter(filt)
                self.filters.append((log,filt))
            bus.attach(self.capture)
            self.task=asyncio.create_task(self.cleanup(),name="day-memory-expiry")
        except Exception as exc:
            logger.warning("短记未启用 [%s]",type(exc).__name__)

    async def cleanup(self):
        while True:
            self.changed.clear()
            try:
                await asyncio.wait_for(self.changed.wait(),self.store.wait_seconds())
            except asyncio.TimeoutError:
                try: self.store.clean()
                except OSError as exc:
                    logger.warning("短记清理稍后重试 [%s]",type(exc).__name__)
                    await asyncio.sleep(5)

    @filter.event_message_type(filter.EventMessageType.PRIVATE_MESSAGE, priority=250)
    async def received(self,event: AstrMessageEvent):
        ident=identity(event)
        if not ident or not self.capture: return
        text,media=content(event.get_messages())
        # Accepted ASR arrives after listen's priority-100 handler. Failed audio still has an event.
        if media=="语音":
            bus.emit("qq",*ident,"in","",media,"audio")
        else:
            event.set_extra("short_event_id",bus.emit("qq",*ident,"in",text,media) or "")
        sequence=0
        def sent(components,response,confirmed):
            nonlocal sequence
            sequence+=1
            data=response.get("data",response) if isinstance(response,dict) else {}
            receipt=str(data.get("message_id") or sequence) if isinstance(data,dict) else str(sequence)
            if identity(event)!=ident: return
            text,media=content(components)
            if confirmed:
                bus.emit("qq",ident[0],ident[1],self.store.clock(),"out",text,media,receipt)
            else:
                bus.emit("qq_unknown",ident[0],ident[1],self.store.clock(),receipt)
        event._private_send_observer=sent

    @filter.event_message_type(filter.EventMessageType.PRIVATE_MESSAGE, priority=99)
    async def voice(self,event: AstrMessageEvent):
        ident=identity(event)
        transcript=event.get_extra("listen_transcript")
        if ident and transcript:
            event.set_extra("short_event_id",bus.emit("qq",*ident,"in",transcript,"语音","asr") or "")

    @filter.on_llm_request(priority=-110)
    async def prepare(self,event: AstrMessageEvent,req: ProviderRequest):
        ident=identity(event)
        if not ident or not self.capture: return
        uid=ident[0]
        audience=OWNER if uid==OWNER_ID else "private:qq:"+uid
        def for_provider(provider):
            opts = bus.wire(provider,audience,event.get_extra("listen_transcript") or event.message_str,
                            lambda: identity(event)==ident,event.get_extra("short_event_id") or "")
            view = opts.get("transient_view") if isinstance(opts, dict) else None
            if view is not None and uid == OWNER_ID:
                view.dedup_since_getter = lambda: event.get_extra("own_timeline_since")
            return opts
        req._transient_wire_options=for_provider

    async def terminate(self):
        for key in ("_daily_release","_summary_release"):
            release=getattr(self,key,None)
            if release:
                release()
                setattr(self,key,None)
        if self.capture: bus.detach(self.capture)
        if self.store: self.store.enabled=False
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)
        for log,filt in self.filters: log.removeFilter(filt)
