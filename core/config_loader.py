"""Unified configuration loader and portable path/binary resolver for living-pet.

Loads `config/settings.default.json` merged with user overrides in `config/settings.json`
(gitignored), resolving all paths relative to the repository root without hardcoded drives.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any

REPO_ROOT = Path(os.environ.get("LIVING_PET_ROOT") or Path(__file__).resolve().parents[1]).resolve()
DEFAULT_SETTINGS_PATH = REPO_ROOT / "config" / "settings.default.json"
USER_SETTINGS_PATH = REPO_ROOT / "config" / "settings.json"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = copy.deepcopy(val)
    return merged


def load_raw_settings() -> dict[str, Any]:
    base: dict[str, Any] = {}
    if DEFAULT_SETTINGS_PATH.is_file():
        base = json.loads(DEFAULT_SETTINGS_PATH.read_text(encoding="utf-8-sig"))
    if USER_SETTINGS_PATH.is_file():
        try:
            user_cfg = json.loads(USER_SETTINGS_PATH.read_text(encoding="utf-8-sig"))
            if isinstance(user_cfg, dict):
                base = _deep_merge(base, user_cfg)
        except Exception:
            pass
    return base


def resolve_repo_path(raw: str | Path) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p.resolve()
    return (REPO_ROOT / p).resolve()


class PathRegistry:
    """Resolved filesystem locations for runtime data, room assets, and ./home/ sandbox."""

    def __init__(self, settings: dict[str, Any]) -> None:
        p = settings.get("paths", {})
        self.repo_root: Path = REPO_ROOT
        astrbot_env = os.environ.get("ASTRBOT_ROOT")
        self.astrbot_root: Path = Path(astrbot_env).resolve() if astrbot_env else resolve_repo_path(
            p.get("astrbot_root", "./runtime/astrbot")
        )
        self.astrbot_data: Path = self.astrbot_root / "data"
        self.astrbot_db: Path = self.astrbot_data / "data_v4.db"
        self.cmd_config: Path = self.astrbot_data / "cmd_config.json"
        self.onebot_messages_db: Path = self.astrbot_data / "onebot_messages.db"

        self.home_root: Path = resolve_repo_path(p.get("home_root", "./home"))
        self.diary_dir: Path = resolve_repo_path(p.get("diary_dir", "./home/diary"))
        self.drawer_dir: Path = resolve_repo_path(p.get("drawer_dir", "./home/drawer"))
        self.letters_dir: Path = resolve_repo_path(p.get("letters_dir", "./home/letters"))
        self.letter_file: Path = self.letters_dir / "letters.md"
        self.daybook_file: Path = self.letters_dir / "daybook.md"
        self.companion_diary_dir: Path = resolve_repo_path(
            p.get("companion_diary_dir", "./home/letters/companion_diary")
        )
        self.album_dir: Path = resolve_repo_path(p.get("album_dir", "./home/album"))
        self.materials_dir: Path = resolve_repo_path(p.get("materials_dir", "./home/materials"))
        self.stickers_dir: Path = resolve_repo_path(p.get("stickers_dir", "./home/stickers"))
        self.workspace_dir: Path = resolve_repo_path(p.get("workspace_dir", "./home/workspace"))

        self.room_root: Path = self.repo_root / "room"
        self.room_private_dir: Path = resolve_repo_path(p.get("room_private_dir", "./runtime/room_private"))
        self.manual_file: Path = resolve_repo_path(p.get("manual_file", "./config/manual.default.md"))


class IdentityRegistry:
    """Dynamic role, owner, group, and privilege identifiers (zero hardcoded personal IDs)."""

    def __init__(self, settings: dict[str, Any]) -> None:
        ident = settings.get("identity", {})
        hp = settings.get("high_privilege", {})
        svc = settings.get("services", {})
        auto = settings.get("autonomy", {})

        self.bot_name: str = str(ident.get("bot_name") or "小宠")
        self.bot_nickname: str = str(ident.get("bot_nickname") or self.bot_name)
        self.bot_qq: str = str(ident.get("bot_qq") or "")
        self.persona_id: str = str(ident.get("persona_id") or "default")
        self.owner_name: str = str(ident.get("owner_name") or "主人")
        self.owner_qq: str = str(ident.get("owner_qq") or "")
        self.owner_origin: str = f"qq:FriendMessage:{self.owner_qq}" if self.owner_qq else "qq:FriendMessage:owner"
        self.companion_name: str = str(ident.get("companion_name") or "家人")

        wakes = ident.get("wake_names") or [self.bot_name, self.bot_nickname]
        self.wake_names: tuple[str, ...] = tuple(dict.fromkeys(str(x) for x in wakes if str(x).strip()))
        legacy = ident.get("legacy_bot_names") or []
        self.legacy_bot_names: tuple[str, ...] = tuple(dict.fromkeys(str(x) for x in legacy if str(x).strip()))
        self.self_labels: frozenset[str] = frozenset(
            x for x in (self.bot_name, self.bot_nickname, *self.wake_names, *self.legacy_bot_names) if x
        )

        trusted = set(str(x) for x in (ident.get("trusted_private_users") or []) if str(x).strip())
        if self.owner_qq:
            trusted.add(self.owner_qq)
        self.trusted_private_users: set[str] = trusted

        self.buddy_bot_ids: set[str] = {str(x) for x in (ident.get("buddy_bot_ids") or []) if str(x).strip()}
        self.allowed_groups: dict[str, str] = {
            str(k): str(v) for k, v in (ident.get("allowed_groups") or {}).items() if str(k).strip()
        }
        v_groups = {str(x) for x in (ident.get("voice_groups") or []) if str(x).strip()}
        self.voice_groups: set[str] = v_groups or set(self.allowed_groups.keys())

        aliases: dict[str, str] = {}
        if self.owner_qq:
            for k in ("主人", self.owner_name):
                aliases[k] = self.owner_qq
        for k, v in (ident.get("person_aliases") or {}).items():
            if str(k).strip() and str(v).strip():
                aliases[str(k)] = str(v)
        self.person_aliases: dict[str, str] = aliases

        self.bili_owner_uid: str = str(ident.get("bili_owner_uid") or "")
        self.bili_self_uid: str = str(ident.get("bili_self_uid") or "")

        self.room_host: str = str(svc.get("room_host") or "127.0.0.1")
        self.room_port: int = int(svc.get("room_port") or 13110)
        self.transient_view_hosts: set[str] = {
            str(x).lower() for x in (svc.get("transient_view_hosts") or ["api.deepseek.com"])
        }

        self.timezone: str = str(auto.get("timezone") or "Asia/Shanghai")
        self.own_time_enabled: bool = bool(auto.get("own_time_enabled", False))
        self.heartbeat_enabled: bool = bool(auto.get("heartbeat_enabled", False))
        self.panic_stop: bool = bool(auto.get("panic_stop", False))

        self.fskit_enabled: bool = bool(hp.get("fskit_enabled", False))
        self.fskit_allowed_subdirs: list[str] = [str(x) for x in (hp.get("fskit_allowed_subdirs") or [])]
        self.pc_enabled: bool = bool(hp.get("pc_enabled", False))
        self.pc_app_whitelist: dict[str, list[str] | str] = dict(hp.get("pc_app_whitelist") or {})
        self.listen_enabled: bool = bool(hp.get("listen_enabled", False))
        self.mc_enabled: bool = bool(hp.get("mc_enabled", False))
        self.mc_pack_dir: str = str(hp.get("mc_pack_dir") or "")


class BinaryRegistry:
    """Portable executable discovery without hardcoded user paths."""

    def __init__(self, settings: dict[str, Any], repo_root: Path) -> None:
        b = settings.get("binaries", {})
        self._cfg = b
        self._repo = repo_root

    @property
    def python(self) -> str:
        custom = str(self._cfg.get("python_bin") or "").strip()
        if custom and Path(custom).is_file():
            return custom
        return sys.executable

    @property
    def node(self) -> str:
        custom = str(self._cfg.get("node_bin") or "").strip()
        if custom and Path(custom).is_file():
            return custom
        return shutil.which("node") or "node"

    @property
    def ffmpeg(self) -> str:
        custom = str(self._cfg.get("ffmpeg_bin") or "").strip()
        if custom and Path(custom).is_file():
            return custom
        found = shutil.which("ffmpeg")
        if found:
            return found
        try:
            import imageio_ffmpeg  # type: ignore

            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            return "ffmpeg"

    @property
    def electron(self) -> str:
        custom = str(self._cfg.get("electron_bin") or "").strip()
        if custom and Path(custom).is_file():
            return custom
        bundled = self._repo / "desktop" / "companion-app" / "runtime-verified" / (
            "electron.exe" if os.name == "nt" else "electron"
        )
        if bundled.is_file():
            return str(bundled)
        return shutil.which("electron") or str(bundled)


_CACHED_RAW: dict[str, Any] | None = None
_CACHED_PATHS: PathRegistry | None = None
_CACHED_IDS: IdentityRegistry | None = None
_CACHED_BINS: BinaryRegistry | None = None
_CACHED_STAMP: tuple[int, int] = (-1, -1)


def _current_settings_stamp() -> tuple[int, int]:
    try:
        st = USER_SETTINGS_PATH.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


def reload_all() -> tuple[dict[str, Any], PathRegistry, IdentityRegistry, BinaryRegistry]:
    global _CACHED_RAW, _CACHED_PATHS, _CACHED_IDS, _CACHED_BINS, _CACHED_STAMP
    _CACHED_STAMP = _current_settings_stamp()
    _CACHED_RAW = load_raw_settings()
    _CACHED_PATHS = PathRegistry(_CACHED_RAW)
    _CACHED_IDS = IdentityRegistry(_CACHED_RAW)
    _CACHED_BINS = BinaryRegistry(_CACHED_RAW, REPO_ROOT)
    return _CACHED_RAW, _CACHED_PATHS, _CACHED_IDS, _CACHED_BINS


def get_bundle() -> tuple[dict[str, Any], PathRegistry, IdentityRegistry, BinaryRegistry]:
    if (
        _CACHED_RAW is None
        or _CACHED_PATHS is None
        or _CACHED_IDS is None
        or _CACHED_BINS is None
        or _current_settings_stamp() != _CACHED_STAMP
    ):
        return reload_all()
    return _CACHED_RAW, _CACHED_PATHS, _CACHED_IDS, _CACHED_BINS
