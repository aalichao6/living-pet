"""心跳负责醒来的节奏。是否做事由自主时间协调器决定。"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
from collections import deque
from contextlib import closing
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import time
from types import SimpleNamespace

from astrbot.api import logger, star
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.core.agent.message import TextPart

from data.plugins._jingjing_access import owner_action
from data.plugins._jingjing_clock import with_clock_prompt
from data.plugins.own_time.actions import has_credentials, normal

OWNER = IDS.owner_qq
SELF = IDS.bot_qq
DB = Path(str(PATHS.astrbot_data / "data_v4.db"))
STATE = Path(str(PATHS.astrbot_data / "heartbeat/state.json"))
DEBUG_LOG = Path(str(PATHS.astrbot_data / "heartbeat_debug.log"))

MIN_GAP = 40 * 60
MAX_GAP = 60 * 60
DAILY_MAX = 999
BLOCK_TICKET = 3
_SENT = deque(maxlen=6)
_CREDENTIAL = re.compile(r"SESSDATA|bili_jct", re.I)


def _load():
    try:
        return json.loads(STATE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"day": "", "count": 0, "last": 0}


def _save(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    temporary.replace(STATE)


def _persona():
    try:
        with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True, timeout=2)) as connection:
            row = connection.execute(
                "SELECT system_prompt FROM personas WHERE persona_id = ?", (IDS.persona_id,)
            ).fetchone()
        return row[0] if row else ""
    except sqlite3.Error:
        return ""


def _log(decision, status):
    try:
        with DEBUG_LOG.open("a", encoding="utf-8") as stream:
            stream.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {decision:<12} {status}\n")
    except OSError:
        pass


class Main(star.Star):
    def __init__(self, context: star.Context):
        self.context = context
        self._task = None

    async def initialize(self):
        # Reclaim the prior version's timer if its instance was not terminated.
        source = os.path.normcase(os.path.abspath(__file__))
        obsolete = []
        for task in asyncio.all_tasks():
            if task is self._task:
                continue
            code = getattr(task.get_coro(), "cr_code", None)
            if code and code.co_name == "_loop" and os.path.normcase(os.path.abspath(code.co_filename)) == source:
                if not task.cancelling():
                    task.cancel()
                obsolete.append(task)
        if obsolete:
            await asyncio.gather(*obsolete, return_exceptions=True)
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def terminate(self):
        task, self._task = self._task, None
        if task and not task.done():
            if not task.cancelling():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    @filter.on_llm_request()
    async def recent_self_said(self, event: AstrMessageEvent, req):
        if not (event.is_private_chat() and str(event.get_sender_id()) == OWNER
                and event.get_platform_id() == "qq"):
            return
        fresh = [text for at, text in _SENT if time.monotonic() - at < 1800]
        if fresh:
            req.extra_user_content_parts.append(TextPart(
                text="[这是你刚才主动发给主人的话。他现在回的可能是其中一句。]\n"
                     + json.dumps(fresh[-4:], ensure_ascii=False)).mark_as_temp())

    async def _loop(self):
        await asyncio.sleep(300)
        while True:
            try:
                await self._beat()
            except Exception as error:
                logger.warning(f"[heartbeat] {type(error).__name__}")
            await asyncio.sleep(random.randint(MIN_GAP, MAX_GAP))

    async def _count_blocked(self, state, reason, activity=None):
        state["blocked"] = int(state.get("blocked", 0)) + 1
        if state["blocked"] < BLOCK_TICKET:
            return
        text = "今天想说话，被拦了 %d 次（最近一次：%s）" % (state["blocked"], reason)
        metadata = self.context.get_registered_star("memory")
        memory = getattr(metadata, "star_cls", None) if getattr(metadata, "activated", False) else None
        if memory:
            if activity:
                activity.check()
            source = SimpleNamespace(get_sender_id=lambda: SELF, get_platform_name=lambda: "心跳",
                                     get_session_id=lambda: "自动记录", message_str="")
            await memory.remember(source, text, tags="心跳,被拦", kind="state")
        state["blocked"] = 0

    async def _speak(self, activity, state):
        persona = with_clock_prompt(await asyncio.to_thread(_persona), clock=activity.now)

        async def ask(prompt):
            response = await activity.model(lambda: activity.provider.text_chat(
                prompt=prompt, system_prompt=persona, contexts=[], func_tool=None, request_max_retries=1))
            return (getattr(response, "completion_text", "") or "").strip()

        decision = await ask(
            "这是你自己的一小会儿。今天有没有话想跟他说？"
            "有就只回 SAY（哪怕只是「我想你了」），没有就只回 NO。"
        )
        if decision.upper() != "SAY" or not 8 <= activity.now().hour < 23:
            _log("quiet", "no_message")
            return
        reply = await ask(
            "想说就跟他说一两句。不用有由头，像随手发的。"
            "不问候模板、不追问「在吗」、不报时。写不出来就只回 NO。"
        )
        if len(reply) < 2 or reply.upper().startswith("NO") or _CREDENTIAL.search(reply):
            await self._count_blocked(state, "没话", activity)
            _save(state)
            _log("quiet", "empty_message")
            return
        await self._send_owner(activity, state, reply[:300])

    async def _send_owner(self, activity, state, text):
        if not await activity.send_owner_text(text, ("qq_owner_text", normal(text))):
            return False
        _SENT.append((time.monotonic(), text))
        activity.progress = True
        state["count"] += 1
        try:
            _save(state)
        except OSError:
            _log("say", "sent_state_unavailable")
        else:
            _log("say", "sent")
        return True

    async def say_to_owner(self, event, text):
        """The autonomous choice for sending a short text to the bound owner."""
        if not owner_action(event, ("say_to_owner",)):
            return "这个入口用于当前的自主时间。"
        activity = event.own_time
        reply = text.strip()
        if not 1 <= len(reply) <= 300 or has_credentials(reply):
            return "请用 300 字以内的话，去掉凭据。"
        day = activity.now().date().isoformat()
        state = _load()
        if state.get("day") != day:
            state = {"day": day, "count": 0, "last": 0}
        if state["count"] >= DAILY_MAX:
            return "今天主动找主人的次数已经用完。"
        if await self._send_owner(activity, state, reply):
            return "已发给主人QQ，收到桥接消息编号。"
        return "QQ发送结果待核对。" if activity.uncertain else "这次未确认发给主人QQ。"

    async def _beat(self):
        _ok_hb, _hb_reason = BUDGET_GUARD.allow_autonomous_start('heartbeat')
        if not _ok_hb:
            _log('skipped', _hb_reason)
            return
        metadata = self.context.get_registered_star("own_time")
        service = getattr(metadata, "star_cls", None) if getattr(metadata, "activated", False) else None
        if not service:
            _log("skipped", "coordinator_unavailable")
            return
        at = service.now()
        today = at.date().isoformat()
        state = _load()
        if state.get("day") != today:
            state = {"day": today, "count": 0, "last": 0}
        if not 8 <= at.hour < 23:
            if not service.foreground_busy() and (service.task is None or service.task.done()):
                await self._count_blocked(state, "夜里")
                _save(state)
            _log("blocked", "night")
            return
        if time.time() - state.get("last", 0) < MIN_GAP:
            return

        async def lead_in(activity):
            if state["count"] < DAILY_MAX:
                await self._speak(activity, state)

        if service.start_heartbeat(lead_in):
            state["last"] = int(time.time())
            _save(state)
        else:
            _log("skipped", "busy_or_unavailable")
