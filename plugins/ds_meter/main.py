"""AstrBot lifecycle hooks for non-invasive DeepSeek per-attempt metering."""

from __future__ import annotations

import logging
from typing import Any
import uuid

from astrbot.api import star
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from astrbot.core.cron.events import CronMessageEvent

from .meter import (
    DATA_DIR,
    AttemptRecorder,
    set_turn_context,
    unwrap_provider_instance,
    wrap_provider_instance,
)

logger = logging.getLogger(__name__)


def _classify_event_entry(event: AstrMessageEvent) -> str:
    try:
        if isinstance(event, CronMessageEvent):
            return "cron"
        if event.get_platform_id() == "qq":
            return "qq_private" if event.is_private_chat() else "qq_group"
        if event.get_platform_id() == "numen":
            return "minecraft"
    except Exception:
        pass
    return "other"


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        super().__init__(context)
        self.recorder = AttemptRecorder(DATA_DIR)
        self._wrapped_insts: list[Any] = []
        self._orig_load_provider: Any = None

    def _scan_and_wrap_all(self) -> int:
        pm = getattr(self.context, "provider_manager", None)
        if pm is None:
            return 0
        count = 0
        candidates: list[Any] = []
        get_insts = getattr(pm, "get_insts", None)
        if callable(get_insts):
            candidates.extend(get_insts() or [])
        inst_map = getattr(pm, "inst_map", None)
        if isinstance(inst_map, dict):
            for v in inst_map.values():
                if v not in candidates:
                    candidates.append(v)
        for inst in candidates:
            try:
                if wrap_provider_instance(inst, self.recorder):
                    self._wrapped_insts.append(inst)
                    count += 1
            except Exception as exc:
                logger.warning("ds_meter: wrap failed (%s)", type(exc).__name__)
        return count

    def _hook_provider_manager(self) -> None:
        pm = getattr(self.context, "provider_manager", None)
        if pm is None:
            return
        cur_load = getattr(pm, "load_provider", None)
        if not callable(cur_load) or getattr(cur_load, "_ds_meter_hooked", False):
            return
        self._orig_load_provider = cur_load
        plugin_self = self

        async def hooked_load_provider(provider_config: dict) -> None:
            await cur_load(provider_config)
            try:
                plugin_self._scan_and_wrap_all()
            except Exception as exc:
                logger.warning("ds_meter: post-load wrap failed (%s)", type(exc).__name__)

        hooked_load_provider._ds_meter_hooked = True  # type: ignore[attr-defined]
        hooked_load_provider._ds_meter_orig = cur_load  # type: ignore[attr-defined]
        pm.load_provider = hooked_load_provider

    def _unhook_provider_manager(self) -> None:
        pm = getattr(self.context, "provider_manager", None)
        if pm is not None:
            cur_load = getattr(pm, "load_provider", None)
            orig = getattr(cur_load, "_ds_meter_orig", None) or self._orig_load_provider
            if getattr(cur_load, "_ds_meter_hooked", False) and orig is not None:
                pm.load_provider = orig
        self._orig_load_provider = None

    async def initialize(self) -> None:
        try:
            self._hook_provider_manager()
            n = self._scan_and_wrap_all()
            logger.info("ds_meter initialized (wrapped_existing=%d)", n)
        except Exception as exc:
            logger.warning("ds_meter initialize skipped (%s)", type(exc).__name__)

    @filter.on_astrbot_loaded()
    async def on_loaded(self) -> None:
        try:
            self._hook_provider_manager()
            n = self._scan_and_wrap_all()
            logger.info("ds_meter on_astrbot_loaded sweep (newly_wrapped=%d)", n)
        except Exception as exc:
            logger.warning("ds_meter on_loaded skipped (%s)", type(exc).__name__)

    @filter.on_llm_request(priority=900)
    async def mark_foreground_turn(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        try:
            corr_id = event.get_extra("_ds_meter_corr_id")
            if not corr_id:
                corr_id = uuid.uuid4().hex[:12]
                event.set_extra("_ds_meter_corr_id", corr_id)
            entry = _classify_event_entry(event)
            set_turn_context(entry=entry, purpose="chat", corr_id=corr_id)
        except Exception:
            pass

    async def terminate(self) -> None:
        try:
            self._unhook_provider_manager()
            pm = getattr(self.context, "provider_manager", None)
            all_insts = list(self._wrapped_insts)
            if pm is not None:
                for inst in (getattr(pm, "get_insts", lambda: [])() or []):
                    if inst not in all_insts:
                        all_insts.append(inst)
            for inst in all_insts:
                try:
                    unwrap_provider_instance(inst)
                except Exception:
                    pass
            self._wrapped_insts.clear()
        except Exception as exc:
            logger.warning("ds_meter terminate warning (%s)", type(exc).__name__)
