"""voice：让她发语音（私聊 + 群）。

- 私聊：只对主人。
- 群聊：只在她自己的那个群里（白名单），且每人每群有冷却，防止被刷。
- 音色：**只有火山复刻音色 （seed-icl-2.0）**，没有兜底——火山挂了就明说嗓子哑。
- 配置：`data\\voice_config.json`（key/音色/资源/语速；不进记忆、不进日志）。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import math
import re
import hashlib
from data.plugins import _jingjing_short as short
from data.plugins._jingjing_access import qq_private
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

_sending = set()
_confirmed = {}
_uncertain = {}


def _receipt(result):
    if result is False:
        return "failed", ""
    if not isinstance(result, dict):
        return "unknown", ""
    status = result.get("status")
    if status in ("pending", "async"):
        return "unknown", ""
    if status in ("failed", "error") or result.get("retcode",0) not in (0,"0",None):
        return "failed", ""
    data = result.get("data", result)
    mid = data.get("message_id") if isinstance(data,dict) else None
    if (status not in (None,"ok","success") or type(mid) not in (int,str)
            or not re.fullmatch(r"-?[0-9]{1,32}",str(mid)) or not int(mid)):
        return "unknown", ""
    return "ok", str(int(mid))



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
        """Use the pet's configured voice and return audio without caching a file."""
        cfg = _conf()
        if not (cfg.get("key") and cfg.get("voice")):
            return b""
        return await asyncio.to_thread(_volcano_synth, text, cfg)

    async def _synth(self, say: str) -> str:
        """合成 mp3（火山复刻音色）；失败返回空串。"""
        path = os.path.join(DIR, f"v_{uuid.uuid4().hex}.mp3")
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

    async def _deliver(self, event, spoken, original, form):
        private = event.is_private_chat()
        target = str(event.get_sender_id() if private else self._group_id(event))
        if private:
            if not qq_private(event, (OWNER,) if form=="sing" else ALLOWED_USERS):
                return "这位联系人不在本项 QQ 私聊语音的接收范围。"
        elif (target not in GROUPS or event.get_platform_id() != "qq"
              or event.get_platform_name() != "aiocqhttp"
              or event.unified_msg_origin != f"qq:GroupMessage:{target}"):
            return "这个群不在语音范围内。"
        key = (private, target)
        delay = PRIVATE_COOLDOWN if private else GROUP_COOLDOWN
        now = time.monotonic()
        if key in _sending:
            return "上一条语音还在处理，没重复发送。"
        left = _confirmed.get(key, -delay) + delay - now
        if left > 0:
            return f"语音已发过，{math.ceil(left)} 秒后可再发。"
        fingerprint = hashlib.sha256(spoken.encode()).digest()
        prior, until = _uncertain.get(key, (None, 0))
        if prior == fingerprint and until > now:
            return "上一条相同语音结果待核对，没重复发送。"
        _sending.add(key)
        try:
            try:
                path = await self._synth(spoken)
            except Exception:
                path = ""
            if not path:
                return "语音合成失败，没有发送。"
            method = "send_private_msg" if private else "send_group_msg"
            args = {"user_id" if private else "group_id": int(target),
                    "message":[{"type":"record","data":{"file":_to_path(path)}}]}
            try:
                result = await event.bot.call_action(method, **args)
                status, mid = _receipt(result)
            except asyncio.CancelledError:
                _uncertain[key] = (fingerprint, time.monotonic()+delay)
                raise
            except Exception:
                status = "unknown"
            if status == "unknown":
                _uncertain[key] = (fingerprint, time.monotonic()+delay)
                return "语音发送结果待核对，别重发，也别说已经发出。"
            if status == "failed":
                return "平台拒绝了这条语音，没有发出。"
            _confirmed[key] = time.monotonic()
            _uncertain.pop(key, None)
            try:
                mark_reply(event, result)
            except Exception:
                pass
            if private and target == OWNER:
                short.emit("owner_outgoing", "qq", target, mid, time.time(), original, form)
            self._cleanup()
            return "说完了，QQ 已确认发送。" if form=="voice" else "唱完了，QQ 已确认发送的是念唱语音。"
        finally:
            _sending.discard(key)

    @llm_tool(name="send_voice")
    async def send_voice(self, event: AstrMessageEvent, text: str) -> str:
        """发送 QQ 语音，最多120字。与念唱共用同一接收方的30秒间隔。仅收到有效消息编号才算发出，结果待核对时勿重发。

        Args:
            text(string): 想说的话，超过120字请自己调整
        """
        say = (text or "").strip()
        if not say:
            return "没内容，不说了。"
        if len(say) > 120:
            return f"共{len(say)}字，超过120字上限{len(say)-120}字，整条没发。"
        return await self._deliver(event, say, say, "voice")

    @llm_tool(name="sing")
    async def sing(self, event: AstrMessageEvent, lyrics: str) -> str:
        """用语音念唱，限主人 QQ 私聊或指定群，按标点或换行分成一至四句。与语音共享30秒间隔，结果待核对时勿重发。

        Args:
            lyrics(string): 歌词，最多四句，超出请自己调整
        """
        text = (lyrics or "").strip()
        lines = [s.strip() for s in re.split(r"[，,。.！!？?\n]+", text) if s.strip()]
        if not lines:
            return "没歌词，唱不了。"
        if len(lines)>4:
            return f"共{len(lines)}句，比四句多{len(lines)-4}句，整段没发。"
        return await self._deliver(event, "，……，".join(lines), text, "sing")
