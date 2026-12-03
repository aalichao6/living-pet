"""Hard filesystem sandbox guard for living-pet role tools.

Confines role file operations strictly inside `./home/` (or explicitly approved
subdirectories under `./home/`), blocking path traversal, symlinks/junctions,
system directories, and repository config/database files.
"""

from __future__ import annotations

import os
from pathlib import Path

from .config_loader import get_bundle

SYSTEM_FORBIDDEN_NAMES = frozenset({
    "windows", "system32", "syswow64", "program files", "program files (x86)",
    "programdata", "appdata", ".ssh", ".gnupg", ".aws", ".kube", "$recycle.bin",
    "system volume information",
})


class SandboxViolation(PermissionError):
    """Raised when a tool attempts to access a path outside the allowed home sandbox."""


def _has_symlink_or_reparse(path: Path, stop_at: Path) -> bool:
    cur = path
    stop = stop_at.resolve(strict=False)
    while True:
        try:
            if cur.exists() and (cur.is_symlink() or (hasattr(cur, "is_junction") and cur.is_junction())):
                return True
        except OSError:
            return True
        if cur == stop or cur.parent == cur:
            break
        cur = cur.parent
    return False


def get_allowed_home_roots(*, subdirs: list[str] | None = None) -> list[Path]:
    _, paths, ids, _ = get_bundle()
    home = paths.home_root.resolve(strict=False)
    names = subdirs if subdirs is not None else ids.fskit_allowed_subdirs
    if not names:
        return [home]
    roots: list[Path] = []
    for sub in names:
        clean = str(sub).strip().strip("/\\")
        if not clean or ".." in Path(clean).parts:
            continue
        candidate = (home / clean).resolve(strict=False)
        if candidate == home or home in candidate.parents:
            roots.append(candidate)
    return roots or [home]


def verify_sandbox_path(raw_path: str | Path, *, allowed_roots: list[Path] | None = None) -> Path:
    _, paths, _, _ = get_bundle()
    home = paths.home_root.resolve(strict=False)
    roots = [r.resolve(strict=False) for r in (allowed_roots or [home])]

    text = str(raw_path or "").strip()
    if not text:
        return roots[0]

    p = Path(text)
    if not p.is_absolute():
        p = home / p

    for part in p.parts:
        if part == ".." or part.lower() in SYSTEM_FORBIDDEN_NAMES:
            raise SandboxViolation("访问被沙箱拒绝：禁止跳出角色家庭目录或访问系统受保护目录。")

    resolved = p.resolve(strict=False)

    # Explicitly block repository sensitive internals even if misconfigured
    protected_internals = (
        paths.repo_root / "config",
        paths.repo_root / "core",
        paths.repo_root / "plugins",
        paths.astrbot_root,
        paths.room_private_dir,
    )
    for prot in protected_internals:
        prot_res = prot.resolve(strict=False)
        if resolved == prot_res or prot_res in resolved.parents:
            raise SandboxViolation("访问被沙箱拒绝：禁止读取或修改框架配置、插件代码与运行数据库。")

    inside = any(resolved == r or r in resolved.parents for r in roots)
    if not inside:
        raise SandboxViolation("访问被沙箱拒绝：仅允许访问角色专属家庭目录（./home/）。")

    for r in roots:
        if resolved == r or r in resolved.parents:
            if _has_symlink_or_reparse(p, r):
                raise SandboxViolation("访问被沙箱拒绝：检测到符号链接或目录联接点。")
            break

    return resolved


def get_core_deny_paths() -> tuple[Path, ...]:
    """Return protected paths that workspace tools must never touch."""
    _, paths, _, _ = get_bundle()
    candidates = [
        paths.astrbot_data / "memory",
        paths.astrbot_db,
        paths.astrbot_data / "archive",
        paths.astrbot_data / "config",
        paths.cmd_config,
        paths.astrbot_data / "plugins",
        paths.repo_root / "config",
        paths.repo_root / "core",
        paths.repo_root / "plugins",
        paths.diary_dir,
        paths.letters_dir,
    ]
    sys_root = os.environ.get("SystemRoot")
    if sys_root:
        candidates.append(Path(sys_root))
    return tuple(candidates)
