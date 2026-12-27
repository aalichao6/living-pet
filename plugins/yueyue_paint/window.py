"""一次画画的总可用时间，同时照顾保存、回看和分享。"""
import asyncio
import logging
import time

logger = logging.getLogger(__name__)

class PaintClock:
    def __init__(self, total, *, material=False):
        self.start = time.monotonic()
        self.total = max(1., min(float(total),180.))
        self.end = self.start + self.total - min(4., self.total*.05)
        self.generate_end = self.end - (6. if material else min(28.,self.total*.18))
        self.timings = {}

    def left(self, generation=False):
        return max(0., (self.generate_end if generation else self.end)-time.monotonic())

    async def call(self, name, fn, *, generation=False, hold=0., cap=180., minimum=.05):
        amount = min(cap, self.left(generation)-hold)
        if amount < minimum:
            raise TimeoutError("no_stage_time")
        start = time.monotonic()
        flag = "error"
        try:
            async with asyncio.timeout(amount):
                result = await fn()
            flag = "ok"
            return result
        except TimeoutError:
            flag = "timeout"
            raise
        except asyncio.CancelledError:
            flag = "cancelled"
            raise
        finally:
            ms = int(1000*(time.monotonic()-start))
            self.timings[name] = (flag, ms)
            try:
                logger.info("yueyue_paint stage=%s status=%s ms=%d",name,flag,ms)
            except Exception:
                pass


async def generation(cfg, name, fn, hold=0., cap=155.):
    clock = cfg.get("_paint_clock")
    if not clock:
        return await fn()
    return await clock.call(name,fn,generation=True,hold=hold,cap=cap,minimum=5.)
