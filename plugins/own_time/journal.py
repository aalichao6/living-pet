"""Local records for the coordinator. Prompts and tool responses stay out of the ledger."""

from datetime import datetime
import hashlib
import json
from pathlib import Path
from uuid import uuid4


END_NAMES = {
    "technical_6": "连续六次技术失败", "decisions_cap": "达到60次选事上限",
    "said_stop": "自己收工", "idle_3": "连续三次没有产出", "idle_6": "连着六次没做成", "items_cap": "达到本段操作上限", "timeout": "单段时间到了",
    "night": "进入夜间", "foreground": "主人发来消息", "shutdown": "插件停止",
    "restart": "进程重启", "drawer_unavailable": "抽屉记录不可用",
    "journal_unavailable": "行动日志不可用",
    "provider_unavailable": "模型或角色不可用", "error": "运行出错",
}
RESULT_NAMES = {"done": "做完了", "partial": "做到一半", "idle": "未完成", "uncertain": "结果待确认"}


def fingerprint(parts):
    data = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


class JournalUnavailable(OSError):
    pass


class Journal:
    def __init__(self, root):
        self.root = Path(root)
        self.logs = self.root / "logs"
        self.logs.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "state.json"
        try:
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.state = {}
        if not isinstance(self.state, dict):
            raise ValueError("invalid_own_time_state")
        if self.state.get("pending_write"):
            if active := self.state.get("active"):
                active["uncertain_writes"] += 1
            self.close_write(uncertain=True)
        if active := self.state.get("active"):
            active["end_reason"] = "restart"
            active["end"] = None
            self.finish(active)

    def _save(self):
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.path)
        except OSError as error:
            raise JournalUnavailable("action state could not be saved") from error

    @staticmethod
    def _append(path, text):
        try:
            with path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
        except OSError as error:
            raise JournalUnavailable("action log could not be appended") from error

    def event(self, summary, at, event, **fields):
        row = {"id": summary["id"], "time": at.isoformat(), "event": event, **fields}
        self._append(self.logs / f"events-{at.date().isoformat()}.jsonl", json.dumps(row, ensure_ascii=False) + "\n")

    def start(self, trigger, at):
        summary = {
            "id": uuid4().hex[:12], "day": at.date().isoformat(), "trigger": trigger,
            "start": at.isoformat(), "end": None, "end_reason": None, "duration_seconds": 0,
            "picked": 0, "decisions": 0, "technical_streak": 0, "done": 0, "items": [], "model_calls": 0, "usage_missing_calls": 0,
            "tokens_reported": 0, "tokens_total": None, "cost": None, "uncertain_writes": 0,
        }
        self.checkpoint(summary)
        self.event(summary, at, "started", trigger=trigger)
        return summary

    def checkpoint(self, summary):
        self.state["active"] = summary
        self._save()

    def set_last(self, keys, bvids):
        self.state["last_keys"] = sorted(set(keys))
        self.state["last_bvids"] = sorted(set(bvids))
        self._save()

    def result(self, summary, label, status, reason, attempt="", cause=""):
        row = {"label": label, "status": status, "reason": reason}
        if cause:
            row["cause"] = cause
        if attempt:
            row["attempt"] = attempt
        summary["items"].append(row)
        if status == "done":
            summary["done"] += 1
        recent_row = {**row, "attempt": attempt} if attempt else row
        self.state["recent"] = (self.state.get("recent", []) + [recent_row])[-8:]
        self.checkpoint(summary)

    def write_blocked(self, key):
        return key == self.state.get("pending_write") or key in self.state.get("unconfirmed", ())

    def open_write(self, key):
        if self.state.get("pending_write") or self.write_blocked(key):
            raise RuntimeError("write_not_retried")
        self.state["pending_write"] = key
        self._save()

    def close_write(self, *, uncertain):
        key = self.state.pop("pending_write", None)
        if key and uncertain:
            self.state.setdefault("unconfirmed", []).append(key)
        self._save()

    def finish(self, summary):
        path = self.logs / f"{summary['day']}.jsonl"
        # A crash after the append but before clearing the checkpoint must not duplicate a period.
        try:
            with path.open(encoding="utf-8") as stream:
                already_logged = any(f'"id": "{summary["id"]}"' in line for line in stream)
        except FileNotFoundError:
            already_logged = False
        except OSError as error:
            raise JournalUnavailable("action log could not be read") from error
        if not already_logged:
            self._append(path, json.dumps(summary, ensure_ascii=False) + "\n")
            self._append(self.logs / f"{summary['day']}.md", self._markdown(summary))
        self.state.pop("active", None)
        self._save()

    @staticmethod
    def _markdown(summary):
        start = datetime.fromisoformat(summary["start"]).strftime("%H:%M:%S")
        why = END_NAMES[summary["end_reason"]]
        tokens = f"{summary['tokens_reported']:,} tokens"
        missing = summary["usage_missing_calls"]
        if missing:
            tokens += f" 已报告，{missing} 次用量未知"
        trigger = "回复后" if summary["trigger"] == "reply" else "心跳"
        lines = [f"### {start} · {trigger} · {why}", "",
                 f"选事 {summary.get('decisions','未记录')} 次，占用操作 {summary['picked']} 项，完成事项 {summary['done']} 件，"
                 f"用时 {summary['duration_seconds']} 秒，模型调用 {summary['model_calls']} 次。",
                 f"用量 {tokens}。金额未知。", ""]
        if summary["uncertain_writes"]:
            lines.extend([f"有 {summary['uncertain_writes']} 个写请求待确认。", ""])
        for row in summary["items"]:
            lines.append(f"- {row['label']} · {RESULT_NAMES[row['status']]} · {row['reason']}")
        return "\n".join(lines) + "\n\n"
