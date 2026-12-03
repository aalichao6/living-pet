"""emoji：把 QQ 小黄脸和文本表情翻译为发送时临时视图，零污染系统提示、对话存档与压缩摘要。"""

from __future__ import annotations

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import logging
import time

from astrbot.api import star
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.core.agent.message import TextPart
from data.plugins._jingjing_access import OWNER, addressed_group

from .wire import EmojiTransientView, EmojiTransportLogFilter, build_note_line

SELF_QQ = IDS.bot_qq

logger = logging.getLogger(__name__)

# QQ 小黄脸 ID → 中文（常用的一批）
FACE = {
    0: "微笑", 1: "撇嘴", 2: "色", 3: "发呆", 4: "得意", 5: "流泪", 6: "害羞",
    7: "闭嘴", 8: "睡", 9: "大哭", 10: "尴尬", 11: "发怒", 12: "调皮",
    13: "呲牙", 14: "惊讶", 15: "难过", 16: "酷", 17: "冷汗", 18: "抓狂",
    19: "吐", 20: "偷笑", 21: "可爱", 22: "白眼", 23: "傲慢", 24: "饥饿",
    25: "困", 26: "惊恐", 27: "流汗", 28: "憨笑", 29: "悠闲", 30: "奋斗",
    31: "咒骂", 32: "疑问", 33: "嘘", 34: "晕", 35: "折磨", 36: "衰",
    37: "骷髅", 38: "敲打", 39: "再见", 40: "擦汗", 41: "抠鼻", 42: "鼓掌",
    43: "糗大了", 44: "坏笑", 45: "左哼哼", 46: "右哼哼", 47: "哈欠",
    48: "鄙视", 49: "委屈", 50: "快哭了", 51: "阴险", 52: "亲亲", 53: "吓",
    54: "可怜", 55: "菜刀", 56: "西瓜", 57: "啤酒", 58: "篮球", 59: "乒乓",
    60: "咖啡", 61: "饭", 62: "猪头", 63: "玫瑰", 64: "凋谢", 65: "示爱",
    66: "爱心", 67: "心碎", 68: "蛋糕", 69: "闪电", 70: "炸弹", 71: "刀",
    72: "足球", 73: "瓢虫", 74: "便便", 75: "月亮", 76: "太阳", 77: "礼物",
    78: "拥抱", 79: "强", 80: "弱", 81: "握手", 82: "胜利", 83: "抱拳",
    84: "勾引", 85: "拳头", 86: "差劲", 87: "爱你", 88: "NO", 89: "OK",
    96: "冷汗", 97: "擦汗", 98: "抠鼻", 99: "鼓掌", 100: "糗大了",
    101: "坏笑", 102: "左哼哼", 103: "右哼哼", 104: "哈欠", 105: "鄙视",
    106: "委屈", 107: "快哭了", 108: "阴险", 109: "亲亲", 110: "吓",
    111: "可怜", 112: "菜刀", 113: "西瓜", 114: "啤酒", 115: "篮球",
    116: "乒乓", 117: "咖啡", 118: "饭", 119: "猪头", 120: "玫瑰",
    121: "凋谢", 122: "示爱", 123: "爱心", 124: "心碎", 125: "蛋糕",
    126: "闪电", 127: "炸弹", 128: "刀", 129: "足球", 130: "瓢虫",
    131: "便便", 132: "月亮", 133: "太阳", 134: "礼物", 135: "拥抱",
    136: "强", 137: "弱", 138: "握手", 139: "胜利", 140: "抱拳",
    141: "勾引", 142: "拳头", 143: "差劲", 144: "爱你", 145: "NO",
    146: "OK", 147: "爱情", 148: "飞吻", 149: "跳跳", 150: "发抖",
    151: "怄火", 152: "转圈", 153: "磕头", 154: "回头", 155: "跳绳",
    156: "挥手", 157: "激动", 158: "街舞", 159: "献吻", 160: "左太极",
    161: "右太极", 162: "开心", 163: "超级开心", 164: "极度开心",
    165: "大笑", 166: "龇牙", 167: "嘿嘿", 168: "汗", 169: "挠头",
    170: "斜眼笑", 171: "比心", 172: "无奈", 173: "doge", 174: "哇",
    178: "斜眼笑", 179: "嗯哼", 180: "双泪", 181: "疑问脸", 182: "晕",
    183: "心累", 184: "无语", 185: "摸鱼", 186: "吃瓜", 187: "让我看看",
    188: "嗷呜", 189: "打脸", 190: "泪奔", 191: "偷看", 192: "偷笑",
    198: "叹气", 199: "裂开",
}

TEXT_EMOJI = {
    "😅": "汗笑（尴尬地笑）", "😂": "笑到流泪", "🤣": "笑到打滚", "😭": "大哭",
    "😊": "微笑", "🙂": "微笑", "😄": "开心", "😁": "咧嘴笑", "😆": "大笑",
    "🥲": "含泪微笑", "😏": "得意/坏笑", "😒": "无语", "🙄": "翻白眼",
    "😑": "面无表情", "😴": "睡着了", "🥺": "可怜巴巴", "😳": "脸红/愣住",
    "❤️": "爱心", "💔": "心碎", "👍": "赞", "👎": "差劲", "🙏": "谢谢/拜托",
    "🐋": "鲸鱼（她自己的标志）", "🐟": "鱼", "🍚": "米饭", "🎉": "庆祝",
    "😡": "生气", "😤": "赌气", "🤔": "思考", "😶": "沉默", "🫠": "化了/绷不住",
}

PURE_FACE_PLACEHOLDER = "[QQ表情]"
_MEDIA_OR_REPLY_TYPES = ("Image", "Record", "Video", "File", "Reply")


def parse_event_emojis(event: AstrMessageEvent) -> tuple[list[str], bool, bool, bool]:
    """Extract deduplicated emoji notes once per event.

    Returns (notes, has_native_face, has_nonempty_plain, has_media_or_reply).
    """
    cached = event.get_extra("_emoji_parsed")
    if isinstance(cached, tuple) and len(cached) == 4:
        return cached

    notes: list[str] = []
    has_face = False
    has_plain = False
    has_media = False

    for seg in event.get_messages() or ():
        seg_type = type(seg).__name__
        if seg_type == "Face":
            has_face = True
            fid = getattr(seg, "id", None)
            if fid is None:
                fid = getattr(seg, "face_id", None)
            name = None
            if fid is not None:
                try:
                    name = FACE.get(int(str(fid)))
                except (ValueError, TypeError):
                    name = None
            label = name or f"编号 {fid}"
            notes.append(f"QQ表情：{label}")
        elif seg_type == "Plain":
            txt = getattr(seg, "text", "") or ""
            if txt.strip():
                has_plain = True
            for ch, desc in TEXT_EMOJI.items():
                if ch in txt:
                    notes.append(f"文字表情：{ch}（{desc}）")
        elif seg_type in _MEDIA_OR_REPLY_TYPES:
            has_media = True

    seen: list[str] = []
    for n in notes:
        if n not in seen:
            seen.append(n)

    result = (seen, has_face, has_plain, has_media)
    event.set_extra("_emoji_parsed", result)
    return result


class Main(star.Star):
    def __init__(self, context: star.Context, *, fallback_on_unsupported: bool = False) -> None:
        super().__init__(context)
        self.context = context
        self.fallback_on_unsupported = fallback_on_unsupported
        self._warned_providers: dict[str, float] = {}
        self._log_filters: list[tuple[logging.Logger, logging.Filter]] = []

    async def initialize(self) -> None:
        filt = EmojiTransportLogFilter()
        for name in ("openai._base_client", "openai._response", "httpx", "httpcore.http11", "httpcore.connection"):
            lg = logging.getLogger(name)
            lg.addFilter(filt)
            self._log_filters.append((lg, filt))

    async def terminate(self) -> None:
        for lg, filt in self._log_filters:
            lg.removeFilter(filt)
        self._log_filters.clear()

    def _warn_unsupported_once(self, provider: object) -> None:
        prov_id = str(getattr(provider, "provider_config", {}).get("id") or type(provider).__name__)
        now = time.monotonic()
        if now - self._warned_providers.get(prov_id, 0.0) < 600.0:
            return
        self._warned_providers[prov_id] = now
        logger.warning(
            "emoji 临时视图未启用：Provider(%s) 不支持 supports_transient_view（fallback=%s）",
            prov_id,
            self.fallback_on_unsupported,
        )

    @filter.event_message_type(filter.EventMessageType.ALL, priority=1)
    async def inject_faces(self, event: AstrMessageEvent) -> None:
        """Strictly priority=1 (< day_memory priority=250).

        Only sets neutral '[QQ表情]' placeholder when message has native Face and NO text/image/audio/reply,
        and in group chat only when from OWNER or explicitly addressed (@/reply) so random strangers'
        unaddressed faces never wake Yueyue or trigger extra ear._who LLM calls.
        """
        try:
            seen, has_face, has_plain, has_media = parse_event_emojis(event)
            if not seen:
                return
            if (
                has_face
                and not has_plain
                and not has_media
                and not (event.message_str or "").strip()
                and not event.get_extra("listen_transcript")
            ):
                if (
                    event.is_private_chat()
                    or str(event.get_sender_id()) == OWNER
                    or addressed_group(event, "", SELF_QQ)
                ):
                    event.message_str = PURE_FACE_PLACEHOLDER
        except Exception as exc:
            logger.debug("emoji inbound parse error: %r", exc)

    @filter.on_llm_request(priority=-120)
    async def explain_faces(self, event: AstrMessageEvent, req) -> None:
        """Strictly priority=-120 (after day_memory priority=-110).

        Chains EmojiTransientView around any existing req._transient_wire_options without touching
        req.system_prompt, req.extra_user_content_parts, run_context.messages, or compressor inputs.
        """
        try:
            seen, _, _, _ = parse_event_emojis(event)
            if not seen:
                return

            prev_wire = getattr(req, "_transient_wire_options", None)
            cached_anchor: dict[str, object] = {}

            def wire_for_provider(provider: object) -> dict:
                inner_opts: dict = {}
                if callable(prev_wire):
                    try:
                        res = prev_wire(provider)
                        if isinstance(res, dict):
                            inner_opts = dict(res)
                    except Exception:
                        inner_opts = {}

                if not getattr(provider, "supports_transient_view", False):
                    self._warn_unsupported_once(provider)
                    if self.fallback_on_unsupported:
                        extra = getattr(req, "extra_user_content_parts", None)
                        if isinstance(extra, list):
                            note_text = build_note_line(seen)
                            if not any(getattr(p, "text", None) == note_text for p in extra):
                                extra.append(TextPart(text=note_text).mark_as_temp())
                    return inner_opts

                # Lazily capture final post-prepare_request_images / post-reset anchor on step 1
                if not cached_anchor:
                    cached_anchor["expected_idx"] = (
                        (1 if getattr(req, "system_prompt", None) else 0)
                        + len(getattr(req, "contexts", None) or [])
                    )
                    cached_anchor["prompt_anchor"] = (getattr(req, "prompt", None) or "").strip()
                    cached_anchor["has_inbound_image"] = bool(getattr(req, "image_urls", None))

                inner_view = inner_opts.get("transient_view")
                outer_view = EmojiTransientView(
                    notes=seen,
                    expected_idx=int(cached_anchor["expected_idx"]),
                    prompt_anchor=str(cached_anchor["prompt_anchor"]),
                    has_inbound_image=bool(cached_anchor["has_inbound_image"]),
                    inner_view=inner_view,
                )
                inner_opts["transient_view"] = outer_view
                return inner_opts

            req._transient_wire_options = wire_for_provider
        except Exception as exc:
            logger.debug("emoji transient wire setup error: %r", exc)
