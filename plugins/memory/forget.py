"""P4 遗忘脚本：按类型衰减 + 归档（不删除）。

规则（和《记忆最终方案》第 5 节一致）：
- pin                → 永不衰减、不计闲置（豁免）
- rule / fact / lesson → 永不衰减；但被冲销（superseded_by 非空）的旧账进归档
- state             → 7 天过期 → 归档
- event             → 强度 = 0.5^(闲置天数/30) × 强化(1+0.1×min(refs,5))；
                       强度 < 0.15 → 归档
- 归档不是删除：整条搬进 forgotten.jsonl，写清 reason 和 date，随时能捞回来

用法：
  python forget.py            # 预演，只报告，不动文件
  python forget.py --apply    # 真的归档（会先自己再备份一份）
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import argparse
import datetime as dt
import io
import json
import os
import shutil
import sys
import time

DIR = str(PATHS.astrbot_data / "memory")
FILE = os.path.join(DIR, "memories.jsonl")
GONE = os.path.join(DIR, "forgotten.jsonl")
HIST = os.path.join(DIR, "history.jsonl")
HIST_OLD = os.path.join(DIR, "history_old.jsonl")
LOG = os.path.join(DIR, "forget.log")
CANDS = os.path.join(DIR, "candidates.jsonl")
CAND_KEEP = 30          # 候选清单最多留最近 30 条

_READ_MTIME = 0.0
STATE_DAYS = 7          # state 过期天数
EVENT_HALF = 30         # event 半衰期（天）
EVENT_FLOOR = 0.15      # 低于这个强度就归档
CANDIDATE_DAYS = 30     # 「以后还会用到吗」的候选：闲置超过这个天数且没被 recall 过


def log(msg: str) -> None:
    line = "%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with io.open(LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass
    print(msg)


def load(path=None):
    """返回 (解析成功的条目, 无法解析的原始行)。坏行绝不丢。"""
    path = path or FILE
    rows, bad = [], []
    if os.path.isfile(path):
        for line in io.open(path, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                bad.append(line)
    return rows, bad


def _ts(item: dict) -> str:
    """记忆用 ts，史条目用 t。"""
    return str(item.get("ts") or item.get("t") or "")


def age_days(ts: str, now: dt.datetime) -> float:
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            t = dt.datetime.strptime(ts.strip(), fmt)
            return max(0.0, (now - t).total_seconds() / 86400.0)
        except Exception:
            continue
    return 0.0


def strength(item: dict, now: dt.datetime) -> float:
    refs = int(item.get("refs", 0) or 0)
    boost = 1.0 + 0.1 * min(refs, 5)
    return (0.5 ** (age_days(_ts(item), now) / EVENT_HALF)) * boost


def decide(item: dict, now: dt.datetime):
    """返回 (是否归档, 理由, 候选标记)。"""
    if item.get("pin"):
        return False, "pin 豁免", False
    if item.get("superseded_by"):
        return True, "已冲销（superseded_by=%s）" % item["superseded_by"], False

    kind = (item.get("kind") or "event").lower()
    if kind in ("rule", "fact", "lesson"):
        return False, "%s 永不衰减" % kind, False
    if kind == "state":
        a = age_days(_ts(item), now)
        if a > STATE_DAYS:
            return True, "state 过期（%.0f 天 > %d 天）" % (a, STATE_DAYS), False
        return False, "state 还新（%.0f 天）" % a, False

    # event（含未知类型按 event 处理）
    s = strength(item, now)
    if s < EVENT_FLOOR:
        return True, "event 衰减（强度 %.3f < %.2f）" % (s, EVENT_FLOOR), False
    if age_days(_ts(item), now) > CANDIDATE_DAYS and int(item.get("refs", 0) or 0) == 0:
        return False, "保留（强度 %.3f），但可问一句「以后还会用到吗」" % s, True
    return False, "保留（强度 %.3f）" % s, False


def remember_candidates(candidates, now) -> None:
    """候选写进清单，等插件隔几天问她一句「还用得到吗」。

    2026-11-15：以前只往日志打一行，等于没人问。现在落成文件。
    同一条不重复写；只留最近 CAND_KEEP 条。
    """
    if not candidates:
        return
    old = []
    if os.path.isfile(CANDS):
        for line in io.open(CANDS, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                old.append(json.loads(line))
            except Exception:
                pass
    seen = {r.get("text") for r in old}
    for it, _why in candidates:
        text = it.get("text") or ""
        if not text or text in seen:
            continue
        seen.add(text)
        old.append({
            "ts": _ts(it),
            "text": text,
            "days": round(age_days(_ts(it), now)),
            "added": now.strftime("%Y-%m-%d %H:%M"),
        })
    try:
        with io.open(CANDS, "w", encoding="utf-8") as f:
            for row in old[-CAND_KEEP:]:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:
        log("候选清单写不进去：%s" % e)


def run(apply: bool) -> int:
    global _READ_MTIME
    now = dt.datetime.now()
    try:
        _READ_MTIME = os.path.getmtime(FILE)
    except Exception:
        _READ_MTIME = 0
    rows, bad_lines = load()
    if not rows:
        log("记忆库是空的，什么都不用做。")
        return 0

    keep, archive, candidates = [], [], []
    for it in rows:
        gone, why, cand = decide(it, now)
        if gone:
            it = dict(it)
            it["archived_at"] = now.strftime("%Y-%m-%d %H:%M")
            it["archive_reason"] = why
            archive.append(it)
        else:
            keep.append(it)
            if cand:
                candidates.append((it, why))

    log("=== %s ===" % ("实际执行" if apply else "预演（不改文件）"))
    log("总计 %d 条 | 保留 %d | 归档 %d | 候选待问 %d | 坏行 %d"
        % (len(rows), len(keep), len(archive), len(candidates), len(bad_lines)))

    for it in archive:
        log("  归档 [%s] %s  ← %s" % (it.get("ts", ""), (it.get("text") or "")[:34], it.get("archive_reason")))
    for it, why in candidates:
        log("  候选 [%s] %s  ← %s" % (it.get("ts", ""), (it.get("text") or "")[:34], why))

    if apply and archive:
        stamp = time.strftime("%Y%m%d-%H%M")
        # 并发保护：读完到写之前，文件被动过就放弃这一轮
        try:
            now_mtime = os.path.getmtime(FILE)
        except Exception:
            now_mtime = 0
        if now_mtime != _READ_MTIME:
            log("文件在读取后被改动过（可能她正在记新事），这轮放弃，下次再来。")
            return 0
        shutil.copy2(FILE, "%s.bak-%s" % (FILE, stamp))
        with io.open(GONE, "a", encoding="utf-8") as f:
            for it in archive:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
        with io.open(FILE, "w", encoding="utf-8") as f:
            for it in keep:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
            for line in bad_lines:      # 坏行原样保留，不静默丢弃
                f.write(line + "\n")
        log("已归档 %d 条到 %s（原文件备份 .bak-%s）" % (len(archive), GONE, stamp))
    elif apply:
        log("没有要归档的，文件没动。")

    if apply:
        remember_candidates(candidates, now)

    # ---- 史库（history.jsonl）同规则跑一遍 ----
    try:
        if os.path.isfile(HIST):
            rows2, bad2 = [json.loads(l) for l in io.open(HIST, encoding="utf-8") if l.strip()], []
            keep2, arch2 = [], []
            for it in rows2:
                gone, why, _c = decide(it, now)
                if gone:
                    it = dict(it)
                    it["archived_at"] = now.strftime("%Y-%m-%d %H:%M")
                    it["archive_reason"] = "史库：" + why
                    arch2.append(it)
                else:
                    keep2.append(it)
            log("史库：共 %d 条 | 保留 %d | 归档 %d" % (len(rows2), len(keep2), len(arch2)))
            for it in arch2:
                log("  史库归档 [%s] %s ← %s" % (_ts(it)[:10], (it.get("text") or "")[:30], it.get("archive_reason")))
            if apply and arch2:
                stamp = time.strftime("%Y%m%d-%H%M")
                shutil.copy2(HIST, "%s.bak-%s" % (HIST, stamp))
                with io.open(HIST_OLD, "a", encoding="utf-8") as f:
                    for it in arch2:
                        f.write(json.dumps(it, ensure_ascii=False) + "\n")
                with io.open(HIST, "w", encoding="utf-8") as f:
                    for it in keep2:
                        f.write(json.dumps(it, ensure_ascii=False) + "\n")
                log("史库已归档 %d 条到 %s" % (len(arch2), HIST_OLD))
    except Exception as e:
        log("史库处理失败：%s" % e)

    return len(archive)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真的执行归档")
    ap.add_argument("--file", default=FILE, help="指定记忆文件（测试用）")
    a = ap.parse_args()
    if a.file != FILE:
        FILE = a.file
        GONE = a.file + ".forgotten"
    run(a.apply)
