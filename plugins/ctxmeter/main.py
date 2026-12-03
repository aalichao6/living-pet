"""ctxmeter：量上下文。

每次 LLM 请求前后各记一份：
- 请求侧：system_prompt / 上下文条数 / prompt 的估算 token
- 响应侧：usage（provider 给了就用真的；没给就留空）

写 ./runtime/astrbot/data/ctx\\YYYY-MM-DD.jsonl，一行一次。
另写一份汇总 ctx\\summary.json：今天最大一次、当天次数、最近一次。

估算口径：中文按 1 字≈0.6 token（保守偏高），英文按 4 字符≈1 token。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import datetime
import io
import json
import os
import time

from astrbot.api import star
from astrbot.api.event import AstrMessageEvent, filter

DIR = str(PATHS.astrbot_data / "ctx")
SUMMARY = os.path.join(DIR, "summary.json")
_pending = {}


def _est(text: str) -> int:
    if not text:
        return 0
    cn = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cn
    return int(cn * 0.6 + other / 4)


def _log_path() -> str:
    return os.path.join(DIR, time.strftime("%Y-%m-%d") + ".jsonl")


def _usage_of(resp) -> dict:
    u = getattr(resp, "usage", None)
    if not u:
        return {}
    if isinstance(u, dict):
        return u
    out = {}
    for k in ("prompt_tokens", "completion_tokens", "total_tokens", "input_tokens", "output_tokens"):
        if hasattr(u, k):
            out[k] = getattr(u, k)
    return out


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        os.makedirs(DIR, exist_ok=True)

    @filter.on_llm_request()
    async def before(self, event: AstrMessageEvent, req) -> None:
        try:
            sp = req.system_prompt or ""
            ctx_tokens = sum(_est(c if isinstance(c, str) else str(c)) for c in (req.contexts or []))
            item = {
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "umo": event.unified_msg_origin,
                "req_system": _est(sp),
                "req_contexts": len(req.contexts or []),
                "req_context_tokens": ctx_tokens,
                "req_prompt": _est(req.prompt or ""),
            }
            item["req_est_total"] = item["req_system"] + item["req_context_tokens"] + item["req_prompt"]
            _pending[id(req)] = item
        except Exception:
            pass

    @filter.on_llm_response()
    async def after(self, event: AstrMessageEvent, resp) -> None:
        try:
            # 找对应的请求记录（取最近一条未完成的）
            item = None
            for k in list(_pending.keys()):
                item = _pending.pop(k)
                break
            if item is None:
                item = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "umo": event.unified_msg_origin}
            item["usage"] = _usage_of(resp)
            if item["usage"].get("prompt_tokens"):
                item["real_input"] = item["usage"]["prompt_tokens"]
            with io.open(_log_path(), "a", encoding="utf-8") as f:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
            self._bump(item)
        except Exception:
            pass

    def _bump(self, item: dict) -> None:
        try:
            s = {}
            if os.path.isfile(SUMMARY):
                s = json.load(io.open(SUMMARY, encoding="utf-8"))
            day = time.strftime("%Y-%m-%d")
            if s.get("day") != day:
                s = {"day": day, "count": 0, "max_request": 0}
            v = item.get("real_input") or item.get("req_est_total", 0)
            s["count"] += 1
            s["max_request"] = max(s.get("max_request", 0), v)
            s["last"] = v
            s["last_ts"] = item.get("ts")
            json.dump(s, io.open(SUMMARY, "w", encoding="utf-8"))
        except Exception:
            pass
