"""Core per-attempt metering wrapper, usage extraction, and cost/summary helpers."""

from __future__ import annotations

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import inspect
import json
import logging
import os
from pathlib import Path
import sys
import time
from typing import Any
from urllib.parse import urlsplit
import uuid

logger = logging.getLogger(__name__)

BEIJING = timezone(timedelta(hours=8))
DATA_DIR = PATHS.astrbot_data / "ds_meter"

# DeepSeek official standard API pricing (CNY per 1M tokens, v3 / chat reference; version-tagged)
PRICE_VERSION = "deepseek-cny-v2026"
PRICING_CNY_PER_1M: dict[str, dict[str, float]] = {
    "default": {"hit": 0.2, "miss": 2.0, "output": 3.0},
    "deepseek-reasoner": {"hit": 0.4, "miss": 4.0, "output": 16.0},
}

_call_ctx: ContextVar[dict[str, str] | None] = ContextVar("ds_meter_call_ctx", default=None)


@contextmanager
def meter_scope(*, entry: str = "", purpose: str = "", corr_id: str = ""):
    prev = _call_ctx.get() or {}
    merged = {
        "entry": entry or prev.get("entry", ""),
        "purpose": purpose or prev.get("purpose", ""),
        "corr_id": corr_id or prev.get("corr_id", "") or uuid.uuid4().hex[:12],
    }
    tok = _call_ctx.set(merged)
    try:
        yield merged
    finally:
        _call_ctx.reset(tok)


def set_turn_context(entry: str, purpose: str = "", corr_id: str = "") -> dict[str, str]:
    ctx = {
        "entry": entry,
        "purpose": purpose,
        "corr_id": corr_id or uuid.uuid4().hex[:12],
    }
    _call_ctx.set(ctx)
    return ctx


def _infer_entry_and_purpose() -> tuple[str, str, str]:
    """Combine explicit ContextVar with lightweight call-stack inspection."""
    ctx = _call_ctx.get() or {}
    entry = ctx.get("entry", "")
    purpose = ctx.get("purpose", "")
    corr_id = ctx.get("corr_id", "")

    # Walk current stack frames (lightweight sys._getframe loop, no inspect.stack() disk I/O!)
    saw_own_time = False
    detected_purpose = ""
    f = sys._getframe(1)
    depth = 0
    while f is not None and depth < 48:
        code = f.f_code
        fn = (code.co_filename or "").replace("\\", "/").lower()
        func = code.co_name
        if "/own_time/" in fn:
            saw_own_time = True
            if not detected_purpose and func == "_run":
                detected_purpose = "own_select"
        elif "context/compressor.py" in fn:
            detected_purpose = "llm_compress"
        elif func == "_resolve_tool_exec" and "tool_loop_agent_runner.py" in fn:
            detected_purpose = "tool_requery"
        elif "/plugins/bili/" in fn and not detected_purpose:
            detected_purpose = "bili"
        elif "/plugins/workspace/" in fn and not detected_purpose:
            detected_purpose = "workspace"
        elif "/plugins/jingjing_room/" in fn and not detected_purpose:
            detected_purpose = "room"
        elif "/plugins/heartbeat/" in fn and not detected_purpose:
            detected_purpose = "heartbeat"
        elif "/plugins/sieve/" in fn and not detected_purpose:
            detected_purpose = "sieve"
        elif "/plugins/letter/" in fn and not detected_purpose:
            detected_purpose = "letter"
        elif "tool_loop_agent_runner.py" in fn and not detected_purpose:
            detected_purpose = "chat"
        f = f.f_back
        depth += 1

    if saw_own_time and not entry:
        entry = "own_time"
    if not entry:
        entry = "other" if detected_purpose in ("heartbeat", "sieve") else "unclassified"
    if detected_purpose and (not purpose or purpose == "chat"):
        # e.g., llm_compress or tool_requery inside a qq_private turn overrides generic "chat"
        purpose = detected_purpose
    if not purpose:
        purpose = "own_select" if saw_own_time else "unclassified"
    if not corr_id:
        corr_id = uuid.uuid4().hex[:12]
    return entry, purpose, corr_id


def extract_raw_usage(usage_obj: Any) -> dict[str, Any]:
    """Extract hit/miss/output tokens from DeepSeek native fields or OpenAI compatible details."""
    if usage_obj is None:
        return {
            "hit_tokens": None,
            "miss_tokens": None,
            "output_tokens": None,
            "reasoning_tokens": None,
            "prompt_tokens": None,
            "usage_source": "missing",
        }

    raw: dict[str, Any] = {}
    if isinstance(usage_obj, dict):
        raw.update(usage_obj)
    else:
        for attr in ("prompt_tokens", "completion_tokens", "total_tokens",
                     "prompt_cache_hit_tokens", "prompt_cache_miss_tokens"):
            val = getattr(usage_obj, attr, None)
            if val is not None:
                raw[attr] = val
        extra = getattr(usage_obj, "model_extra", None)
        if isinstance(extra, dict):
            for k, v in extra.items():
                if v is not None and k not in raw:
                    raw[k] = v
        ptd = getattr(usage_obj, "prompt_tokens_details", None)
        if ptd is not None:
            raw["prompt_tokens_details"] = ptd
        ctd = getattr(usage_obj, "completion_tokens_details", None)
        if ctd is not None:
            raw["completion_tokens_details"] = ctd

    def _int_or_none(v: Any) -> int | None:
        return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None

    prompt_tok = _int_or_none(raw.get("prompt_tokens"))
    out_tok = _int_or_none(raw.get("completion_tokens"))

    reasoning_tok = None
    ctd = raw.get("completion_tokens_details")
    if isinstance(ctd, dict):
        reasoning_tok = _int_or_none(ctd.get("reasoning_tokens"))
    elif ctd is not None:
        reasoning_tok = _int_or_none(getattr(ctd, "reasoning_tokens", None))

    ds_hit = _int_or_none(raw.get("prompt_cache_hit_tokens"))
    ds_miss = _int_or_none(raw.get("prompt_cache_miss_tokens"))
    if ds_hit is not None and ds_miss is not None:
        return {
            "hit_tokens": ds_hit,
            "miss_tokens": ds_miss,
            "output_tokens": out_tok,
            "reasoning_tokens": reasoning_tok,
            "prompt_tokens": prompt_tok if prompt_tok is not None else (ds_hit + ds_miss),
            "usage_source": "deepseek_native",
        }

    ptd = raw.get("prompt_tokens_details")
    cached = None
    if isinstance(ptd, dict):
        cached = _int_or_none(ptd.get("cached_tokens"))
    elif ptd is not None:
        cached = _int_or_none(getattr(ptd, "cached_tokens", None))

    if cached is not None and prompt_tok is not None and prompt_tok >= cached:
        return {
            "hit_tokens": cached,
            "miss_tokens": prompt_tok - cached,
            "output_tokens": out_tok,
            "reasoning_tokens": reasoning_tok,
            "prompt_tokens": prompt_tok,
            "usage_source": "openai_details",
        }

    if prompt_tok is not None or out_tok is not None:
        return {
            "hit_tokens": None,
            "miss_tokens": None,
            "output_tokens": out_tok,
            "reasoning_tokens": reasoning_tok,
            "prompt_tokens": prompt_tok,
            "usage_source": "basic_only",
        }

    return {
        "hit_tokens": None,
        "miss_tokens": None,
        "output_tokens": None,
        "reasoning_tokens": None,
        "prompt_tokens": None,
        "usage_source": "unknown",
    }


def estimate_cost_cny(model: str, hit: int | None, miss: int | None, out: int | None) -> float | None:
    if hit is None or miss is None or out is None:
        return None
    m = (model or "").lower()
    rates = PRICING_CNY_PER_1M["deepseek-reasoner"] if "reasoner" in m else PRICING_CNY_PER_1M["default"]
    cost = (hit * rates["hit"] + miss * rates["miss"] + out * rates["output"]) / 1_000_000.0
    return round(cost, 8)


class AttemptRecorder:
    """Isolated append-only JSONL writer; never raises to caller."""

    def __init__(self, root: Path = DATA_DIR) -> None:
        self.root = Path(root)

    def write_record(self, row: dict[str, Any]) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            day = str(row.get("started_at", ""))[:10]
            if len(day) != 10:
                day = datetime.now(BEIJING).strftime("%Y-%m-%d")
            path = self.root / f"attempts-{day}.jsonl"
            data = (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
            with path.open("ab") as f:
                f.write(data)
                f.flush()
        except Exception as exc:
            logger.warning("ds_meter: failed to write attempt log (%s)", type(exc).__name__)


def is_target_deepseek_provider(inst: Any) -> bool:
    if inst is None or not callable(getattr(inst, "_send_prepared", None)):
        return False
    cfg = getattr(inst, "provider_config", None) or {}
    base = str(cfg.get("api_base") or "").lower()
    pid = str(cfg.get("id") or "").lower()
    ptype = str(cfg.get("type") or "").lower()
    return "deepseek" in base or "deepseek" in pid or ptype == "openai_chat_completion"


def wrap_provider_instance(inst: Any, recorder: AttemptRecorder, *, fixed=None) -> bool:
    """Idempotently wrap inst._send_prepared; returns True if newly wrapped."""
    if not is_target_deepseek_provider(inst):
        return False
    current = getattr(inst, "_send_prepared", None)
    if getattr(current, "_ds_meter_wrapped", False):
        return False

    orig_send_prepared = inst._send_prepared

    async def metered_send_prepared(payloads: dict, transient_view: Any, **options: Any):
        attempt_id = uuid.uuid4().hex[:16]
        started_dt = datetime.now(BEIJING)
        t0 = time.monotonic()
        try:
            entry, purpose, corr_id = fixed or _infer_entry_and_purpose()
            model_name = str((payloads or {}).get("model") or getattr(inst, "get_model", lambda: "")() or "")
            is_stream = bool(options.get("stream"))
        except Exception:
            entry, purpose, corr_id, model_name, is_stream = "unclassified", "unclassified", uuid.uuid4().hex[:12], "", False

        if not is_stream:
            try:
                completion = await orig_send_prepared(payloads, transient_view, **options)
            except asyncio.CancelledError:
                _safe_record(
                    recorder, attempt_id, corr_id, model_name, started_dt, time.monotonic() - t0, None,
                    entry, purpose, False, "cancelled", None,
                )
                raise
            except Exception as exc:
                status = "timeout" if "timeout" in type(exc).__name__.lower() else f"error:{type(exc).__name__}"
                _safe_record(
                    recorder, attempt_id, corr_id, model_name, started_dt, time.monotonic() - t0, None,
                    entry, purpose, False, status, None,
                )
                raise

            elapsed = time.monotonic() - t0
            try:
                actual_model = str(getattr(completion, "model", None) or model_name)
                usage_obj = getattr(completion, "usage", None)
            except Exception:
                actual_model, usage_obj = model_name, None
            _safe_record(
                recorder, attempt_id, corr_id, actual_model, started_dt, elapsed, elapsed,
                entry, purpose, False, "ok", usage_obj,
            )
            return completion

        # Streaming path: preserve original stream iteration, cancellation, and close() semantics
        try:
            raw_stream = await orig_send_prepared(payloads, transient_view, **options)
        except asyncio.CancelledError:
            _safe_record(
                recorder, attempt_id, corr_id, model_name, started_dt, time.monotonic() - t0, None,
                entry, purpose, True, "cancelled", None,
            )
            raise
        except Exception as exc:
            status = "timeout" if "timeout" in type(exc).__name__.lower() else f"error:{type(exc).__name__}"
            _safe_record(
                recorder, attempt_id, corr_id, model_name, started_dt, time.monotonic() - t0, None,
                entry, purpose, True, status, None,
            )
            raise

        result = _metered_stream(
            raw_stream, recorder, attempt_id, corr_id, model_name, started_dt, t0, entry, purpose, prime=True
        )
        # Enter the cleanup block now, without consuming an SDK chunk. Otherwise
        # aclose before first anext silently leaks both the stream and its receipt.
        await anext(result)
        return result

    def attach_child(child, *, entry, purpose, corr_id):
        """Bind an isolated child for one request; do not register a transient model source."""
        if child is inst or getattr(inst, "_send_prepared", None) is not metered_send_prepared:
            return None
        if not wrap_provider_instance(child, recorder, fixed=(entry, purpose, corr_id)):
            return None
        installed = child._send_prepared
        def detach():
            if getattr(child, "_send_prepared", None) is installed:
                unwrap_provider_instance(child)
        return detach

    if fixed is None:
        metered_send_prepared._ds_meter_child = attach_child

    metered_send_prepared._ds_meter_wrapped = True  # type: ignore[attr-defined]
    metered_send_prepared._ds_meter_orig = orig_send_prepared  # type: ignore[attr-defined]
    inst._send_prepared = metered_send_prepared
    return True


def unwrap_provider_instance(inst: Any) -> bool:
    current = getattr(inst, "_send_prepared", None)
    orig = getattr(current, "_ds_meter_orig", None)
    if getattr(current, "_ds_meter_wrapped", False) and orig is not None:
        inst._send_prepared = orig
        return True
    return False


async def _metered_stream(
    stream: Any,
    recorder: AttemptRecorder,
    attempt_id: str,
    corr_id: str,
    model_name: str,
    started_dt: datetime,
    t0: float,
    entry: str,
    purpose: str,
    *, prime=False,
):
    ttft: float | None = None
    captured_usage: Any = None
    actual_model = model_name
    status = "incomplete"
    try:
        if prime:
            yield None
        async for chunk in stream:
            if ttft is None:
                ttft = time.monotonic() - t0
            try:
                c_model = getattr(chunk, "model", None)
                if c_model:
                    actual_model = str(c_model)
                c_usage = getattr(chunk, "usage", None)
                if c_usage is not None:
                    captured_usage = c_usage
                else:
                    choices = getattr(chunk, "choices", None)
                    if choices:
                        ch_u = getattr(choices[0], "usage", None)
                        if ch_u is not None:
                            captured_usage = ch_u
            except Exception:
                pass
            yield chunk
        status = "ok"
    except asyncio.CancelledError:
        status = "cancelled"
        raise
    except GeneratorExit:
        status = "cancelled"
        raise
    except Exception as exc:
        status = "timeout" if "timeout" in type(exc).__name__.lower() else f"error:{type(exc).__name__}"
        raise
    finally:
        try:
            close_fn = getattr(stream, "aclose", None) or getattr(stream, "close", None)
            if callable(close_fn):
                res = close_fn()
                if inspect.isawaitable(res):
                    await res
        except Exception:
            pass
        _safe_record(
            recorder, attempt_id, corr_id, actual_model, started_dt, time.monotonic() - t0, ttft,
            entry, purpose, True, status, captured_usage,
        )


def _safe_record(
    recorder: AttemptRecorder,
    attempt_id: str,
    corr_id: str,
    model: str,
    started_dt: datetime,
    elapsed: float,
    ttft: float | None,
    entry: str,
    purpose: str,
    stream: bool,
    status: str,
    usage_obj: Any,
) -> None:
    try:
        parsed = extract_raw_usage(usage_obj)
        cost = estimate_cost_cny(
            model, parsed["hit_tokens"], parsed["miss_tokens"], parsed["output_tokens"]
        )
        row = {
            "attempt_id": attempt_id,
            "corr_id": corr_id,
            "started_at": started_dt.isoformat(),
            "elapsed_ms": round(elapsed * 1000, 1),
            "ttft_ms": round(ttft * 1000, 1) if ttft is not None else None,
            "model": model,
            "stream": stream,
            "entry": entry,
            "purpose": purpose,
            "status": status,
            "prompt_cache_hit_tokens": parsed["hit_tokens"],
            "prompt_cache_miss_tokens": parsed["miss_tokens"],
            "completion_tokens": parsed["output_tokens"],
            "reasoning_tokens": parsed["reasoning_tokens"],
            "prompt_tokens": parsed["prompt_tokens"],
            "usage_source": parsed["usage_source"],
            "est_cost_cny": cost,
            "price_version": PRICE_VERSION,
        }
        recorder.write_record(row)
    except Exception as exc:
        logger.warning("ds_meter: record build failed (%s)", type(exc).__name__)


def summarize_day(day: str, root: Path = DATA_DIR) -> dict[str, Any]:
    path = Path(root) / f"attempts-{day}.jsonl"
    if not path.is_file():
        return {"day": day, "attempts": 0}
    rows, bad, dup, ids = [], 0, 0, set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError()
        except ValueError:
            bad += 1
            continue
        key = row.get("attempt_id")
        if isinstance(key, str) and key:
            if key in ids:
                dup += 1
                continue
            ids.add(key)
        rows.append(row)
    statuses = {}
    for r in rows:
        state = str(r.get("status") or "unknown")
        statuses[state] = statuses.get(state,0) + 1
    by_entry: dict[str, dict[str, Any]] = {}
    by_purpose: dict[str, dict[str, Any]] = {}

    def _acc(bucket: dict[str, dict[str, Any]], key: str, r: dict[str, Any]):
        b = bucket.setdefault(key, {"attempts": 0, "hit": 0, "miss": 0, "out": 0, "unknown_usage": 0, "cost_cny": 0.0})
        b["attempts"] += 1
        h, m, o = r.get("prompt_cache_hit_tokens"), r.get("prompt_cache_miss_tokens"), r.get("completion_tokens")
        if isinstance(h, int) and isinstance(m, int):
            b["hit"] += h
            b["miss"] += m
        else:
            b["unknown_usage"] += 1
        if isinstance(o, int):
            b["out"] += o
        if isinstance(r.get("est_cost_cny"), (int, float)):
            b["cost_cny"] = round(b["cost_cny"] + float(r["est_cost_cny"]), 6)

    for r in rows:
        _acc(by_entry, str(r.get("entry") or "unclassified"), r)
        _acc(by_purpose, str(r.get("purpose") or "unclassified"), r)

    total_hit = sum(v["hit"] for v in by_entry.values())
    total_miss = sum(v["miss"] for v in by_entry.values())
    total_in = total_hit + total_miss
    unclassified = by_purpose.get("unclassified", {}).get("attempts", 0)
    return {
        "day": day,
        "attempts": len(rows),
        "by_status": statuses, "bad_lines":bad, "duplicate_attempt_ids":dup,
        "missing_usage":sum(not any(type(r.get(k)) is int for k in (
            "prompt_tokens","prompt_cache_hit_tokens","prompt_cache_miss_tokens","completion_tokens")) for r in rows),
        "unpriced_attempts":sum(not isinstance(r.get("est_cost_cny"), (int,float)) for r in rows),
        "hit_tokens": total_hit,
        "miss_tokens": total_miss,
        "cache_hit_rate": round(total_hit / total_in, 4) if total_in else None,
        "est_cost_cny": round(sum(v["cost_cny"] for v in by_entry.values()), 6),
        "classified_rate": round((len(rows) - unclassified) / len(rows), 4) if rows else 1.0,
        "by_entry": by_entry,
        "by_purpose": by_purpose,
    }
