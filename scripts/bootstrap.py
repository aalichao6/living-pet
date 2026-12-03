#!/usr/bin/env python3
"""One-stop environment bootstrapper for living-pet.

Initializes:
1. `./home/` role sandbox directory from `./home_template/` (non-destructive; never overwrites user files).
2. `config/settings.json` and `config/persona.md` from defaults if not yet created.
3. `./runtime/astrbot/data/` runtime skeleton and links/copies `plugins/` into `data/plugins/`.
4. Applies the 6 verified AstrBot 4.29.1 compatibility patches if AstrBot is installed.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(os.environ.get("LIVING_PET_ROOT") or Path(__file__).resolve().parents[1]).resolve()
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.config_loader import reload_all  # noqa: E402
from core import patch_manager  # noqa: E402


def copy_missing_tree(src: Path, dst: Path) -> int:
    copied = 0
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.rglob("*"):
        rel = item.relative_to(src)
        if item.name == ".gitkeep":
            (dst / rel.parent).mkdir(parents=True, exist_ok=True)
            continue
        target = dst / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
            copied += 1
    return copied


def sync_plugins_to_runtime(src_plugins: Path, dst_plugins: Path) -> int:
    dst_plugins.mkdir(parents=True, exist_ok=True)
    count = 0
    for item in src_plugins.iterdir():
        if item.name.startswith(".") or item.name == "__pycache__":
            continue
        target = dst_plugins / item.name
        if item.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(item, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            count += 1
        elif item.is_file():
            shutil.copy2(item, target)
    return count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bootstrap living-pet single-repo workspace.")
    parser.add_argument("--skip-patches", action="store_true", help="Skip applying AstrBot 4.29.1 core patches.")
    parser.add_argument("--site-packages", type=Path, default=None, help="Explicit site-packages path for AstrBot patches.")
    args = parser.parse_args(argv)

    # 1. Seed config/settings.json & config/persona.md if absent
    default_cfg = REPO_ROOT / "config" / "settings.default.json"
    user_cfg = REPO_ROOT / "config" / "settings.json"
    if not user_cfg.exists() and default_cfg.is_file():
        shutil.copy2(default_cfg, user_cfg)
        print(f"[INIT] Created {user_cfg.relative_to(REPO_ROOT)} (Safe Mode: own_time=false, heartbeat=false)")

    example_persona = REPO_ROOT / "config" / "persona.example.md"
    user_persona = REPO_ROOT / "config" / "persona.md"
    if not user_persona.exists() and example_persona.is_file():
        shutil.copy2(example_persona, user_persona)
        print(f"[INIT] Created {user_persona.relative_to(REPO_ROOT)}")

    _, paths, _, _ = reload_all()

    # 2. Initialize ./home/ family sandbox from ./home_template/
    template_dir = REPO_ROOT / "home_template"
    added = copy_missing_tree(template_dir, paths.home_root)
    print(f"[INIT] Home sandbox ready at {paths.home_root} ({added} template file(s) initialized)")

    # 3. Initialize ./runtime/astrbot/data/ structure and mount plugins
    paths.astrbot_root.mkdir(parents=True, exist_ok=True)
    (paths.astrbot_root / ".astrbot").touch(exist_ok=True)
    for sub in ("config", "memory", "day_memory", "starsea", "own_time/logs", "ds_meter", "ctx", "bili", "temp", "video", "voice"):
        (paths.astrbot_data / sub).mkdir(parents=True, exist_ok=True)
    # Leave room_private_dir itself for jingjing_room to create with owner-only Windows DACL
    paths.room_private_dir.parent.mkdir(parents=True, exist_ok=True)

    plugin_dirs = sync_plugins_to_runtime(REPO_ROOT / "plugins", paths.astrbot_data / "plugins")
    print(f"[INIT] Mounted {plugin_dirs} plugin package(s) into {paths.astrbot_data / 'plugins'}")

    # 4. Apply AstrBot 4.29.1 patches if requested and AstrBot is available
    if not args.skip_patches:
        try:
            sp = args.site_packages.resolve() if args.site_packages else patch_manager.detect_site_packages()
            patch_manager.apply_all(sp, patch_manager.DEFAULT_PATCH_DIR)
        except Exception as exc:
            print(f"[NOTE] Skipped AstrBot patch step ({exc}). Install astrbot==4.29.1 and re-run bootstrap.py.")

    print("[DONE] living-pet workspace bootstrap complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
