#!/usr/bin/env python3
"""Unified launcher for living-pet (Web Management Console + optional AstrBot runtime)."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import webbrowser

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
WEB_CONSOLE_DIR = REPO_ROOT / "web-console"
if str(WEB_CONSOLE_DIR) not in sys.path:
    sys.path.insert(0, str(WEB_CONSOLE_DIR))

from core import config_loader  # noqa: E402


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


def _ensure_bootstrapped() -> None:
    if not config_loader.USER_SETTINGS_PATH.is_file():
        bootstrap_script = REPO_ROOT / "scripts" / "bootstrap.py"
        if bootstrap_script.is_file():
            print("[living-pet] First run detected — initializing config & ./home/ sandbox...")
            subprocess.run([sys.executable, str(bootstrap_script)], check=False)
            config_loader.reload_all()


def main(argv: list[str] | None = None) -> int:
    _ensure_bootstrapped()
    raw_cfg, paths, _, bins = config_loader.get_bundle()
    svc = raw_cfg.get("services") or {}

    parser = argparse.ArgumentParser(description="Start living-pet Web Management Console (and optionally AstrBot).")
    parser.add_argument("--host", default=str(svc.get("console_host") or "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(svc.get("console_port") or 13120))
    parser.add_argument("--with-astrbot", action="store_true", help="Also spawn AstrBot runtime if offline.")
    parser.add_argument("--astrbot-port", type=int, default=6185, help="AstrBot dashboard port (default: 6185).")
    parser.add_argument("--open", action="store_true", help="Open Web Management Console in default browser.")
    args = parser.parse_args(argv)

    ab_proc: subprocess.Popen | None = None
    if args.with_astrbot and not _port_open("127.0.0.1", args.astrbot_port):
        paths.astrbot_root.mkdir(parents=True, exist_ok=True)
        (paths.astrbot_root / ".astrbot").touch(exist_ok=True)
        (paths.astrbot_data / "config").mkdir(parents=True, exist_ok=True)
        (paths.astrbot_data / "plugins").mkdir(parents=True, exist_ok=True)
        (paths.astrbot_data / "temp").mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "ASTRBOT_ROOT": str(paths.astrbot_root), "LIVING_PET_ROOT": str(REPO_ROOT)}
        print(f"[living-pet] Starting AstrBot on port {args.astrbot_port} in {paths.astrbot_root} ...")
        ab_proc = subprocess.Popen(
            [bins.python, "-m", "astrbot.cli", "run", "-p", str(args.astrbot_port)],
            cwd=str(paths.astrbot_root),
            env=env,
        )

    url = f"http://{args.host}:{args.port}/"
    if args.open:
        def _open_later() -> None:
            time.sleep(0.8)
            webbrowser.open(url)
        threading.Thread(target=_open_later, daemon=True).start()

    from backend.server import create_app  # noqa: E402
    from aiohttp import web  # noqa: E402

    print(f"[living-pet] Web Management Console listening on {url}")
    try:
        web.run_app(create_app(), host=args.host, port=args.port, print=None)
    finally:
        if ab_proc and ab_proc.poll() is None:
            ab_proc.terminate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
