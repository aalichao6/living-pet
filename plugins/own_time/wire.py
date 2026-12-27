"""Per-attempt transient wire view and echo scrubber for today's autonomous timeline in QQ chat."""

from __future__ import annotations

from contextvars import ContextVar
import inspect
import logging
import re
from typing import Any
import uuid

_timeline_wire_call = ContextVar("own_timeline_ephemeral_http_request", default=False)

SYNTHETIC_USER_PREFIXES = (
    "[SYSTEM NOTICE: Agent step budget exhausted]",
    "You have decided to call tool(s):",
    "Stop output.",
)


class TimelineTransportLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not _timeline_wire_call.get()


def opening(nonce: str) -> str:
    return f"<<<own_timeline:{nonce}>>>"


def closing(nonce: str) -> str:
    return f"<<<end own_timeline:{nonce}>>>"


def build_block(today_text: str, nonce: str) -> str:
    return f"{opening(nonce)}\n{today_text}\n{closing(nonce)}"


def strip_timeline_owned(text: str, nonce: str) -> str:
    """Remove echoed own_timeline blocks, tags, or bare nonces while keeping genuine reply text."""
    if not text or not nonce or nonce not in text:
        return text
    head = opening(nonce)
    tail = closing(nonce)
    head_esc = re.escape(head)
    tail_esc = re.escape(tail)
    out = re.sub(f"{head_esc}.*?{tail_esc}", "", text, flags=re.DOTALL)
    out = re.sub(f"{head_esc}.*$", "", out, flags=re.DOTALL)
    out = out.replace(tail, "").replace(head, "").replace(nonce, "")
    return out


class TimelineChannel:
    """Streaming state machine scrubbing owned timeline blocks/tags/nonce across arbitrary chunk splits."""

    def __init__(self, nonce: str):
        self.head = opening(nonce)
        self.tail = closing(nonce)
        self.nonce = nonce
        self.tokens = tuple(t for t in (self.head, self.tail, self.nonce) if t)
        self.pending = ""
        self.hidden = False

    def feed(self, value: str) -> str:
        data = self.pending + value
        self.pending = ""
        out: list[str] = []
        while data:
            if self.hidden:
                n = data.find(self.tail)
                if n < 0:
                    keep = max(0, len(self.tail) - 1)
                    self.pending = data[-keep:] if keep else ""
                    return "".join(out)
                data = data[n + len(self.tail):]
                self.hidden = False
                continue

            hits = [(data.find(t), t) for t in self.tokens if t in data]
            partial = min(
                (
                    len(data) - n
                    for token in self.tokens
                    for n in range(1, min(len(token) - 1, len(data)) + 1)
                    if data.endswith(token[:n])
                ),
                default=len(data),
            )
            if hits and min(pos for pos, _ in hits) < partial:
                at, matched = min(hits, key=lambda x: (x[0], -len(x[1])))
                out.append(data[:at])
                self.hidden = matched == self.head
                data = data[at + len(matched):]
                continue
            self.pending = data[partial:]
            out.append(data[:partial])
            break
        return "".join(out)

    def finish(self) -> str:
        if self.hidden:
            self.pending = ""
            self.hidden = False
            return ""
        rest = strip_timeline_owned(self.pending, self.nonce)
        self.pending = ""
        return rest


def _extract_msg_text(msg: dict[str, Any]) -> tuple[str, bool, bool]:
    """Return (concatenated_user_text, has_text_part, has_image_part)."""
    content = msg.get("content")
    if isinstance(content, str):
        return content, bool(content.strip()), False
    if isinstance(content, list):
        texts: list[str] = []
        has_user_text = False
        has_img = False
        for part in content:
            if not isinstance(part, dict):
                continue
            ptype = part.get("type")
            if ptype == "text":
                t = str(part.get("text") or "")
                texts.append(t)
                stripped = t.strip()
                if stripped and not (stripped.startswith("<system_reminder>") and stripped.endswith("</system_reminder>")):
                    has_user_text = True
            elif ptype == "image_url":
                has_img = True
        return "\n".join(texts), has_user_text, has_img
    return "", False, False


def is_synthetic_user_message(
    messages: list[Any],
    idx: int,
    *,
    has_inbound_image: bool = False,
) -> bool:
    """Detect synthetic role='user' messages injected by ToolLoopAgentRunner."""
    msg = messages[idx]
    if not isinstance(msg, dict) or msg.get("role") != "user":
        return True

    if idx > 0 and isinstance(messages[idx - 1], dict):
        prev = messages[idx - 1]
        prev_role = prev.get("role")
        if prev_role == "tool":
            return True
        if prev_role == "assistant" and prev.get("tool_calls"):
            return True

    full_text, has_user_text, has_img = _extract_msg_text(msg)
    stripped = full_text.strip()

    for prefix in SYNTHETIC_USER_PREFIXES:
        if stripped.startswith(prefix):
            return True

    if has_img and not has_user_text and not has_inbound_image:
        return True

    return False


def matches_inbound_anchor(
    msg: dict[str, Any],
    *,
    prompt_anchor: str,
    has_inbound_image: bool,
) -> bool:
    full_text, _, has_img = _extract_msg_text(msg)
    if prompt_anchor:
        return prompt_anchor in full_text
    if has_inbound_image:
        return has_img
    return False


class TimelineTransientView:
    """Chained transient wire view: projects today's autonomous timeline onto inbound user copy."""

    def __init__(
        self,
        *,
        today_text: str,
        expected_idx: int,
        prompt_anchor: str,
        has_inbound_image: bool,
        inner_view: Any = None,
    ):
        self.today_text = (today_text or "").strip()
        self.expected_idx = expected_idx
        self.prompt_anchor = prompt_anchor
        self.has_inbound_image = has_inbound_image
        self.inner_view = inner_view

    def locate_inbound_user(self, messages: list[Any]) -> int | None:
        if (
            0 <= self.expected_idx < len(messages)
            and isinstance(messages[self.expected_idx], dict)
            and messages[self.expected_idx].get("role") == "user"
            and not is_synthetic_user_message(
                messages, self.expected_idx, has_inbound_image=self.has_inbound_image
            )
            and matches_inbound_anchor(
                messages[self.expected_idx],
                prompt_anchor=self.prompt_anchor,
                has_inbound_image=self.has_inbound_image,
            )
        ):
            return self.expected_idx

        for idx in range(len(messages) - 1, -1, -1):
            msg = messages[idx]
            if not isinstance(msg, dict) or msg.get("role") != "user":
                continue
            if is_synthetic_user_message(messages, idx, has_inbound_image=self.has_inbound_image):
                continue
            if matches_inbound_anchor(
                msg,
                prompt_anchor=self.prompt_anchor,
                has_inbound_image=self.has_inbound_image,
            ):
                return idx
        return None

    def project(self, payload: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
        from astrbot.core.agent.message import TextPart

        if not self.today_text:
            return payload, None
        messages = payload.get("messages") or []
        if not isinstance(messages, list) or not messages:
            return payload, None

        idx = self.locate_inbound_user(messages)
        if idx is None:
            return payload, None

        nonce = uuid.uuid4().hex
        block_text = build_block(self.today_text, nonce)
        part = TextPart(text=block_text).mark_as_temp().model_dump()

        old_content = messages[idx].get("content")
        if isinstance(old_content, str):
            parts = [{"type": "text", "text": old_content}]
        elif isinstance(old_content, list):
            parts = list(old_content)
        else:
            return payload, None

        parts.append(part)
        copied_messages = list(messages)
        copied_messages[idx] = {**messages[idx], "content": parts}
        return {**payload, "messages": copied_messages}, nonce

    async def create(self, send: Any, payload: dict[str, Any], **options: Any) -> Any:
        try:
            packet, nonce = self.project(payload)
        except Exception:
            packet, nonce = payload, None

        tok = _timeline_wire_call.set(bool(nonce))
        try:
            if self.inner_view is not None:
                response = await self.inner_view.create(send, packet, **options)
            else:
                response = await send(**packet, **options)
        except Exception as exc:
            if nonce and nonce in str(exc):
                raise RuntimeError("provider rejected transient timeline context") from None
            raise
        finally:
            _timeline_wire_call.reset(tok)

        if not nonce:
            return response
        if options.get("stream"):
            return self._stream(response, nonce)
        return self._clean(response, nonce)

    @staticmethod
    def _clean(model: Any, nonce: str) -> Any:
        if not hasattr(model, "choices") or nonce not in str(model.choices):
            return model

        def scrub(value: Any) -> Any:
            if isinstance(value, str):
                return strip_timeline_owned(value, nonce)
            if isinstance(value, dict):
                return {k: scrub(v) for k, v in value.items()}
            if isinstance(value, list):
                return [scrub(v) for v in value]
            return value

        return type(model).model_validate(scrub(model.model_dump(exclude_unset=True)))

    @staticmethod
    async def _stream(stream: Any, nonce: str):
        channels: dict[tuple[Any, Any], TimelineChannel] = {}
        try:
            async for chunk in stream:
                for choice in getattr(chunk, "choices", None) or ():
                    delta = getattr(choice, "delta", None)
                    if delta is None:
                        continue

                    def filter_field(obj: Any, attr: str, ch_key: Any) -> None:
                        val = getattr(obj, attr, None)
                        if not isinstance(val, str):
                            return
                        ch = channels.setdefault(
                            (choice.index, ch_key),
                            TimelineChannel(nonce),
                        )
                        setattr(obj, attr, ch.feed(val))

                    for field_name in ("content", "reasoning_content", "reasoning", "refusal"):
                        filter_field(delta, field_name, field_name)

                    for idx, tc in enumerate(getattr(delta, "tool_calls", None) or ()):
                        fn = getattr(tc, "function", None)
                        if fn is not None:
                            tc_idx = tc.index if getattr(tc, "index", None) is not None else idx
                            filter_field(fn, "arguments", ("tool", tc_idx))

                    if getattr(choice, "finish_reason", None):
                        for field_name in ("content", "reasoning_content", "reasoning", "refusal"):
                            ch = channels.pop((choice.index, field_name), None)
                            if ch is not None:
                                rest = ch.finish()
                                if rest:
                                    setattr(delta, field_name, (getattr(delta, field_name, None) or "") + rest)
                        tool_keys = [
                            k for k in list(channels.keys())
                            if k[0] == choice.index and isinstance(k[1], tuple) and k[1][0] == "tool"
                        ]
                        for k in tool_keys:
                            ch = channels.pop(k)
                            rest = ch.finish()
                            if not rest:
                                continue
                            t_idx = k[1][1]
                            existing = None
                            for tc in getattr(delta, "tool_calls", None) or ():
                                if getattr(tc, "index", None) == t_idx and getattr(tc, "function", None) is not None:
                                    existing = tc
                                    break
                            if existing is not None:
                                existing.function.arguments = (existing.function.arguments or "") + rest
                            else:
                                try:
                                    from openai.types.chat.chat_completion_chunk import (
                                        ChoiceDeltaToolCall,
                                        ChoiceDeltaToolCallFunction,
                                    )
                                    extra_tc = ChoiceDeltaToolCall(
                                        index=t_idx,
                                        type="function",
                                        function=ChoiceDeltaToolCallFunction(arguments=rest),
                                    )
                                    if delta.tool_calls is None:
                                        delta.tool_calls = [extra_tc]
                                    else:
                                        delta.tool_calls.append(extra_tc)
                                except Exception:
                                    pass
                yield chunk
        finally:
            close_fn = getattr(stream, "aclose", None) or getattr(stream, "close", None)
            if callable(close_fn):
                res = close_fn()
                if inspect.isawaitable(res):
                    await res


# Reorder only the owner QQ send copy, after the normal collectors have finished.
# A pasted tag, including one sent as the whole message, is still the owner's text.
_TAG = re.compile(r"^<<<(own_timeline|day_memory|emoji_hint):(?:\d{4}-\d{2}-\d{2}:)?([0-9a-f]{32})>>>\n")
_ORDER = {"own_timeline":0, "day_memory":1, "emoji_hint":2}


def _texts(rows):
    for row in rows:
        if not isinstance(row,dict) or row.get("role") != "user":
            continue
        parts = row.get("content")
        if isinstance(parts,str):
            yield parts
        elif isinstance(parts,list):
            for part in parts:
                if isinstance(part,dict) and part.get("type") == "text":
                    yield str(part.get("text") or "")


class OwnerOrder:
    """Final provider projection. All previous guards, filtering and echo scrubbing stay in force."""
    def __init__(self, previous, prompt, media, notes, current):
        self.previous, self.prompt, self.media = previous, prompt, media
        self.notes, self.current = notes, current

    def _target(self, rows):
        if not self.current():
            return None
        for i in range(len(rows)-1,-1,-1):
            if is_synthetic_user_message(rows, i, has_inbound_image=bool(self.media)):
                continue
            parts = rows[i].get("content")
            if isinstance(parts,str):
                return i if self.prompt and parts.strip()==self.prompt else None
            if not isinstance(parts,list) or not parts:
                return None
            text = str(parts[0].get("text") or "").strip()
            if self.prompt:
                return i if self.prompt == text else None
            if self.media and any(p.get("type") in self.media for p in parts):
                return i
            return None
        return None

    def arrange(self, original, packet):
        # Do not rely on an offset in history. Compression and legacy filtering can remove pairs.
        old = original.get("messages", [])
        new = packet.get("messages", [])
        if not isinstance(old,list) or not isinstance(new,list):
            return packet
        present = {t for t in _texts(old) if t.startswith("<<<")}
        background = []
        result = list(new)
        for i,row in enumerate(new):
            if not isinstance(row,dict) or row.get("role")!="user":
                continue
            parts = row.get("content")
            if not isinstance(parts,list):
                continue
            end = len(parts)
            while end:
                item = parts[end-1]
                text = item.get("text","") if isinstance(item,dict) and item.get("type")=="text" else ""
                hit = _TAG.match(text)
                if not hit or text in present or not text.endswith(f"<<<end {hit[1]}:{hit[2]}>>>"):
                    break
                background.append((_ORDER[hit[1]],item))
                end -= 1
            if end < len(parts):
                rest = parts[:end]
                # A previously plain-text continuation is still a string after moving its hint.
                pos = i+len(old)-len(new)
                if 0<=pos<len(old) and isinstance(old[pos],dict) and isinstance(old[pos].get("content"),str):
                    if rest == [{"type":"text","text":old[pos]["content"]}]:
                        rest = old[pos]["content"]
                result[i] = {**row, "content":rest}
        idx = self._target(result)
        if idx is None:
            # No trusted current message. Never attach private context to a continuation or a tool image.
            return {**packet, "messages":result}
        row = result[idx]
        parts = row["content"]
        if isinstance(parts,str):
            parts = [{"type":"text","text":parts}]
        # Only literal server-provided temporary notes can move ahead of the actual utterance.
        # Preserve relative order of the original prompt, each image, audio and all following tool events.
        first, other = [], []
        for j,part in enumerate(parts):
            if j and part.get("type")=="text" and part.get("text") in self.notes:
                first.append(part)
            else:
                other.append(part)
        if first or background:
            lead = [v for _,v in sorted(background, key=lambda pair:pair[0])]
            result[idx] = {**row, "content":[*lead,*first,*other]}
        return {**packet,"messages":result}

    async def create(self, send, payload, **options):
        async def dispatch(**packet):
            try:
                ready = self.arrange(payload, packet)
            except Exception:
                # A malformed optional note cannot break chat or cause a retry.
                ready = {**packet,"messages":payload.get("messages",[])}
            return await send(**ready)
        if self.previous is None:
            return await dispatch(**payload, **options)
        return await self.previous.create(dispatch,payload,**options)
