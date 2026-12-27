"""Core service layer for living-pet Web Management Console.

Strictly local, non-intrusive to LLM hot paths, enforces ./home/ sandbox boundaries,
masks secrets on read, and validates archives against zip-slip attacks.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import sys
import time
import types
from typing import Any
import zipfile
from zoneinfo import ZoneInfo

REPO_ROOT = Path(os.environ.get("LIVING_PET_ROOT") or Path(__file__).resolve().parents[2]).resolve()
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import budget_guard, config_loader, sandbox  # noqa: E402
from .plugin_catalog import CATEGORY_LABELS, list_plugins_status  # noqa: E402

SECRET_MASK = "__UNCHANGED__"
SECRET_FIELDS: list[tuple[str, str]] = [
    ("services", "astrbot_password_md5"),
    ("paint", "modelscope_token"),
    ("paint", "zhipu_api_key"),
    ("paint", "siliconflow_api_key"),
]

MEMORY_KINDS = ("rule", "fact", "lesson", "event", "state")
MEMORY_PIN_MAX = 17
MANUAL_SECTION_WARN_CHARS = 1800
MAX_UPLOAD_IMAGE_BYTES = 15 * 1024 * 1024
MAX_UPLOAD_GLB_BYTES = 80 * 1024 * 1024
MAX_BACKUP_RESTORE_BYTES = 200 * 1024 * 1024
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
OUTFIT_SLOTS = ("front", "side", "back", "preview")

ALLOWED_RESTORE_PREFIXES = (
    "config/settings.json",
    "config/persona.md",
    "config/manual.default.md",
    "home/",
    "runtime/astrbot/data/memory/",
    "runtime/astrbot/data/day_memory/",
    "runtime/astrbot/data/stickers/",
    "runtime/room_private/",
)


def _now_tz() -> datetime:
    _, _, ids, _ = config_loader.get_bundle()
    try:
        return datetime.now(ZoneInfo(ids.timezone))
    except Exception:
        return datetime.now(timezone(timedelta(hours=8)))


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def _atomic_write_json(path: Path, payload: Any) -> None:
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            return sock.connect_ex((host, int(port))) == 0
    except OSError:
        return False


def _detect_primary_llm_provider() -> dict[str, str]:
    """Read primary OpenAI-compatible provider from runtime cmd_config.json without mutating it."""
    _, paths, _, _ = config_loader.get_bundle()
    if not paths.cmd_config.is_file():
        return {"api_base": "", "model": "", "provider_type": "", "configured": False}
    try:
        cfg = json.loads(paths.cmd_config.read_text(encoding="utf-8-sig"))
    except Exception:
        return {"api_base": "", "model": "", "provider_type": "", "configured": False}

    providers = cfg.get("provider") or []
    active_id = (cfg.get("provider_settings") or {}).get("default_provider_id") or ""
    chosen = None
    for p in providers:
        if not isinstance(p, dict):
            continue
        if active_id and p.get("id") == active_id:
            chosen = p
            break
    if chosen is None:
        for p in providers:
            if isinstance(p, dict) and p.get("enable", True):
                chosen = p
                break
    if not chosen:
        return {"api_base": "", "model": "", "provider_type": "", "configured": False}

    model_cfg = chosen.get("model_config") or {}
    return {
        "api_base": str(chosen.get("api_base") or ""),
        "model": str(model_cfg.get("model") or chosen.get("model") or ""),
        "provider_type": str(chosen.get("type") or ""),
        "configured": True,
    }


def _summarize_ds_meter_day(day: str) -> dict[str, Any]:
    _, paths, _, _ = config_loader.get_bundle()
    jsonl_path = paths.astrbot_data / "ds_meter" / f"attempts-{day}.jsonl"
    if not jsonl_path.is_file():
        return {
            "day": day,
            "attempts": 0,
            "hit_tokens": 0,
            "miss_tokens": 0,
            "out_tokens": 0,
            "cache_hit_rate": None,
            "est_cost_cny": 0.0,
            "by_entry": {},
            "by_purpose": {},
        }

    by_entry: dict[str, dict[str, Any]] = {}
    by_purpose: dict[str, dict[str, Any]] = {}
    total_attempts = 0
    total_cost = 0.0
    total_out = 0

    def _acc(bucket: dict[str, dict[str, Any]], key: str, row: dict[str, Any], cost: float) -> None:
        b = bucket.setdefault(key, {"attempts": 0, "hit": 0, "miss": 0, "out": 0, "cost_cny": 0.0})
        b["attempts"] += 1
        h = row.get("prompt_cache_hit_tokens")
        m = row.get("prompt_cache_miss_tokens")
        o = row.get("completion_tokens")
        if isinstance(h, int) and isinstance(m, int):
            b["hit"] += h
            b["miss"] += m
        if isinstance(o, int):
            b["out"] += o
        b["cost_cny"] = round(b["cost_cny"] + cost, 6)

    for raw in jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except Exception:
            continue
        cost = budget_guard._row_cost_cny(row)
        total_attempts += 1
        total_cost += cost
        if isinstance(row.get("completion_tokens"), int):
            total_out += int(row["completion_tokens"])
        _acc(by_entry, str(row.get("entry") or "unclassified"), row, cost)
        _acc(by_purpose, str(row.get("purpose") or "unclassified"), row, cost)

    total_hit = sum(v["hit"] for v in by_entry.values())
    total_miss = sum(v["miss"] for v in by_entry.values())
    total_in = total_hit + total_miss
    return {
        "day": day,
        "attempts": total_attempts,
        "hit_tokens": total_hit,
        "miss_tokens": total_miss,
        "out_tokens": total_out,
        "cache_hit_rate": round(total_hit / total_in, 4) if total_in else None,
        "est_cost_cny": round(total_cost, 6),
        "by_entry": by_entry,
        "by_purpose": by_purpose,
    }


def _list_recent_meter_days(limit: int = 7) -> list[dict[str, Any]]:
    _, paths, _, _ = config_loader.get_bundle()
    meter_dir = paths.astrbot_data / "ds_meter"
    if not meter_dir.is_dir():
        return []
    days: list[str] = []
    for f in sorted(meter_dir.glob("attempts-*.jsonl"), reverse=True):
        m = re.match(r"attempts-(\d{4}-\d{2}-\d{2})\.jsonl$", f.name)
        if m:
            days.append(m.group(1))
        if len(days) >= limit:
            break
    out = []
    for d in reversed(days):
        s = _summarize_ds_meter_day(d)
        out.append({
            "day": d,
            "attempts": s["attempts"],
            "est_cost_cny": s["est_cost_cny"],
            "cache_hit_rate": s["cache_hit_rate"],
        })
    return out


# ---------------------------------------------------------------------------
# 1. Overview & Cost/Cache Guard
# ---------------------------------------------------------------------------

def get_overview() -> dict[str, Any]:
    raw_cfg, paths, ids, _ = config_loader.get_bundle()
    svc = raw_cfg.get("services") or {}
    auto = raw_cfg.get("autonomy") or {}
    now_dt = _now_tz()
    today = now_dt.strftime("%Y-%m-%d")

    panic, panic_reason = budget_guard._read_panic_lock()
    snap = budget_guard.get_today_meter_snapshot(today)
    detailed = _summarize_ds_meter_day(today)
    own_ok, own_reason = budget_guard.allow_autonomous_start("own_time", now=now_dt)
    hb_ok, hb_reason = budget_guard.allow_autonomous_start("heartbeat", now=now_dt)

    provider = _detect_primary_llm_provider()
    preflight = budget_guard.preflight_check_provider(provider["api_base"], provider["model"])

    # Probe local ports quickly
    ab_port = 6185
    try:
        ab_url = str(svc.get("astrbot_dashboard_url") or "http://127.0.0.1:6185")
        ab_port = int(ab_url.rsplit(":", 1)[-1].split("/", 1)[0])
    except Exception:
        ab_port = 6185

    ob_port = 3000
    try:
        ob_url = str(svc.get("onebot_http_url") or "http://127.0.0.1:3000")
        ob_port = int(ob_url.rsplit(":", 1)[-1].split("/", 1)[0])
    except Exception:
        ob_port = 3000

    mem_count = len(_read_memory_items())
    diary_count = len(list(paths.diary_dir.glob("*.txt"))) + len(list(paths.diary_dir.glob("*.md"))) if paths.diary_dir.is_dir() else 0
    album_count = len(_read_jsonl_file(paths.album_dir / "album.jsonl"))
    mat_count = len(_read_jsonl_file(paths.materials_dir / "materials.jsonl"))

    return {
        "now": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "timezone": ids.timezone,
        "identity": {
            "bot_name": ids.bot_name,
            "bot_nickname": ids.bot_nickname,
            "owner_name": ids.owner_name,
            "persona_id": ids.persona_id,
        },
        "ports": {
            "astrbot": {"port": ab_port, "online": _port_open("127.0.0.1", ab_port)},
            "onebot": {"port": ob_port, "online": _port_open("127.0.0.1", ob_port)},
            "room": {"port": ids.room_port, "online": _port_open("127.0.0.1", ids.room_port)},
        },
        "guard": {
            "panic_stop": panic,
            "panic_reason": panic_reason,
            "own_time_enabled": bool(auto.get("own_time_enabled", False)),
            "heartbeat_enabled": bool(auto.get("heartbeat_enabled", False)),
            "own_time_allowed_now": own_ok,
            "own_time_gate_reason": own_reason,
            "heartbeat_allowed_now": hb_ok,
            "heartbeat_gate_reason": hb_reason,
            "is_active_hour": budget_guard.is_active_hour(now_dt),
            "quiet_hours": auto.get("quiet_hours") or ["00:00", "08:00"],
            "daily_budget_cny": float(auto.get("daily_budget_cny", 5.0) or 0.0),
            "cache_cliff_tripped": bool(snap.get("cache_cliff_tripped", False)),
            "recent_own_long_hit_rates": snap.get("recent_own_long_hit_rates") or [],
        },
        "meter": {
            "today": detailed,
            "recent_days": _list_recent_meter_days(7),
        },
        "provider": provider,
        "preflight": preflight,
        "counts": {
            "memories": mem_count,
            "diaries": diary_count,
            "album": album_count,
            "materials": mat_count,
            "plugins": len(list_plugins_status(paths.repo_root, raw_cfg)),
        },
    }


def trigger_panic_stop(active: bool, reason: str = "console_panic_button") -> dict[str, Any]:
    res = budget_guard.set_panic_stop(bool(active), reason=reason, persist_settings=True)
    return {"ok": True, "state": res, "overview": get_overview()}


def run_preflight(api_base: str, model: str) -> dict[str, Any]:
    return budget_guard.preflight_check_provider(api_base, model)


# ---------------------------------------------------------------------------
# 2. Global Settings & API Keys
# ---------------------------------------------------------------------------

def get_masked_settings() -> dict[str, Any]:
    raw_cfg, _, _, _ = config_loader.get_bundle()
    out = json.loads(json.dumps(raw_cfg))
    secrets_present: dict[str, bool] = {}
    for section, key in SECRET_FIELDS:
        sec_obj = out.setdefault(section, {})
        val = str(sec_obj.get(key) or "")
        has = bool(val.strip())
        secrets_present[f"{section}.{key}"] = has
        sec_obj[key] = SECRET_MASK if has else ""
    return {"settings": out, "secrets_present": secrets_present}


def update_settings(patch: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(patch, dict):
        raise ValueError("Settings payload must be a JSON object")

    current, _, _, _ = config_loader.get_bundle()
    merged = json.loads(json.dumps(current))

    # Merge section by section, preserving masked secrets unless explicitly replaced or cleared
    clear_secrets = set(patch.pop("_clear_secrets", []) or [])
    for section, value in patch.items():
        if section.startswith("_"):
            continue
        if isinstance(value, dict) and isinstance(merged.get(section), dict):
            for k, v in value.items():
                dotted = f"{section}.{k}"
                if (section, k) in SECRET_FIELDS:
                    if dotted in clear_secrets:
                        merged[section][k] = ""
                    elif v == SECRET_MASK or v is None:
                        continue
                    elif isinstance(v, str) and v.strip() == "" and merged[section].get(k):
                        # Keep existing secret if blank unless explicitly cleared
                        continue
                    else:
                        if section == "services" and k == "astrbot_password_md5" and len(str(v)) != 32:
                            # Auto-MD5 plaintext dashboard password for convenience
                            merged[section][k] = hashlib.md5(str(v).encode("utf-8")).hexdigest()
                        else:
                            merged[section][k] = str(v)
                else:
                    merged[section][k] = v
        else:
            merged[section] = value

    # Validate quiet_hours format
    qh = (merged.get("autonomy") or {}).get("quiet_hours")
    if isinstance(qh, list) and len(qh) == 2:
        for item in qh:
            if not re.match(r"^\d{2}:\d{2}$", str(item)):
                raise ValueError(f"quiet_hours 需为 HH:MM 格式，收到: {item}")

    _atomic_write_json(config_loader.USER_SETTINGS_PATH, merged)
    config_loader.reload_all()

    # Sync panic lock file if panic_stop changed
    if "autonomy" in patch and "panic_stop" in (patch.get("autonomy") or {}):
        budget_guard.set_panic_stop(
            bool(merged["autonomy"].get("panic_stop", False)),
            reason="console_settings",
            persist_settings=False,
        )

    return get_masked_settings()


# ---------------------------------------------------------------------------
# 3. Persona & Manual Studio
# ---------------------------------------------------------------------------

def _persona_path() -> Path:
    _, paths, _, _ = config_loader.get_bundle()
    p = paths.repo_root / "config" / "persona.md"
    if not p.is_file():
        example = paths.repo_root / "config" / "persona.example.md"
        if example.is_file():
            p.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    return p


def _parse_manual_sections(text: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    title = None
    buf: list[str] = []
    in_code = False
    for line in text.splitlines():
        if line.startswith("## "):
            if title and title != "目录":
                body = "\n".join(buf).strip()
                sections.append({
                    "title": title,
                    "chars": len(body),
                    "exceeds_limit": len(body) > MANUAL_SECTION_WARN_CHARS,
                    "limit": MANUAL_SECTION_WARN_CHARS,
                })
            title = line[3:].strip()
            buf = []
            in_code = False
        elif line.startswith("```"):
            in_code = not in_code
        elif title and in_code:
            buf.append(line)
    if title and title != "目录":
        body = "\n".join(buf).strip()
        sections.append({
            "title": title,
            "chars": len(body),
            "exceeds_limit": len(body) > MANUAL_SECTION_WARN_CHARS,
            "limit": MANUAL_SECTION_WARN_CHARS,
        })
    return sections


def get_persona_and_manual() -> dict[str, Any]:
    _, paths, ids, _ = config_loader.get_bundle()
    p_path = _persona_path()
    persona_text = p_path.read_text(encoding="utf-8") if p_path.is_file() else ""
    m_path = paths.manual_file
    manual_text = m_path.read_text(encoding="utf-8") if m_path.is_file() else ""
    return {
        "persona": {
            "path": str(p_path.relative_to(paths.repo_root)),
            "persona_id": ids.persona_id,
            "content": persona_text,
            "chars": len(persona_text),
            "db_available": paths.astrbot_db.is_file(),
        },
        "manual": {
            "path": str(m_path.relative_to(paths.repo_root)) if m_path.is_relative_to(paths.repo_root) else str(m_path),
            "content": manual_text,
            "chars": len(manual_text),
            "limit": MANUAL_SECTION_WARN_CHARS,
            "sections": _parse_manual_sections(manual_text),
        },
    }


def save_persona(content: str, sync_db: bool = False) -> dict[str, Any]:
    _, paths, ids, _ = config_loader.get_bundle()
    p_path = _persona_path()
    _atomic_write_text(p_path, content)
    db_synced = False
    db_note = ""
    if sync_db and paths.astrbot_db.is_file():
        try:
            conn = sqlite3.connect(str(paths.astrbot_db), timeout=3)
            try:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(personas)").fetchall()}
                if {"persona_id", "system_prompt"}.issubset(cols):
                    cur = conn.execute(
                        "UPDATE personas SET system_prompt = ? WHERE persona_id = ?",
                        (content, ids.persona_id),
                    )
                    conn.commit()
                    db_synced = cur.rowcount > 0
                    db_note = f"已同步至 data_v4.db (persona_id={ids.persona_id})" if db_synced else f"未在数据库中找到 persona_id={ids.persona_id}"
                else:
                    db_note = "data_v4.db 暂无标准 personas 表，已保存至 config/persona.md"
            finally:
                conn.close()
        except Exception as exc:
            db_note = f"同步数据库跳过: {exc}"
    return {"ok": True, "chars": len(content), "db_synced": db_synced, "db_note": db_note}


def save_manual(content: str) -> dict[str, Any]:
    _, paths, _, _ = config_loader.get_bundle()
    _atomic_write_text(paths.manual_file, content)
    sections = _parse_manual_sections(content)
    warnings = [s["title"] for s in sections if s["exceeds_limit"]]
    return {"ok": True, "chars": len(content), "sections": sections, "warnings": warnings}


# ---------------------------------------------------------------------------
# 4. 3-Layer Memory, 48h Day Memory, Starsea & One-Click Backup/Restore
# ---------------------------------------------------------------------------

def _memory_dir() -> Path:
    _, paths, _, _ = config_loader.get_bundle()
    return paths.astrbot_data / "memory"


def _norm_memory(it: dict[str, Any]) -> dict[str, Any]:
    return {
        "ts": str(it.get("ts", "")),
        "text": str(it.get("text", "")).strip()[:200],
        "tags": str(it.get("tags", "")).strip()[:60],
        "kind": it.get("kind", "event") if it.get("kind") in MEMORY_KINDS else "event",
        "who": str(it.get("who", "")),
        "subject": str(it.get("subject", "")) or str(it.get("who", "")),
        "unverified": bool(it.get("unverified", False)),
        "said": str(it.get("said", ""))[:120],
        "src": str(it.get("src", "")),
        "feel": str(it.get("feel", "")),
        "refs": int(it.get("refs", 0) or 0),
        "superseded_by": it.get("superseded_by"),
        "pin": bool(it.get("pin", False)),
    }


def _read_memory_items() -> list[dict[str, Any]]:
    f = _memory_dir() / "memories.jsonl"
    if not f.is_file():
        return []
    out: list[dict[str, Any]] = []
    for raw in f.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            out.append(_norm_memory(json.loads(line)))
        except Exception:
            continue
    return out


def _write_memory_items(items: list[dict[str, Any]]) -> None:
    f = _memory_dir() / "memories.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(it, ensure_ascii=False) + "\n" for it in items)
    _atomic_write_text(f, text)


def list_memories(query: str = "", kind: str = "", status: str = "", pin_only: bool = False) -> dict[str, Any]:
    items = _read_memory_items()
    q = (query or "").strip().casefold()
    results: list[dict[str, Any]] = []
    pinned_count = sum(1 for it in items if it.get("pin"))
    retired_count = sum(1 for it in items if it.get("superseded_by"))

    for idx, it in enumerate(items):
        is_retired = bool(it.get("superseded_by"))
        if kind and it["kind"] != kind:
            continue
        if status == "active" and is_retired:
            continue
        if status == "retired" and not is_retired:
            continue
        if pin_only and not it["pin"]:
            continue
        if q:
            hay = " ".join([it["text"], it["tags"], it["who"], it["said"], it["src"]]).casefold()
            if q not in hay:
                continue
        results.append({"index": idx, **it})

    results.reverse()  # newest first
    handnote_file = _memory_dir() / "handnote.json"
    handnote = {}
    if handnote_file.is_file():
        try:
            handnote = json.loads(handnote_file.read_text(encoding="utf-8"))
        except Exception:
            handnote = {}

    return {
        "total": len(items),
        "pinned_count": pinned_count,
        "pin_max": MEMORY_PIN_MAX,
        "retired_count": retired_count,
        "items": results,
        "handnote": handnote,
    }


def inject_memory(text: str, tags: str = "", kind: str = "fact", who: str = "", pin: bool = False) -> dict[str, Any]:
    clean_text = (text or "").strip()[:200]
    if not clean_text:
        raise ValueError("记忆内容不能为空")
    k = (kind or "fact").strip().lower()
    if k not in MEMORY_KINDS:
        k = "event"

    _, _, ids, _ = config_loader.get_bundle()
    items = _read_memory_items()
    if pin:
        pins = sum(1 for it in items if it.get("pin"))
        if pins >= MEMORY_PIN_MAX:
            raise ValueError(f"钉住条数已达上限 ({MEMORY_PIN_MAX})，请先解开一条")

    who_val = (who or ids.owner_qq or ids.owner_name or "owner").strip()
    rec = _norm_memory({
        "ts": _now_tz().strftime("%Y-%m-%d %H:%M"),
        "text": clean_text,
        "tags": (tags or "").strip()[:60],
        "kind": k,
        "who": who_val,
        "subject": who_val,
        "said": clean_text[:120],
        "src": "web-console 手动注入",
        "unverified": False,
        "pin": bool(pin),
    })
    items.append(rec)
    _write_memory_items(items)
    return {"ok": True, "index": len(items) - 1, "item": rec}


def set_memory_pin(index: int, pin: bool) -> dict[str, Any]:
    items = _read_memory_items()
    if index < 0 or index >= len(items):
        raise ValueError("记忆索引不存在")
    if pin and not items[index]["pin"]:
        if items[index].get("superseded_by"):
            raise ValueError("已作废的记忆不能钉住")
        pins = sum(1 for it in items if it.get("pin"))
        if pins >= MEMORY_PIN_MAX:
            raise ValueError(f"钉住条数已达上限 ({MEMORY_PIN_MAX})")
    items[index]["pin"] = bool(pin)
    _write_memory_items(items)
    return {"ok": True, "index": index, "item": items[index]}


def retire_memory(index: int, reason: str = "") -> dict[str, Any]:
    items = _read_memory_items()
    if index < 0 or index >= len(items):
        raise ValueError("记忆索引不存在")
    items[index]["superseded_by"] = f"作废 {_now_tz().strftime('%Y-%m-%d %H:%M')}：{(reason or '控制台手动标记')[:40]}"
    items[index]["pin"] = False
    _write_memory_items(items)
    return {"ok": True, "index": index, "item": items[index]}


def restore_memory(index: int) -> dict[str, Any]:
    items = _read_memory_items()
    if index < 0 or index >= len(items):
        raise ValueError("记忆索引不存在")
    items[index]["superseded_by"] = None
    _write_memory_items(items)
    return {"ok": True, "index": index, "item": items[index]}


def save_handnote(most: str, felt: str, tomorrow: str) -> dict[str, Any]:
    rec = {
        "date": _now_tz().strftime("%Y-%m-%d"),
        "most": (most or "").strip()[:80],
        "felt": (felt or "").strip()[:80],
        "tomorrow": (tomorrow or "").strip()[:80],
        "ts": _now_tz().strftime("%H:%M"),
    }
    _atomic_write_json(_memory_dir() / "handnote.json", rec)
    return {"ok": True, "handnote": rec}


def list_day_memory(scope: str = "", kind: str = "", limit: int = 200) -> dict[str, Any]:
    _, paths, _, _ = config_loader.get_bundle()
    events_dir = paths.astrbot_data / "day_memory" / "events"
    now_ts = time.time()
    rows: list[dict[str, Any]] = []
    scopes: set[str] = set()
    if events_dir.is_dir():
        for f in sorted(events_dir.glob("*.jsonl")):
            for raw in f.read_text(encoding="utf-8", errors="replace").splitlines():
                line = raw.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                exp = float(row.get("expires") or 0)
                if exp and exp < now_ts:
                    continue
                sc = str(row.get("scope") or "")
                scopes.add(sc)
                if scope and sc != scope:
                    continue
                if kind and str(row.get("kind") or "") != kind:
                    continue
                t_val = float(row.get("time") or 0)
                rem_sec = max(0, int(exp - now_ts)) if exp else 0
                rows.append({
                    **row,
                    "time_str": datetime.fromtimestamp(t_val).strftime("%m-%d %H:%M:%S") if t_val else "",
                    "ttl_hours": round(rem_sec / 3600.0, 1),
                })
    rows.sort(key=lambda r: float(r.get("time") or 0), reverse=True)
    return {
        "total": len(rows),
        "scopes": sorted(scopes),
        "items": rows[:max(1, min(500, limit))],
    }


def _load_starsea_module():
    """Load plugins/starsea/viewer/starsea.py cleanly with a data.plugins._pet_config shim."""
    _, paths, _, _ = config_loader.get_bundle()
    viewer_path = paths.repo_root / "plugins" / "starsea" / "viewer" / "starsea.py"
    if not viewer_path.is_file():
        raise FileNotFoundError(f"找不到识海构建脚本: {viewer_path}")

    # Ensure data.plugins._pet_config resolves to repo plugins/_pet_config.py
    if "data" not in sys.modules:
        m_data = types.ModuleType("data")
        m_data.__path__ = [str(paths.repo_root)]
        sys.modules["data"] = m_data
    if "data.plugins" not in sys.modules:
        m_plugs = types.ModuleType("data.plugins")
        m_plugs.__path__ = [str(paths.repo_root / "plugins")]
        sys.modules["data.plugins"] = m_plugs

    pet_cfg_path = paths.repo_root / "plugins" / "_pet_config.py"
    spec_cfg = importlib.util.spec_from_file_location("data.plugins._pet_config", str(pet_cfg_path))
    assert spec_cfg and spec_cfg.loader
    mod_cfg = importlib.util.module_from_spec(spec_cfg)
    sys.modules["data.plugins._pet_config"] = mod_cfg
    spec_cfg.loader.exec_module(mod_cfg)

    spec = importlib.util.spec_from_file_location("living_pet_starsea_viewer", str(viewer_path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_starsea() -> dict[str, Any]:
    _, paths, ids, _ = config_loader.get_bundle()
    mod = _load_starsea_module()
    payload = mod.build()
    mod.write_json(payload)
    mod.write_html(payload)

    out_html = Path(mod.OUT_HTML)
    return {
        "ok": True,
        "nodes": len(payload.get("nodes") or []),
        "links": len(payload.get("links") or []),
        "generated_at": payload.get("generated_at") or _now_tz().isoformat(),
        "html_ready": out_html.is_file(),
    }


def get_starsea_html() -> str:
    _, paths, _, _ = config_loader.get_bundle()
    html_path = paths.astrbot_data / "starsea" / "sea.html"
    if not html_path.is_file():
        build_starsea()
    return html_path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Backup & Restore (Zip-Slip Safe)
# ---------------------------------------------------------------------------

def _backups_dir() -> Path:
    _, paths, _, _ = config_loader.get_bundle()
    d = paths.repo_root / "runtime" / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _add_path_to_zip(zf: zipfile.ZipFile, src: Path, arc_prefix: str) -> int:
    count = 0
    if src.is_file():
        zf.write(src, arc_prefix)
        return 1
    if src.is_dir():
        for root, _, files in os.walk(src):
            for fn in files:
                fp = Path(root) / fn
                if fp.is_symlink():
                    continue
                rel = fp.relative_to(src).as_posix()
                zf.write(fp, f"{arc_prefix.rstrip('/')}/{rel}")
                count += 1
    return count


def create_backup_zip(tag: str = "manual") -> dict[str, Any]:
    _, paths, ids, _ = config_loader.get_bundle()
    ts = _now_tz().strftime("%Y%m%d-%H%M%S")
    safe_tag = re.sub(r"[^a-zA-Z0-9_-]", "", tag)[:20] or "manual"
    filename = f"living-pet-backup-{ts}-{safe_tag}.zip"
    out_path = _backups_dir() / filename

    targets: list[tuple[Path, str]] = [
        (config_loader.USER_SETTINGS_PATH, "config/settings.json"),
        (paths.repo_root / "config" / "persona.md", "config/persona.md"),
        (paths.manual_file, "config/manual.default.md"),
        (paths.home_root, "home"),
        (paths.astrbot_data / "memory", "runtime/astrbot/data/memory"),
        (paths.astrbot_data / "day_memory", "runtime/astrbot/data/day_memory"),
        (paths.astrbot_data / "stickers", "runtime/astrbot/data/stickers"),
        (paths.room_private_dir, "runtime/room_private"),
    ]

    file_count = 0
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for src, arc in targets:
            file_count += _add_path_to_zip(zf, src, arc)
        manifest = {
            "format": "living-pet-backup-v1",
            "created_at": _now_tz().isoformat(),
            "bot_name": ids.bot_name,
            "file_count": file_count,
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    return {
        "ok": True,
        "filename": filename,
        "size_bytes": out_path.stat().st_size,
        "file_count": file_count,
        "created_at": manifest["created_at"],
    }


def list_backups() -> list[dict[str, Any]]:
    d = _backups_dir()
    out: list[dict[str, Any]] = []
    for f in sorted(d.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
        st = f.stat()
        out.append({
            "filename": f.name,
            "size_bytes": st.st_size,
            "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        })
    return out


def get_backup_file(filename: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.zip", filename):
        raise ValueError("非法的备份文件名")
    p = (_backups_dir() / filename).resolve()
    if p.parent != _backups_dir().resolve() or not p.is_file():
        raise FileNotFoundError("备份文件不存在")
    return p


def _is_allowed_restore_member(name: str) -> bool:
    norm = name.replace("\\", "/")
    if norm.startswith("/") or ":" in norm.split("/")[0]:
        return False
    parts = [p for p in norm.split("/") if p]
    if any(p in ("..", ".") for p in parts):
        return False
    if norm == "manifest.json":
        return True
    return any(norm == pfx or norm.startswith(pfx) for pfx in ALLOWED_RESTORE_PREFIXES)


def restore_backup_zip(raw_bytes: bytes) -> dict[str, Any]:
    if len(raw_bytes) > MAX_BACKUP_RESTORE_BYTES:
        raise ValueError("备份包超过 200MB 大小限制")

    _, paths, _, _ = config_loader.get_bundle()
    repo_root = paths.repo_root.resolve()

    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        infos = zf.infolist()
        total_uncompressed = 0
        for info in infos:
            # Reject symlinks in zip
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f"拒绝包含符号链接的备份项: {info.filename}")
            if info.is_dir():
                continue
            if not _is_allowed_restore_member(info.filename):
                raise ValueError(f"拒绝越权恢复路径（Zip-Slip 防护）: {info.filename}")
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_BACKUP_RESTORE_BYTES:
                raise ValueError("解压总大小超过 200MB 限制")

        # Create safety snapshot before overwriting
        pre_backup = create_backup_zip(tag="pre-restore")

        restored = 0
        for info in infos:
            if info.is_dir() or info.filename == "manifest.json":
                continue
            rel = info.filename.replace("\\", "/")
            # Map logical archive paths to configured destinations
            if rel.startswith("home/"):
                dest = (paths.home_root / rel[len("home/"):]).resolve()
                dest.relative_to(paths.home_root.resolve())
            elif rel.startswith("runtime/astrbot/data/"):
                dest = (paths.astrbot_data / rel[len("runtime/astrbot/data/"):]).resolve()
                dest.relative_to(paths.astrbot_data.resolve())
            elif rel.startswith("runtime/room_private/"):
                dest = (paths.room_private_dir / rel[len("runtime/room_private/"):]).resolve()
                dest.relative_to(paths.room_private_dir.resolve())
            elif rel == "config/settings.json":
                dest = config_loader.USER_SETTINGS_PATH.resolve()
            elif rel == "config/persona.md":
                dest = (repo_root / "config" / "persona.md").resolve()
            elif rel == "config/manual.default.md":
                dest = paths.manual_file.resolve()
            else:
                continue

            dest.parent.mkdir(parents=True, exist_ok=True)
            data = zf.read(info)
            tmp = dest.with_suffix(dest.suffix + ".restore.tmp")
            tmp.write_bytes(data)
            tmp.replace(dest)
            restored += 1

    config_loader.reload_all()
    return {
        "ok": True,
        "restored_files": restored,
        "safety_backup": pre_backup["filename"],
    }


# ---------------------------------------------------------------------------
# 5. Room, Wardrobe & Custom Assets
# ---------------------------------------------------------------------------

def _wardrobe_state_file() -> Path:
    _, paths, _, _ = config_loader.get_bundle()
    return paths.astrbot_data / "console_wardrobe.json"


def _run_house_engine(payload: dict[str, Any]) -> dict[str, Any] | None:
    _, paths, _, bins = config_loader.get_bundle()
    engine = paths.room_root / "engine" / "house.mjs"
    if not engine.is_file():
        return None
    try:
        proc = subprocess.run(
            [bins.node, str(engine)],
            input=json.dumps(payload, ensure_ascii=False) + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        if proc.returncode != 0:
            return None
        for line in reversed(proc.stdout.splitlines()):
            if line.strip().startswith("{"):
                return json.loads(line)
    except Exception:
        return None
    return None


def get_room_wardrobe() -> dict[str, Any]:
    _, paths, ids, _ = config_loader.get_bundle()
    outfits_dir = paths.room_root / "public" / "assets" / "outfits"
    models_dir = paths.room_root / "public" / "assets" / "models"

    saved_state: dict[str, Any] = {}
    sf = _wardrobe_state_file()
    if sf.is_file():
        try:
            saved_state = json.loads(sf.read_text(encoding="utf-8"))
        except Exception:
            saved_state = {}

    engine_out = _run_house_engine({"op": "state", "state": saved_state.get("engine_state")})
    active_outfit = "default"
    builtin_outfits: list[dict[str, Any]] = [
        {"id": "default", "label": "蓝白女仆裙", "short": "原版", "desc": "蓝白荷叶边女仆裙与鲸鱼围裙", "builtin": True},
        {"id": "claude_hoodie", "label": "小黄花卫衣套", "short": "小黄花卫衣", "desc": "米白拉链连帽卫衣与小黄花配饰", "builtin": True},
        {"id": "snow_whale", "label": "雪落鲸背（冬夜暖光）", "short": "雪落鲸背", "desc": "白色毛绒贝雷帽与雪花冬日披肩", "builtin": True},
        {"id": "song_whale", "label": "春和景明-百褶藏鲸", "short": "百褶藏鲸", "desc": "宋制海浪刺绣长褙子与百迭裙", "builtin": True},
        {"id": "xmas_cloak", "label": "糖霜小鲸", "short": "糖霜小鲸", "desc": "红白毛绒边圣诞小斗篷与圣诞帽", "builtin": True},
        {"id": "fluff_whale", "label": "雪绒鲸", "short": "雪绒鲸", "desc": "斜领米白粗针织毛衣与蓝毛球毛线帽", "builtin": True},
    ]
    if engine_out and isinstance(engine_out.get("home"), dict):
        life = engine_out["home"].get("life") or {}
        active_outfit = str(life.get("outfit") or saved_state.get("active_outfit") or "default")
        eng_list = life.get("outfits")
        if isinstance(eng_list, list) and eng_list:
            builtin_outfits = [{**o, "builtin": True} for o in eng_list]

    known_ids = {o["id"] for o in builtin_outfits}
    custom_outfits: list[dict[str, Any]] = []
    if outfits_dir.is_dir():
        for child in sorted(outfits_dir.iterdir()):
            if not child.is_dir() or child.name in known_ids:
                continue
            meta_f = child / "meta.json"
            meta = {}
            if meta_f.is_file():
                try:
                    meta = json.loads(meta_f.read_text(encoding="utf-8"))
                except Exception:
                    meta = {}
            slots = [s for s in OUTFIT_SLOTS if (child / f"{s}.png").is_file()]
            custom_outfits.append({
                "id": child.name,
                "label": meta.get("label") or child.name,
                "short": meta.get("short") or meta.get("label") or child.name,
                "desc": meta.get("desc") or "用户自定义服装设定",
                "builtin": False,
                "slots": slots,
            })

    # Attach preview availability for all outfits
    all_outfits = builtin_outfits + custom_outfits
    for o in all_outfits:
        odir = outfits_dir / o["id"]
        has_preview = (odir / "preview.png").is_file() or (odir / "front.png").is_file()
        o["has_preview"] = has_preview
        if (odir / "preview.png").is_file():
            o["preview_url"] = f"/api/media/outfit/{o['id']}/preview.png"
        elif (odir / "front.png").is_file():
            o["preview_url"] = f"/api/media/outfit/{o['id']}/front.png"
        else:
            o["preview_url"] = ""

    glb_files: list[dict[str, Any]] = []
    active_glb = False
    if models_dir.is_dir():
        for f in sorted(models_dir.glob("*.glb")):
            st = f.stat()
            if f.name == "da-feiyu.opt.glb":
                active_glb = True
            glb_files.append({
                "filename": f.name,
                "size_mb": round(st.st_size / (1024 * 1024), 2),
                "active": f.name == "da-feiyu.opt.glb",
            })

    return {
        "room_url": f"http://{ids.room_host}:{ids.room_port}/room/",
        "room_online": _port_open("127.0.0.1", ids.room_port),
        "active_outfit": saved_state.get("active_outfit") or active_outfit,
        "outfits": all_outfits,
        "custom_glb_active": active_glb,
        "glb_models": glb_files,
        "assets_notice": "致谢 dsh-pet (PC2005-cloud)、原画师及 Poly Haven 等创作者的优秀作品！默认随仓形象素材仅限非商业学习与项目演示使用（详见 ASSETS_LICENSE.md），严禁商业牟利或拆包分发；可随时在此上传自定义 2D 服装或 3D .glb 模型替换。",
    }


def switch_outfit(target_id: str) -> dict[str, Any]:
    clean_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(target_id or "")).strip()
    if not clean_id:
        raise ValueError("无效的服装 ID")

    sf = _wardrobe_state_file()
    saved: dict[str, Any] = {}
    if sf.is_file():
        try:
            saved = json.loads(sf.read_text(encoding="utf-8"))
        except Exception:
            saved = {}

    engine_result = None
    if clean_id in ("default", "claude_hoodie"):
        engine_result = _run_house_engine({
            "op": "act",
            "args": {"action": "switch_outfit", "target": clean_id},
            "state": saved.get("engine_state"),
        })
        if engine_result and isinstance(engine_result.get("state"), dict):
            saved["engine_state"] = engine_result["state"]

    saved["active_outfit"] = clean_id
    saved["updated_at"] = _now_tz().isoformat()
    _atomic_write_json(sf, saved)
    return {
        "ok": True,
        "active_outfit": clean_id,
        "engine_result": engine_result.get("result") if isinstance(engine_result, dict) else None,
    }


def upload_custom_outfit(outfit_id: str, label: str, desc: str, files: dict[str, bytes]) -> dict[str, Any]:
    clean_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(outfit_id or "")).lower()[:32]
    if not clean_id or clean_id in ("default", "claude_hoodie"):
        raise ValueError("服装 ID 需为非内置的英文/数字/下划线标识（如 spring_dress）")
    if not files:
        raise ValueError("请至少上传一张设定图（front / preview）")

    _, paths, _, _ = config_loader.get_bundle()
    out_dir = paths.room_root / "public" / "assets" / "outfits" / clean_id
    out_dir.mkdir(parents=True, exist_ok=True)

    saved_slots: list[str] = []
    for slot, raw in files.items():
        if slot not in OUTFIT_SLOTS:
            continue
        if len(raw) > MAX_UPLOAD_IMAGE_BYTES:
            raise ValueError(f"{slot} 图片超过 15MB 限制")
        (out_dir / f"{slot}.png").write_bytes(raw)
        saved_slots.append(slot)

    meta = {
        "id": clean_id,
        "label": (label or clean_id).strip()[:32],
        "short": (label or clean_id).strip()[:12],
        "desc": (desc or "用户上传自定义服装").strip()[:120],
        "updated_at": _now_tz().isoformat(),
    }
    _atomic_write_json(out_dir / "meta.json", meta)
    return {"ok": True, "outfit": {**meta, "slots": saved_slots}}


def upload_custom_glb(filename: str, raw: bytes, activate: bool = True) -> dict[str, Any]:
    if len(raw) > MAX_UPLOAD_GLB_BYTES:
        raise ValueError("GLB 模型超过 80MB 限制")
    if len(raw) < 12 or raw[:4] != b"glTF":
        raise ValueError("无效的 GLB 二进制文件头（需为标准 glTF Binary .glb）")

    _, paths, _, _ = config_loader.get_bundle()
    models_dir = paths.room_root / "public" / "assets" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)

    stem = re.sub(r"[^a-zA-Z0-9_-]", "_", Path(filename or "custom.glb").stem)[:40] or "custom"
    target = models_dir / f"{stem}.glb"
    target.write_bytes(raw)
    if activate:
        (models_dir / "da-feiyu.opt.glb").write_bytes(raw)
    return {"ok": True, "filename": target.name, "activated": bool(activate), "size_mb": round(len(raw) / (1024 * 1024), 2)}


def reset_custom_glb() -> dict[str, Any]:
    _, paths, _, _ = config_loader.get_bundle()
    active_file = paths.room_root / "public" / "assets" / "models" / "da-feiyu.opt.glb"
    removed = False
    if active_file.is_file():
        active_file.unlink()
        removed = True
    return {"ok": True, "removed_active_glb": removed}


# ---------------------------------------------------------------------------
# 6. Creative Spaces: Diary, Letters, Drawer, Album, Materials, Stickers
# ---------------------------------------------------------------------------

def _read_jsonl_file(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
        except Exception:
            continue
    return rows


def list_home_files(area: str) -> list[dict[str, Any]]:
    _, paths, _, _ = config_loader.get_bundle()
    root_map = {
        "diary": paths.diary_dir,
        "letters": paths.letters_dir,
        "drawer": paths.drawer_dir,
        "workspace": paths.workspace_dir,
    }
    base = root_map.get(area)
    if base is None:
        raise ValueError(f"不支持的家庭目录区域: {area}")
    base.mkdir(parents=True, exist_ok=True)

    items: list[dict[str, Any]] = []
    for root, _, files in os.walk(base):
        for fn in sorted(files):
            fp = Path(root) / fn
            if fp.is_symlink():
                continue
            try:
                sandbox.verify_sandbox_path(fp, allowed_roots=[base])
            except Exception:
                continue
            rel = fp.relative_to(base).as_posix()
            st = fp.stat()
            items.append({
                "name": fn,
                "rel_path": rel,
                "size_bytes": st.st_size,
                "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
    items.sort(key=lambda x: x["modified_at"], reverse=True)
    return items


def read_home_file(area: str, rel_path: str) -> dict[str, Any]:
    _, paths, _, _ = config_loader.get_bundle()
    root_map = {
        "diary": paths.diary_dir,
        "letters": paths.letters_dir,
        "drawer": paths.drawer_dir,
        "workspace": paths.workspace_dir,
    }
    base = root_map.get(area)
    if base is None:
        raise ValueError(f"不支持的区域: {area}")
    target = sandbox.verify_sandbox_path(base / rel_path, allowed_roots=[base])
    target.relative_to(base.resolve())
    if not target.is_file():
        raise FileNotFoundError("文件不存在")
    content = target.read_text(encoding="utf-8", errors="replace")
    return {"area": area, "rel_path": rel_path, "content": content, "chars": len(content)}


def write_home_file(area: str, rel_path: str, content: str) -> dict[str, Any]:
    _, paths, _, _ = config_loader.get_bundle()
    root_map = {
        "diary": paths.diary_dir,
        "letters": paths.letters_dir,
        "drawer": paths.drawer_dir,
        "workspace": paths.workspace_dir,
    }
    base = root_map.get(area)
    if base is None:
        raise ValueError(f"不支持的区域: {area}")
    clean_rel = rel_path.strip().lstrip("/\\")
    if not clean_rel or ".." in Path(clean_rel).parts:
        raise ValueError("非法相对路径")
    target = sandbox.verify_sandbox_path(base / clean_rel, allowed_roots=[base])
    target.relative_to(base.resolve())
    _atomic_write_text(target, content)
    return {"ok": True, "area": area, "rel_path": clean_rel, "chars": len(content)}


def get_album_and_materials() -> dict[str, Any]:
    _, paths, _, _ = config_loader.get_bundle()
    album_rows = list(reversed(_read_jsonl_file(paths.album_dir / "album.jsonl")))
    for r in album_rows:
        fn = Path(str(r.get("filename") or r.get("path") or "")).name
        r["image_url"] = f"/api/media/album/{fn}" if fn and (paths.album_dir / fn).is_file() else ""

    mat_rows = list(reversed(_read_jsonl_file(paths.materials_dir / "materials.jsonl")))
    for r in mat_rows:
        fn = Path(str(r.get("filename") or r.get("path") or "")).name
        r["image_url"] = f"/api/media/materials/{fn}" if fn and (paths.materials_dir / fn).is_file() else ""

    return {"album": album_rows, "materials": mat_rows}


def upload_material(filename: str, raw: bytes, title: str = "", note: str = "", audience: str = "self") -> dict[str, Any]:
    if len(raw) > MAX_UPLOAD_IMAGE_BYTES:
        raise ValueError("素材图超过 15MB 限制")
    ext = Path(filename or "material.png").suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise ValueError(f"仅支持图片格式: {', '.join(sorted(ALLOWED_IMAGE_EXTS))}")

    _, paths, _, _ = config_loader.get_bundle()
    paths.materials_dir.mkdir(parents=True, exist_ok=True)
    ts = _now_tz().strftime("%Y-%m-%d %H:%M:%S")
    stem = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fff-]", "_", Path(title or filename).stem)[:32] or "material"
    stamp = _now_tz().strftime("%Y%m%d_%H%M%S")
    final_name = f"{stamp}_{stem}{ext}"
    dest = sandbox.verify_sandbox_path(paths.materials_dir / final_name, allowed_roots=[paths.materials_dir])
    dest.write_bytes(raw)

    mat_id = "mat_" + hashlib.sha256(f"{final_name}|{ts}".encode("utf-8")).hexdigest()[:12]
    entry = {
        "material_id": mat_id,
        "title": (title or stem).strip()[:60],
        "filename": final_name,
        "note": (note or "").strip()[:200],
        "vision_summary": (note or title or stem).strip()[:200],
        "audience": audience if audience in ("self", "owner", "public") else "self",
        "source": "web-console",
        "ts": ts,
    }
    jsonl_path = paths.materials_dir / "materials.jsonl"
    with jsonl_path.open("a", encoding="utf-8", newline="\n") as fp:
        fp.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return {"ok": True, "item": {**entry, "image_url": f"/api/media/materials/{final_name}"}}


def _stickers_dir() -> Path:
    _, paths, _, _ = config_loader.get_bundle()
    d = paths.astrbot_data / "stickers"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_stickers() -> dict[str, Any]:
    d = _stickers_dir()
    idx_f = d / "index.json"
    cat_f = d / "catalog.json"
    index = json.loads(idx_f.read_text(encoding="utf-8")) if idx_f.is_file() else {}
    catalog = json.loads(cat_f.read_text(encoding="utf-8")) if cat_f.is_file() else {}
    moods = []
    for mood, files in index.items():
        items = []
        for fn in files or []:
            items.append({
                "filename": fn,
                "desc": catalog.get(fn, ""),
                "image_url": f"/api/media/stickers/{fn}" if (d / fn).is_file() else "",
            })
        moods.append({"mood": mood, "items": items})
    return {"moods": moods, "total": sum(len(m["items"]) for m in moods)}


def upload_sticker(mood: str, filename: str, raw: bytes, desc: str = "") -> dict[str, Any]:
    if len(raw) > MAX_UPLOAD_IMAGE_BYTES:
        raise ValueError("表情包图片超过 15MB 限制")
    ext = Path(filename or "sticker.png").suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise ValueError("仅支持 PNG/JPG/WebP/GIF 图片")
    clean_mood = "".join(ch for ch in (mood or "cute").strip().lower() if ch.isalnum() or ch == "_")[:12] or "cute"
    d = _stickers_dir()
    stem = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fff-]", "_", Path(filename or "sticker").stem)[:24] or "stk"
    final_name = f"{clean_mood}_{_now_tz().strftime('%Y%m%d%H%M%S')}_{stem}{ext}"
    (d / final_name).write_bytes(raw)

    idx_f = d / "index.json"
    cat_f = d / "catalog.json"
    index = json.loads(idx_f.read_text(encoding="utf-8")) if idx_f.is_file() else {}
    catalog = json.loads(cat_f.read_text(encoding="utf-8")) if cat_f.is_file() else {}
    index.setdefault(clean_mood, [])
    if final_name not in index[clean_mood]:
        index[clean_mood].append(final_name)
    catalog[final_name] = (desc or stem).strip()[:120]
    _atomic_write_json(idx_f, index)
    _atomic_write_json(cat_f, catalog)
    return {"ok": True, "mood": clean_mood, "filename": final_name, "desc": catalog[final_name]}


def resolve_media_file(kind: str, subpath: str) -> Path:
    _, paths, _, _ = config_loader.get_bundle()
    clean = subpath.lstrip("/\\")
    if ".." in Path(clean).parts:
        raise PermissionError("非法媒体路径")

    if kind == "album":
        base = paths.album_dir.resolve()
        target = (base / Path(clean).name).resolve()
    elif kind == "materials":
        base = paths.materials_dir.resolve()
        target = (base / Path(clean).name).resolve()
    elif kind == "stickers":
        base = _stickers_dir().resolve()
        target = (base / Path(clean).name).resolve()
    elif kind == "outfit":
        parts = Path(clean).parts
        if len(parts) != 2:
            raise PermissionError("非法服装图路径")
        base = (paths.room_root / "public" / "assets" / "outfits").resolve()
        target = (base / parts[0] / parts[1]).resolve()
    else:
        raise ValueError("未知媒体类型")

    target.relative_to(base)
    if not target.is_file() or target.suffix.lower() not in ALLOWED_IMAGE_EXTS:
        raise FileNotFoundError("媒体文件不存在")
    return target


# ---------------------------------------------------------------------------
# 7. All 36 Plugins Matrix & Single-Plugin Hot Reload
# ---------------------------------------------------------------------------

def get_plugins_matrix() -> dict[str, Any]:
    raw_cfg, paths, _, _ = config_loader.get_bundle()
    plugins = list_plugins_status(paths.repo_root, raw_cfg)
    return {
        "total": len(plugins),
        "categories": CATEGORY_LABELS,
        "plugins": plugins,
    }


def toggle_plugin_flag(plugin_name: str, enabled: bool) -> dict[str, Any]:
    raw_cfg, paths, _, _ = config_loader.get_bundle()
    plugins = {p["name"]: p for p in list_plugins_status(paths.repo_root, raw_cfg)}
    info = plugins.get(plugin_name)
    if not info or not info.get("config_key"):
        raise ValueError(f"插件 {plugin_name} 不支持直接配置总开关")
    section, key = str(info["config_key"]).split(".", 1)
    update_settings({section: {key: bool(enabled)}})
    return {"ok": True, "plugin": plugin_name, "enabled": bool(enabled)}


def hot_reload_plugin(plugin_name: str) -> dict[str, Any]:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", plugin_name):
        raise ValueError("非法插件名")
    raw_cfg, paths, _, _ = config_loader.get_bundle()
    svc = raw_cfg.get("services") or {}
    base_url = str(svc.get("astrbot_dashboard_url") or "http://127.0.0.1:6185").rstrip("/")
    username = str(svc.get("astrbot_username") or "astrbot")
    pwd_md5 = str(svc.get("astrbot_password_md5") or "")
    if not pwd_md5:
        return {
            "ok": False,
            "message": "尚未配置 AstrBot Dashboard 密码（可在「全局配置与密钥」填写 services.astrbot_password_md5）。",
        }

    reload_script = paths.repo_root / "scripts" / "astrbot_reload.py"
    spec = importlib.util.spec_from_file_location("living_pet_reload_helper", str(reload_script))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        rc = mod.reload_single_plugin(plugin_name, base_url=base_url, username=username, password_md5=pwd_md5)
        return {
            "ok": rc == 0,
            "code": rc,
            "message": f"插件 {plugin_name} 热重载成功并已核验 activated=True" if rc == 0 else f"热重载返回码 {rc}，请检查 AstrBot 控制台日志",
        }
    except Exception as exc:
        return {"ok": False, "message": f"无法连接 AstrBot Dashboard ({base_url}): {exc}"}
