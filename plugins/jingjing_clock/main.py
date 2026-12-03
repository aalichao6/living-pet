"""Attach the current clock to the QQ turn, without saving clock metadata."""

from astrbot.api import star
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from astrbot.core.agent.message import TextPart

from data.plugins._jingjing_clock import (
    CLOCK_PREFIX,
    CLOCK_RULE,
    clean_qq_history,
    clock_text,
    without_native_clock,
)


class Main(star.Star):
    @filter.on_llm_request(priority=-100)
    async def add_clock(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        if event.get_platform_id() != "qq" or event.get_platform_name() != "aiocqhttp":
            return

        req.contexts = clean_qq_history(req.contexts)
        parts = [
            part for part in req.extra_user_content_parts
            if not (
                isinstance(part, TextPart) and part._no_save and part.text.startswith(CLOCK_PREFIX)
            )
        ]
        req.extra_user_content_parts = without_native_clock(parts)
        req.extra_user_content_parts.append(TextPart(text=clock_text()).mark_as_temp())
        if CLOCK_RULE not in (req.system_prompt or ""):
            req.system_prompt = "\n\n".join(part for part in (req.system_prompt, CLOCK_RULE) if part)
