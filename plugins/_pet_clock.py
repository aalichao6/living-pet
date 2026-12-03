"""Portable real-time clock helper and native QQ clock metadata cleaner."""

from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from astrbot.core.agent.message import Message, TextPart

from ._pet_config import IDS

CLOCK_PREFIX = "[实时时间]"
CLOCK_RULE = (
    "现实中的今天、昨天、明天和星期以本轮的「实时时间」为准。"
    "旧对话、日记、引用和游戏内时间只用于对应的事。"
    "取时失败时就说暂时无法确认日期。"
)
_WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
_NATIVE_START = "<system_reminder>"
_NATIVE_END = "</system_reminder>"
_NATIVE_DATE = re.compile(
    r"Current datetime: \d{4}-\d{2}-\d{2} \d{2}:\d{2} \([^<>\r\n]+\), "
    r"Weekday: (?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
)


def _utc_now():
    return datetime.now(timezone.utc)


def clock_text(clock=None):
    try:
        instant = (clock or _utc_now)()
        if not isinstance(instant, datetime) or instant.utcoffset() is None:
            raise ValueError("clock requires an aware datetime")
        local = instant.astimezone(ZoneInfo(IDS.timezone))
        today = local.date()
        yesterday = today - timedelta(days=1)
        tomorrow = today + timedelta(days=1)
        offset = local.strftime("%z")
        tz_label = f"UTC{offset[:3]}:{offset[3:]}" if len(offset) == 5 else IDS.timezone
    except (OSError, OverflowError, RuntimeError, ValueError, ZoneInfoNotFoundError):
        return f"{CLOCK_PREFIX} 当前日期和时间暂不可用。"

    return (
        f"{CLOCK_PREFIX} 今天 {today.isoformat()}，{_WEEKDAYS[local.weekday()]}，"
        f"现在 {local:%H:%M}（{tz_label}）。"
        f"昨天 {yesterday.isoformat()}，明天 {tomorrow.isoformat()}。"
    )


def with_clock_prompt(system_prompt, *, clock=None):
    base = f"{system_prompt}\n\n" if system_prompt else ""
    return f"{base}{CLOCK_RULE}\n{clock_text(clock)}"


def without_native_clock(parts):
    kept = []
    for part in parts:
        if isinstance(part, TextPart):
            text = part.text
        elif isinstance(part, dict) and part.get("type") == "text":
            text = part.get("text")
        else:
            text = None
        if isinstance(text, str) and text.startswith(_NATIVE_START) and text.endswith(_NATIVE_END):
            body = text[len(_NATIVE_START):-len(_NATIVE_END)]
            metadata, _, date_line = body.rpartition("\n")
            if _NATIVE_DATE.fullmatch(date_line):
                if metadata:
                    text = _NATIVE_START + metadata + _NATIVE_END
                    part = part.model_copy(update={"text": text}) if isinstance(part, TextPart) else {
                        **part, "text": text,
                    }
                else:
                    continue
        kept.append(part)
    return kept


def clean_qq_history(history):
    if not isinstance(history, list):
        return history
    cleaned = []
    for item in history:
        if isinstance(item, Message):
            role, content = item.role, item.content
        elif isinstance(item, dict):
            role, content = item.get("role"), item.get("content")
        else:
            role, content = None, None
        if role == "user" and isinstance(content, list) and len(content) > 1:
            supplemental = without_native_clock(content[1:])
            if supplemental != content[1:]:
                replacement = [content[0], *supplemental]
                if isinstance(item, Message):
                    item = item.model_copy(update={"content": replacement})
                else:
                    item = {**item, "content": replacement}
        cleaned.append(item)
    return cleaned
