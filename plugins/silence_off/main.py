"""silence：群里该不该接话，先判一下。

顺序：
1. 被 @ / 被引用 / 提到配置的唤醒名（IDS.wake_names） → 一定接；
2. 其余 → 判断这句话是否说给当前角色（IDS.bot_name），无关就 stop_event；
3. 另一个闺女说话时交给 botbuddy。

只对群消息生效；私聊一概不碰。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import time

from astrbot.api import star
from astrbot.api.event import AstrMessageEvent, filter
from data.plugins._jingjing_access import OWNER, addressed_group

SELF = IDS.bot_qq
OTHER_AI = next(iter(IDS.buddy_bot_ids), "")
_cache = {}            # 文本 -> (判断结果, 时间)


def _dbg(msg: str) -> None:
    try:
        with open(str(PATHS.astrbot_data / "silence_debug.log"), "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context

    @filter.event_message_type(filter.EventMessageType.ALL, priority=1)
    async def judge(self, event: AstrMessageEvent):
        try:
            # 2026-11-09 修审计 27：ear 在的时候由它判，这里不再重复花一次云端判定。
            try:
                meta = self.context.get_registered_star("ear")
                if getattr(meta, "activated", False):
                    return
            except Exception:
                pass
            if event.is_private_chat():
                return
            uid = str(event.get_sender_id())
            if uid in (SELF, OWNER):
                # 2026-11-17：主人免点名直通，跟 ear 那边同一条规则（这里是 ear 不在时的兜底）。
                return
            if uid == OTHER_AI:
                return      # 交给 botbuddy
            text = (event.message_str or "").strip()
            if addressed_group(event, text, SELF):
                _dbg("被点名或引用，放行")
                return
            if not text:
                return

            # 2026-11-09 修审计 27：缓存按「会话 + 文字」存。
            umo = getattr(event, "unified_msg_origin", "") or ""
            ckey = (umo, text)
            cached = _cache.get(ckey)
            if cached and time.time() - cached[1] < 600:
                verdict = cached[0]
                _dbg("用缓存判断: %s" % verdict)
            else:
                verdict = await self._ask(text, event)
                _cache[ckey] = (verdict, time.time())
                if len(_cache) > 200:
                    _cache.clear()

            if not verdict:
                _dbg("无关，沉默: %s" % text[:30])
                event.stop_event()
        except Exception as e:
            _dbg("出错: %r" % (e,))

    async def _ask(self, text: str, event) -> bool:
        """问一句：这话跟当前角色有关吗？返回 True=有关。"""
        aliases = "、".join(IDS.wake_names) or IDS.bot_name
        prompt = (
            f"下面是一句群聊消息。判断它是不是在对{IDS.bot_name}（唤醒称呼：{aliases}）说话。"
            "只回一个字：1（在对她说）或 0（在跟别人说或没有特定对象）。\n\n"
            f"消息：{text}"
        )
        try:
            provider = self.context.get_using_provider(umo=event.unified_msg_origin)
            if provider is None:
                return True
            resp = await provider.text_chat(prompt=prompt, contexts=[])
            out = (getattr(resp, "completion_text", "") or "").strip()
            return not out.startswith("0")
        except Exception as e:
            _dbg("判官出错，默认放行: %r" % (e,))
            return True
