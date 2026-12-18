"""A rolling planner view of durable action events."""
from datetime import datetime, timedelta
import json
import os
import re

_STALE_SNACK_EMPTY_RE = re.compile(r"[；;]\s*零食柜里的[^；;。]*?可以跟爹说一声补货")

TOPICS = ("视频", "游戏", "绘画", "音乐", "房间", "阅读", "日常")
DELIVERY = {"sent": "已送达", "unknown": "送达待核对", "failed": "发送失败",
            "unlogged": "已送达，短记未写入", "legacy": "旧流水记有发送，回执未核对"}


def speech_topic(text, video=False):
    if video:
        return "视频"
    for word, topic in (("视频", "视频"), ("游戏", "游戏"), ("画画", "绘画"), ("音乐", "音乐"),
                        ("房间", "房间"), ("读书", "阅读")):
        if word in text:
            return topic
    return "日常"


def planner_event(row):
    kind = row.get("event")
    if kind not in ("say", "picked", "idle", "result", "stopped"):
        return None
    at = datetime.fromisoformat(row["time"])
    if at.tzinfo is None:
        return None
    if kind == "say":
        topic = row.get("topic") or speech_topic(str(row.get("text") or ""))
        state = DELIVERY.get(row.get("delivery"), DELIVERY["legacy"])
        safe = {"id": row.get("id"), "event": kind, "status": state,
                "delivery": row.get("delivery"),
                "topic": topic if topic in TOPICS else "日常",
                "receipt": row.get("receipt")}
    else:
        safe = {key: row.get(key) for key in ("id", "attempt", "event", "label", "status",
                                               "reason", "diary_day", "evidence")}
    return at, safe


DRAFT_CHAR_CAP = 25000
DRAFT_REBUILD_TARGET = 20000
REALTIME_CHAR_CAP = 5000
CHAT_TOTAL_CAP = 30000
CHAT_YESTERDAY_CAP = 15000
DRAFT_HEADER = "【昨日12点至今已确认行动底稿（早于实时区）】"
EXPIRING_HEADER = "【较早的行动记录】"
REALTIME_HEADER = "【当前时间及刚发生的行动回执】"
YESTERDAY_CHAT_PREFIX = "【昨日12点至24点自主行动记录"
TODAY_CHAT_PREFIX = "【今日0点至今自主行动记录"


def window_start(now):
    """Return yesterday 12:00:00 in now's timezone (lazy per-calendar-day anchor)."""
    yday = now.date() - timedelta(days=1)
    return datetime(yday.year, yday.month, yday.day, 12, 0, 0, tzinfo=now.tzinfo)


def floor_quarter_hour(dt):
    return dt.replace(minute=(dt.minute // 15) * 15, second=0, microsecond=0)


def _compress_line_text(rendered_line, limit=140):
    if len(rendered_line) <= limit:
        return rendered_line
    # Keep "MM-DD HH:MM label · state" intact and shorten trailing evidence/reason
    segs = rendered_line.split(" · ")
    if len(segs) >= 3:
        head = " · ".join(segs[:2])
        tail = " · ".join(segs[2:])
        room = max(16, limit - len(head) - 4)
        if len(tail) > room:
            return f"{head} · {tail[:room - 1]}…"
    return rendered_line[:limit - 1] + "…"


class Timeline:
    def __init__(self, logs):
        self.logs = logs
        self.parts = {}
        self.diary_notes = {}
        self._draft = None
        self._fallback_rounds = []
        self._chat_yday_cache = None

    def remember_diary(self, attempt, at, note):
        if attempt and note:
            self.diary_notes[attempt] = at, note

    def _rows(self, day):
        path = self.logs / f"events-{day}.jsonl"
        try:
            with path.open("rb") as stream:
                st = os.fstat(stream.fileno())
                ident = (st.st_dev, st.st_ino)
                old_id, offset, rows, old_mtime = self.parts.get(day, (None, 0, [], None))
                if ident != old_id or st.st_size < offset or (st.st_size == offset and old_mtime != st.st_mtime_ns):
                    offset, rows = 0, []
                stream.seek(offset)
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    offset += len(line)
                    try:
                        entry = planner_event(json.loads(line))
                        if entry:
                            rows.append(entry)
                    except (ValueError, KeyError, AttributeError, TypeError):
                        continue
                self.parts[day] = ident, offset, rows, st.st_mtime_ns
                return rows
        except FileNotFoundError:
            self.parts.pop(day, None)
            return []

    def _collect_entries(self, now):
        """Run the authoritative state machine for [yesterday 12:00:00, now] and return entries + diary set."""
        low = window_start(now)
        self.diary_notes = {key: pair for key, pair in self.diary_notes.items() if low <= pair[0] <= now}
        days = sorted({low.date(), now.date()})
        self.parts = {d: part for d, part in self.parts.items() if d in days}
        events = sorted((entry for day in days for entry in self._rows(day)
                         if low <= entry[0] <= now), key=lambda entry: entry[0])
        actions, pending, receipts, entries = {}, {}, set(), []
        say_by_ref = {}
        stop_counts = {}
        terminal = {}
        by_attempt = {}
        conflicted_labels = set()

        for at, row in events:
            kind = row["event"]
            if kind == "say":
                ref = row["receipt"]
                if ref and ref in receipts:
                    prev = say_by_ref.get(ref)
                    if prev is not None:
                        prev["earliest_at"] = min(prev["earliest_at"], at)
                        prev["latest_at"] = max(prev["latest_at"], at)
                    continue
                if ref:
                    receipts.add(ref)
                body = f"给主人发QQ（{row['topic']}） · {row['status']}"
                confirmed = bool(ref and row.get("delivery") in ("sent", "unlogged"))
                uid = ("say", str(ref)) if confirmed else None
                ent = {
                    "uid": uid,
                    "kind": "say",
                    "round_id": str(row.get("id") or ""),
                    "attempt": "",
                    "label": f"给主人发QQ（{row['topic']}）",
                    "status": "done" if confirmed else "uncertain",
                    "reason": row["status"],
                    "at": at,
                    "earliest_at": at,
                    "latest_at": at,
                    "body": body,
                    "rendered_line": f"{at:%m-%d %H:%M} {body}",
                    "diary_day": None,
                    "terminal_confirmed": confirmed,
                    "conflicted": False,
                }
                if ref:
                    say_by_ref[ref] = ent
                entries.append(ent)
                continue

            if kind == "stopped":
                body = "收工 · " + (row["reason"] or "结束")
                rid = str(row.get("id") or "")
                if rid:
                    skey = (rid, at.isoformat())
                    occ = stop_counts.get(skey, 0)
                    stop_counts[skey] = occ + 1
                    uid = ("stop", rid, at.isoformat(), occ)
                    confirmed = True
                else:
                    uid = None
                    confirmed = False
                entries.append({
                    "uid": uid,
                    "kind": "stopped",
                    "round_id": rid,
                    "attempt": "",
                    "label": "收工",
                    "status": "done",
                    "reason": row["reason"] or "结束",
                    "at": at,
                    "earliest_at": at,
                    "latest_at": at,
                    "body": body,
                    "rendered_line": f"{at:%m-%d %H:%M} {body}",
                    "diary_day": None,
                    "terminal_confirmed": confirmed,
                    "conflicted": False,
                })
                continue

            label = row["label"] or "自主行动"
            key = row["id"], row["attempt"]
            legacy_key = row["id"], label
            has_full_uid = bool(row["id"] and row["attempt"])

            if kind == "picked":
                if key[1] and key in actions:
                    continue
                if key[1]:
                    actions[key] = len(entries)
                else:
                    pending.setdefault(legacy_key, []).append(len(entries))
                body = label + " · 结果待核对"
                ent = {
                    "uid": ("act", str(row["id"]), str(row["attempt"])) if has_full_uid else None,
                    "kind": "action",
                    "round_id": str(row["id"] or ""),
                    "attempt": str(row["attempt"] or ""),
                    "label": label,
                    "status": "uncertain",
                    "reason": "结果待核对",
                    "at": at,
                    "earliest_at": at,
                    "latest_at": at,
                    "body": body,
                    "rendered_line": f"{at:%m-%d %H:%M} {body}",
                    "diary_day": None,
                    "terminal_confirmed": False,
                    "conflicted": False,
                }
                if ent["attempt"]:
                    by_attempt[ent["attempt"]] = ent
                entries.append(ent)
                continue

            if key[1]:
                idx = actions.get(key)
            else:
                matches = pending.get(legacy_key, [])
                idx = matches.pop() if len(matches) == 1 and row["id"] else None
            if idx is None and not key[1]:
                # An orphan legacy result cannot change a different action's status.
                body = label + " · 旧结果归属待核对"
                entries.append({
                    "uid": None,
                    "kind": "legacy_orphan",
                    "round_id": str(row["id"] or ""),
                    "attempt": "",
                    "label": label,
                    "status": "uncertain",
                    "reason": "旧结果归属待核对",
                    "at": at,
                    "earliest_at": at,
                    "latest_at": at,
                    "body": body,
                    "rendered_line": f"{at:%m-%d %H:%M} {body}",
                    "diary_day": None,
                    "terminal_confirmed": False,
                    "conflicted": False,
                })
                continue

            if key[1]:
                signature = (row["status"], row["label"], row["reason"], row["diary_day"], row["evidence"])
                if key in terminal:
                    ent = entries[actions[key]]
                    ent["earliest_at"] = min(ent["earliest_at"], at)
                    if signature != terminal[key]:
                        ent["latest_at"] = max(ent["latest_at"], at)
                        ent["body"] = label + " · 回执不一致，结果待核对"
                        ent["rendered_line"] = f"{ent['at']:%m-%d %H:%M} {ent['body']}"
                        ent["diary_day"] = None
                        ent["terminal_confirmed"] = False
                        ent["conflicted"] = True
                        ent["status"] = "uncertain"
                        ent["reason"] = "回执不一致，结果待核对"
                        conflicted_labels.add(ent["label"])
                        conflicted_labels.add(label)
                    continue
                terminal[key] = signature

            state = {"done": "完成", "partial": "部分完成", "idle": "未完成", "uncertain": "结果待核对"}.get(
                row["status"], "结果待核对"
            )
            legacy_unverified = False
            if not key[1] and label.startswith("读日记 ·") and row["status"] == "done" and not row["diary_day"]:
                state = "旧工具有回执，是否读到正文待核对"
                legacy_unverified = True
            parts = [label, state]
            clean_reason = _STALE_SNACK_EMPTY_RE.sub("", str(row["reason"] or "")).strip()
            if clean_reason and clean_reason not in ("工具已返回结果", "工具没有完成所选事项"):
                parts.append(clean_reason)
            dday = None
            note_at = None
            if row["diary_day"] and row["status"] == "done":
                dday = row["diary_day"]
                note = self.diary_notes.get(row["attempt"])
                if note:
                    note_at = note[0]
                    parts.append("读到的片段：" + note[1])
                else:
                    parts.append("已读，暂无摘要")
            elif row["evidence"]:
                parts.append(row["evidence"])
            body = " · ".join(parts)
            confirmed = bool(
                has_full_uid
                and row["status"] in ("done", "partial", "idle")
                and not legacy_unverified
            )
            eff_status = row["status"] if row["status"] in ("done", "partial", "idle", "uncertain") else "uncertain"
            eff_reason = clean_reason or state

            if idx is None:
                actions[key] = len(entries)
                earliest = min(at, note_at) if note_at else at
                latest = max(at, note_at) if note_at else at
                ent = {
                    "uid": ("act", str(row["id"]), str(row["attempt"])) if has_full_uid else None,
                    "kind": "action",
                    "round_id": str(row["id"] or ""),
                    "attempt": str(row["attempt"] or ""),
                    "label": label,
                    "status": eff_status,
                    "reason": eff_reason,
                    "at": at,
                    "earliest_at": earliest,
                    "latest_at": latest,
                    "body": body,
                    "rendered_line": f"{at:%m-%d %H:%M} {body}",
                    "diary_day": dday,
                    "terminal_confirmed": confirmed,
                    "conflicted": False,
                }
                if ent["attempt"]:
                    by_attempt[ent["attempt"]] = ent
                entries.append(ent)
            else:
                ent = entries[idx]
                ent["uid"] = ("act", str(row["id"]), str(row["attempt"])) if has_full_uid else None
                ent["label"] = label
                ent["status"] = eff_status
                ent["reason"] = eff_reason
                ent["earliest_at"] = min(ent["earliest_at"], at, *([note_at] if note_at else []))
                ent["latest_at"] = max(ent["latest_at"], at)
                ent["body"] = body
                ent["rendered_line"] = f"{ent['at']:%m-%d %H:%M} {body}"
                ent["diary_day"] = dday
                ent["terminal_confirmed"] = confirmed
                ent["conflicted"] = False
                if ent["attempt"]:
                    by_attempt[ent["attempt"]] = ent

        diary_days = {e["diary_day"] for e in entries if e["diary_day"]}
        latest_by_label = {}
        for e in entries:
            if e.get("label"):
                latest_by_label[e["label"]] = e
        return entries, diary_days, by_attempt, latest_by_label

    def render(self, now):
        entries, diary_days, _, _ = self._collect_entries(now)
        if not entries:
            return ""
        header = f"【昨日12点至今行动流水，{len(entries)}条】"
        if diary_days:
            header += f" 已核实读到{len(diary_days)}篇不同日期的日记。"
        body, size = [], 0
        for ent in reversed(entries):
            line = ent["rendered_line"]
            if size + len(line) + 1 > 30000:
                break
            body.append(line)
            size += len(line) + 1
        if len(body) < len(entries):
            header += f" 较早的{len(entries)-len(body)}条未列出。"
        return "\n\n" + header + "\n" + "\n".join(reversed(body))

    @staticmethod
    def _fit_chat_section(prefix, entries, diary_days, cap, omitted_prefix):
        if not entries or cap <= 0:
            return ""
        base_header = f"{prefix}（共{len(entries)}条）】"
        if diary_days:
            base_header += f" 已核实读到{len(diary_days)}篇不同日期的日记。"
        raw_lines = [e["rendered_line"] for e in entries]
        full_text = base_header + "\n" + "\n".join(raw_lines)
        if len(full_text) <= cap:
            return full_text

        comp_lines = [_compress_line_text(line, limit=100) for line in raw_lines]
        comp_text = base_header + "\n" + "\n".join(comp_lines)
        if len(comp_text) <= cap:
            return comp_text

        # Reserve enough room for the omitted-count suffix on header
        reserve = len(f" {omitted_prefix}{len(entries)}条未列出。")
        body_budget = cap - len(base_header) - reserve
        if body_budget <= 0:
            return base_header[:cap]
        kept_rev = []
        used = 0
        for line in reversed(comp_lines):
            need = 1 + len(line)
            if used + need > body_budget:
                break
            kept_rev.append(line)
            used += need
        omitted = len(entries) - len(kept_rev)
        header = base_header + (f" {omitted_prefix}{omitted}条未列出。" if omitted > 0 else "")
        if not kept_rev:
            return header[:cap]
        return header + "\n" + "\n".join(reversed(kept_rev))

    def render_chat_blocks(self, now, *, total_cap=CHAT_TOTAL_CAP, yesterday_cap=CHAT_YESTERDAY_CAP):
        """Return (yesterday_block, today_block, meta) for QQ & room private chat.

        - yesterday_block: [yesterday 12:00:00, today 00:00:00), immutable all day, <= yesterday_cap.
        - today_block: [today 00:00:00, now], dynamic budget = max(0, total_cap - len(yesterday_block)).
        - Total length strictly <= total_cap (30,000 chars).
        """
        entries, _, _, _ = self._collect_entries(now)
        start_dt = window_start(now)
        midnight_dt = datetime(now.year, now.month, now.day, 0, 0, 0, tzinfo=now.tzinfo)
        yday_entries = [e for e in entries if e["at"] < midnight_dt]
        today_entries = [e for e in entries if e["at"] >= midnight_dt]

        eff_yday_cap = min(yesterday_cap, total_cap)
        yday_sig = (
            now.date(),
            eff_yday_cap,
            tuple((e["at"].isoformat(), e["rendered_line"], e["diary_day"]) for e in yday_entries),
        )
        if self._chat_yday_cache and self._chat_yday_cache[0] == yday_sig:
            yesterday_block = self._chat_yday_cache[1]
        else:
            yday_diaries = {e["diary_day"] for e in yday_entries if e["diary_day"]}
            yesterday_block = self._fit_chat_section(
                YESTERDAY_CHAT_PREFIX,
                yday_entries,
                yday_diaries,
                eff_yday_cap,
                "昨日较早的",
            )
            self._chat_yday_cache = (yday_sig, yesterday_block)

        today_cap = max(0, total_cap - len(yesterday_block))
        today_diaries = {e["diary_day"] for e in today_entries if e["diary_day"]}
        today_block = self._fit_chat_section(
            TODAY_CHAT_PREFIX,
            today_entries,
            today_diaries,
            today_cap,
            "今日较早的",
        )

        meta = {
            "ok": True,
            "anchor_day": now.date().isoformat(),
            "window_start": start_dt.isoformat(),
            "window_start_ts": start_dt.timestamp(),
            "yesterday_count": len(yday_entries),
            "today_count": len(today_entries),
            "yesterday_chars": len(yesterday_block),
            "today_chars": len(today_block),
        }
        return yesterday_block, today_block, meta

    def _build_draft(self, entries, t_cut, round_id, anchor_day, *, cap=DRAFT_CHAR_CAP):
        eligible = [
            e for e in entries
            if e["uid"] is not None
            and e["terminal_confirmed"]
            and e["latest_at"] <= t_cut
        ]
        if not eligible:
            return {
                "anchor_day": anchor_day,
                "t_cut": t_cut,
                "round_id": round_id,
                "text": "",
                "earliest_at": None,
                "sigs": {},
                "dropped_uids": set(),
            }
        # Try uncompressed newest-first first; if exceeds cap, compress lines to preserve more history
        raw_total = len(DRAFT_HEADER) + sum(1 + len(e["rendered_line"]) for e in eligible)
        use_compressed = raw_total > cap
        kept_rev = []
        used = len(DRAFT_HEADER)
        for e in reversed(eligible):
            line = _compress_line_text(e["rendered_line"], limit=90) if use_compressed else e["rendered_line"]
            line_len = 1 + len(line)
            if used + line_len > cap:
                break
            kept_rev.append((e, line))
            used += line_len
        kept = list(reversed(kept_rev))
        if not kept:
            return {
                "anchor_day": anchor_day,
                "t_cut": t_cut,
                "round_id": round_id,
                "text": "",
                "earliest_at": None,
                "sigs": {},
                "dropped_uids": {e["uid"] for e in eligible},
            }
        text = DRAFT_HEADER + "\n" + "\n".join(line for _, line in kept)
        kept_uids = {e["uid"] for e, _ in kept}
        return {
            "anchor_day": anchor_day,
            "t_cut": t_cut,
            "round_id": round_id,
            "text": text,
            "earliest_at": min(e["earliest_at"] for e, _ in kept),
            "sigs": {e["uid"]: (e["rendered_line"], e["diary_day"]) for e, _ in kept},
            "dropped_uids": {e["uid"] for e in eligible if e["uid"] not in kept_uids},
        }

    def _append_draft(self, entries, t_cut, round_id):
        """Append newly confirmed entries <= t_cut to the existing same-day draft without altering its prefix.

        Returns True if append succeeded (or no new entries); False if cap overflow forces full rebuild.
        """
        draft = self._draft
        existing_sigs = draft["sigs"]
        dropped_uids = draft.get("dropped_uids") or set()
        new_eligible = [
            e for e in entries
            if e["uid"] is not None
            and e["terminal_confirmed"]
            and e["latest_at"] <= t_cut
            and e["uid"] not in existing_sigs
            and e["uid"] not in dropped_uids
        ]
        if not new_eligible:
            draft["t_cut"] = t_cut
            draft["round_id"] = round_id
            return True

        old_text = draft["text"]
        base_prefix = old_text if old_text else DRAFT_HEADER
        raw_addition = "".join("\n" + e["rendered_line"] for e in new_eligible)
        if len(base_prefix) + len(raw_addition) <= DRAFT_CHAR_CAP:
            addition = raw_addition
        else:
            comp_addition = "".join("\n" + _compress_line_text(e["rendered_line"], limit=80) for e in new_eligible)
            if len(base_prefix) + len(comp_addition) <= DRAFT_CHAR_CAP:
                addition = comp_addition
            else:
                return False

        draft["text"] = base_prefix + addition
        draft["t_cut"] = t_cut
        draft["round_id"] = round_id
        for e in new_eligible:
            existing_sigs[e["uid"]] = (e["rendered_line"], e["diary_day"])
            if draft["earliest_at"] is None or e["earliest_at"] < draft["earliest_at"]:
                draft["earliest_at"] = e["earliest_at"]
        return True

    @staticmethod
    def _format_stats_line(total_count, draft_count, shown_count, diary_count, omitted_count):
        if total_count == 0:
            return "昨日12点至今暂无行动流水。"
        parts = [f"昨日12点至今有效行动共{total_count}条（底稿{draft_count}条，本区列出{shown_count}条）。"]
        if diary_count:
            parts.append(f"已核实读到{diary_count}篇不同日期的日记。")
        if omitted_count > 0:
            parts.append(f"较早的{omitted_count}条未列出。")
        return " ".join(parts)

    @classmethod
    def _assemble_realtime_text(cls, clock_line, live_lines, exp_lines, total_count, draft_count, diary_count):
        shown_count = len(live_lines) + len(exp_lines)
        omitted_count = max(0, total_count - draft_count - shown_count)
        stats_line = cls._format_stats_line(total_count, draft_count, shown_count, diary_count, omitted_count)
        sections = []
        if exp_lines:
            sections.append(EXPIRING_HEADER + "\n" + "\n".join(exp_lines))
        rt_lines = [REALTIME_HEADER]
        if clock_line:
            rt_lines.append(clock_line)
        rt_lines.extend(live_lines)
        rt_lines.append(stats_line)
        sections.append("\n".join(rt_lines))
        return "\n\n".join(sections)

    def render_segmented(self, now, *, round_id="", clock_line=""):
        """Return (stable_draft_for_system, realtime_and_expiring_for_user, meta).

        Guarantees:
        1. Fixed calendar-day window: [yesterday 12:00:00, now], lazily computed with zero midnight cron needed.
        2. Same-day strictly append-only draft: crossing quarter-hours appends newly confirmed entries to the tail
           without altering the existing prefix bytes (zero rolling head cache-busts).
        3. Full rebuild only on cold_init, new_day (calendar date change), signature_mismatch (conflict receipt),
           or draft_cap_overflow (rare >25,000 char day even after compressing new lines).
        4. Round-Sticky across quarter-hours while pre-checks pass.
        5. Stable draft <= 25,000 chars; realtime <= 5,000 chars (smooth single-round fallback if mandatory items > 5,000).
        """
        if round_id and round_id in self._fallback_rounds:
            rt = f"{REALTIME_HEADER}\n{clock_line}" if clock_line else REALTIME_HEADER
            _, _, by_attempt, latest_by_label = self._collect_entries(now)
            return self.render(now).lstrip("\n"), rt, {
                "mode": "fallback_latched",
                "rebuilt": False,
                "rebuild_reason": None,
                "by_attempt": by_attempt,
                "latest_by_label": latest_by_label,
            }

        entries, diary_days, by_attempt, latest_by_label = self._collect_entries(now)
        anchor_day = now.date()
        t_cut = floor_quarter_hour(now)

        rebuilt = False
        rebuild_reason = None
        if self._draft is None:
            rebuilt = True
            rebuild_reason = "cold_init"
        elif self._draft.get("anchor_day") != anchor_day:
            rebuilt = True
            rebuild_reason = "new_day"
        else:
            auth_by_uid = {e["uid"]: e for e in entries if e["uid"] is not None}
            for uid, expected_sig in self._draft["sigs"].items():
                cur = auth_by_uid.get(uid)
                if (cur is None or not cur["terminal_confirmed"]
                        or (cur["rendered_line"], cur["diary_day"]) != expected_sig):
                    rebuilt = True
                    rebuild_reason = "signature_mismatch"
                    break
            if not rebuilt:
                if t_cut != self._draft["t_cut"]:
                    if round_id and self._draft["round_id"] == round_id:
                        # Round-Sticky: crossing a 15-min mark mid-round keeps draft frozen
                        pass
                    else:
                        if self._append_draft(entries, t_cut, round_id):
                            rebuild_reason = "appended"
                        else:
                            rebuilt = True
                            rebuild_reason = "draft_cap_overflow"
                elif round_id and self._draft["round_id"] != round_id:
                    # Adopt existing same-quarter-hour draft for this new round so it stays Round-Sticky
                    self._draft["round_id"] = round_id

        if rebuilt:
            build_cap = DRAFT_REBUILD_TARGET if rebuild_reason == "draft_cap_overflow" else DRAFT_CHAR_CAP
            self._draft = self._build_draft(entries, t_cut, round_id, anchor_day, cap=build_cap)

        draft_sigs = self._draft["sigs"]
        draft_text = self._draft["text"]
        active_t_cut = self._draft["t_cut"]
        total_count = len(entries)
        draft_count = len(draft_sigs)
        diary_count = len(diary_days)

        remaining = [e for e in entries if e["uid"] not in draft_sigs]
        expiring = []
        recent_live = []
        for e in remaining:
            if e["terminal_confirmed"] and e["latest_at"] <= active_t_cut:
                expiring.append(e)
            elif e["uid"] is None and e["status"] in ("done", "partial", "idle") and e["latest_at"] <= active_t_cut - timedelta(hours=2):
                expiring.append(e)
            else:
                recent_live.append(e)

        # Determine mandatory items in recent_live (latest 2 items + active/unconfirmed items of current round)
        mandatory_indices = set()
        if recent_live:
            for idx in range(max(0, len(recent_live) - 2), len(recent_live)):
                mandatory_indices.add(idx)
            for idx, e in enumerate(recent_live):
                if not e["terminal_confirmed"] and (not round_id or e["round_id"] == round_id or e["conflicted"]):
                    mandatory_indices.add(idx)

        # Greedily select items within REALTIME_CHAR_CAP (5,000 chars):
        # Tier 1: mandatory recent_live -> Tier 2: other recent_live (newest first) -> Tier 3: expiring (newest first)
        selected_live_idx = sorted(mandatory_indices)
        candidate_text = self._assemble_realtime_text(
            clock_line,
            [recent_live[i]["rendered_line"] for i in selected_live_idx],
            [],
            total_count, draft_count, diary_count,
        )

        if len(candidate_text) > REALTIME_CHAR_CAP:
            # Step 1 fallback: compress non-core descriptions on mandatory lines
            comp_live = [_compress_line_text(recent_live[i]["rendered_line"]) for i in selected_live_idx]
            candidate_text = self._assemble_realtime_text(
                clock_line, comp_live, [], total_count, draft_count, diary_count
            )
            if len(candidate_text) > REALTIME_CHAR_CAP:
                # Step 2 fallback: latch current round to legacy Timeline.render (<=30,000 chars)
                if round_id:
                    self._fallback_rounds.append(round_id)
                    del self._fallback_rounds[:-16]
                rt = f"{REALTIME_HEADER}\n{clock_line}" if clock_line else REALTIME_HEADER
                return self.render(now).lstrip("\n"), rt, {
                    "mode": "fallback_triggered",
                    "rebuilt": rebuilt,
                    "rebuild_reason": "realtime_cap_exceeded",
                    "by_attempt": by_attempt,
                    "latest_by_label": latest_by_label,
                }
            return draft_text, candidate_text, {
                "mode": "segmented_compressed",
                "rebuilt": rebuilt,
                "rebuild_reason": rebuild_reason,
                "t_cut": active_t_cut.isoformat(),
                "draft_count": draft_count,
                "diary_count": diary_count,
                "by_attempt": by_attempt,
                "latest_by_label": latest_by_label,
            }

        # Add remaining recent_live newest-first while <= REALTIME_CHAR_CAP
        chosen_live_set = set(selected_live_idx)
        for idx in range(len(recent_live) - 1, -1, -1):
            if idx in chosen_live_set:
                continue
            trial_idx = sorted(chosen_live_set | {idx})
            trial_text = self._assemble_realtime_text(
                clock_line,
                [recent_live[i]["rendered_line"] for i in trial_idx],
                [],
                total_count, draft_count, diary_count,
            )
            if len(trial_text) <= REALTIME_CHAR_CAP:
                chosen_live_set.add(idx)
                candidate_text = trial_text
            else:
                break

        live_lines = [recent_live[i]["rendered_line"] for i in sorted(chosen_live_set)]

        # Add expiring old entries newest-first only if all recent_live fit and budget remains
        chosen_exp_set = set()
        if len(chosen_live_set) == len(recent_live) and expiring:
            for idx in range(len(expiring) - 1, -1, -1):
                trial_exp = sorted(chosen_exp_set | {idx})
                trial_text = self._assemble_realtime_text(
                    clock_line,
                    live_lines,
                    [expiring[i]["rendered_line"] for i in trial_exp],
                    total_count, draft_count, diary_count,
                )
                if len(trial_text) <= REALTIME_CHAR_CAP:
                    chosen_exp_set.add(idx)
                    candidate_text = trial_text
                else:
                    break

        return draft_text, candidate_text, {
            "mode": "segmented",
            "rebuilt": rebuilt,
            "rebuild_reason": rebuild_reason,
            "t_cut": active_t_cut.isoformat(),
            "draft_count": draft_count,
            "shown_live": len(live_lines),
            "shown_expiring": len(chosen_exp_set),
            "diary_count": diary_count,
            "by_attempt": by_attempt,
            "latest_by_label": latest_by_label,
        }


