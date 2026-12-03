"""voice：让她发语音（私聊 + 群）。

- 私聊：只对主人。
- 群聊：只在她自己的那个群里（白名单），且每人每群有冷却，防止被刷。
- 音色：**只有火山复刻音色 （seed-icl-2.0）**，没有兜底——火山挂了就明说嗓子哑。
- 配置：`data\\voice_config.json`（key/音色/资源/语速；不进记忆、不进日志）。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import base64
import io as _io2
import json
import os
import time
import urllib.request
import uuid

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent
from data.plugins.own_time.flow import mark_reply

OWNER = IDS.owner_qq
DIR = str(PATHS.astrbot_data / "voice")
CONF = str(PATHS.astrbot_data / "voice_config.json")
VOLC_URL = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"
VOLC_UID = "jingjing"

GROUPS = set(IDS.voice_groups)   # 允许发语音的群（两个都是自己人的群）
ALLOWED_USERS = set(IDS.trusted_private_users)   # 允许私聊收语音的人
GROUP_COOLDOWN = 30             # 同一个群里两次语音最小间隔（秒）
PRIVATE_COOLDOWN = 30           # 同一个人私聊两次语音最小间隔（秒）

_last_group_voice = 0.0
_last_voice_by_user = {}
_last_voice_by_group = {}



_volcano_down_at = 0.0      # 占位（已无兜底，保留以免旧代码引用）


def _conf() -> dict:
    try:
        with _io2.open(CONF, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return {}


def _volcano_synth(text: str, cfg: dict) -> bytes:
    """同步调用火山 v3，返回 mp3 字节；失败抛异常。"""
    body = {
        "user": {"uid": cfg.get("uid") or VOLC_UID},
        "req_params": {
            "text": text,
            "speaker": cfg["voice"],
            "audio_params": {
                "format": "mp3",
                "sample_rate": 24000,
                "speed_ratio": float(cfg.get("speed", 0.95)),
            },
        },
    }
    req = urllib.request.Request(
        VOLC_URL,
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": cfg["key"],
            "X-Api-Resource-Id": cfg.get("resource", "seed-icl-2.0"),
            "X-Api-Request-Id": str(uuid.uuid4()),
        },
    )
    with urllib.request.urlopen(req, timeout=40) as r:
        raw = r.read().decode("utf-8", "ignore")
    audio = bytearray()
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            line = line[5:].strip()
        if not line or line == "[DONE]":
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if obj.get("data"):
            audio.extend(base64.b64decode(obj["data"]))
        elif obj.get("code") not in (0, 20000000):
            # 20000000 是正常结束标记（message=OK），不是错误
            raise RuntimeError("volc code=%s" % obj.get("code"))
    if not audio:
        raise RuntimeError("volc: empty audio")
    return bytes(audio)


def _to_path(p: str) -> str:
    return p.replace("\\", "/")


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        os.makedirs(DIR, exist_ok=True)

    @staticmethod
    def _owner(event: AstrMessageEvent) -> bool:
        try:
            return str(event.get_sender_id()) == OWNER and event.is_private_chat()
        except Exception:
            return False

    @staticmethod
    def _group_id(event: AstrMessageEvent):
        try:
            return event.get_group_id()
        except Exception:
            return None

    async def synthesize_mp3(self, text: str) -> bytes:
        """Use XiaoJingJing's configured voice and return audio without caching a file."""
        cfg = _conf()
        if not (cfg.get("key") and cfg.get("voice")):
            return b""
        return await asyncio.to_thread(_volcano_synth, text, cfg)

    async def _synth(self, say: str) -> str:
        """合成 mp3（火山复刻音色）；失败返回空串。"""
        path = os.path.join(DIR, f"v_{int(time.time() * 1000)}.mp3")
        try:
            data = await self.synthesize_mp3(say)
            if data and len(data) > 1000:
                with open(path, "wb") as f:
                    f.write(data)
                return path
        except Exception:
            pass
        return ""

    def _cleanup(self) -> None:
        try:
            files = sorted(
                (os.path.join(DIR, f) for f in os.listdir(DIR) if f.endswith(".mp3")),
                key=os.path.getmtime,
            )
            for old in files[:-20]:
                os.remove(old)
        except Exception:
            pass

    @llm_tool(name="send_voice")
    async def send_voice(self, event: AstrMessageEvent, text: str) -> str:
        """发送 QQ 语音回复。桥接确认后即算这轮已回，无需再重复文字；失败时不要说已发送。

        Args:
            text(string): 要说的话，一到两句（15 到 40 个字最好）
        """
        global _last_group_voice

        say = (text or "").strip()
        if not say:
            return "没内容，不说了。"
        say = say[:120]

        now = time.time()
        if event.is_private_chat():
            uid = str(event.get_sender_id())
            if uid not in ALLOWED_USERS:
                return "私聊语音只给主人和他说过的那位。"
            last = _last_voice_by_user.get(uid, 0)
            if now - last < PRIVATE_COOLDOWN:
                return f"刚给他发过语音，{int(PRIVATE_COOLDOWN - (now - last))} 秒后再说。"
            _last_voice_by_user[uid] = now
        else:
            gid = str(self._group_id(event))
            if GROUPS and gid not in GROUPS:
                return "这个群本鱼不发语音。"
            last = _last_voice_by_group.get(gid, 0)
            if now - last < GROUP_COOLDOWN:
                return f"群里刚说过话，{int(GROUP_COOLDOWN - (now - last))} 秒后再来。"
            _last_voice_by_group[gid] = now

        path = await self._synth(say)
        if not path:
            return "嗓子有点哑（网络那头断了），等下再说。"

        try:
            if event.is_private_chat():
                # 发给正在说话的人，不是固定发给主人（2026-10-25 修）
                result = await event.bot.call_action(
                    "send_private_msg",
                    user_id=int(event.get_sender_id()),
                    message=[{"type": "record", "data": {"file": _to_path(path)}}],
                )
            else:
                gid = self._group_id(event)
                result = await event.bot.call_action(
                    "send_group_msg",
                    group_id=int(gid),
                    message=[{"type": "record", "data": {"file": _to_path(path)}}],
                )
                _last_group_voice = time.time()
            mark_reply(event, result)
        except Exception as e:
            return f"语音没发出去：{e}"

        self._cleanup()
        return f"说完了：{say}"

    @llm_tool(name="sing")
    async def sing(self, event: AstrMessageEvent, lyrics: str) -> str:
        """把几句歌词“哼”出来（TTS 唱不了调，只能念得有节奏；想听真旋律得另装歌声合成）。

        Args:
            lyrics(string): 歌词，一到四句，每句短一点
        """
        global _last_group_voice

        text = (lyrics or "").strip()
        if not text:
            return "没歌词，唱不了。"

        if event.is_private_chat():
            if not self._owner(event):
                return "唱歌只唱给主人听。"
        else:
            gid = self._group_id(event)
            if str(gid) not in GROUPS:
                return "这个群本鱼不唱。"
            if time.time() - _last_group_voice < GROUP_COOLDOWN:
                return "刚唱过一句，喘口气再来。"

        # 按标点断句，句间留停顿，语速放慢，语调略起伏 —— 尽量像“念歌”
        import re
        lines = [s.strip() for s in re.split(r"[，,。.！!？?\n]+", text) if s.strip()]
        spoken = "，……，".join(lines[:4])
        path = await self._synth(spoken)
        if not path:
            return "嗓子有点哑（网络那头断了），等下再唱。"

        try:
            if event.is_private_chat():
                # 发给正在说话的人，不是固定发给主人（2026-10-25 修）
                result = await event.bot.call_action(
                    "send_private_msg",
                    user_id=int(event.get_sender_id()),
                    message=[{"type": "record", "data": {"file": _to_path(path)}}],
                )
            else:
                result = await event.bot.call_action(
                    "send_group_msg",
                    group_id=int(self._group_id(event)),
                    message=[{"type": "record", "data": {"file": _to_path(path)}}],
                )
                _last_group_voice = time.time()
            mark_reply(event, result)
        except Exception as e:
            return f"唱不出去：{e}"

        self._cleanup()
        return "唱完了（先说明：这是念的，不是真唱调）。"
