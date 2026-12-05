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
import json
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
                _dbg("主人说话，免点名放行: %s" % (event.message_str or "")[:30])
                return

            text = (event.message_str or "").strip()
            if not text:
                return

            if addressed_group(event, text, SELF):
                _dbg("接（被点名/名字）: %s" % text[:30])
                return

            # 2026-11-09 修审计 27：缓存按「会话 + 文字」存，别让两个群的同一句话串判定。
            umo = getattr(event, "unified_msg_origin", "") or ""
            key = (umo, text)
            verdict = _cache.get(key)
            if not verdict or time.time() - verdict[1] > 600:
                verdict = (await self._who(text, event), time.time())
                _cache[key] = verdict
                if len(_cache) > 300:
                    _cache.clear()
            who = verdict[0]
            _dbg("判为 %s: %s" % (who, text[:30]))

            if who == "her":
                # 叫的是另一个闺女，不是她——除非同时点了她的名字
                if any(n in text for n in OTHER_AI_NAMES):
                    _dbg("判 her 但叫的是伙伴Bot → 改判 others: %s" % text[:24])
                    who = "others"
                else:
                    return

            # 听：偶尔给她插一句的机会
            if random.random() < INTERJECT_RATE:
                hint = ("\n[这句不是说给你的，你只是在旁边听着。想插就说一句**有内容**的话（一句判断、一句玩笑都行）；说不出来就继续听——**别用「嗯」「哦」当存在感**，那不算说话。]")
                event.message_str = (event.message_str or "").strip() + hint
                _dbg("听→放行一次（插话机会）")
                return

            event.stop_event()
        except Exception as e:
            _dbg("出错: %r" % (e,))

    async def _who(self, text: str, event) -> str:
        aliases = "、".join(IDS.wake_names) or IDS.bot_name
        prompt = (
            f"这个群里有几个人：{IDS.bot_name}（也叫{aliases}）、伙伴Bot（另一个机器人，不是{IDS.bot_name}）、"
            "以及几个人类。判断下面这条消息是说给谁的。只回一个词：\n"
            f"- her：在跟「{IDS.bot_name}」说话，或者点了她的名字\n"
            "- others：在跟别人说话（包括叫「伙伴Bot」的），或者群里其他人之间在聊\n"
            "- all：泛泛而谈、对所有人说、没有特定对象\n\n"
            f"消息：{text}"
        )
        try:
            provider = self.context.get_using_provider(umo=event.unified_msg_origin)
            if provider is None:
                return "her"
            resp = await provider.text_chat(prompt=prompt, contexts=[])
            out = (getattr(resp, "completion_text", "") or "").strip().lower()
            for key in ("her", "others", "all"):
                if key in out:
                    return key
            return "her"
        except Exception as e:
            _dbg("判官出错，默认接: %r" % (e,))
            return "her"
