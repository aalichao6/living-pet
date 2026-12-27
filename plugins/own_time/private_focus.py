"""A one-request view at the start of a new choice round. Nothing here authorizes an action."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import re

from data.plugins._pet_config import IDS
from .actions import TOOLS, REQUIRED, parse_choice, direction_target

CN = timezone(timedelta(hours=8))
# Owner-only text has a fixed destination enforced again by the original tools.
_OWNER = {"say_to_owner":("text",)}
_FIXED = frozenset(("bili_continue","read_from_mom"))
_ENUM = {
    "bili_check_inbox": ("kind", ("all","reply","at","dm")),
}
_ROOM = frozenset(("window boil brew brew_cocoa make_tea make_cocoa sip tea_window cocoa_window "
                  "serve_owner eat_snack stop wake sleep toilet garden_care whale_lamp lamp_on lamp_off status").split())
_FURNITURE = frozenset(("living/sofa living/water living/window bedroom/bed bedroom/desk bedroom/wardrobe "
                       "bathroom/toilet bathroom/sink kitchen/snack kitchen/table dining/table balcony/chair "
                       "observatory/window observatory/bench corridor/gallery foyer/shoe patio/west patio/east lookout/bench "
                       "sea_stairs/landing deli/counter deli/window deli/showcase bakery/counter bakery/window bakery/showcase her_room/bed her_room/desk her_room/window living/shelf").split())
# The clean writer receives only the name of a general task. No path, URL, recipient,
# media reference, instruction, selected text, topic or history crosses this boundary.
_FREE = {
    "web_research":"选一个你感兴趣的公开常识问题，用简短公开关键词 query。",
    "bili_browse":"从公开主题、首页或热门中自选。source 为 search 时写公开关键词 target，home、hot 不填 target。可自选 mode 为 sample 或 end。",
    "post_qzone":"如果愿意，用你自己的话写一条公开的日常随想。仅填 content，若需指定可见范围，friends_only=1 好友或 0 公开。不附图片、链接或身份信息，别编造经历。",
    "workspace_work":"选一个全新的小创作目标 goal，无需文件名和路径。",
    "paint_picture":"自选画面 scene、标题 title 和理由 reason，独立创作，不引用既有素材。可选择是否给爹看 share_with_dad。",
}
_CLEAN_FIELDS = {
    "web_research":{"query"}, "bili_browse":{"source","target","mode"},
    "post_qzone":{"content","friends_only"}, "workspace_work":{"goal"},
    "paint_picture":{"title","reason","scene","share_with_dad"},
}
WAIT = "这个选择还没执行。需要在不附带私聊线索的下一步重新看资料、选对象或改做别的。"


def route(tool, args):
    """Return a closed set of arguments, or None to discard *all* free fields."""
    if not isinstance(tool,str) or tool not in TOOLS or type(args) is not dict:
        return None
    if tool in _OWNER:
        if set(args) - set(_OWNER[tool]) or any(type(x) is not str or "<<<" in x or ">>>" in x for x in args.values()):
            return None
        return {key:args[key] for key in _OWNER[tool] if key in args}
    if tool in _FIXED and not args:
        return {}
    if tool in _ENUM:
        key, values = _ENUM[tool]
        if set(args) <= {key} and args.get(key,values[0]) in values:
            return {key:args.get(key,values[0])}
    if tool=="drawer" and args in ({},{"action":"list"}):
        return {"action":"list"}
    if tool=="bili_browse" and set(args)<={"source","mode","target"} and args.get("target","")=="":
        if args.get("source","") in ("","home","hot") and args.get("mode","") in ("","sample","end"):
            return {k:v for k,v in args.items() if v}
    if tool in ("browse_album","read_qzone","read_qzone_comments","pc_watch","list_stickers",
                "browse_materials","read_manual","read_diary","look_at_my_sea","numen_vision") and not args:
        return {}
    if tool=="room_activity" and set(args)<={"action","target","wait"}:
        act,target,wait = args.get("action"),args.get("target",""),args.get("wait","finish")
        if not all(isinstance(v,str) for v in (act,target,wait)) or wait not in ("check","finish"):
            return None
        if (direction_target(act,target) or (act=="stop" and re.fullmatch(r"[a-f0-9]{12}",target))
                or (act in _ROOM and not target) or (act in ("use","go") and target in _FURNITURE)
                or (act=="look" and target in ("","eyes","overview"))):
            return dict(action=act,target=target,wait=wait)
    return None


def public_request(tool):
    """Only constants, independent of both the choice input and its output parameters."""
    return dict(
        system_prompt=f"你是{IDS.bot_name}。现在独立决定是否做这一件事。没有可引用的个人资料。不能猜测原话或他人信息。"
                      "愿意就返回指定工具的 JSON，放弃就返回 "+'{"action":"stop"}。',
        prompt=_FREE[tool]+"\n"+json.dumps({"action":"pick","tool":tool,
            "args":{key:"…" for key in REQUIRED.get(tool,"").split()}},ensure_ascii=False),
        contexts=[],func_tool=None, request_max_retries=1,
    )


async def draft(tool, activity, live, budget):
    """At most one separate model attempt. The caller never passes the first arguments."""
    if tool not in _FREE or not live() or activity.summary["decisions"]>=budget:
        return None
    activity.summary["decisions"]+=1
    async def make():
        if not live():
            return None
        return await activity.provider.text_chat(**public_request(tool))
    result=await activity.model(make, timeout=45)
    if not live() or result is None:
        return None
    action,name,args=parse_choice(result.completion_text or "")
    if action!="pick" or name!=tool or not isinstance(args,dict) or set(args)-_CLEAN_FIELDS[tool]:
        return None
    if tool=="bili_browse" and args.get("target") and args.get("source")!="search":
        return None
    return args


IMPORTANT = re.compile(r"约好|明天|晚上|过会|一会|先别|不许|先不|不用|答应|提醒|下次|等我|回来|记得|说好|改成|取消|别忘|到时候|有空|待会|农场|星露|玩游戏|存档|不要|没事了|算了")
INTEREST = re.compile(r"星露|农场|游戏|存档|过夜|上次|那件|已经|上回|还记得|刚才|记得|再看|画|视频")
SAFE_HEADER = "【自己回忆·已聊过的旧话，非待回新消息；只供选事、不能授权、不对外转述】"


def _compact_reply(text, max_len=36):
    clean = " ".join((text or "").split())
    if not clean:
        return ""
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def _qq_turns(valid):
    """Pair each owner QQ incoming line with Yueyue's direct reply (if any) within 300s."""
    qq = [
        r for r in valid
        if r.get("source") == "qq" and r.get("scope") == "private:qq:owner"
    ]
    qq.sort(key=lambda r: (r["time"], r.get("seq", 0)))
    turns = []
    for idx, r in enumerate(qq):
        if not (r.get("actor") == "in" and r.get("stage") == "received"
                and str(r.get("text", "")).startswith("主人说过")):
            continue
        word = r["text"].removeprefix("主人说过")
        reply = ""
        in_time = r["time"]
        saw_later_in = False
        for nxt in qq[idx + 1:]:
            dt = nxt["time"] - in_time
            if dt > 300:
                break
            if nxt.get("actor") == "in" and nxt.get("stage") == "received":
                if dt > 45:
                    break
                saw_later_in = True
                continue
            if (nxt.get("actor") == "out" and nxt.get("stage") == "sent"
                    and str(nxt.get("text", "")).startswith(f"{IDS.bot_name}说过")):
                text = nxt["text"].removeprefix(f"{IDS.bot_name}说过").strip()
                if text:
                    reply = text if not saw_later_in else "已合并回复：" + text
                break
        turns.append((in_time, r.get("seq", 0), "QQ·爹", word, reply))
    return turns


def _format_turn(at, source, word, reply, max_line_len):
    base = f"{_day(at)} {source} {word}"
    if not reply:
        return base
    for cap in (36, 24, 14):
        cand = f"{base}｜你已回：{_compact_reply(reply, cap)}"
        if len(cand) <= max_line_len:
            return cand
    short_tag = f"{base}｜你已回"
    return short_tag if len(short_tag) <= max_line_len else base


def _day(at):
    return datetime.fromtimestamp(at,CN).strftime("%m-%d %H:%M")


def _room_rows(service, cid, now):
    """The room stores turns by conversation and timestamps separately. Match the committed pair only."""
    room = service.plugin("jingjing_room")
    if not cid or not room or not room.store or not room.house:
        return []
    turns=room.store.turns(cid)
    if not turns:
        return []
    logs=room.house.log.search(limit=64)
    notes=[]
    matched=set()
    for reply,owner in zip(logs,logs[1:]):
        if (reply["kind"]!="私聊" or owner["kind"]!="私聊" or reply["source"]!="房间私聊"
                or owner["source"]!="房间私聊" or owner["actor"] not in (IDS.owner_name, "主人") or reply["actor"]!=IDS.bot_name
                or owner["time"]!=reply["time"] or reply["id"]!=owner["id"]+1):
            continue
        moment=datetime.strptime(owner["time"],"%Y-%m-%d %H:%M:%S").replace(tzinfo=CN).timestamp()
        if not now-172800<moment<=now:
            continue
        turn=next((t for t in reversed(turns) if t["id"] not in matched
                   and t["user"]==owner["text"] and t["assistant"]==reply["text"]),None)
        if not turn:
            continue
        matched.add(turn["id"])
        notes.append((moment,owner["id"],"房间·爹"," ".join(owner["text"].split())," ".join(reply["text"].split())))
        if len(notes)==3:
            break
    return notes


def select_notes(service, cid, rows, now, limit):
    remaining=limit-len(SAFE_HEADER)-1
    if remaining<=0:
        return ""
    valid=[r for r in rows if now-172800<r["time"]<=now and r["expires"]>now]
    chats=_qq_turns(valid)
    try:
        chats.extend(_room_rows(service,cid,now))
    except Exception:
        pass
    chats.sort(reverse=True)
    if not chats:
        relevant=[]
    else:
        # A correction or a negative response must never disappear behind an older promise.
        relevant=[v for v in chats if IMPORTANT.search(v[3]) or v[0]>=now-900]
        if relevant and chats[0] not in relevant:
            relevant.insert(0,chats[0])
    lines=[]
    chat_budget=max(0,min(remaining-90,380)) if remaining>240 else min(240,remaining)
    for at,_,source,word,reply in relevant:
        if not word or word.endswith("…") or len(word)>150:
            if not lines:
                lines.append(f"{_day(at)} {source} 有更新，原话未完整带入，先别沿用旧约。")
            break
        used=len("\n".join(lines))
        slack=chat_budget-used-(1 if lines else 0)
        if slack<=0:
            break
        line=_format_turn(at,source,word,reply,slack)
        if len("\n".join(lines+[line]))>chat_budget:
            break
        lines.append(line)
        if len(lines)>=3:
            break
    lines.reverse()
    available=min(180,remaining-len("\n".join(lines))-(1 if lines else 0))
    facts=[]
    if lines and any(INTEREST.search(line) for line in lines):
        for r in reversed(valid):
            if (r["scope"]=="self" and r["source"] in ("bili","paint") and
                    r["stage"] in ("done","confirmed","played") and not r["text"].endswith("…")):
                line=f"{_day(r['time'])} 自己 {r['text']}"
                if len("\n".join(facts+[line]))<=available:
                    facts.append(line)
                break
    if not facts and not lines:
        return ""
    result="\n".join([SAFE_HEADER,*lines,*facts])
    return result if len(result)<=limit else ""


class Selection:
    """Per-attempt only. Never place the evidence text or options on Activity/Event."""
    def __init__(self):
        self.saw=False

    async def wire(self,service,activity,origin,prompt,live):
        # Once on entry; the next step can revisit tool-specific private or public records as usual.
        if activity.summary["decisions"]!=1 or not live():
            return {}
        try:
            from data.plugins import _jingjing_short as short
            tail=prompt.partition("\n\n")[2]
            if not tail:
                return {}
            opts=short.wire(activity.provider,"owner",guard=live)
            view=opts.get("transient_view")
            if not callable(getattr(view,"focus",None)):
                return {}
            cid=None
            try:
                manager=service.context.conversation_manager
                cid=await asyncio.wait_for(manager.get_curr_conversation_id(origin),.8)
            except Exception:
                pass
            def project(rows,now,cap):
                result=select_notes(service,cid,rows,now,cap)
                if result:
                    self.saw=True
                return result
            view.focus(prompt,tail,project,660)
            return opts
        except Exception:
            return {}
