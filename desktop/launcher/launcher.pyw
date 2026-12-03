#!/usr/bin/env python3
"""Portable GUI launcher for living-pet (manages AstrBot + Room + Web Console)."""

from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import tkinter as tk
import webbrowser

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.config_loader import get_bundle  # noqa: E402


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


class LauncherApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        _, self.paths, self.ids, self.bins = get_bundle()
        raw_cfg, _, _, _ = get_bundle()
        svc = raw_cfg.get("services") or {}
        self.console_port = int(svc.get("console_port") or 13120)
        self.proc: subprocess.Popen | None = None
        self.console_proc: subprocess.Popen | None = None
        root.title(f"{self.ids.bot_name} · 启动器 (living-pet)")
        root.geometry("540x320")
        root.minsize(520, 300)
        self.status_var = tk.StringVar(value="检测状态中…")
        tk.Label(root, textvariable=self.status_var, font=("Microsoft YaHei UI", 11, "bold")).pack(pady=16)
        btn_frame = tk.Frame(root)
        btn_frame.pack(pady=8)
        tk.Button(btn_frame, text="启动 AstrBot", width=15, command=self.start_astrbot).grid(row=0, column=0, padx=6, pady=4)
        tk.Button(btn_frame, text="停止 AstrBot", width=15, command=self.stop_astrbot).grid(row=0, column=1, padx=6, pady=4)
        tk.Button(btn_frame, text="启动管理控制台", width=15, command=self.start_console).grid(row=1, column=0, padx=6, pady=4)
        tk.Button(btn_frame, text="打开管理控制台", width=15, command=self.open_console).grid(row=1, column=1, padx=6, pady=4)
        tk.Button(btn_frame, text="打开 3D 房间", width=15, command=self.open_room).grid(row=2, column=0, columnspan=2, pady=6)
        self.refresh()

    def start_console(self) -> None:
        if port_open(self.console_port):
            return
        env = {**os.environ, "LIVING_PET_ROOT": str(REPO_ROOT)}
        self.console_proc = subprocess.Popen(
            [self.bins.python, str(REPO_ROOT / "scripts" / "start.py")],
            cwd=str(REPO_ROOT),
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.refresh()

    def open_console(self) -> None:
        if not port_open(self.console_port):
            self.start_console()
            self.root.after(900, lambda: webbrowser.open(f"http://127.0.0.1:{self.console_port}/"))
            return
        webbrowser.open(f"http://127.0.0.1:{self.console_port}/")

    def open_room(self) -> None:
        webbrowser.open(f"http://{self.ids.room_host}:{self.ids.room_port}/room/")

    def start_astrbot(self) -> None:
        if port_open(6185):
            return
        env = {**os.environ, "ASTRBOT_ROOT": str(self.paths.astrbot_root), "LIVING_PET_ROOT": str(REPO_ROOT)}
        self.paths.astrbot_root.mkdir(parents=True, exist_ok=True)
        (self.paths.astrbot_root / ".astrbot").touch(exist_ok=True)
        (self.paths.astrbot_data / "config").mkdir(parents=True, exist_ok=True)
        (self.paths.astrbot_data / "plugins").mkdir(parents=True, exist_ok=True)
        (self.paths.astrbot_data / "temp").mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            [self.bins.python, "-m", "astrbot.cli", "run", "-p", "6185"],
            cwd=str(self.paths.astrbot_root),
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.refresh()

    def stop_astrbot(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.refresh()

    def refresh(self) -> None:
        ab_up = port_open(6185)
        room_up = port_open(self.ids.room_port)
        console_up = port_open(self.console_port)
        onebot_up = port_open(3000)
        self.status_var.set(
            f"AstrBot(6185): {'在线' if ab_up else '离线'}  |  "
            f"控制台({self.console_port}): {'在线' if console_up else '离线'}\n"
            f"房间({self.ids.room_port}): {'在线' if room_up else '离线'}  |  "
            f"OneBot(3000): {'已连' if onebot_up else '未连'}"
        )
        self.root.after(2500, self.refresh)


if __name__ == "__main__":
    win = tk.Tk()
    LauncherApp(win)
    win.mainloop()
