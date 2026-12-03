"""Cost protection, Prefix Cache cliff detector, pre-flight check, and Panic Stop guard.

Protects newcomers from accidental API bill explosions during high-frequency
autonomous loops (`own_time` & `heartbeat`) while keeping normal foreground chat alive.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading
import time
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .config_loader import USER_SETTINGS_PATH, get_bundle, reload_all

CACHE_CLIFF_WINDOW = 5
CACHE_CLIFF_MIN_PROMPT_TOKENS = 4000
CACHE_CLIFF_MIN_HIT_RATE = 0.30

# Conservative fallback CNY per 1M tokens when a non-DeepSeek provider omits est_cost_cny
FALLBACK_UNCACHED_RATES_CNY_1M = {"input": 4.0, "output": 12.0}

KNOWN_CACHE_FRIENDLY_HOSTS = frozenset({
    "api.deepseek.com",
})

HIGH_COST_MODEL_KEYWORDS = (
    "gpt-4o", "gpt-4.1", "gpt-4-turbo", "o1", "o3",
    "claude-3-opus", "claude-opus", "claude-3-5-sonnet", "claude-3-7-sonnet", "claude-sonnet-4",
)

_LEDGER_LOCK = threading.Lock()
_LEDGER_CACHE: dict[str, Any] = {
    "path": None,
    "mtime_ns": -1,
    "size": -1,
    "offset": 0,
    "cost_cny": 0.0,
    "attempts": 0,
    "hit_tokens": 0,
    "miss_tokens": 0,
    "recent_own_long": [],  # list[float] hit rates for recent long own_time calls
}


def _now_in_configured_tz() -> datetime:
    _, _, ids, _ = get_bundle()
    try:
        return datetime.now(ZoneInfo(ids.timezone))
    except Exception:
        return datetime.now(timezone(timedelta(hours=8)))


def _parse_hhmm(value: str, fallback: int) -> int:
    try:
        parts = str(value).strip().split(":")
        return int(parts[0]) * 60 + int(parts[1])
    except Exception:
        return fallback


def is_active_hour(at: datetime | None = None) -> bool:
    """Return True if `at` is outside configured `autonomy.quiet_hours`."""
    raw_cfg, _, _, _ = get_bundle()
    now_dt = at or _now_in_configured_tz()
    quiet = (raw_cfg.get("autonomy") or {}).get("quiet_hours") or ["00:00", "08:00"]
    if not isinstance(quiet, list) or len(quiet) != 2:
        return 8 <= now_dt.hour < 23
    q_start = _parse_hhmm(quiet[0], 0)
    q_end = _parse_hhmm(quiet[1], 480)
    cur_min = now_dt.hour * 60 + now_dt.minute
    if q_start == q_end:
        return True
    if q_start < q_end:
        in_quiet = q_start <= cur_min < q_end
    else:
        # Crosses midnight, e.g. ["23:00", "08:00"]
        in_quiet = cur_min >= q_start or cur_min < q_end
    return not in_quiet


def _guard_state_file() -> Path:
    _, paths, _, _ = get_bundle()
    return paths.astrbot_data / "budget_guard_state.json"


def _read_panic_lock() -> tuple[bool, str]:
    raw_cfg, _, ids, _ = get_bundle()
    if ids.panic_stop or bool((raw_cfg.get("autonomy") or {}).get("panic_stop", False)):
        return True, "panic_stop_config"
    lock_file = _guard_state_file()
    if lock_file.is_file():
        try:
            data = json.loads(lock_file.read_text(encoding="utf-8"))
            if bool(data.get("panic_stop", False)):
                return True, str(data.get("reason") or "panic_stop_button")
        except Exception:
            pass
    return False, ""


def set_panic_stop(active: bool, *, reason: str = "manual_panic_stop", persist_settings: bool = True) -> dict[str, Any]:
    """Activate or release emergency Panic Stop immediately across the workspace."""
    lock_file = _guard_state_file()
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "panic_stop": bool(active),
        "reason": reason if active else "",
        "updated_at": _now_in_configured_tz().isoformat(),
    }
    tmp = lock_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(lock_file)

    if persist_settings and USER_SETTINGS_PATH.is_file():
        try:
            cfg = json.loads(USER_SETTINGS_PATH.read_text(encoding="utf-8-sig"))
            cfg.setdefault("autonomy", {})["panic_stop"] = bool(active)
            if active:
                cfg["autonomy"]["own_time_enabled"] = False
                cfg["autonomy"]["heartbeat_enabled"] = False
            stmp = USER_SETTINGS_PATH.with_suffix(".json.tmp")
            stmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            stmp.replace(USER_SETTINGS_PATH)
            reload_all()
        except Exception:
            pass
    return payload


def _row_cost_cny(row: dict[str, Any]) -> float:
    est = row.get("est_cost_cny")
    if isinstance(est, (int, float)) and est >= 0:
        return float(est)
    p_tok = row.get("prompt_tokens")
    c_tok = row.get("completion_tokens")
    in_t = int(p_tok) if isinstance(p_tok, (int, float)) and p_tok > 0 else 0
    out_t = int(c_tok) if isinstance(c_tok, (int, float)) and c_tok > 0 else 0
    if in_t or out_t:
        return (in_t * FALLBACK_UNCACHED_RATES_CNY_1M["input"] + out_t * FALLBACK_UNCACHED_RATES_CNY_1M["output"]) / 1_000_000.0
    return 0.0


def get_today_meter_snapshot(day: str | None = None) -> dict[str, Any]:
    """Incrementally read today's `ds_meter` attempts JSONL with O(delta) tailing."""
    _, paths, _, _ = get_bundle()
    target_day = day or _now_in_configured_tz().strftime("%Y-%m-%d")
    jsonl_path = paths.astrbot_data / "ds_meter" / f"attempts-{target_day}.jsonl"

    if not jsonl_path.is_file():
        return {
            "day": target_day,
            "attempts": 0,
            "cost_cny": 0.0,
            "hit_tokens": 0,
            "miss_tokens": 0,
            "cache_hit_rate": None,
            "cache_cliff_tripped": False,
        }

    with _LEDGER_LOCK:
        st = jsonl_path.stat()
        same_file = (
            _LEDGER_CACHE["path"] == jsonl_path
            and st.st_size >= _LEDGER_CACHE["offset"]
            and _LEDGER_CACHE["offset"] >= 0
        )
        if not same_file:
            _LEDGER_CACHE.update({
                "path": jsonl_path,
                "mtime_ns": -1,
                "size": 0,
                "offset": 0,
                "cost_cny": 0.0,
                "attempts": 0,
                "hit_tokens": 0,
                "miss_tokens": 0,
                "recent_own_long": [],
            })

        if st.st_mtime_ns != _LEDGER_CACHE["mtime_ns"] or st.st_size != _LEDGER_CACHE["size"]:
            with jsonl_path.open("rb") as fp:
                fp.seek(_LEDGER_CACHE["offset"])
                chunk = fp.read()
                new_offset = fp.tell()

            for raw_line in chunk.splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line.decode("utf-8", errors="replace"))
                except Exception:
                    continue
                _LEDGER_CACHE["attempts"] += 1
                _LEDGER_CACHE["cost_cny"] += _row_cost_cny(row)

                hit = row.get("prompt_cache_hit_tokens")
                miss = row.get("prompt_cache_miss_tokens")
                prompt_tok = row.get("prompt_tokens")
                if isinstance(hit, int) and isinstance(miss, int):
                    _LEDGER_CACHE["hit_tokens"] += hit
                    _LEDGER_CACHE["miss_tokens"] += miss
                    total_p = hit + miss
                else:
                    total_p = int(prompt_tok) if isinstance(prompt_tok, int) else 0

                if str(row.get("entry") or "") == "own_time" and str(row.get("status") or "") == "ok":
                    if total_p >= CACHE_CLIFF_MIN_PROMPT_TOKENS:
                        rate = (float(hit) / total_p) if (isinstance(hit, int) and total_p > 0) else 0.0
                        recent: list[float] = _LEDGER_CACHE["recent_own_long"]
                        recent.append(rate)
                        if len(recent) > CACHE_CLIFF_WINDOW:
                            del recent[:-CACHE_CLIFF_WINDOW]

            _LEDGER_CACHE["offset"] = new_offset
            _LEDGER_CACHE["mtime_ns"] = st.st_mtime_ns
            _LEDGER_CACHE["size"] = st.st_size

        total_hm = _LEDGER_CACHE["hit_tokens"] + _LEDGER_CACHE["miss_tokens"]
        recent_rates: list[float] = list(_LEDGER_CACHE["recent_own_long"])
        cliff = (
            len(recent_rates) >= CACHE_CLIFF_WINDOW
            and all(r < CACHE_CLIFF_MIN_HIT_RATE for r in recent_rates[-CACHE_CLIFF_WINDOW:])
        )
        return {
            "day": target_day,
            "attempts": _LEDGER_CACHE["attempts"],
            "cost_cny": round(_LEDGER_CACHE["cost_cny"], 6),
            "hit_tokens": _LEDGER_CACHE["hit_tokens"],
            "miss_tokens": _LEDGER_CACHE["miss_tokens"],
            "cache_hit_rate": round(_LEDGER_CACHE["hit_tokens"] / total_hm, 4) if total_hm > 0 else None,
            "cache_cliff_tripped": cliff,
            "recent_own_long_hit_rates": [round(x, 4) for x in recent_rates],
        }


def is_own_time_enabled() -> bool:
    raw_cfg, _, _, _ = get_bundle()
    return bool((raw_cfg.get("autonomy") or {}).get("own_time_enabled", False))


def is_heartbeat_enabled() -> bool:
    raw_cfg, _, _, _ = get_bundle()
    return bool((raw_cfg.get("autonomy") or {}).get("heartbeat_enabled", False))


def is_high_priv_enabled(feature: str) -> bool:
    raw_cfg, _, _, _ = get_bundle()
    hp = raw_cfg.get("high_privilege") or {}
    return bool(hp.get(f"{feature}_enabled", False))


def allow_autonomous_start(kind: str = "own_time", *, now: datetime | None = None) -> tuple[bool, str]:
    """Gatekeeper before launching background `own_time` or `heartbeat`."""
    panic, panic_reason = _read_panic_lock()
    if panic:
        return False, f"panic_stop:{panic_reason}"

    raw_cfg, _, _, _ = get_bundle()
    auto = raw_cfg.get("autonomy") or {}

    if kind == "own_time" and not bool(auto.get("own_time_enabled", False)):
        return False, "safe_mode_own_time_disabled"
    if kind == "heartbeat" and not bool(auto.get("heartbeat_enabled", False)):
        return False, "safe_mode_heartbeat_disabled"

    if not is_active_hour(now):
        return False, "quiet_hours"

    snap = get_today_meter_snapshot((now or _now_in_configured_tz()).strftime("%Y-%m-%d"))
    budget = float(auto.get("daily_budget_cny", 5.0) or 0.0)
    if budget > 0 and snap["cost_cny"] >= budget:
        return False, f"daily_budget_exceeded:{snap['cost_cny']:.4f}/{budget:.2f}"

    if kind == "own_time" and snap["cache_cliff_tripped"] and not bool(auto.get("allow_uncached_own_time", False)):
        return False, "cache_cliff_tripped"

    return True, "ok"


def should_abort_running(*, now: datetime | None = None) -> tuple[bool, str]:
    """Fast check inside `Activity.check()` to abort mid-flight autonomous loops on Panic Stop or budget trip."""
    panic, reason = _read_panic_lock()
    if panic:
        return True, f"panic_stop:{reason}"

    raw_cfg, _, _, _ = get_bundle()
    auto = raw_cfg.get("autonomy") or {}
    if not bool(auto.get("own_time_enabled", False)):
        return True, "own_time_disabled"

    snap = get_today_meter_snapshot((now or _now_in_configured_tz()).strftime("%Y-%m-%d"))
    budget = float(auto.get("daily_budget_cny", 5.0) or 0.0)
    if budget > 0 and snap["cost_cny"] >= budget:
        return True, "daily_budget_exceeded"

    if snap["cache_cliff_tripped"] and not bool(auto.get("allow_uncached_own_time", False)):
        return True, "cache_cliff_tripped"

    return False, ""


def preflight_check_provider(api_base: str = "", model: str = "") -> dict[str, Any]:
    """Evaluate whether a configured LLM provider is safe for high-frequency `own_time`."""
    host = (urlsplit(api_base).hostname or "").lower()
    m_low = (model or "").lower()

    if any(kw in m_low for kw in HIGH_COST_MODEL_KEYWORDS):
        return {
            "level": "high_risk",
            "cache_friendly": False,
            "warning": (
                f"检测到高单价模型 `{model}`。自主时间每步携带约 1.5万~2.5万字流水底稿，"
                "使用高价模型或无前缀缓存接口极易导致单日账单超过数十元！强烈建议切换为支持 Prefix Cache 的低单价模型。"
            ),
        }

    if host in KNOWN_CACHE_FRIENDLY_HOSTS or "deepseek" in m_low:
        return {
            "level": "safe",
            "cache_friendly": True,
            "warning": "",
        }

    return {
        "level": "caution",
        "cache_friendly": False,
        "warning": (
            f"当前接口域名 `{host or '未知'}` 未在已知自动前缀缓存白名单中。"
            "开启自主时间后系统将自动监控前 5 次长请求缓存命中率，若低于 30% 将自动熔断暂停以保护账单。"
        ),
    }
