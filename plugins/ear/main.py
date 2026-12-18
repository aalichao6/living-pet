"""ear：判断“这句话是说给谁的”，决定接、听、还是偶尔插一句。

规则：
1. @ 她 / 引用她 / 提到配置的唤醒名（IDS.wake_names） → 接（不花钱判）；
2. 其余交给一次小判断，输出三类：
   - her    在跟她说话 / 在点她   → 接
   - others 别人之间在聊           → 听（stop_event，不唤起大模型）
   - all    泛泛而谈、没有特定对象 → 听
3. “听”的消息有 10% 概率放行一次，并提示她“只是听着，想插一句就短一句”。
4. 私聊、她自己说的话、另一个闺女（<BUDDY_BOT_ID>，归 botbuddy 管）都不碰。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import re
from collections import Counter
from contextlib import ExitStack
import uuid
import random
import time

from astrbot.api import star
from astrbot.api.event import AstrMessageEvent, filter
from data.plugins._jingjing_access import OWNER, addressed_group

SELF = IDS.bot_qq
OTHER_AI = next(iter(IDS.buddy_bot_ids), "")
OTHER_AI_NAMES = ("伙伴Bot", "满儿")      # 另一个闺女，叫这个名字不是在叫她
INTERJECT_RATE = 0.10
_cache = {}
_stats = Counter()


def _count(outcome):
    _stats[outcome] += 1
    _dbg("群聊判定 " + outcome)


def _event_key(event, uid):
    """同文无关。只有能定位原平台、群、发送者和消息编号的投递才能去重。"""
    try:
        obj = event.message_obj
        raw = getattr(obj, "raw_message", None)
        mid = raw.get("message_id") if isinstance(raw, dict) else getattr(obj,"message_id",None)
        pid, gid = event.get_platform_id(), event.get_group_id()
        if (not pid or not gid or not uid or type(mid) not in (str, int)
                or not re.fullmatch(r"-?[0-9]{1,32}", str(mid)) or not int(mid)):
            return None
        return str(pid), str(gid), uid, str(int(mid))
    except Exception:
        return None


def _first_delivery(key):
    if key is None:
        return True
    # check + claim 不跨 await；含正在判断的重复投递。内存只留编号及到期时刻。
    now = time.monotonic()
    while _cache:
        oldest = next(iter(_cache))
        if _cache[oldest] > now:
            break
        _cache.pop(oldest)
    if key in _cache:
        return False
    if len(_cache) >= 300:
        _cache.pop(next(iter(_cache)))
    _cache[key] = now + 600
    return True


def _dbg(msg: str) -> None:
    try:
        with open(str(PATHS.astrbot_data / "ear_debug.log"), "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context

    @filter.event_message_type(filter.EventMessageType.ALL, priority=1)
    async def listen(self, event: AstrMessageEvent):
        try:
            if event.is_private_chat():
                return
            uid = str(event.get_sender_id())
            if uid in (SELF, OTHER_AI):
                return

            # 2026-11-17：主人随口说一句也该听得见。以前这条直通在 silence 那边，
            # silence 让位给 ear 之后掉了——没点名的话被模型判成 others 就整句拦掉。
            if uid == OWNER:
                _count("owner_bypass")
                return

            text = (event.message_str or "").strip()
            if not text:
                return

            if addressed_group(event, text, SELF):
                _count("addressed_bypass")
                return

            key = _event_key(event, uid)
            if not _first_delivery(key):
                _count("duplicate")
                event.stop_event()
                return
            if key is None:
                _count("no_id")
            who = await self._who(text, event)
            if who not in ("her", "others", "all"):
                _count("unknown")
                event.stop_event()
                return
            _count("verdict_" + who)

            if who == "her":
                # 叫的是另一个闺女，不是她——除非同时点了她的名字
                if any(n in text for n in OTHER_AI_NAMES):
                    _dbg("改判 others")
                    who = "others"
                else:
                    return

            # 听：偶尔给她插一句的机会
            if random.random() < INTERJECT_RATE:
                hint = ("\n[这句不是说给你的，你只是在旁边听着。想插就说一句**有内容**的话（一句判断、一句玩笑都行）；说不出来就继续听——**别用「嗯」「哦」当存在感**，那不算说话。]")
                event.set_extra("_group_turn_hint", hint.strip())
                _dbg("听→放行一次（插话机会）")
                return

            event.stop_event()
        except Exception as e:
            _dbg("判断失败 %s" % type(e).__name__)
            event.stop_event()

    async def _who(self, text: str, event) -> str:
        wake_hint = "、".join(IDS.wake_names) if IDS.wake_names else IDS.bot_name
        prompt = (
            f"这个群里有几个人：{IDS.bot_name}（唤醒称呼：{wake_hint}）、伙伴Bot（另一个 AI，不是{IDS.bot_name}）、"
            "以及几个人类。判断下面这条消息是说给谁的。只回一个词：\n"
            f"- her：在跟「{IDS.bot_name}」说话，或者点了她的名字\n"
            "- others：在跟别人说话（包括叫「伙伴Bot」的），或者群里其他人之间在聊\n"
            "- all：泛泛而谈、对所有人说、没有特定对象\n\n"
            f"消息：{text}"
        )
        try:
            provider = self.context.get_using_provider(umo=event.unified_msg_origin)
            if provider is None:
                return "unknown"
            # 统计挂接失败时仍只请求一次，退出失败也不重跑已完成的判定。
            scope = ExitStack()
            try:
                from data.plugins.ds_meter.meter import meter_scope
                scope.enter_context(meter_scope(entry="ear", purpose="group_address", corr_id=uuid.uuid4().hex[:12]))
            except Exception:
                _count("meter_unavailable")
            try:
                _count("judge")
                resp = await provider.text_chat(prompt=prompt, contexts=[])
            finally:
                try:
                    scope.close()
                except Exception:
                    _count("meter_exit_error")
            out = (getattr(resp, "completion_text", "") or "").strip().lower()
            # others 内含 her，只允许完整判定词。
            return out if out in ("her", "others", "all") else "unknown"
        except Exception as exc:
            _dbg("判断不可用 %s" % type(exc).__name__)
            return "unknown"

    @filter.on_llm_request(priority=-125)
    async def group_hint(self, event: AstrMessageEvent, req):
        """群聊提示只加到本次发送副本，保留原有临时视图链。"""
        if event.is_private_chat():
            return
        note = event.get_extra("_group_turn_hint")
        if not note:
            return
        previous = getattr(req, "_transient_wire_options", None)
        anchor = {}
        def options(provider):
            try:
                base = previous(provider) if callable(previous) else {}
            except Exception:
                # 无法保留既有链时不再加群聊提示。
                return {}
            if not isinstance(base,dict) or not getattr(provider, "supports_transient_view", False):
                return base
            try:
                from data.plugins.emoji.wire import EmojiTransientView, opening, closing

                class GroupHint(EmojiTransientView):
                    def project(self, payload):
                        messages = payload.get("messages")
                        if not isinstance(messages, list):
                            return payload, None
                        idx = self.locate_inbound_user(messages)
                        if idx is None:
                            return payload, None
                        row = messages[idx]
                        content = row.get("content")
                        if isinstance(content,str):
                            content = [{"type":"text","text":content}]
                        if not isinstance(content,list):
                            return payload, None
                        nonce = uuid.uuid4().hex
                        block = f"{opening(nonce)}\n{note}\n{closing(nonce)}"
                        copy = list(messages)
                        copy[idx] = dict(row, content=[*content, {"type":"text","text":block}])
                        return dict(payload, messages=copy), (nonce,note)

                # 首次发送时图片准备和对话重置已完成。工具续问不能改变原始入站锚点。
                if not anchor:
                    anchor.update(expected_idx=len(req.contexts or [])+bool(req.system_prompt),
                                  prompt_anchor=(req.prompt or "").strip(),
                                  has_inbound_image=bool(getattr(req, "image_urls", None)))
                view = GroupHint(notes=(note,), **anchor, inner_view=base.get("transient_view"))
                return dict(base, transient_view=view)
            except Exception:
                return base
        req._transient_wire_options = options
