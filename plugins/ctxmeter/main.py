"""ctxmeter：量上下文。

每次 LLM 请求前后各记一份：
- 请求侧：system_prompt / 上下文条数 / prompt 的估算 token
- 响应侧：usage（provider 给了就用真的；没给就留空）

写 ./runtime/astrbot/data/ctx\\YYYY-MM-DD.jsonl，一行一次。
另写一份汇总 ctx\\summary.json：今天最大一次、当天次数、最近一次。

估算口径：中文按 1 字≈0.6 token（保守偏高），英文按 4 字符≈1 token。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import uuid
from data.plugins._jingjing_tokens import estimate as _est
import io
import json
import os
import time

from astrbot.api import star
from astrbot.api.event import AstrMessageEvent, filter

DIR = str(PATHS.astrbot_data / "ctx")
SUMMARY = os.path.join(DIR, "summary.json")
_EVENT_SLOT = "_yue_ctx_estimate_v2"


def _log_path() -> str:
    return os.path.join(DIR, time.strftime("%Y-%m-%d") + ".jsonl")


def _usage_of(resp) -> dict:
    usage = getattr(resp, "usage", None)
    if usage is None:
        return {}
    def number(*keys):
        for key in keys:
            val = usage.get(key) if isinstance(usage, dict) else getattr(usage, key, None)
            if type(val) is int and val >= 0:
                return val
        return None
    hit, miss = number("input_cached", "prompt_cache_hit_tokens"), number("input_other", "prompt_cache_miss_tokens")
    prompt = number("input", "prompt_tokens", "input_tokens")
    if prompt is None and hit is not None and miss is not None:
        prompt = hit + miss
    output = number("output", "completion_tokens", "output_tokens")
    total = number("total", "total_tokens")
    if total is None and prompt is not None and output is not None:
        total = prompt + output
    return {k: v for k, v in (
        ("prompt_tokens",prompt), ("completion_tokens",output), ("total_tokens",total),
        ("input_cached",hit), ("input_other",miss),
    ) if v is not None}


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        try:
            os.makedirs(DIR, exist_ok=True)
        except OSError:
            pass

    @filter.on_llm_request()
    async def before(self, event: AstrMessageEvent, req) -> None:
        try:
            # The event owns this one estimate; cancelled requests cannot consume another event.
            setattr(event, _EVENT_SLOT, None)
            sp = req.system_prompt or ""
            ctx_tokens = _est(req.contexts or [])
            item = {
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "umo": event.unified_msg_origin,
                "request_id": uuid.uuid4().hex[:16],
                "req_system": _est(sp),
                "req_media_est": 1024 * len(getattr(req, "image_urls", None) or []),
                "req_contexts": len(req.contexts or []),
                "req_context_tokens": ctx_tokens,
                "req_prompt": _est(req.prompt or ""),
            }
            item["req_est_total"] = item["req_system"] + item["req_context_tokens"] + item["req_prompt"]
            item["req_est_total"] += item["req_media_est"]
            setattr(event, _EVENT_SLOT, item)
        except Exception:
            pass

    @filter.on_llm_response()
    async def after(self, event: AstrMessageEvent, resp) -> None:
        try:
            item = getattr(event, _EVENT_SLOT, None)
            setattr(event, _EVENT_SLOT, None)
            if item is None:
                item = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "umo": event.unified_msg_origin,
                        "correlation":"unpaired"}
            else:
                item["correlation"]="event"
            item["usage_scope"]="agent_response"
            item["usage"] = _usage_of(resp)
            if "prompt_tokens" in item["usage"]:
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
                with io.open(SUMMARY, encoding="utf-8") as f:
                    s = json.load(f)
            day = time.strftime("%Y-%m-%d")
            if s.get("day") != day:
                s = {"day": day, "count": 0, "max_request": 0}
            for metric in ("real_input", "req_est_total"):
                if metric in item:
                    s["max_"+metric] = max(s.get("max_"+metric, 0), item[metric])
            s["last_source"] = "response" if "real_input" in item else "estimate" if "req_est_total" in item else "unknown"
            s["missing_input"] = s.get("missing_input", 0) + int("real_input" not in item)
            v = item.get("real_input", item.get("req_est_total", 0))
            s["count"] += 1
            s["max_request"] = max(s.get("max_request", 0), v)
            s["last"] = v
            s["last_ts"] = item.get("ts")
            tmp = SUMMARY+".new"
            with io.open(tmp, "w", encoding="utf-8") as f:
                json.dump(s, f)
            os.replace(tmp, SUMMARY)
        except Exception:
            pass
