"""Portable call-site authorization and session origin checks for living-pet."""

from collections.abc import Mapping
from datetime import date
from pathlib import Path
import re

from astrbot.core.agent.tool import ToolSet
from astrbot.core.cron.events import CronMessageEvent
from astrbot.core.platform.astr_message_event import AstrMessageEvent
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import AiocqhttpMessageEvent

from ._pet_config import IDS, ONEBOT_MIRROR

OWNER = IDS.owner_qq
OWNER_ORIGIN = IDS.owner_origin
PRIVATE_ONLY = "这项资料只在已授权的主人私聊或本机内部任务中使用。"
PRIVATE_TOOLS = frozenset({
    "recall", "recall_history", "search_archive", "read_archive", "list_archive",
    "look_at_my_sea", "read_diary", "write_diary", "sieve_history", "remember",
    "pin_memory", "unpin_memory", "retire_memory", "write_handnote",
})


class AutonomousOwnerEvent:
    """Marker for the coordinator's active internal event."""


class PrivateGameEvent(AstrMessageEvent):
    def __init__(self, *args, access_live):
        super().__init__(*args)
        self.access_live = access_live


def qq_private(event, users):
    if not isinstance(event, AiocqhttpMessageEvent):
        return False
    uid = str(event.get_sender_id())
    raw = event.message_obj.raw_message
    if isinstance(raw, Mapping):
        ONEBOT_MIRROR.record_onebot_raw(raw, default_is_group=False, default_session=uid)
    allowed = {str(u) for u in users if str(u).strip()}
    return (
        bool(uid)
        and uid in allowed
        and event.is_private_chat()
        and event.get_platform_id() == "qq"
        and event.get_platform_name() == "aiocqhttp"
        and event.unified_msg_origin == f"qq:FriendMessage:{uid}"
        and (not isinstance(raw, Mapping) or raw.get("post_type") in (None, "message"))
    )


def owner_cron(event):
    if not OWNER or not isinstance(event, CronMessageEvent) or event.unified_msg_origin != OWNER_ORIGIN:
        return False
    payload = event.get_extra("cron_payload")
    return (
        isinstance(payload, dict)
        and payload.get("session") == OWNER_ORIGIN
        and (
            str(payload.get("sender_id") or "") == OWNER
            or (payload.get("origin") == "api" and getattr(event, "role", "") == "admin")
        )
    )


def owner_game(event):
    return (
        bool(OWNER)
        and isinstance(event, PrivateGameEvent)
        and event.is_private_chat()
        and event.get_platform_id() == "numen"
        and event.get_platform_name() == "minecraft"
        and str(event.get_sender_id()) == OWNER
        and event.access_live()
    )


def owner_action(event, tools):
    if not tools or not isinstance(event, AutonomousOwnerEvent):
        return False
    activity = event.own_time
    return (
        activity.event is event
        and activity.service._activity is activity
        and not activity.service.stopping
        and not activity.service.journal_failed
        and getattr(activity.choice, "tool", "") in tools
    )


def private_access(event, *tools, game=False):
    return (
        (bool(OWNER) and qq_private(event, (OWNER,)))
        or owner_cron(event)
        or owner_action(event, tools)
        or (game and owner_game(event))
    )


def hide_tools(request, names):
    if getattr(request, "func_tool", None):
        request.func_tool = ToolSet(tools=[item for item in request.func_tool.tools if item.name not in names])


def dated_file(directory, day, suffix):
    if not isinstance(day, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
        raise ValueError("日期请用 YYYY-MM-DD")
    date.fromisoformat(day)
    root = Path(directory).resolve()
    root.mkdir(parents=True, exist_ok=True)
    path = root / (day + suffix)
    if path.resolve().parent != root or path.is_symlink():
        raise ValueError("日期对应的文件不可用")
    return path


def addressed_group(event, text, bot_id):
    raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
    if isinstance(raw, Mapping):
        ONEBOT_MIRROR.record_onebot_raw(raw, default_is_group=True, default_session=str(event.get_group_id() or ""))
    if any(name and name in text for name in IDS.wake_names):
        return True
    for segment in event.get_messages():
        kind = type(segment).__name__
        if kind == "At" and str(getattr(segment, "qq", "")) in (bot_id, "all"):
            return True
        if kind == "Reply" and str(getattr(segment, "sender_id", "")) == bot_id:
            return True
    return False
