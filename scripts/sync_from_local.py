#!/usr/bin/env python3
"""Read-only, one-way desanitizing sync tool from local runtime to `living-pet`.

Reads source locations and local ID mappings from gitignored `.local-sync-map.json`,
never touches or modifies any source files, skips all backups/databases/private logs,
and rewrites hardcoded paths/IDs to use `data.plugins._pet_config` (`PATHS`, `IDS`, `BINS`, `SANDBOX`).
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SYNC_MAP_FILE = REPO_ROOT / ".local-sync-map.json"

SKIP_DIR_PREFIXES = ("backup", "_backup", "__pycache__", ".git", "node_modules", "profile", "runtime-verified")
SKIP_FILE_SUFFIXES = (".pyc", ".pyo", ".bak", ".backup", ".log", ".pid", ".db", ".sqlite", ".glb", ".zip")


def should_skip(rel_parts: tuple[str, ...], filename: str) -> bool:
    for part in rel_parts[:-1]:
        low = part.lower()
        if low.startswith(SKIP_DIR_PREFIXES):
            return True
    low_name = filename.lower()
    if ".bak" in low_name or low_name.startswith(SKIP_DIR_PREFIXES):
        return True
    if any(low_name.endswith(sfx) for sfx in SKIP_FILE_SUFFIXES):
        return True
    return False


def sanitize_free_text(text: str, cfg: dict[str, Any]) -> str:
    """Scrub local drive paths, private numeric IDs, and personal labels in comments/docs."""
    ids = cfg["ids"]
    # Replace Windows drive paths in comments/docstrings/markdown (stop at ASCII & CJK delimiters)
    drive_stop = r"[^\s\"'`<>|,)\]，。；：！？（）【】「」『』]+"
    text = re.sub(r"(?i)[a-z]:\\\\+Tools\\\\+AstrBot\\\\+data\\\\+", "./runtime/astrbot/data/", text)
    text = re.sub(r"(?i)[a-z]:\\Tools\\AstrBot\\data\\", "./runtime/astrbot/data/", text)
    text = re.sub(rf"(?i)[a-z]:\\\\+{drive_stop}", "./home/", text)
    text = re.sub(rf"(?i)\b[c-z]:\\{drive_stop}", "./home/", text)

    # Replace specific IDs in prose/comments
    if ids.get("owner_qq"):
        text = text.replace(ids["owner_qq"], "<OWNER_ID>")
    if ids.get("bot_qq"):
        text = text.replace(ids["bot_qq"], "<BOT_ID>")
    if ids.get("buddy_qq"):
        text = text.replace(ids["buddy_qq"], "<BUDDY_BOT_ID>")
    if ids.get("friend_qq"):
        text = text.replace(ids["friend_qq"], "<TRUSTED_USER_ID>")
    for idx, gid in enumerate(ids.get("group_ids") or [], 1):
        text = text.replace(gid, f"<GROUP_ID_{idx}>")
    if ids.get("volc_voice"):
        text = text.replace(ids["volc_voice"], "<CUSTOM_VOICE_ID>")

    for src_str, dst_str in cfg.get("text_replacements", []):
        text = text.replace(src_str, dst_str)

    # Scrub protocol client brand name in docs/comments without eating quotes
    text = re.sub(r"(?i)snowluma(?:\s+v?\d+(?:\.\d+)*)?", "OneBot-v11", text)
    return text


def write_shared_foundations(dst_plugins: Path) -> None:
    """Create portable `_pet_access.py`, `_pet_clock.py`, `_pet_short.py` and `_jingjing_*` shims."""
    pet_access = '''"""Portable call-site authorization and session origin checks for living-pet."""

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
'''

    pet_clock = '''"""Portable real-time clock helper and native QQ clock metadata cleaner."""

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
    r"Current datetime: \\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2} \\([^<>\\r\\n]+\\), "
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
    base = f"{system_prompt}\\n\\n" if system_prompt else ""
    return f"{base}{CLOCK_RULE}\\n{clock_text(clock)}"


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
            metadata, _, date_line = body.rpartition("\\n")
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
'''

    pet_short = '''"""Optional in-process short-term memory observer and transient view wire helper."""

import logging
from urllib.parse import urlsplit

from ._pet_config import IDS

_listener = None
_log = logging.getLogger(__name__)


def attach(listener):
    global _listener
    _listener = listener


def detach(listener):
    global _listener
    if _listener is listener:
        _listener = None


def emit(name, *args):
    if _listener is not None:
        try:
            handler = getattr(_listener, name)
            with _listener.ledger.receipt():
                return handler(*args)
        except Exception as exc:
            _log.warning("短记采集未完成 [%s/%s]", name, type(exc).__name__)


def wire(provider, audience, query="", guard=None, exclude=""):
    base = getattr(provider, "provider_config", {}).get("api_base") or ""
    host = (urlsplit(base).hostname or "").lower()
    if (
        _listener is None
        or not getattr(provider, "supports_transient_view", False)
        or urlsplit(base).scheme != "https"
        or (IDS.transient_view_hosts and host not in IDS.transient_view_hosts)
    ):
        return {}
    try:
        view = _listener.view(audience, query, guard, exclude)
        return {"transient_view": view} if view else {}
    except Exception:
        return {}
'''

    (dst_plugins / "_pet_access.py").write_text(pet_access, encoding="utf-8")
    (dst_plugins / "_pet_clock.py").write_text(pet_clock, encoding="utf-8")
    (dst_plugins / "_pet_short.py").write_text(pet_short, encoding="utf-8")

    (dst_plugins / "_jingjing_access.py").write_text(
        '"""Compatibility shim forwarding to `_pet_access`."""\nfrom ._pet_access import *  # noqa: F401,F403\n',
        encoding="utf-8",
    )
    (dst_plugins / "_jingjing_clock.py").write_text(
        '"""Compatibility shim forwarding to `_pet_clock`."""\nfrom ._pet_clock import *  # noqa: F401,F403\n',
        encoding="utf-8",
    )
    (dst_plugins / "_jingjing_short.py").write_text(
        '"""Compatibility shim forwarding to `_pet_short`."""\nfrom ._pet_short import *  # noqa: F401,F403\n',
        encoding="utf-8",
    )


def inject_pet_config_import(code: str) -> str:
    """Insert `from data.plugins._pet_config import ...` right after future imports / module docstring."""
    import_stmt = "from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX\n"
    if "from data.plugins._pet_config import" in code:
        return code
    lines = code.splitlines(keepends=True)
    idx = 0
    # Skip shebang / encoding comment
    while idx < len(lines) and (lines[idx].startswith("#!") or "coding" in lines[idx]):
        idx += 1
    # Skip module docstring if present
    if idx < len(lines) and lines[idx].lstrip().startswith(('"""', "'''")):
        quote = '"""' if lines[idx].lstrip().startswith('"""') else "'''"
        first = lines[idx].lstrip()[3:]
        idx += 1
        if quote not in first:
            while idx < len(lines) and quote not in lines[idx]:
                idx += 1
            if idx < len(lines):
                idx += 1
    # Skip __future__ imports
    while idx < len(lines) and (not lines[idx].strip() or lines[idx].startswith("from __future__")):
        idx += 1
    lines.insert(idx, import_stmt)
    return "".join(lines)


def transform_python_plugin(rel_posix: str, code: str, cfg: dict[str, Any]) -> str:
    """Rewrite hardcoded paths, IDs, and privileges in a plugin Python file."""
    ids = cfg["ids"]
    owner_qq = ids.get("owner_qq", "")
    bot_qq = ids.get("bot_qq", "")
    buddy_qq = ids.get("buddy_qq", "")
    friend_qq = ids.get("friend_qq", "")

    needs_cfg = False

    def sub_tracked(pattern: str, repl: str, text: str, flags: int = 0) -> str:
        nonlocal needs_cfg
        new_text, count = re.subn(pattern, repl, text, flags=flags)
        if count > 0:
            needs_cfg = True
        return new_text

    # 1. Special full-module security & portability overrides
    if rel_posix == "fskit/main.py":
        return '''"""fskit: Sandboxed read-only directory viewer strictly confined to `./home/`."""

from __future__ import annotations

import os
from pathlib import Path

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent
from data.plugins._pet_access import private_access, PRIVATE_ONLY
from data.plugins._pet_config import IDS, SANDBOX


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context

    def _check_enabled_and_auth(self, event: AstrMessageEvent, tool_name: str) -> str | None:
        if not private_access(event, tool_name):
            return PRIVATE_ONLY
        if not IDS.fskit_enabled:
            return "文件查看扩展当前默认关闭（可在管理控制台的高权限设置中为指定家庭子目录开启）。"
        return None

    @llm_tool(name="look_dir")
    async def look_dir(self, event: AstrMessageEvent, path: str = "") -> str:
        """查看角色家庭沙箱目录（./home/）下的文件与子目录列表。

        Args:
            path(string): 家庭目录内的相对路径，如 diary 或 drawer
        """
        err = self._check_enabled_and_auth(event, "look_dir")
        if err:
            return err
        try:
            roots = SANDBOX.get_allowed_home_roots()
            target = SANDBOX.verify_sandbox_path(path, allowed_roots=roots)
        except SANDBOX.SandboxViolation as exc:
            return str(exc)
        if not target.is_dir():
            return "该目录不存在。"
        entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:80]
        if not entries:
            return "目录是空的。"
        return "\\n".join(f"[DIR] {p.name}" if p.is_dir() else f"{p.name} ({p.stat().st_size}B)" for p in entries)

    @llm_tool(name="look_file")
    async def look_file(self, event: AstrMessageEvent, path: str, max_chars: int = 3000) -> str:
        """只读查看角色家庭沙箱目录内的文本文件内容。

        Args:
            path(string): 家庭目录内的相对文件路径
            max_chars(number): 最大读取字符数，默认 3000
        """
        err = self._check_enabled_and_auth(event, "look_file")
        if err:
            return err
        try:
            roots = SANDBOX.get_allowed_home_roots()
            target = SANDBOX.verify_sandbox_path(path, allowed_roots=roots)
        except SANDBOX.SandboxViolation as exc:
            return str(exc)
        if not target.is_file():
            return "文件不存在。"
        cap = max(200, min(int(max_chars or 3000), 8000))
        return target.read_text(encoding="utf-8", errors="replace")[:cap]

    @llm_tool(name="find_file")
    async def find_file(self, event: AstrMessageEvent, keyword: str) -> str:
        """在已授权的角色家庭沙箱子目录中按文件名关键字搜索。

        Args:
            keyword(string): 文件名关键字
        """
        err = self._check_enabled_and_auth(event, "find_file")
        if err:
            return err
        kw = (keyword or "").strip().lower()
        if not kw:
            return "请提供搜索关键字。"
        hits: list[str] = []
        roots = SANDBOX.get_allowed_home_roots()
        for root in roots:
            if not root.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                for fname in filenames:
                    if kw in fname.lower():
                        full = Path(dirpath) / fname
                        hits.append(str(full.relative_to(root.parent)))
                        if len(hits) >= 40:
                            return "\\n".join(hits)
        return "\\n".join(hits) if hits else "未找到匹配的文件。"
'''

    if rel_posix == "jingjing_room/state.py":
        # Make Windows ACL optional with POSIX chmod 0700 fallback and use PATHS.room_private_dir
        code = code.replace(
            "import pywintypes\nimport win32api\nimport win32con\nimport win32file\nimport win32security",
            "import os\ntry:\n    import pywintypes, win32api, win32con, win32file, win32security\n    _HAS_WIN32 = True\nexcept ImportError:\n    _HAS_WIN32 = False",
        )
        code = sub_tracked(r'PROJECT\s*=\s*Path\([^\n]+\)', "PROJECT = PATHS.room_private_dir.parent", code)
        code = sub_tracked(r'DATA\s*=\s*PROJECT\s*/\s*"private"', "DATA = PATHS.room_private_dir", code)
        code = code.replace(
            "def private_directory(root):",
            "def private_directory(root):\n    root = Path(root)\n    if not _HAS_WIN32:\n        root.mkdir(parents=True, exist_ok=True, mode=0o700)\n        return",
        )
        code = sanitize_free_text(code, cfg)
        return inject_pet_config_import(code)

    if rel_posix == "jingjing_room/life.py":
        code = sub_tracked(r'RELEASE\s*=\s*Path\([^\n]+\)', "RELEASE = PATHS.room_root", code)
        code = sub_tracked(r'NODE\s*=\s*Path\([^\n]+\)', "NODE = Path(BINS.node)", code)
        code = sub_tracked(r'actor="[^"]+"', "actor=IDS.bot_name", code)
        code = code.replace("subprocess.CREATE_NO_WINDOW", 'getattr(subprocess, "CREATE_NO_WINDOW", 0)')
        code = sanitize_free_text(code, cfg)
        return inject_pet_config_import(code)

    if rel_posix == "workspace/files.py":
        code = re.sub(
            r"DENY_PATHS\s*=\s*tuple\(map\(Path,\s*\([\s\S]*?\)\)\)",
            "DENY_PATHS = SANDBOX.get_core_deny_paths()",
            code,
            count=1,
        )
        needs_cfg = True
        code = sanitize_free_text(code, cfg)
        return inject_pet_config_import(code)

    # 2. Generic & targeted constant replacements across all plugins
    # SnowLuma messages.db -> ONEBOT_MIRROR.get_messages_db_path()
    code = sub_tracked(
        r'Path\(r?["\'][^"\']*messages\.db["\']\)',
        "ONEBOT_MIRROR.get_messages_db_path()",
        code,
    )
    code = sub_tracked(
        r'r?["\'][^"\']*messages\.db["\']',
        "str(ONEBOT_MIRROR.get_messages_db_path())",
        code,
    )

    # FFmpeg / Electron / Python / Node hardcoded binaries
    code = re.sub(
        r'FFMPEG\s*=\s*\(\s*r?["\'][^"\']+["\']\s*r?["\'][^"\']+["\']\s*\)',
        "FFMPEG = BINS.ffmpeg",
        code,
    )
    if "BINS.ffmpeg" in code:
        needs_cfg = True
    code = sub_tracked(r'FFMPEG\s*=\s*r?["\'][^"\']*ffmpeg[^"\']*["\']', "FFMPEG = BINS.ffmpeg", code, flags=re.I)
    code = sub_tracked(r'ELECTRON\s*=\s*Path\([^\n]+\)', "ELECTRON = Path(BINS.electron)", code)
    code = sub_tracked(r'PYTHON\s*=\s*r?["\'][^"\']*python\.exe["\']', "PYTHON = BINS.python", code, flags=re.I)

    # Life & painting directories -> PATHS.* (loaded from gitignored .local-sync-map.json)
    for pat, repl in cfg.get("code_path_rules", []):
        code = sub_tracked(pat, repl, code)

    # Generic <Drive>:\Tools\AstrBot\data\<subpath> string literals
    def _replace_ab_data(m: re.Match[str]) -> str:
        nonlocal needs_cfg
        needs_cfg = True
        sub = m.group(1).replace("\\", "/").strip("/")
        if not sub:
            return "str(PATHS.astrbot_data)"
        return f'str(PATHS.astrbot_data / "{sub}")'

    ab_data_re = r'(?<!["\'])r?["\'][A-Za-z]:' + r'\\+Tools\\+AstrBot\\+data\\*([^"\'\r\n]*)["\'](?!["\'])'
    code = re.sub(ab_data_re, _replace_ab_data, code)

    # Remove personal local app paths in pc/main.py whitelist
    if rel_posix == "pc/main.py":
        code = re.sub(
            r"APPS\s*=\s*\{[\s\S]*?\n\}",
            "APPS = dict(IDS.pc_app_whitelist)",
            code,
            count=1,
        )
        needs_cfg = True

    if rel_posix == "starsea/main.py":
        code = sub_tracked(
            r'STARSEA_PY\s*=\s*os\.path\.join\(STARSEA_DIR,\s*"starsea\.py"\)',
            'STARSEA_PY = str(Path(__file__).resolve().parent / "viewer" / "starsea.py")',
            code,
        )
        if "from pathlib import Path" not in code:
            code = "from pathlib import Path\n" + code

    # Replace hardcoded numeric ID assignments and dicts
    code = sub_tracked(r'^(OWNER\s*=\s*)["\']\d+["\']', r"\1IDS.owner_qq", code, flags=re.M)
    code = sub_tracked(r'^(SELF(?:_QQ)?\s*=\s*)["\']\d+["\']', r"\1IDS.bot_qq", code, flags=re.M)
    code = sub_tracked(r'^(BOT\s*=\s*)["\']\d+["\']', r"\1IDS.bot_qq", code, flags=re.M)
    code = sub_tracked(r'^(OTHER_AI\s*=\s*)["\']\d+["\']', r'\1next(iter(IDS.buddy_bot_ids), "")', code, flags=re.M)
    code = sub_tracked(r'^(AI_IDS\s*=\s*)\{[^\n]+\}', r"\1set(IDS.buddy_bot_ids)", code, flags=re.M)
    code = sub_tracked(r'^(OWNER_ORIGIN\s*=\s*)["\']qq:FriendMessage:\d+["\']', r"\1IDS.owner_origin", code, flags=re.M)
    code = sub_tracked(r'^(GROUPS\s*=\s*)\{[^\n]+\}', r"\1(IDS.allowed_groups if isinstance(IDS.allowed_groups, dict) else set(IDS.voice_groups))", code, flags=re.M)
    if rel_posix == "voice/main.py":
        code = code.replace(
            "(IDS.allowed_groups if isinstance(IDS.allowed_groups, dict) else set(IDS.voice_groups))",
            "set(IDS.voice_groups)",
        )
        if ids.get("volc_voice"):
            code = code.replace(ids["volc_voice"], "")
    code = sub_tracked(r'^(PRIVATE_OK\s*=\s*)\{[^\n]+\}', r"\1set(IDS.trusted_private_users)", code, flags=re.M)
    code = sub_tracked(r'^(ALLOWED_USERS\s*=\s*)\{[^\n]+\}', r"\1set(IDS.trusted_private_users)", code, flags=re.M)

    if rel_posix == "histtool/main.py":
        code = re.sub(
            r"NAMES\s*=\s*\{[\s\S]*?\n\}",
            "NAMES = dict(IDS.person_aliases)",
            code,
            count=1,
        )
        needs_cfg = True

    if rel_posix == "sieve/main.py":
        if owner_qq:
            code = sub_tracked(rf'["\']qq:FriendMessage:{re.escape(owner_qq)}["\']', "IDS.owner_origin", code)
            code = sub_tracked(rf'return\s+["\']{re.escape(owner_qq)}["\']', "return IDS.owner_qq", code)
        if bot_qq:
            code = sub_tracked(rf'return\s+["\']{re.escape(bot_qq)}["\']', "return IDS.bot_qq", code)
            code = sub_tracked(rf'["\']{re.escape(bot_qq)}["\']', "IDS.bot_qq", code)

    if rel_posix == "groupmem/main.py" and bot_qq:
        code = sub_tracked(rf"uid\s*==\s*{re.escape(bot_qq)}", "str(uid) == IDS.bot_qq", code)

    if rel_posix == "pc/main.py":
        if owner_qq:
            code = sub_tracked(rf'\(["\']{re.escape(owner_qq)}["\'],\)', "(IDS.owner_qq,)", code)
            code = sub_tracked(rf"uid\s*!=\s*{re.escape(owner_qq)}", "str(uid) != IDS.owner_qq", code)
        if bot_qq:
            code = sub_tracked(rf"uid\s*!=\s*{re.escape(bot_qq)}", "str(uid) != IDS.bot_qq", code)
        code = code.replace(
            "def _is_owner(event: AstrMessageEvent) -> bool:\n    try:\n        return (",
            "def _is_owner(event: AstrMessageEvent) -> bool:\n    if not BUDGET_GUARD.is_high_priv_enabled('pc') or not OWNER:\n        return False\n    try:\n        return (",
        )
        code = sub_tracked(
            r'REFUSE\s*=\s*"[^"]*碰电脑的事[^"]*"',
            'REFUSE = "电脑桌面辅助扩展当前处于默认安全关闭状态（或非主人私聊会话）；如需使用请在管理控制台开启。"',
            code,
        )
        code = code.replace(
            "    async def _reserve_autonomous_view(self, activity) -> str:\n        activity.check()",
            "    async def _reserve_autonomous_view(self, activity) -> str:\n        activity.check()\n        if not BUDGET_GUARD.is_high_priv_enabled('pc'):\n            return '电脑桌面辅助扩展当前默认关闭。'",
        )

    if rel_posix == "listen/main.py":
        code = sub_tracked(
            r"def allowed\(event\):\n\s+return event\.is_private_chat\(\) and str\(event\.get_sender_id\(\)\) == OWNER",
            "def allowed(event):\n    return BUDGET_GUARD.is_high_priv_enabled('listen') and bool(OWNER) and event.is_private_chat() and str(event.get_sender_id()) == OWNER",
            code,
        )

    if rel_posix == "drawer/main.py":
        code = code.replace(
            "    return path\n",
            "    SANDBOX.verify_sandbox_path(path, allowed_roots=[PATHS.drawer_dir])\n    return path\n",
            1,
        )
        needs_cfg = True

    if rel_posix == "own_time/main.py":
        code = sub_tracked(
            r"def daytime\(at\):\n\s+return 8 <= at\.hour < 23",
            "def daytime(at):\n    return BUDGET_GUARD.is_active_hour(at)",
            code,
        )
        code = code.replace(
            "        if self.service.stopping:\n            raise asyncio.CancelledError",
            "        if self.service.stopping:\n            raise asyncio.CancelledError\n        _abort_now, _ = BUDGET_GUARD.should_abort_running(now=self.now())\n        if _abort_now:\n            raise asyncio.CancelledError",
            1,
        )
        code = code.replace(
            "        if self.journal_failed:\n            return '行动日志暂时保存不了，自主时间没有安排。'",
            "        _ok_ot, _ot_reason = BUDGET_GUARD.allow_autonomous_start('own_time', now=self.now())\n"
            "        if not _ok_ot:\n"
            "            if 'safe_mode' in _ot_reason:\n"
            "                return '自主时间当前处于默认安全休眠档，可在管理控制台开启后再安排。'\n"
            "            if 'quiet_hours' not in _ot_reason:\n"
            "                return f'自主时间安全保护已触发（{_ot_reason}），当前暂不启动后台活动。'\n"
            "        if self.journal_failed:\n            return '行动日志暂时保存不了，自主时间没有安排。'",
            1,
        )
        code = code.replace(
            "    def _start(self, trigger, lead_in=None):\n",
            "    def _start(self, trigger, lead_in=None):\n"
            "        _ok_bg, _ = BUDGET_GUARD.allow_autonomous_start('own_time', now=self.now())\n"
            "        if not _ok_bg:\n"
            "            return False\n",
            1,
        )
        needs_cfg = True

    if rel_posix == "heartbeat/main.py":
        code = code.replace(
            "    async def _beat(self):\n",
            "    async def _beat(self):\n"
            "        _ok_hb, _hb_reason = BUDGET_GUARD.allow_autonomous_start('heartbeat')\n"
            "        if not _ok_hb:\n"
            "            _log('skipped', _hb_reason)\n"
            "            return\n",
            1,
        )
        needs_cfg = True

    if rel_posix == "videolook/main.py":
        for gid in ids.get("group_ids") or []:
            code = sub_tracked(
                rf'str\(event\.get_group_id\(\)\)\s*==\s*["\']{re.escape(gid)}["\']',
                "str(event.get_group_id()) in IDS.allowed_groups",
                code,
            )

    if rel_posix == "histtool/main.py" and bot_qq:
        code = sub_tracked(rf'str\(sid\)\s*==\s*["\']{re.escape(bot_qq)}["\']', "str(sid) == IDS.bot_qq", code)

    local_persona = str(cfg.get("local_persona_id") or "").strip()
    if rel_posix in ("letter/main.py", "diary/main.py", "heartbeat/main.py", "catchup/main.py") and local_persona:
        code = sub_tracked(rf'\(["\']{re.escape(local_persona)}["\'],\)', "(IDS.persona_id,)", code)

    # ProgramFiles / Fonts lookup strings -> cross-platform env lookups
    pf_prefix = 'r"' + "C:" + "\\\\Program"
    code = code.replace(pf_prefix + ' Files"', 'os.environ.get("ProgramFiles", "/usr/bin")')
    code = code.replace(pf_prefix + ' Files (x86)"', 'os.environ.get("ProgramFiles(x86)", "/usr/local/bin")')
    code = code.replace("'" + "C:\\\\Program Files'", "os.environ.get('ProgramFiles', '/usr/bin')")
    code = code.replace("'" + "C:\\\\Program Files (x86)'", "os.environ.get('ProgramFiles(x86)', '/usr/local/bin')")
    win_font_prefix = 'r"' + "C:" + "\\\\Windows\\\\Fonts\\\\"
    code = code.replace(win_font_prefix + 'msyh.ttc"', 'os.path.join(os.environ.get("SystemRoot", "/usr/share/fonts"), "Fonts", "msyh.ttc")')
    code = code.replace(win_font_prefix + 'msyhbd.ttc"', 'os.path.join(os.environ.get("SystemRoot", "/usr/share/fonts"), "Fonts", "msyhbd.ttc")')

    # Scrub remaining comments/docstrings
    code = sanitize_free_text(code, cfg)

    if needs_cfg:
        code = inject_pet_config_import(code)
    return code


def sync_plugins_and_viewers(cfg: dict[str, Any]) -> int:
    src_plugins = Path(cfg["sources"]["plugins_dir"])
    src_ab_data = Path(cfg["sources"]["astrbot_data"])
    dst_plugins = REPO_ROOT / "plugins"
    dst_plugins.mkdir(parents=True, exist_ok=True)

    write_shared_foundations(dst_plugins)

    plugin_count = 0
    for sub in sorted(src_plugins.iterdir()):
        if not sub.is_dir() or sub.name.startswith(SKIP_DIR_PREFIXES) or sub.name.startswith("."):
            continue
        plugin_count += 1
        dst_sub = dst_plugins / sub.name
        if dst_sub.exists():
            shutil.rmtree(dst_sub)
        dst_sub.mkdir(parents=True, exist_ok=True)

        for item in sorted(sub.rglob("*")):
            if not item.is_file():
                continue
            rel_parts = item.relative_to(sub).parts
            if should_skip(rel_parts, item.name):
                continue
            rel_inside_plugins = item.relative_to(src_plugins).as_posix()
            out_file = dst_sub / item.relative_to(sub)
            out_file.parent.mkdir(parents=True, exist_ok=True)

            if item.suffix.lower() == ".py":
                raw_code = item.read_text("utf-8-sig", errors="replace")
                clean_code = transform_python_plugin(rel_inside_plugins, raw_code, cfg)
                out_file.write_text(clean_code, encoding="utf-8")
            elif item.suffix.lower() in (".yaml", ".yml", ".md", ".txt", ".cjs", ".js"):
                raw_txt = item.read_text("utf-8-sig", errors="replace")
                out_file.write_text(sanitize_free_text(raw_txt, cfg), encoding="utf-8")
            else:
                shutil.copy2(item, out_file)

    # Bundle `memory/forget.py` into `plugins/memory/forget.py`
    src_forget = src_ab_data / "memory" / "forget.py"
    if src_forget.is_file():
        f_txt = src_forget.read_text("utf-8-sig", errors="replace")
        f_txt = re.sub(r'DIR\s*=\s*r?["\'][^"\']+["\']', 'DIR = str(PATHS.astrbot_data / "memory")', f_txt)
        f_txt = inject_pet_config_import(sanitize_free_text(f_txt, cfg))
        (dst_plugins / "memory" / "forget.py").write_text(f_txt, encoding="utf-8")

    # Bundle `starsea` offline viewer code (excluding private `sea.html` and `latest.json` snapshots!)
    src_starsea = src_ab_data / "starsea"
    dst_viewer = dst_plugins / "starsea" / "viewer"
    dst_viewer.mkdir(parents=True, exist_ok=True)
    if (src_starsea / "starsea.py").is_file():
        s_txt = (src_starsea / "starsea.py").read_text("utf-8-sig", errors="replace")
        s_txt = re.sub(r'MEM_DIR\s*=\s*r?["\'][^"\']+["\']', 'MEM_DIR = str(PATHS.astrbot_data / "memory")', s_txt)
        s_txt = re.sub(r'OUT_DIR\s*=\s*r?["\'][^"\']+["\']', 'OUT_DIR = str(PATHS.astrbot_data / "starsea")', s_txt)
        s_txt = re.sub(
            r"SECTOR_ORDER\s*=\s*\[[^\n]+\]",
            'SECTOR_ORDER = ["她", IDS.owner_name, IDS.companion_name, "亲友", "未标来历"]',
            s_txt,
        )
        s_txt = re.sub(
            r"WHO_NAMES\s*=\s*\{[\s\S]*?\n\}",
            'WHO_NAMES = ({IDS.bot_qq: "她"} if IDS.bot_qq else {}) | ({IDS.owner_qq: IDS.owner_name} if IDS.owner_qq else {}) | {"companion": IDS.companion_name}',
            s_txt,
            count=1,
        )
        s_txt = inject_pet_config_import(sanitize_free_text(s_txt, cfg))
        (dst_viewer / "starsea.py").write_text(s_txt, encoding="utf-8")

    for asset_name in ("gpu-adapter.js", "gpu-renderer.js", "starsea.ico", "README.md"):
        src_asset = src_starsea / asset_name
        if src_asset.is_file():
            if src_asset.suffix.lower() in (".js", ".md"):
                (dst_viewer / asset_name).write_text(
                    sanitize_free_text(src_asset.read_text("utf-8-sig", errors="replace"), cfg),
                    encoding="utf-8",
                )
            else:
                shutil.copy2(src_asset, dst_viewer / asset_name)

    return plugin_count


def sync_room(cfg: dict[str, Any]) -> None:
    src_v3 = Path(cfg["sources"]["room_v3_dir"])
    dst_room = REPO_ROOT / "room"
    if dst_room.exists():
        shutil.rmtree(dst_room)
    dst_room.mkdir(parents=True, exist_ok=True)

    # Preserve upstream MIT license
    if (src_v3 / "source" / "LICENSE").is_file():
        shutil.copy2(src_v3 / "source" / "LICENSE", dst_room / "LICENSE.upstream")

    for sub_name in ("engine", "public"):
        src_sub = src_v3 / sub_name
        if not src_sub.is_dir():
            continue
        for item in sorted(src_sub.rglob("*")):
            if not item.is_file():
                continue
            rel_parts = item.relative_to(src_sub).parts
            # Strictly exclude .glb 3D models per Option A decision
            if should_skip(rel_parts, item.name):
                continue
            out_file = dst_room / sub_name / item.relative_to(src_sub)
            out_file.parent.mkdir(parents=True, exist_ok=True)
            if item.suffix.lower() in (".md", ".txt") and item.name != "LICENSE-three.txt":
                out_file.write_text(
                    sanitize_free_text(item.read_text("utf-8-sig", errors="replace"), cfg),
                    encoding="utf-8",
                )
            else:
                shutil.copy2(item, out_file)

    # Add a clear README in room/public/assets/models explaining custom .glb drop-in
    models_readme = dst_room / "public" / "assets" / "models" / "README.md"
    models_readme.parent.mkdir(parents=True, exist_ok=True)
    models_readme.write_text(
        "# 自定义 3D 模型槽位（Custom `.glb` Slot）\n\n"
        "本公开仓库默认启用 2D 立绘模式与纯代码程序化生成的 `ChibiActor` 3D 角色（支持双套服装切换），默认不随仓分发第三方 `.glb` 模型文件。\n"
        "如需加载你自己的 `.glb` 模型（脚底位于 `y=0`、正面朝 `+Z`），可放入此目录或在可视化管理控制台中上传。\n",
        encoding="utf-8",
    )


def sync_desktop_and_manual(cfg: dict[str, Any]) -> None:
    # 1. Manual template
    src_manual = Path(cfg["sources"]["manual_file"])
    if src_manual.is_file():
        raw_manual = src_manual.read_text("utf-8-sig", errors="replace")
        clean_manual = sanitize_free_text(raw_manual, cfg)
        clean_manual = re.sub(r"^#\s+[^\n]*工具手册[^\n]*$", "# 角色工具操作手册（Manual Template）", clean_manual, count=1, flags=re.M)
        (REPO_ROOT / "config" / "manual.default.md").write_text(clean_manual, encoding="utf-8")

    # 2. Desktop Electron companion shell
    src_comp = Path(cfg["sources"]["companion_app_dir"])
    dst_comp = REPO_ROOT / "desktop" / "companion-app"
    if dst_comp.exists():
        shutil.rmtree(dst_comp)
    dst_comp.mkdir(parents=True, exist_ok=True)
    for fname in ("main.cjs", "package.json", "download-runtime.py", "SHASUMS256.txt", "home.ico", "install-shortcut.ps1"):
        fsrc = src_comp / fname
        if not fsrc.is_file():
            continue
        if fname in ("main.cjs", "package.json", "download-runtime.py", "install-shortcut.ps1"):
            txt = fsrc.read_text("utf-8-sig", errors="replace")
            for home_lbl in cfg.get("local_room_titles") or []:
                if home_lbl:
                    txt = txt.replace(home_lbl, "living-pet Room")
            txt = txt.replace("yueyue-home", "living-pet-home")
            txt = sanitize_free_text(txt, cfg)
            (dst_comp / fname).write_text(txt, encoding="utf-8")
        else:
            shutil.copy2(fsrc, dst_comp / fname)

    # 3. Portable Tkinter process launcher (decoupled from SnowLuma)
    dst_launcher = REPO_ROOT / "desktop" / "launcher"
    dst_launcher.mkdir(parents=True, exist_ok=True)
    launcher_py = '''#!/usr/bin/env python3
"""Portable GUI launcher for living-pet (manages AstrBot + Room + Web Console)."""

from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import tkinter as tk

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.config_loader import get_bundle  # noqa: E402


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


class LauncherApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        _, self.paths, self.ids, self.bins = get_bundle()
        self.proc: subprocess.Popen | None = None
        root.title(f"{self.ids.bot_name} · 启动器 (living-pet)")
        root.geometry("420x220")
        self.status_var = tk.StringVar(value="检测状态中…")
        tk.Label(root, textvariable=self.status_var, font=("Microsoft YaHei UI", 12, "bold")).pack(pady=18)
        btn_frame = tk.Frame(root)
        btn_frame.pack(pady=8)
        tk.Button(btn_frame, text="启动 AstrBot", width=14, command=self.start_astrbot).grid(row=0, column=0, padx=6)
        tk.Button(btn_frame, text="停止 AstrBot", width=14, command=self.stop_astrbot).grid(row=0, column=1, padx=6)
        self.refresh()

    def start_astrbot(self) -> None:
        if port_open(6185):
            return
        env = {**os.environ, "ASTRBOT_ROOT": str(self.paths.astrbot_root), "LIVING_PET_ROOT": str(REPO_ROOT)}
        self.paths.astrbot_root.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            [self.bins.python, "-m", "astrbot", "run", "-p", "6185"],
            cwd=str(self.paths.astrbot_root),
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.refresh()

    def stop_astrbot(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.refresh()

    def refresh(self) -> None:
        ab_up = port_open(6185)
        room_up = port_open(self.ids.room_port)
        onebot_up = port_open(3000)
        self.status_var.set(
            f"AstrBot(6185): {'在线' if ab_up else '离线'}  |  "
            f"房间({self.ids.room_port}): {'在线' if room_up else '离线'}  |  "
            f"OneBot(3000): {'已连' if onebot_up else '未连'}"
        )
        self.root.after(2500, self.refresh)


if __name__ == "__main__":
    win = tk.Tk()
    LauncherApp(win)
    win.mainloop()
'''
    (dst_launcher / "launcher.pyw").write_text(launcher_py, encoding="utf-8")


def main() -> int:
    if not SYNC_MAP_FILE.is_file():
        print(f"Error: {SYNC_MAP_FILE} not found (maintainer-only local sync config).", file=sys.stderr)
        return 1
    cfg = json.loads(SYNC_MAP_FILE.read_text(encoding="utf-8"))
    plugin_count = sync_plugins_and_viewers(cfg)
    sync_room(cfg)
    sync_desktop_and_manual(cfg)
    # Remove placeholder .gitkeep files in populated directories
    for gk in (REPO_ROOT / "plugins" / "core" / ".gitkeep", REPO_ROOT / "plugins" / "extensions" / ".gitkeep", REPO_ROOT / "desktop" / ".gitkeep"):
        if gk.is_file():
            gk.unlink()
    for empty_dir in (REPO_ROOT / "plugins" / "core", REPO_ROOT / "plugins" / "extensions"):
        if empty_dir.is_dir() and not any(empty_dir.iterdir()):
            empty_dir.rmdir()
    print(f"[SYNC DONE] Desanitized and integrated {plugin_count} plugins + shared core + room + desktop + manual.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
