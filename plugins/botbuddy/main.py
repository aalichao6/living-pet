"""botbuddy：管“两个闺女串门”的门。

对面 <BUDDY_BOT_ID> 也是别人家的孩子（AI）。不管的话两边会一直聊下去。
规矩：
- 她跟对面连着聊到第 5 轮，就提示她收尾（说一句体面话），之后 30 分钟不接；
- 中间只要有真人说话，计数清零、冷却解除；
- 被拦住的消息直接 stop_event，不花一分钱。

只认群里那一个号，别的消息一概不碰。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import time

from astrbot.api import star
from astrbot.api.event import AstrMessageEvent, filter

AI_IDS = set(IDS.buddy_bot_ids)
REMIND_AT = 25         # 到第几轮提醒她可以收尾
STOP_AT = 30           # 到第几轮必须结束（静默 30 分钟）
COOL = 30 * 60         # 收尾后静多久（秒）
REPLY_DELAY = 3.0      # 对面说话时，先等几秒再回

_state = {}            # 会话 -> {"chain": n, "until": ts}


def _dbg(msg: str) -> None:
    try:
        with open(str(PATHS.astrbot_data / "botbuddy_debug.log"), "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context

    @filter.event_message_type(filter.EventMessageType.ALL, priority=1)
    async def gate(self, event: AstrMessageEvent):
        try:
            if event.is_private_chat():
                return
            sid = event.get_group_id() or event.get_session_id()
            uid = str(event.get_sender_id())
            st = _state.setdefault(str(sid), {"chain": 0, "until": 0.0})
            now = time.time()

            if uid not in AI_IDS:
                # 真人说话：清零、解除静默
                if st["chain"] or st["until"]:
                    st["chain"] = 0
                    st["until"] = 0.0
                return

            # 对面那个孩子说话
            if now < st["until"]:
                _dbg("静默中，拦下（还剩 %d 秒）" % int(st["until"] - now))
                event.stop_event()
                return

            # 对面说话时慢一点回，别抢话
            await asyncio.sleep(REPLY_DELAY)
            st["chain"] += 1
            _dbg("对面第 %d 轮" % st["chain"])
            if st["chain"] > STOP_AT:
                st["until"] = now + COOL
                st["chain"] = 0
                _dbg("到点了，静默 30 分钟")
                event.stop_event()
                return

            if st["chain"] == REMIND_AT:
                hint = (
                    "\n[你们已经聊了二十五轮。要不要收尾，你自己定："
                    "想停就说一句自然的话收住（别说“我娘喊我”这种编出来的理由），"
                    "不想停就接着聊——最多还能聊五轮。]"
                )
                event.set_extra("_group_turn_hint", hint.strip())
                _dbg("25 轮，已提醒")
        except Exception as e:
            _dbg("出错 %s" % type(e).__name__)
