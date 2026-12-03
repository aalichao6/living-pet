"""Standard OneBot v11 local SQLite message mirror.

Replaces any proprietary protocol client database dependency with a lightweight,
self-contained WAL SQLite table (`messages`) populated directly from standard
AiocqhttpMessageEvent traffic inside AstrBot.
"""

from __future__ import annotations

from collections.abc import Mapping
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any

from .config_loader import get_bundle

_INIT_LOCK = threading.Lock()
_INITIALIZED_DBS: set[Path] = set()
MAX_MIRROR_ROWS = 5000


def get_messages_db_path() -> Path:
    _, paths, _, _ = get_bundle()
    return paths.onebot_messages_db


def _ensure_schema(db_path: Path) -> None:
    resolved = db_path.resolve()
    if resolved in _INITIALIZED_DBS and resolved.is_file():
        return
    with _INIT_LOCK:
        resolved.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(resolved), timeout=3)
        try:
            con.execute("PRAGMA journal_mode=WAL;")
            con.execute(
                "CREATE TABLE IF NOT EXISTS messages ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "timestamp INTEGER NOT NULL, "
                "is_group INTEGER NOT NULL, "
                "session_id TEXT NOT NULL, "
                "data TEXT NOT NULL)"
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_group_session_ts "
                "ON messages(is_group, session_id, timestamp DESC)"
            )
            con.commit()
            _INITIALIZED_DBS.add(resolved)
        finally:
            con.close()


def record_onebot_raw(raw: Mapping[str, Any] | None, *, default_is_group: bool = False, default_session: str = "") -> None:
    if not isinstance(raw, Mapping):
        return
    db_path = get_messages_db_path()
    try:
        _ensure_schema(db_path)
        ts = int(raw.get("time") or time.time())
        msg_type = str(raw.get("message_type") or "")
        is_group = 1 if (msg_type == "group" or raw.get("group_id") or default_is_group) else 0
        if is_group:
            session_id = str(raw.get("group_id") or default_session or "")
        else:
            session_id = str(raw.get("target_id") or raw.get("user_id") or default_session or "")
        if not session_id:
            return
        payload = json.dumps(dict(raw), ensure_ascii=False, default=str)
        con = sqlite3.connect(str(db_path), timeout=3)
        try:
            with con:
                con.execute(
                    "INSERT INTO messages(timestamp, is_group, session_id, data) VALUES (?, ?, ?, ?)",
                    (ts, is_group, session_id, payload),
                )
                # Periodic lightweight cap trim (~1 in 128 inserts)
                if (ts & 0x7F) == 0:
                    con.execute(
                        "DELETE FROM messages WHERE id NOT IN ("
                        "SELECT id FROM messages ORDER BY id DESC LIMIT ?)",
                        (MAX_MIRROR_ROWS,),
                    )
        finally:
            con.close()
    except Exception:
        pass
