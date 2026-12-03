"""Shared per-message controls and receipts; nothing is persisted here."""
import asyncio
from collections.abc import Mapping

from astrbot.api.message_components import Plain, Record
from astrbot.core.utils.active_event_registry import active_event_registry

VOICE_PENDING = "jingjing_voice_pending"
VOICE_ARRIVAL = "jingjing_voice_arrival"
CONTROL = "jingjing_control"
REPLIED = "jingjing_bridge_reply"
REPLY_TRACKED = "jingjing_reply_tracked"
START_AFTER_REPLY = "jingjing_start_after_reply"

COMMANDS = {
    "停止逛b站": "bili_stop", "/bili_stop": "bili_stop",
    "b站状态": "bili_status", "/bili_status": "bili_status",
    "开启陪看": "listen_start", "/listen_start": "listen_start",
    "停止陪看": "listen_stop", "/listen_stop": "listen_stop",
    "陪看状态": "listen_status", "/listen_status": "listen_status",
    "/stop": "chat_stop",
}


def command_of(text):
    return COMMANDS.get(str(text or "").strip().rstrip("。！？.!?").strip().casefold())


def extra(event, key, default=None):
    get = getattr(event, "get_extra", None)
    return get(key, default) if callable(get) else default


def has_voice(event):
    get = getattr(event, "get_messages", None)
    return callable(get) and any(isinstance(part, Record) for part in get())


def is_chat_message(event):
    # OneBot converts private notices to the same AstrBot event type as chat.
    raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
    return not isinstance(raw, Mapping) or raw.get("post_type") in (None, "message")


def command_event(event):
    return extra(event, CONTROL) or (None if has_voice(event) else command_of(event.message_str))


def live_events(origin):
    # The pipeline retains the event until all response sends have finished.
    return tuple(active_event_registry._events.get(origin, ()))


async def wait_for_voice(origin):
    while any(extra(e, VOICE_PENDING, False) for e in live_events(origin)):
        await asyncio.sleep(.025)


def bridge_accepted(result):
    # aiocqhttp raises on rejected actions and returns only the data field;
    # a successful response can have null data.
    return result is not False and (not isinstance(result, dict) or (
        result.get("status") not in ("failed", "error") and result.get("retcode", 0) in (0, "0", None)
    ))


def qzone_post_receipt(result):
    """OneBot may strip a successful envelope and return null data."""
    if isinstance(result, dict) and result.get("status") in ("async", "pending"):
        return "unknown"
    if not bridge_accepted(result):
        return "rejected"
    if isinstance(result, dict):
        status = result.get("status")
        if status is not None and status not in ("ok", "success"):
            return "unknown"
        return "accepted"
    return "accepted" if result is None or result is True else "unknown"


def mark_reply(event, result):
    if not bridge_accepted(result):
        raise RuntimeError("bridge_rejected")
    setter = getattr(event, "set_extra", None)
    if callable(setter):
        setter(REPLIED, True)


def reply_confirmed(event):
    return bool(extra(event, REPLIED) and not extra(event, "own_time_send_failed"))


def track_replies(event):
    """Count real, nonempty QQ sends, including chunks from native streaming."""
    if extra(event, REPLY_TRACKED):
        return None
    send = event.send
    event.set_extra(REPLY_TRACKED, True)

    async def track_send(message):
        try:
            result = await send(message)
            if not bridge_accepted(result):
                event.set_extra("own_time_send_failed", True)
            else:
                chain = getattr(message, "chain", None) or ()
                has_payload = (bool(message.strip()) if isinstance(message, str) else
                               any(not isinstance(part, Plain) or part.text.strip() for part in chain))
                if has_payload:
                    mark_reply(event, result)
            return result
        except BaseException:
            event.set_extra("own_time_send_failed", True)
            raise

    def restore():
        if event.send is track_send:
            event.send = send

    event.send = track_send
    return restore


def notify_control(context, event, command):
    event.set_extra(CONTROL, command)
    get = getattr(context, "get_registered_star", None)
    meta = get("own_time") if callable(get) else None
    handler = getattr(getattr(meta, "star_cls", None), "interrupt_control", None)
    if getattr(meta, "activated", False) and callable(handler):
        handler(event, command)
