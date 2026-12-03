#!/usr/bin/env python3
"""Serial single-plugin hot-reload helper for AstrBot 4.29.1.

Reads dashboard URL and credentials from `config/settings.json` (or CLI / env overrides)
and verifies `activated: True` after reload.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.config_loader import get_bundle  # noqa: E402


def http_json(url: str, *, method: str = "GET", payload: dict | None = None, token: str = "") -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def reload_single_plugin(plugin_name: str, *, base_url: str, username: str, password_md5: str) -> int:
    login_res = http_json(
        f"{base_url}/api/auth/login",
        method="POST",
        payload={"username": username, "password": password_md5},
    )
    if login_res.get("status") != "ok":
        print(f"[FAIL] Dashboard login failed: {login_res.get('message')}", file=sys.stderr)
        return 1
    token = login_res["data"]["token"]

    rel_res = http_json(
        f"{base_url}/api/plugin/reload",
        method="POST",
        payload={"name": plugin_name},
        token=token,
    )
    if rel_res.get("status") != "ok":
        print(f"[FAIL] Reload failed for {plugin_name}: {rel_res}", file=sys.stderr)
        return 1

    list_res = http_json(f"{base_url}/api/plugin/get?name={plugin_name}", token=token)
    items = list_res.get("data") or []
    target = next((p for p in items if p.get("name") == plugin_name), None)
    activated = bool(target and target.get("activated"))
    print(f"[{'OK' if activated else 'WARN'}] plugin={plugin_name} activated={activated}")
    return 0 if activated else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hot-reload a single AstrBot plugin.")
    parser.add_argument("plugin", help="Single plugin directory name to reload.")
    parser.add_argument("--url", default="", help="Override AstrBot dashboard URL.")
    parser.add_argument("--username", default="", help="Override dashboard username.")
    parser.add_argument("--password", default="", help="Plaintext dashboard password (will be MD5 hashed).")
    args = parser.parse_args(argv)

    raw_cfg, _, _, _ = get_bundle()
    svc = raw_cfg.get("services", {})
    base_url = (args.url or os.environ.get("ASTRBOT_DASHBOARD_URL") or svc.get("astrbot_dashboard_url") or "http://127.0.0.1:6185").rstrip("/")
    username = args.username or os.environ.get("ASTRBOT_USERNAME") or svc.get("astrbot_username") or "astrbot"
    pwd_plain = args.password or os.environ.get("ASTRBOT_PASSWORD") or ""
    pwd_md5 = hashlib.md5(pwd_plain.encode("utf-8")).hexdigest() if pwd_plain else str(svc.get("astrbot_password_md5") or "")
    if not pwd_md5:
        print("Error: Provide --password, ASTRBOT_PASSWORD env var, or services.astrbot_password_md5 in config/settings.json.", file=sys.stderr)
        return 1

    return reload_single_plugin(args.plugin, base_url=base_url, username=username, password_md5=pwd_md5)


if __name__ == "__main__":
    sys.exit(main())
