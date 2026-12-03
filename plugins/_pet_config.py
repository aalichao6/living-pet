"""Bridge module inside `data/plugins/` exposing `living-pet` core configuration & sandbox."""

from __future__ import annotations

import os
from pathlib import Path
import sys


def _locate_repo_root() -> Path:
    env_root = os.environ.get("LIVING_PET_ROOT")
    if env_root and (Path(env_root) / "core" / "config_loader.py").is_file():
        return Path(env_root).resolve()
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "core" / "config_loader.py").is_file():
            return parent
    raise RuntimeError("Cannot locate living-pet repository root; set LIVING_PET_ROOT environment variable.")


REPO_ROOT = _locate_repo_root()
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import budget_guard as BUDGET_GUARD  # noqa: E402
from core import onebot_mirror as ONEBOT_MIRROR  # noqa: E402
from core import sandbox as SANDBOX  # noqa: E402
from core.config_loader import get_bundle, reload_all  # noqa: E402

RAW_CFG, PATHS, IDS, BINS = get_bundle()

__all__ = [
    "Path",
    "REPO_ROOT",
    "RAW_CFG",
    "PATHS",
    "IDS",
    "BINS",
    "SANDBOX",
    "ONEBOT_MIRROR",
    "BUDGET_GUARD",
    "get_bundle",
    "reload_all",
]
