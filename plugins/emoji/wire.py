"""Per-attempt transient wire view and echo scrubber for QQ Face & text emojis."""

from __future__ import annotations

from contextvars import ContextVar
import inspect
import logging
import re
from typing import Any
import uuid

_emoji_wire_call = ContextVar("emoji_ephemeral_http_request", default=False)

SYNTHETIC_USER_PREFIXES = (
    "[SYSTEM NOTICE: Agent step budget exhausted]",
    "You have decided to call tool(s):",
    "Stop output.",
)


class EmojiTransportLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not _emoji_wire_call.get()


def opening(nonce: str) -> str:
    return f"<<<emoji_hint:{nonce}>>>"


def closing(nonce: str) -> str:
    return f"<<<end emoji_hint:{nonce}>>>"


def build_note_line(notes: list[str] | tuple[str, ...]) -> str:
    return f"[本条消息附带表情：{'、'.join(notes)}；代表语气，顺着接话即可，不要复述标记]"


def build_block(notes: list[str] | tuple[str, ...], nonce: str) -> tuple[str, str]:
    note_line = build_note_line(notes)
    return f"{opening(nonce)}\n{note_line}\n{closing(nonce)}", note_line


def strip_emoji_owned(text: str, nonce: str, note_line: str = "") -> str:
    """Remove echoed emoji_hint blocks, tags, bare nonces, or verbatim note_line while keeping genuine reply text."""
    if not text:
        return text
    has_nonce = bool(nonce and nonce in text)
    has_note = bool(note_line and note_line in text)
    if not has_nonce and not has_note:
        return text

    out = text
    if has_nonce:
        head_esc = re.escape(opening(nonce))
        tail_esc = re.escape(closing(nonce))
        # Strip closed blocks first, then any unclosed trailing block
        out = re.sub(f"{head_esc}.*?{tail_esc}", "", out, flags=re.DOTALL)
        out = re.sub(f"{head_esc}.*$", "", out, flags=re.DOTALL)
        out = out.replace(closing(nonce), "").replace(opening(nonce), "")
    if note_line and note_line in out:
        out = out.replace(note_line, "")
    if nonce and nonce in out:
        out = out.replace(nonce, "")
    return out


class EmojiChannel:
    """Streaming state machine scrubbing owned emoji blocks/tags/note_line across arbitrary chunk splits."""

    def __init__(self, nonce: str, note_line: str = ""):
        self.head = opening(nonce)
        self.tail = closing(nonce)
        self.nonce = nonce
        self.note_line = note_line
        self.tokens = tuple(t for t in (self.head, self.tail, self.note_line, self.nonce) if t)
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
                # Only opening tag enters span-hiding mode; standalone tail/note_line/nonce is excised directly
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
        rest = strip_emoji_owned(self.pending, self.nonce, self.note_line)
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
    """Detect synthetic role='user' messages injected by ToolLoopAgentRunner (L1148, L1180, L1473)."""
    msg = messages[idx]
    if not isinstance(msg, dict) or msg.get("role") != "user":
        return True

    # 1. Preceded by tool output or an assistant tool-call turn -> mid-loop synthetic user message
    if idx > 0 and isinstance(messages[idx - 1], dict):
        prev = messages[idx - 1]
        prev_role = prev.get("role")
        if prev_role == "tool":
            return True
        if prev_role == "assistant" and prev.get("tool_calls"):
            return True

    full_text, has_user_text, has_img = _extract_msg_text(msg)
    stripped = full_text.strip()

    # 2. Matches AstrBot synthetic prompt templates (skills_like requery, max_steps, interruption)
    for prefix in SYNTHETIC_USER_PREFIXES:
        if stripped.startswith(prefix):
            return True

    # 3. Image-only user message when inbound event carried no image (L1148 cached tool image)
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


class EmojiTransientView:
    """Outer transient wire view: projects emoji hint onto original inbound user copy and scrubs echoes."""

    def __init__(
        self,
        *,
        notes: list[str] | tuple[str, ...],
        expected_idx: int,
        prompt_anchor: str,
        has_inbound_image: bool,
        inner_view: Any = None,
    ):
        self.notes = tuple(notes)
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

    def project(self, payload: dict[str, Any]) -> tuple[dict[str, Any], tuple[str, str] | None]:
        from astrbot.core.agent.message import TextPart

        if not self.notes:
            return payload, None
        messages = payload.get("messages") or []
        if not isinstance(messages, list) or not messages:
            return payload, None

        idx = self.locate_inbound_user(messages)
        if idx is None:
            return payload, None

        nonce = uuid.uuid4().hex
        block_text, note_line = build_block(self.notes, nonce)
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
        return {**payload, "messages": copied_messages}, (nonce, note_line)

    async def create(self, send: Any, payload: dict[str, Any], **options: Any) -> Any:
        try:
            packet, owned = self.project(payload)
        except Exception:
            packet, owned = payload, None

        tok = _emoji_wire_call.set(bool(owned))
        try:
            if self.inner_view is not None:
                response = await self.inner_view.create(send, packet, **options)
            else:
                response = await send(**packet, **options)
        except Exception as exc:
            if owned and owned[0] in str(exc):
                raise RuntimeError("provider rejected transient emoji context") from None
            raise
        finally:
            _emoji_wire_call.reset(tok)

        if not owned:
            return response
        nonce, note_line = owned
        if options.get("stream"):
            return self._stream(response, nonce, note_line)
        return self._clean(response, nonce, note_line)

    @staticmethod
    def _clean(model: Any, nonce: str, note_line: str) -> Any:
        if not hasattr(model, "choices"):
            return model
        raw_repr = str(model.choices)
        if nonce not in raw_repr and (not note_line or note_line not in raw_repr):
            return model

        def scrub(value: Any) -> Any:
            if isinstance(value, str):
                return strip_emoji_owned(value, nonce, note_line)
            if isinstance(value, dict):
                return {k: scrub(v) for k, v in value.items()}
            if isinstance(value, list):
                return [scrub(v) for v in value]
            return value

        return type(model).model_validate(scrub(model.model_dump(exclude_unset=True)))

    @staticmethod
    async def _stream(stream: Any, nonce: str, note_line: str):
        channels: dict[tuple[Any, Any], EmojiChannel] = {}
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
                            EmojiChannel(nonce, note_line),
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
                        # Flush any pending partial bytes on tool_calls arguments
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
