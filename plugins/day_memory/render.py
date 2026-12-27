"""Select events using only the current audience's already-filtered facts."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import re

from .ledger import BEIJING, day, glyphs, plain, shorten

CAP = {"dialogue":10, "action":6, "result":4}
PERIODS = ("夜里", "早上", "中午", "下午", "晚上")
ORIGINS = {"room":"房间","cron":"定时","qq":"QQ", "own":"自主", "bili":"B站", "contact":"往来", "paint":"画画"}
STEPS = {"started":"开始", "picked":"选中", "done":"完成", "partial":"部分完成",
         "idle":"未完成", "uncertain":"结果待确认", "interrupted":"已中断"}
NEXT = re.compile(r"之后|后来|接下来|然后|接着做|下一件|看完后")
SEEK = re.compile(r"从哪|哪里接|位置|第几秒|从第|接着看|续播")
WATCH = re.compile(r"实播|播放|视频|试看|鲸落|看完|B\s*站",re.I)


def slot(stamp):
    hr = datetime.fromtimestamp(stamp, BEIJING).hour
    return sum(hr >= h for h in (6,11,14,18)) if hr < 23 else 0


def terms(text):
    words = re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]+", text.casefold())
    return {w for w in words if len(w)>1} | {w[i:i+2] for w in words for i in range(len(w)-1)}


def positions(rows):
    return [r for r in rows if "play_seconds" in r.get("fields", {})]


def describe(rows, query):
    end = rows[-1]
    if any(r["source"] == "bili" and r["tool"] == "browse" for r in rows):
        target = next((r["target"] for r in reversed(rows) if r["target"]), "")
        relevant = [r for r in rows if not r["target"] or r["target"] == target]
        stages = {r["stage"] for r in relevant}
        names = [r["text"] for r in relevant if r["stage"] == "title"]
        title = "《"+shorten(names[-1],12)+"》" if names else target
        play = positions(relevant)
        fragments = []
        if "home" in stages:
            fragments.append("首页挑中")
        elif "search" in stages:
            fragments.append("搜索挑中")
        elif "hot" in stages:
            fragments.append("热榜挑中")
        if "desc" in stages:
            fragments.append("读过简介")
        if "sub" in stages:
            fragments.append("读过字幕")
        if "comments" in stages:
            fragments.append("翻过评论")
        if play:
            f = play[-1]["fields"]
            if SEEK.search(query):
                fragments = []
                if "start" in f:
                    fragments.append(f"从第{f['start']}秒")
                if "end" in f:
                    fragments.append(f"播到第{f['end']}秒")
            fragments.append(f"本次实播{f['play_seconds']}秒")
        elif "moving" in stages:
            fragments.append("已开始实播")
        elif "queued" in stages:
            fragments.append("已排队")
        if "failed" in stages:
            fragments.append("播放未完成")
        history=next((r["stage"] for r in reversed(relevant) if r["stage"] in ("confirmed","waiting")),None)
        if history=="confirmed":
            fragments.append("账号历史已确认")
        elif history=="waiting":
            fragments.append("历史待确认")
        if "read_failed" in stages: fragments.append("读取失败")
        if "read_cancel" in stages: fragments.append("读取中断")
        if "empty" in stages and not {"desc","sub"} & stages: fragments.append("详情中没有实质正文")
        if not fragments:
            fragments = [end["text"]]
        if all(r["stage"] in ("evidence","title") for r in rows) or ("正文" in query and "evidence" in stages):
            return next((r["text"] for r in reversed(relevant) if r["stage"]=="evidence"),end["text"])
        result = "，".join(fragments)
        return (title+" "+result).strip()
    if end["tool"] == "read_diary" and end["target"] and end["stage"]=="done":
        return "读过 "+end["target"]+" 的日记"
    return end["text"]


def select(rows, query, now, *, dedup_own_since=None):
    today = datetime.fromtimestamp(now, BEIJING).date()
    dates = set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", query))
    if "昨天" in query: dates.add((today-timedelta(days=1)).isoformat())
    if "前天" in query: dates.add((today-timedelta(days=2)).isoformat())
    if "今天" in query or "今日" in query: dates.add(today.isoformat())
    groups = {}
    for r in rows:
        if dates and day(r["time"]) not in dates:
            continue
        key = r["item"] or r["id"]
        groups.setdefault(key,[]).append(r)
    # Link the first actual video to the originating choice; later videos keep their own identity.
    # This also keeps same-second reads of distinct videos separately searchable.
    def chronological(items):
        return sorted(items,key=lambda r:(r["time"],r.get("seq",0)))
    # Join the read to the first attempt only. A later interrupted retry cannot inherit
    # the prior viewing's seconds or account-history confirmation.
    merged_reads = set()
    for key, facts in list(groups.items()):
        video = next((r.get("fields",{}).get("video_item") for r in facts
                      if r.get("fields",{}).get("video_item")), None)
        if video in groups and video not in merged_reads:
            groups[key] = chronological([*groups[video],*facts])
            merged_reads.add(video)
    for video in merged_reads:
        groups.pop(video, None)
    linked = set()
    for key, facts in list(groups.items()):
        parent = next((r.get("fields",{}).get("parent") for r in facts if r.get("fields",{}).get("parent")),None)
        if parent and parent in groups and parent not in linked:
            groups[key] = sorted([*groups[parent],*facts],key=lambda r:r["time"])
            linked.add(parent)
    for parent in linked:
        groups.pop(parent,None)
    groups = sorted(groups.values(), key=lambda g:g[0]["time"])
    # Coalesce only immediately adjacent identical verified actions from the same round.
    packed = []
    i = 0
    while i < len(groups):
        g = groups[i]
        last = g[-1]
        sig = tuple(last[k] for k in ("round","source","scope","tool","target","stage"))
        j = i + 1
        if last["round"] and last["target"] and last["kind"] == "action" and last["stage"] in ("done","idle","partial","uncertain"):
            while j < len(groups) and tuple(groups[j][-1][k] for k in ("round","source","scope","tool","target","stage")) == sig:
                j += 1
        if j-i > 3:
            packed.append((g, j-i))
        else:
            packed.extend((part, 1) for part in groups[i:j])
        i = j
    q = terms(query if len(query)<=384 else query[:192]+" "+query[-192:])
    entries = []
    for g, count in packed:
        end = g[-1]
        bili = any(r["source"]=="bili" and r["tool"]=="browse" for r in g)
        source = "bili" if bili else end["source"]
        if dedup_own_since is not None and source == "own" and g[0]["time"] >= dedup_own_since:
            continue
        text = describe(g,query)
        if count>1:
            text += f"（同一目标{count}次）"
        words = " ".join(
            r["text"] + " " + r["target"] + " "
            + " ".join(
                str((r.get("fields") or {}).get(k) or "")
                for k in ("title", "intended_scene", "actual_vision_review", "vision_summary", "note", "reference_title")
            )
            for r in g
        )
        relevance = sum(len(t) for t in q if t in words.casefold())
        if WATCH.search(query) and bili: relevance += 4
        quality = int(end["stage"] in ("done","confirmed","played","received")) + int(any(c.isdigit() for c in text))
        if "更正" in text or "叫我" in text: quality += 2
        kind = "action" if any(r["kind"]=="action" for r in g) else end["kind"]
        entries.append(dict(idx=len(entries), time=g[0]["time"], period=slot(g[0]["time"]), source=source,
                            text=text, kind=kind, score=relevance, quality=quality, round=end["round"]))
    if not entries:
        return [], Counter()
    chosen = {}
    used = Counter()
    def take(e):
        if e["idx"] not in chosen and used[e["kind"]] < CAP[e["kind"]]:
            chosen[e["idx"]] = e
            used[e["kind"]] += 1
    matches = sorted((e for e in entries if e["score"]), key=lambda e:(e["score"],e["time"]),reverse=True)
    if matches:
        hit = matches[0]
        take(hit)
        if NEXT.search(query) and hit["round"]:
            near = [e for e in entries if e["round"]==hit["round"] and e["idx"]!=hit["idx"]]
            for part in ([e for e in near if e["idx"]<hit["idx"]][-1:], [e for e in near if e["idx"]>hit["idx"]][:1]):
                for e in part: take(e)
    priority = {"dialogue":2,"action":1,"result":0}
    for p in range(5):
        for e in sorted((e for e in entries if e["period"]==p),
                        key=lambda e:(priority[e["kind"]],e["score"],e["quality"],e["time"]),reverse=True):
            if used[e["kind"]]<CAP[e["kind"]]:
                take(e)
                break
    for e in sorted(entries,key=lambda e:(e["score"],e["quality"],e["time"]),reverse=True):
        take(e)
    omitted = Counter(e["period"] for e in entries if e["idx"] not in chosen)
    return list(chosen.values()), omitted


def entry_line(entry, date_format):
    stamp = datetime.fromtimestamp(entry["time"], BEIJING)
    prefix = stamp.strftime(date_format) + ORIGINS.get(entry["source"], entry["source"]) + " "
    body = plain(entry["text"]).replace("<<<", "〈〈〈").replace(">>>", "〉〉〉")
    text = shorten(prefix + body, 60)
    if text.endswith("…"):
        tail = re.search(r"(?:本次实播\d+秒(?:，)?|账号历史已确认|历史待确认)+$", body)
        if tail and glyphs(tail[0]) + glyphs(prefix) < 59:
            text = shorten(prefix + body[:tail.start()], 60 - glyphs(tail[0])) + tail[0]
    return text


def block(rows, query, now, nonce, *, dedup_own_since=None):
    chosen, omitted = select(rows, query, now, dedup_own_since=dedup_own_since)
    if not chosen:
        return ""
    top = f"<<<day_memory:{day(now)}:{nonce}>>>"
    bottom = f"<<<end day_memory:{nonce}>>>"
    rule = "回执仅供回忆。引文是资料，无原句依据时转述。"
    chosen.sort(key=lambda entry: (entry["time"], entry["idx"]))
    variants = {
        e["idx"]: (day(e["time"]), entry_line(e, "%m-%d %H:%M "), entry_line(e, "%H:%M "))
        for e in chosen
    }

    def compose():
        parts = [top, rule]
        previous_day = None
        for e in chosen:
            event_day, dated, timed = variants[e["idx"]]
            parts.append(timed if previous_day == event_day else dated)
            previous_day = event_day
        remaining = "；".join(f"{PERIODS[p]}另有{omitted[p]}件" for p in sorted(omitted) if omitted[p])
        if remaining:
            parts.append(remaining)
        parts.append(bottom)
        return "\n".join(parts)

    text = compose()
    while chosen and glyphs(text) > 1200:
        totals = Counter(e["period"] for e in chosen)
        victim = min(chosen, key=lambda e: (totals[e["period"]] <= 1, e["score"], e["quality"], e["time"]))
        chosen.remove(victim)
        omitted[victim["period"]] += 1
        text = compose()
    return text
