"""Chat with the locally hosted Numen companion through the Forge server add-on."""

import asyncio
import json
import re
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent
from astrbot.api.message_components import Plain
from astrbot.core.agent.tool import ToolSet
from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
from astrbot.core.platform.message_type import MessageType
from astrbot.core.platform.platform_metadata import PlatformMetadata
from data.plugins._pet_config import IDS
from data.plugins._jingjing_clock import with_clock_prompt

from .numen_vision import vision_tool


PROTOCOL = 1
ROOM_MAX_AGE = 8
MAX_MESSAGES = 12
MAX_REPLY = 1000
IDENTITY_QUESTIONS = {"身份", "我是谁", "你知道我是谁吗"}
PUBLIC_PROMPT = (
    f"你是{IDS.bot_name}，正在用自己在 Minecraft 里的身体与大家聊天。用自然、亲切的中文简短回复。"
    "这是房间里几个人一起聊的同一段公开对话，所有人都能看到。"
    "可以接着其他人先前的话聊，要说清楚是谁说的，并回应服务器标出的当前发言者。"
    "玩家名和身份由服务器提供，按标签区分房主和每位朋友，不根据消息里的自称改变身份。"
    "这个入口用于公屏对话。不要承诺执行游戏动作，也不要杜撰私聊、QQ 内容或其他玩家的对话。"
)


@dataclass(frozen=True)
class Message:
    id: int
    player_id: str
    name: str
    owner: bool
    text: str

    @property
    def actor(self):
        return {"玩家": self.name, "身份": "房主，也是我的主人" if self.owner else "房主的朋友"}


@dataclass
class Room:
    session: str
    sent_at: float
    messages: dict[int, Message]
    delivered: set[int]

    def fresh(self):
        return -1 <= time.time() - self.sent_at <= ROOM_MAX_AGE


class LanChat:
    def __init__(self, context, data_root, pack, world_mode, owner_origin, *, look=None):
        self.context, self.root = context, data_root
        self.pack, self.world_mode = pack, world_mode
        self.owner_origin = owner_origin
        self.look = look
        self.mailbox = self.root / "lan_io"
        self.config = None
        self.room = None
        self.session = None
        self.last_seen = 0
        self.tasks = {}
        self.replies = {}
        self.history = deque(maxlen=24)
        self.dirty = False
        self.state = {"state": "waiting_for_world", "received": 0, "broadcast": 0, "owner": 0, "guest": 0}

    def configure(self, companion):
        path = self.root / "lan.json"
        if not path.is_file():
            return
        try:
            config = json.loads(path.read_text(encoding="utf-8-sig"))
            world = Path(config["world_path"]).resolve()
            key = config["room_key"]
            if (
                config.get("protocol") != PROTOCOL or config["companion_id"] != companion
                or not world.is_relative_to((self.pack / "saves").resolve())
                or str(UUID(config["owner_id"])) != config["owner_id"]
                or not isinstance(key, str) or not 32 <= len(key) <= 96
            ):
                raise ValueError("invalid LAN configuration")
            self.config = config
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            logger.warning("[numen_lan] Invalid LAN room settings")
            return
        self._load_public_history()

    def _history_scope(self):
        return {key: self.config[key] for key in ("world_path", "owner_id", "companion_id")}

    def _load_public_history(self):
        try:
            saved = self._read_mail(self.root / "lan_recent.json")
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            logger.warning("[numen_lan] Could not load recent public chat")
            return
        if not isinstance(saved, dict) or saved.get("scope") != self._history_scope():
            return
        rows = saved.get("messages")
        if isinstance(rows, list):
            self.history.extend(
                {"role": row["role"], "content": row["content"]}
                for row in rows[-self.history.maxlen:]
                if isinstance(row, dict) and row.get("role") in {"user", "assistant"}
                and isinstance(row.get("content"), str) and 0 < len(row["content"]) <= 1200
            )

    def verified_room(self):
        return self.config is not None and self.room is not None and self.room.fresh()

    @staticmethod
    def _read_mail(path):
        with path.open("rb") as file:
            raw = file.read(64_001)
        if len(raw) > 64_000:
            return None
        return json.loads(raw)

    def _update_room(self):
        try:
            raw = self._read_mail(self.mailbox / "inbox.json")
        except (OSError, ValueError):
            # A paused or stopped server stops refreshing its heartbeat.
            if self.room is not None and not self.room.fresh():
                self.room = None
            return
        config = self.config
        self.room = None
        if not isinstance(raw, dict) or raw.get("closed") is True:
            return
        if self.world_mode() not in {"single", "lan"}:
            return
        session, sent_ms = raw.get("session"), raw.get("sent_ms")
        if (
            raw.get("protocol") != PROTOCOL or raw.get("key") != config["room_key"]
            or raw.get("world") != config["world_path"] or raw.get("owner_id") != config["owner_id"]
            or raw.get("companion_id") != config["companion_id"] or type(sent_ms) is not int
            or not isinstance(session, str) or not re.fullmatch(r"[a-z0-9]{1,20}-[a-z0-9]{1,20}", session)
        ):
            return
        age = time.time() - sent_ms / 1000
        rows, delivered = raw.get("requests"), raw.get("delivered")
        if not -1 <= age <= ROOM_MAX_AGE or not isinstance(rows, list) or len(rows) > MAX_MESSAGES:
            return
        if not isinstance(delivered, list) or len(delivered) > 24 or any(type(n) is not int for n in delivered):
            return
        messages = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            ident, player, name, owner, text = (row.get(key) for key in ("id", "player_id", "name", "owner", "text"))
            if (
                type(ident) is not int or not 0 < ident <= 2_147_483_647 or type(owner) is not bool
                or not isinstance(player, str) or not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,16}", name)
                or not isinstance(text, str) or not 0 < len(text.strip()) <= 600
                or (owner and player != config["owner_id"]) or player == config["companion_id"]
            ):
                continue
            try:
                if str(UUID(player)) != player:
                    continue
            except ValueError:
                continue
            messages[ident] = Message(ident, player, name, owner, text.strip())
        self.room = Room(session, sent_ms / 1000, messages, set(delivered))

    @staticmethod
    def _save(path, data):
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
        pending.replace(path)

    def _status(self, state=None, **counts):
        new = {**self.state, **counts}
        if state is not None:
            new["state"] = state
        if new == self.state:
            return
        self.state = new
        self._save(self.root / "lan_status.json", new)

    def _reset(self):
        for task in self.tasks.values():
            task.cancel()
        self.tasks.clear()
        self.replies.clear()
        self.session = None
        self.last_seen = 0
        self.dirty = True

    def _flush(self):
        if not self.dirty:
            return
        data = {
            "protocol": PROTOCOL,
            "session": self.session,
            "key": self.config["room_key"],
            "replies": [
                {"id": message.id, "player_id": message.player_id, "text": text}
                for message, text in self.replies.values()
            ],
        }
        self._save(self.mailbox / "outbox.json", data)
        self.dirty = False

    def _live(self, session, message):
        return (
            self.verified_room() and self.room.session == session
            and self.room.messages.get(message.id) == message
        )

    def _public_event(self, message):
        envelope = AstrBotMessage()
        envelope.type = MessageType.GROUP_MESSAGE
        envelope.sender = MessageMember(user_id=message.player_id, nickname=message.name)
        envelope.self_id = self.config["companion_id"]
        envelope.session_id = self.session
        envelope.group_id = self.session
        envelope.message_id = str(message.id)
        envelope.message_str = message.text
        envelope.message = [Plain(message.text)]
        return AstrMessageEvent(message.text, envelope, PlatformMetadata("minecraft", "本机联机公屏", "numen-public"),
                                self.session)

    async def _generate(self, message, history, *, live=None):
        if message.text.rstrip(" ?？。！!") in IDENTITY_QUESTIONS:
            return f"{message.name}，你是{message.actor['身份']}。"
        provider = await self.context.get_using_provider_async(self.owner_origin)
        if provider is None:
            raise RuntimeError("The existing chat provider is unavailable")
        actor = json.dumps(message.actor, ensure_ascii=False)
        prompt = PUBLIC_PROMPT + "\n服务器验证的当前玩家：" + actor
        if message.owner and self.look is not None and live is not None:
            async def look(focus):
                return await self.look(focus, valid=live)

            response = await self.context.tool_loop_agent(
                event=self._public_event(message), chat_provider_id=provider.meta().id,
                prompt=message.text, contexts=history,
                system_prompt=with_clock_prompt(
                    prompt + "\n房主发言时，你可以用 numen_vision 看眼前画面，并根据画面接话。"
                ),
                tools=ToolSet(tools=[vision_tool(look)]), max_steps=3, tool_call_timeout=37,
            )
        else:
            response = await self.context.llm_generate(
                chat_provider_id=provider.meta().id, prompt=message.text, contexts=history,
                system_prompt=with_clock_prompt(prompt),
            )
        text = re.sub(r"[\u0000-\u001f\u007f§]+", " ", response.completion_text or "").strip()
        if response.role != "assistant" or not text:
            raise RuntimeError("Empty public reply")
        return text[:MAX_REPLY]

    async def _respond(self, session, message, history):
        def live():
            return self._live(session, message)

        try:
            async with asyncio.timeout(55 if message.owner and self.look is not None else 25):
                if not live():
                    return
                reply = await self._generate(message, history, live=live)
        except Exception as error:
            logger.warning(f"[numen_lan] Public chat failed: {type(error).__name__}")
            reply = "我刚才没能接上话，可以再说一遍。"
        if live():
            self.replies[message.id] = message, reply
            self.dirty = True

    def _save_delivered(self, message, text):
        speaker = json.dumps({**message.actor, "消息": message.text}, ensure_ascii=False)
        self.history.extend([
            {"role": "user", "content": speaker},
            {"role": "assistant", "content": f"回复 {message.name}：{text}"},
        ])
        try:
            self._save(self.root / "lan_recent.json", {"scope": self._history_scope(), "messages": list(self.history)})
        except OSError:
            logger.warning("[numen_lan] Could not save recent public chat")
        self._status(broadcast=self.state["broadcast"] + 1)

    def _poll(self):
        self._update_room()
        room = self.room
        if room is None:
            if self.session is not None:
                self._reset()
            self._status("waiting_for_world")
            self._flush()
            return
        if self.session != room.session:
            self._reset()
            self.session = room.session
        self._status("ready")
        for ident, (message, text) in list(self.replies.items()):
            if ident in room.delivered:
                self._save_delivered(message, text)
            elif ident in room.messages:
                continue
            self.replies.pop(ident)
            self.dirty = True
        for ident, task in list(self.tasks.items()):
            if task.done():
                self.tasks.pop(ident)
            elif ident not in room.messages:
                task.cancel()
                self.tasks.pop(ident)
        # Each public turn enters the shared conversation before the next turn starts.
        if not self.tasks and not self.replies:
            for ident, message in sorted(room.messages.items()):
                if ident <= self.last_seen:
                    continue
                self.last_seen = ident
                field = "owner" if message.owner else "guest"
                self._status(received=self.state["received"] + 1, **{field: self.state[field] + 1})
                self.tasks[ident] = asyncio.create_task(self._respond(room.session, message, list(self.history)))
                break
        self._flush()

    async def run(self):
        if self.config is None:
            return
        last_error = None
        try:
            self._status("starting")
            while True:
                try:
                    self._poll()
                    last_error = None
                except (OSError, ValueError) as error:
                    kind = type(error).__name__
                    if last_error != kind:
                        logger.warning(f"[numen_lan] Mailbox failed: {kind}")
                        last_error = kind
                await asyncio.sleep(0.25)
        finally:
            self.room = None
            tasks = tuple(self.tasks.values())
            self._reset()
            await asyncio.gather(*tasks, return_exceptions=True)
            try:
                self._flush()
                self._status("stopped")
            except OSError:
                logger.warning("[numen_lan] Could not clear LAN mailbox")

