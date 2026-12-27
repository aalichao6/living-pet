"""A per-transport-attempt view. Neither prompts nor tool-loop message objects are mutated."""
from contextvars import ContextVar
import inspect
import logging
import re
import uuid

from .ledger import day
from .render import block
from .legacy import without_legacy

_private_call = ContextVar("ephemeral_http_request", default=False)


class TransportLogFilter(logging.Filter):
    def filter(self, record):
        return not _private_call.get()


def opening(date, nonce):
    return f"<<<day_memory:{date}:{nonce}>>>"


def closing(nonce):
    return f"<<<end day_memory:{nonce}>>>"


def strip_owned(text, nonce):
    """A malformed plugin-owned copy must fall back to the clean source."""
    if nonce not in text:
        return text
    start = re.compile(r"<<<day_memory:\d{4}-\d{2}-\d{2}:"+re.escape(nonce)+r">>>")
    stop = closing(nonce)
    while nonce in text:
        a = start.search(text)
        b = text.find(stop, a.end() if a else 0)
        if not a or b < 0 or nonce in text[:a.start()] or start.search(text,a.end(),b):
            return None
        text = text[:a.start()] + text[b+len(stop):]
    return text


class Channel:
    """Pass normal text immediately; keep a possible split owned delimiter until identified."""
    def __init__(self, head, tail, nonce):
        self.head, self.tail, self.nonce = head,tail,nonce
        self.pending=""
        self.hidden=False

    def feed(self, value):
        data=self.pending+value
        self.pending=""
        out=[]
        while data:
            if self.hidden:
                n=data.find(self.tail)
                if n<0:
                    self.pending=data[-(len(self.tail)-1):]
                    return "".join(out)
                data=data[n+len(self.tail):]
                self.hidden=False
                continue
            tokens=(self.head,self.tail,self.nonce)
            hits=[(data.find(t),t) for t in tokens if t in data]
            partial = min((len(data)-n for token in tokens
                           for n in range(1,min(len(token)-1,len(data))+1) if data.endswith(token[:n])),
                          default=len(data))
            if hits and min(pos for pos,_ in hits)<partial:
                at,t=min(hits,key=lambda x:(x[0],-len(x[1])))
                out.append(data[:at])
                self.hidden=t!=self.tail
                data=data[at+len(t):]
                continue
            self.pending=data[partial:]
            out.append(data[:partial])
            break
        return "".join(out)

    def finish(self):
        rest=self.pending if not self.hidden and self.nonce not in self.pending else ""
        self.pending=""
        return rest


class View:
    def __init__(self, ledger, audience, query, guard=None, exclude="", dedup_since_getter=None):
        self.ledger,self.audience,self.query = ledger,audience,query or ""
        self.guard,self.exclude = guard,exclude
        self.dedup_since_getter = dedup_since_getter
        self.private_insert = None

    def focus(self, prompt, before, select, limit):
        """Opt in on a single direct request with contexts=[]. Never persist this context."""
        if self.audience != "owner" or not before or not prompt.endswith(before):
            raise ValueError("private prompt")
        self.private_insert = (prompt, before, select, min(int(limit),1200))

    def _focused(self, payload, rows, now, nonce):
        expected,before,select,limit=self.private_insert
        messages=payload.get("messages",())
        users=[i for i,m in enumerate(messages) if m.get("role")=="user"]
        if len(users)!=1: return payload,None
        i=users[0]
        content=messages[i].get("content")
        parts=[{"type":"text","text":content}] if isinstance(content,str) else list(content or [])
        targets=[j for j,p in enumerate(parts) if p.get("type")=="text" and p.get("text")==expected]
        if len(targets)!=1: return payload,None
        top, bottom=opening(day(now),nonce),closing(nonce)
        available=limit-len(top)-len(bottom)-4
        if available<=0:return payload,None
        body=select(rows,now,available)
        if not body or len(body)>available:return payload,None
        text=top+"\n"+body.replace("<<<","〈〈〈").replace(">>>","〉〉〉")+"\n"+bottom+"\n"
        j=targets[0]
        from astrbot.core.agent.message import TextPart
        inserted=TextPart(text=text).mark_as_temp().model_dump()
        addition=[{**parts[j],"text":expected[:-len(before)]}] if len(expected)>len(before) else []
        parts[j:j+1]=[*addition,inserted,{**parts[j],"text":before}]
        check=self.ledger.clock()
        if (not self.ledger.enabled or self.guard and not self.guard() or check<now or
                any(r["expires"]<=check for r in rows) or day(now)!=day(check)):
            return payload,None
        new=list(messages)
        new[i]={**messages[i],"content":parts}
        return {**payload,"messages":new},(nonce,day(now))

    def project(self, payload):
        from astrbot.core.agent.message import TextPart
        now=self.ledger.clock()
        if not self.ledger.enabled or (self.guard and not self.guard()):
            return payload,None
        history = payload.get("messages")
        clean = without_legacy(history)
        if clean is not history:
            payload = {**payload,"messages":clean}
        nonce=uuid.uuid4().hex
        rows=self.ledger.rows(self.audience,now=now,exclude=self.exclude)
        if self.private_insert is not None:
            return self._focused(payload,rows,now,nonce)
        dedup_since = None
        if callable(self.dedup_since_getter):
            try:
                val = self.dedup_since_getter()
                if isinstance(val, (int, float)):
                    dedup_since = float(val)
            except Exception:
                dedup_since = None
        text=block(rows,self.query,now,nonce,dedup_own_since=dedup_since)
        if not text: return payload,None
        messages=payload.get("messages") or []
        idx=next((i for i in range(len(messages)-1,-1,-1) if messages[i].get("role")=="user"),None)
        if idx is None: return payload,None
        part=TextPart(text=text).mark_as_temp()
        old=messages[idx].get("content")
        if isinstance(old,str): parts=[{"type":"text","text":old}]
        elif isinstance(old,list): parts=list(old)
        else: return payload,None
        parts.append(part.model_dump())
        copy=list(messages)
        copy[idx]={**messages[idx],"content":parts}
        # A scope or event can expire while a large set is being selected.
        check=self.ledger.clock()
        if (not self.ledger.enabled or self.guard and not self.guard()
                or any(r["expires"]<=check for r in rows) or day(now)!=day(check)):
            return payload,None
        return {**payload,"messages":copy},(nonce,day(now))

    async def create(self, send, payload, **options):
        try:
            packet,owned=self.project(payload)
        except Exception:
            packet,owned=payload,None
        token=_private_call.set(bool(owned))
        try:
            response=await send(**packet,**options)
        except Exception as exc:
            if owned and owned[0] in str(exc):
                raise RuntimeError("provider rejected transient context") from None
            raise
        finally:
            _private_call.reset(token)
        if not owned: return response
        if options.get("stream"): return self._stream(response,*owned)
        return self._clean(response,owned[0])

    @staticmethod
    def _clean(model,nonce):
        if not hasattr(model,'choices') or nonce not in str(model.choices): return model
        # Clean only the newly returned provider object, never input or stored user messages.
        def scrub(value):
            if isinstance(value,str): return strip_owned(value,nonce) or ""
            if isinstance(value,dict): return {k:scrub(v) for k,v in value.items()}
            if isinstance(value,list): return [scrub(v) for v in value]
            return value
        return type(model).model_validate(scrub(model.model_dump(exclude_unset=True)))

    async def _stream(self, stream, nonce, date):
        channels={}
        try:
            async for chunk in stream:
                for choice in chunk.choices:
                    delta=choice.delta
                    if delta is None: continue
                    def filter_field(obj,name,key):
                        value=getattr(obj,name,None)
                        if not isinstance(value,str): return
                        channel=channels.setdefault((choice.index,key),Channel(opening(date,nonce),closing(nonce),nonce))
                        setattr(obj,name,channel.feed(value))
                    for key in ("content","reasoning_content","reasoning","refusal"):
                        filter_field(delta,key,key)
                    for i,call in enumerate(delta.tool_calls or ()):
                        if call.function:
                            filter_field(call.function,"arguments",("tool",call.index if call.index is not None else i))
                    if choice.finish_reason:
                        for key in ("content","reasoning_content","reasoning","refusal"):
                            channel=channels.pop((choice.index,key),None)
                            if channel:
                                rest=channel.finish()
                                if rest: setattr(delta,key,(getattr(delta,key,None) or "")+rest)
                yield chunk
        finally:
            close=getattr(stream,"aclose",None) or getattr(stream,"close",None)
            if callable(close):
                res = close()
                if inspect.isawaitable(res):
                    await res
