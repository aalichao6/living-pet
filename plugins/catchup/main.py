"""Catch up through the configured QQ bridge after a process startup."""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from aiocqhttp.exceptions import ActionFailed, ApiNotAvailable
from astrbot.api import logger, star
from astrbot.api.event import MessageChain, filter

from data.plugins._jingjing_access import OWNER, OWNER_ORIGIN, qq_private
from data.plugins.own_time.flow import command_event, live_events

BOT = IDS.bot_qq
DATA = Path(__file__).resolve().parents[2]
MESSAGES_DB = ONEBOT_MIRROR.get_messages_db_path()
STATE = DATA / "catchup/state.json"
DB = DATA / "data_v4.db"
NOTICE = DATA / "watchdog-notice.json"
MAX_MSG = 20
COUNT = 50


def _load_state():
    try:
        value = json.loads(STATE.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        value = {}
    if not isinstance(value, dict) or not isinstance(value.get("outbox", {}), dict):
        raise ValueError("catchup state unavailable")
    value["friend_ts"] = int(value.get("friend_ts") or 0)
    value.setdefault("outbox", {})
    return value


def _save_state(value):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temp = STATE.with_name(f".{STATE.name}.{uuid4().hex}.tmp")
    try:
        with temp.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(STATE)
    finally:
        temp.unlink(missing_ok=True)


def _read_database(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)


def _fetch_history(count=COUNT):
    """Read one consistent view of the live WAL database from a worker thread."""
    if not MESSAGES_DB.is_file():
        return []
    with closing(_read_database(MESSAGES_DB)) as con:
        rows = con.execute(
            "select timestamp, data from messages where is_group = 0 and session_id = ? "
            "order by timestamp desc limit ?", (OWNER, count),
        ).fetchall()
    result = []
    for timestamp, data in rows:
        try:
            event = json.loads(data)
            if isinstance(event, dict) and event.get("post_type") in (None, "message", "message_sent"):
                result.append({"time": int(timestamp), "user_id": str(event.get("user_id") or ""),
                               "message": event.get("message") or []})
        except (TypeError, ValueError):
            continue
    return result


def _text_of(msg):
    parts = []
    for segment in msg.get("message") or ():
        if not isinstance(segment, dict):
            continue
        kind = segment.get("type")
        meta = segment.get("data")
        if kind == "text" and isinstance(meta, dict):
            parts.append(str(meta.get("text") or ""))
        elif kind == "image":
            parts.append("[图片]")
        elif kind == "face":
            parts.append("[表情]")
    return "".join(parts).strip()


def _digest(value):
    return sha256(value if isinstance(value, bytes) else value.encode("utf-8")).hexdigest()


def _notice():
    try:
        raw = NOTICE.read_bytes()
        note = json.loads(raw)
    except (FileNotFoundError, ValueError):
        return None
    text = str(note.get("text") or "").strip() if isinstance(note, dict) else ""
    return (_digest(raw), text) if text else None


def _clear_notice(identity):
    # On a failure or a newer notice, keep the original file for a future boot.
    try:
        if _digest(NOTICE.read_bytes()) == identity:
            NOTICE.unlink()
    except OSError:
        pass


def _persona():
    with closing(_read_database(DB)) as con:
        row = con.execute("select system_prompt from personas where persona_id = ?", (IDS.persona_id,)).fetchone()
        return row[0] if row else ""


class Main(star.Star):
    def __init__(self, context):
        self.context = context
        self._task = None
        self._revision = 0

    @filter.on_astrbot_loaded()
    async def on_boot(self):
        if self._task is None:
            self._task = asyncio.create_task(self._worker())

    @filter.event_message_type(filter.EventMessageType.PRIVATE_MESSAGE, priority=220)
    async def observe_chat(self, event):
        if qq_private(event, (OWNER,)) and not command_event(event):
            self._revision += 1

    async def terminate(self):
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    @staticmethod
    def _complete(state, kind, row):
        row["status"] = "confirmed"
        if kind == "catchup":
            state["friend_ts"] = max(state["friend_ts"], row["cursor"])
        _save_state(state)
        if kind == "notice":
            _clear_notice(row["identity"])

    def _reconcile(self, state, messages):
        for kind, row in list(state["outbox"].items()):
            if row["status"] == "confirmed":
                if kind == "notice":
                    _clear_notice(row["identity"])
                continue
            matches = [m for m in messages if m["user_id"] == BOT and m["time"] >= row["after"]
                       and _digest(_text_of(m)) == row["digest"]]
            if len(matches) == 1:
                self._complete(state, kind, row)
                logger.info("[catchup] %s 已由 QQ 消息记录核对", kind)

    async def _deliver(self, kind, text, state, *, cursor=0, identity=""):
        # A crash or a transport timeout leaves this attempt for reconciliation only.
        row = {"status": "dispatching", "digest": _digest(text), "after": int(time.time()),
               "cursor": cursor, "identity": identity}
        state["outbox"][kind] = row
        _save_state(state)
        try:
            async with asyncio.timeout(20):
                sent = await self.context.send_message(OWNER_ORIGIN, MessageChain().message(text))
        except (ActionFailed, ApiNotAvailable):
            sent = False
        except Exception:
            sent = None
        if sent is True:
            self._complete(state, kind, row)
            logger.info("[catchup] %s 桥接已确认", kind)
            return True
        if sent is False:
            del state["outbox"][kind]
            _save_state(state)
            logger.warning("[catchup] %s 未送达，保留原记录", kind)
        else:
            logger.warning("[catchup] %s 结果待核对，暂不重发", kind)
        return False

    async def _flush_notice(self, state):
        notice = _notice()
        if notice is None:
            return
        identity, text = notice
        previous = state["outbox"].get("notice")
        if previous:
            if previous["status"] != "confirmed":
                return
            if previous["identity"] == identity:
                _clear_notice(identity)
                return
        await self._deliver("notice", text, state, identity=identity)

    async def _catch_up(self):
        revision = self._revision
        state = _load_state()
        messages = await asyncio.to_thread(_fetch_history)
        self._reconcile(state, messages)
        if revision != self._revision or live_events(OWNER_ORIGIN):
            return
        await self._flush_notice(state)
        previous = state["outbox"].get("catchup")
        if previous and previous["status"] != "confirmed":
            return
        if revision != self._revision or live_events(OWNER_ORIGIN):
            return

        notice_digest = (state["outbox"].get("notice") or {}).get("digest")
        bot_last = max((m["time"] for m in messages if m["user_id"] == BOT
                        and _digest(_text_of(m)) != notice_digest
                        and not any(x in _text_of(m) for x in ("掉了一下", "已经回来了"))), default=0)
        threshold = max(state["friend_ts"], bot_last)
        picked = sorted((m["time"], text) for m in messages if m["user_id"] == OWNER
                        and m["time"] > threshold and (text := _text_of(m)))[-MAX_MSG:]
        if not picked:
            return
        provider = self.context.get_using_provider()
        if provider is None:
            return
        persona = await asyncio.to_thread(_persona)
        listing = "\n".join(f"[{time.strftime('%H:%M', time.localtime(ts))}] {text}" for ts, text in picked)
        prompt = (
            "你刚才不在线，主人给你发了下面这些消息。\n"
            f"{listing}\n\n"
            "现在你回来了。用你自己的话说一到三句，可以回应其中一两条。别逐条复述。"
        )
        async with asyncio.timeout(45):
            reply = await provider.text_chat(prompt=prompt, system_prompt=persona, contexts=[])
        text = (getattr(reply, "completion_text", "") or "").strip()
        if text and revision == self._revision and not live_events(OWNER_ORIGIN):
            await self._deliver("catchup", text, state, cursor=picked[-1][0])

    async def _worker(self):
        await asyncio.sleep(45)
        try:
            await self._catch_up()
        except Exception as error:
            logger.warning("[catchup] 本次未完成：%s", type(error).__name__)
