"""Translate source receipts to scoped facts; no free-text source can become a self fact."""
from datetime import date
import re

from data.plugins._pet_config import IDS
from .ledger import OWNER, OWNER_MATERIAL, OWNER_SUMMARY, PLAN, SELF, digest, epoch, plain, shorten

VIDEO = re.compile(r"(?:BV[0-9A-Za-z]{10}|ep[0-9]{1,16}|dynamic:[0-9]{1,20})\Z")
STOPS = {"technical_6":"连续六次技术失败","decisions_cap":"达到选事次数上限","said_stop":"自己收工","idle_3":"连续没有产出","idle_6":"连续没有产出","items_cap":"达到件数上限",
         "timeout":"本轮时间到","night":"进入夜间","foreground":"主人插话","shutdown":"服务停止","restart":"进程重启",
         "drawer_unavailable":"抽屉不可用","journal_unavailable":"行动账不可用","provider_unavailable":"模型不可用","error":"行动异常"}
OUTCOMES = {"picked":"选了","done":"完成","partial":"部分完成","idle":"未完成","uncertain":"结果待确认","interrupted":"中断"}
TOPICS = {"视频":"视频","游戏":"游戏","画画":"绘画","绘画":"绘画","音乐":"音乐","房间":"房间","模型":"模型","书":"阅读"}
PLACES = {"home":"首页","hot":"热榜","search":"搜索"}
ROOM_USES = {
  "kitchen/fridge": "在冰箱边吃东西",
  "kitchen/dining": "在餐桌吃饭",
  "kitchen/sink": "在厨房接水喝",
  "living/water": "在饮水机接水喝",
  "living/sofa": "在沙发打盹",
  "living/shelf": "看看书架",
  "living/rug": "在地毯上伸展",
  "her_room/bedside": "喝床头水",
  "her_room/desk": "在书桌写写画画",
  "her_room/window": "在卧室窗边看海",
  "bathroom/toilet": "去洗手间",
  "bathroom/sink": "刷牙洗脸",
  "bathroom/shower": "洗澡",
  "laundry/washer": "把衣服放进洗衣机",
  "balcony/rail": "在栏杆旁吹风",
  "balcony/plant": "看看盆栽",
  "observatory/window": "在全景窗前看海",
  "observatory/bench": "在海底长椅休息",
  "corridor/gallery": "欣赏画廊",
  "foyer/shoe": "整理鞋柜"
}
ROOM_ACTIONS = {"turn":"转头","wander":"自由走动","garden_resume":"接着处理菜园安排","garden_drop":"放弃待选菜园安排","toilet":"去洗手间","wake":"自己起床","stop":"停止房间动作","status":"查看身体和房间状态",
                "lamp_on":"打开房间灯","lamp_off":"关掉房间灯","snack_eat":"拿零食吃","go":"在家里走动",
                "make_tea":"泡茶喝","make_cocoa":"冲可可喝","cocoa_window":"冲可可后在窗边喝",
                "change_outfit":"换衣服","eat_snack":"继续吃手里的零食","sip":"喝手里的饮品",
                "tea_window":"烧水泡茶后到窗边喝","window":"到窗边看鱼","garden_care":"照料菜园","look":"观察房间","tea":"泡茶","watch_fish":"看鱼","boil":"烧水","drink":"喝水","sleep":"睡觉"}
def topic(text):
    return next((v for k,v in TOPICS.items() if k in text),"")


def thread(item):
    if not (str(item.sender).isdecimal() and str(item.account).isdecimal()):
        return ""
    if item.kind == "dm":
        return f"private:bili:{item.account}:{item.sender}"
    if item.kind in ("at", "reply") and item.thread:
        return "public:bili:"+digest(item.account,*item.thread[:3])
    return ""


def action_key(activity):
    if not activity: return "",""
    r = activity.summary["id"]
    return r, digest("own",r,getattr(activity,"short_seq",0))


class Capture:
    def __init__(self, ledger, owner_id, labels):
        self.ledger = ledger
        self.owner_id = owner_id
        # Caller supplies only the statically registered tool names/labels.
        self.labels = dict(labels)

    def view(self, audience, query="", guard=None, exclude=""):
        from .wire import View
        if not self.ledger.enabled or not self.ledger.scopes(audience): return None
        return View(self.ledger,audience,query,guard,exclude)

    def qq(self, uid, message_id, at, actor, text, media="", receipt=""):
        if not re.fullmatch(r"[0-9]{1,20}", uid) or not re.fullmatch(r"-?\d{1,22}",message_id):
            return ""
        scope = "private:qq:"+("owner" if uid==self.owner_id else uid)
        source_key = (uid,message_id,actor,receipt)
        is_text = bool(plain(text))
        if not is_text and media not in ("图片","语音","视频","文件","表情","转发"): return ""
        body = (IDS.owner_name if uid==self.owner_id else "对方") if actor=="in" else IDS.bot_name
        body += ("说过" if is_text else "发来") + (plain(text) if is_text else media)
        self.ledger.put(source_key,at,"qq",scope,actor,"dialogue",body,stage="received" if actor=="in" else "sent")
        if uid!=self.owner_id:
            about = topic(text)
            desc = "有一位 QQ 联系人"+("来过私信" if actor=="in" else f"收到了{IDS.bot_name}的回复")
            self.ledger.put(source_key,at,"contact",OWNER_SUMMARY,"contact","result",desc+("，主题为"+about if about else ""))
        return digest("qq",scope,source_key)

    def owner_outgoing(self, account, uid, mid, at, message, form=""):
        """One owner-private fact per actual OneBot delivery on this instance."""
        if (account != "qq" or uid != self.owner_id or not re.fullmatch(r"-?[0-9]{1,32}", mid)
                or not int(mid) or not plain(message)):
            return False
        scope = "private:qq:owner"
        key = ("owner_outgoing", account, uid, mid)
        ident = digest("qq", scope, key)
        if not self.ledger.enabled or not self.ledger.live(epoch(at), self.ledger.clock()):
            return False
        label = {"voice":f"{IDS.bot_name}用语音说过", "sing":f"{IDS.bot_name}用语音念唱过"}.get(form, f"{IDS.bot_name}说过")
        return ident in self.ledger.by_id or self.ledger.put(
            key, at, "qq", scope, "out", "dialogue", label + plain(message), stage="sent")

    def room_view(self,ident,at,source,view,count):
        # Autonomous activity already has a scoped picked/result pair.
        caption={"eyes":"亲眼取景","overview":"全屋俯瞰取景","follow":"亲眼跟看取景"}.get(view)
        if (type(ident) is not int or ident<1 or source not in ("主人QQ","房间私聊")
                or not caption or type(count) is not int or not 1<=count<=3):
            return False
        return self.ledger.put(("home_view",ident),at,"room","private:qq:owner",IDS.bot_name,"result",
                   f"{caption}，{source}时核对{count}张画面，房间经历#{ident}",
                   tool="room_look",stage="done")

    def own_video(self, activity):
        """Only playback receipts tied to this precise autonomous attempt."""
        rid, parent = action_key(activity)
        attempts = {}
        saw_history = set()
        for ident in self.ledger.by_round.get(rid, ()):
            row = self.ledger.by_id[ident]
            fields = row.get("fields") or {}
            if (row["scope"] != SELF or fields.get("parent") != parent
                    or not self.ledger.live(row["time"], self.ledger.clock())):
                continue
            item = row["item"]
            if row["stage"] in ("played", "checkpoint") and fields.get("play_seconds", 0) > 0:
                old = attempts.get(item)
                if not old or (row["stage"] == "played", row["seq"]) > old[:2]:
                    attempts[item] = (row["stage"] == "played", row["seq"], fields["play_seconds"], row["target"])
            elif row["stage"] == "confirmed":
                saw_history.add(item)
        return "；".join(f"{target} 已核实实播{seconds}秒" + ("，账号历史已确认" if item in saw_history else "")
                        for item, (_, seq, seconds, target) in sorted(attempts.items(), key=lambda entry: entry[1][1]))

    def qq_unknown(self,uid,mid,at,receipt):
        if not str(uid).isdecimal(): return
        scope="private:qq:"+("owner" if uid==self.owner_id else uid)
        self.ledger.put((uid,mid,receipt),at,"qq",scope,IDS.bot_name,"result","QQ 发送结果待确认",stage="uncertain")

    @staticmethod
    def audience(item):
        return thread(item) if item else ""

    def owner_contact(self,key,row,at):
        if not self.ledger.live(epoch(row.get("time")),self.ledger.clock()): return
        status=row.get("status")
        kind={"bili_dm_owner":"B站私信主人","bili_comment_at_owner":"在B站评论中提及主人",
              "dm_owner":"B站私信主人","comment_at_owner":"在B站评论中提及主人"}.get(row.get("action"))
        if not kind: return
        result="平台已确认" if status=="sent" and row.get("receipt") else "发送结果待确认" if status in ("uncertain","submitting") else "这次未送达"
        self.ledger.put((key,status),at,"bili",SELF,IDS.bot_name,"result",kind+"，"+result,stage="sent" if result=="平台已确认" else "unconfirmed")

    def round_result(self,record,activity,at):
        parent,_=action_key(activity)
        rid=record["id"]
        state={"completed":"结束","done":"结束","finished":"结束","stopped":"停下","paused":"暂停","blocked":"受限",
               "public_access_blocked":"公开访问受限","unfinished":"未完成","cancelled":"取消","partial_access_blocked":"部分受限","close_incomplete":"收尾未完成",
               "model_output_invalid":"模型未作有效决定","failed_silent":"失败收工","interrupted_restart":"重启中断"}.get(record.get("status"))
        if not state: return
        n=len(record.get("candidates") or [])
        read=len(record.get("reads") or {})
        real=sum(bool(d.get("readable")) for d in (record.get("reads") or {}).values())
        text=f"B站轮次{state}，候选{n}条，取得详情{read}条，有正文{real}条"
        self.ledger.put((rid,state,n,read,real),at,"bili",SELF,IDS.bot_name,"result",text,round_id=parent or rid,stage="round_result")

    def interaction(self,record,activity,tool,target,status,receipt,at):
        labels={"like":"点赞","favorite":"收藏","coin":"投币","toview":"稍后再看","follow":"关注","danmaku":"发弹幕",
                "dynamic":"发动态","comment":"发表评论","reply":"回复评论","folder":"操作收藏夹",
                "share":"分享","triple":"一键三连","watchlater":"稍后再看"}
        if tool not in labels: return
        confirmed=status in ("ok","sent","confirmed")
        outcome="已确认" if confirmed else "结果待确认" if status in ("pending","uncertain") else "未确认完成"
        target=target if VIDEO.fullmatch(target or "") else ""
        parent,_=action_key(activity)
        rid=record["id"]
        self.ledger.put((rid,tool,target,status,digest(receipt)),at,"bili",SELF,IDS.bot_name,"result",
                        labels[tool]+" "+target+" "+outcome,round_id=parent or rid,tool=tool,target=target,stage="confirmed" if confirmed else "uncertain")

    def progress(self,record,activity,play,at,attempt):
        # A moving playhead proves one start, not another completed viewing.
        n=play.get("played_this")
        if type(n) in (float,int) and n>0:
            self.bili(record,activity,play.get("target",""),"moving",at,attempt)
            if n >= 1:
                self.bili(record,activity,play.get("target",""),"checkpoint",at,attempt,play)

    def own_round(self, summary, at, phase, reason):
        r = summary["id"]
        if phase=="start":
            text = "回复后开始自主时间" if reason=="reply" else "心跳开始自主时间"
        else:
            text = "自主时间收工，"+STOPS.get(reason,"本轮结束")
        self.ledger.put((r,phase),at,"own",SELF,IDS.bot_name,"result",text,round_id=r,tool="own_time",stage=phase)

    def own(self, activity, choice, at, stage, delegated=False):
        if not choice or choice.tool not in self.labels or stage not in OUTCOMES: return
        r,item = action_key(activity)
        target = ""
        if choice.tool=="read_diary":
            try: target = date.fromisoformat(choice.args.get("day","")).isoformat()
            except (ValueError,TypeError): pass
        if choice.tool in ("paint_picture", "save_material"):
            target = plain(choice.args.get("title",""))[:30]
        if choice.tool in ("bili_browse","bili_continue","bili_look","bili_comments","bili_reply","bili_comment"):
            target = next((s for s in choice.bvids if VIDEO.fullmatch(s)),"")
        label = self.labels[choice.tool]
        if choice.tool=="room_activity":
            if choice.args.get("action")=="look":
                view=choice.args.get("target") or "eyes"
                label={"eyes":"亲眼取景","overview":"全屋俯瞰取景","stop":"结束跟看"}.get(view,"亲眼跟看取景")
            elif choice.args.get("action")=="use":
                label=ROOM_USES.get(choice.args.get("target"),"使用家具")
            else:
                label=ROOM_ACTIONS.get(choice.args.get("action"),label)
        if choice.tool=="drawer":
            label = {"list":"翻抽屉目录","read":"读抽屉笔记","write":"写抽屉笔记","append":"补记抽屉笔记"}.get(choice.args.get("action"),label)
        # 只存客观结果，不把选事提示、消息内容和错误细节带进短记。
        cause = getattr(activity, "short_cause", "") if stage != "picked" else ""
        if cause == "empty" and stage == "done":
            if choice.tool == "read_diary":
                label = "查询" + (target or "该日") + "的日记，没有可读正文"
                target = ""  # 旧渲染器只把带日期目标的 done 解释为已读。
            elif choice.tool == "bili_check_inbox":
                label = "查看B站收件箱，没有可处理的消息"
            else:
                label = "查询（" + label + "），没有找到结果"
        elif choice.tool == "bili_check_inbox" and cause == "declined":
            label = "查看B站收件箱，自己选择不回"
        if delegated: label = "主人托办的"+label
        outcome=OUTCOMES[stage]
        if choice.tool=="room_activity" and choice.args.get("action") in ("look","wander","turn","go","use","toilet") and stage=="partial":
            outcome="尚未确认做完"
        self.ledger.put((item,stage),at,"own",SELF,IDS.bot_name,"action",outcome+label+(" "+target if target else ""),
                        round_id=r,item=item,tool=choice.tool,target=target,stage=stage)

    def painting(self, entry, at, activity=None):
        if not isinstance(entry, dict):
            return ""
        title = plain(entry.get("title") or "无题")[:40]
        reason = plain(entry.get("reason") or "")[:200]
        intended = plain(entry.get("intended_scene") or "")[:300]
        review = plain(entry.get("actual_vision_review") or "")[:240]
        file_path = str(entry.get("file_path") or "").strip()
        engine_used = str(entry.get("engine_used") or "").strip()
        shared = bool(entry.get("shared_with_dad"))
        caption = plain(entry.get("caption") or "")[:200]
        raw_aud = str(entry.get("audience") or ("owner" if shared else SELF)).strip()
        audience_tag = raw_aud if (raw_aud in (SELF, OWNER, "private:qq:owner") or re.fullmatch(r"private:qq:\d+", raw_aud)) else (OWNER if shared else SELF)
        rid, parent = action_key(activity)
        key_base = (file_path or title, str(entry.get("timestamp") or ""))
        item_id = digest("paint", *key_base)
        fields = {
            "title": title,
            "reason": reason,
            "intended_scene": intended,
            "actual_vision_review": review,
            "file_path": file_path,
            "engine_used": engine_used,
            "shared_with_dad": shared,
            "audience": audience_tag,
        }
        if caption:
            fields["caption"] = caption
        if entry.get("reference_title"):
            fields["reference_title"] = plain(entry.get("reference_title") or "")[:60]
        if entry.get("reference_path"):
            fields["reference_path"] = str(entry.get("reference_path") or "").strip()
        if entry.get("reference_mode_used"):
            fields["reference_mode_used"] = str(entry.get("reference_mode_used") or "").strip()
        if parent:
            fields["parent"] = parent
        self_body = f"画了《{title}》" + ("（已发给爹）" if shared else "（收进画册）") + (f"：{review}" if review else "")
        self.ledger.put(
            (*key_base, "self"), at, "paint", SELF, IDS.bot_name, "action", self_body,
            round_id=rid, item=item_id, tool="paint_picture", target=title,
            stage="shared" if shared else "saved", fields=fields,
        )
        if shared:
            dm_scope = "private:qq:owner" if audience_tag in (OWNER, "private:qq:owner") else (
                audience_tag if re.fullmatch(r"private:qq:\d+", audience_tag) else ""
            )
            if dm_scope:
                dm_body = f"{IDS.bot_name}发了自己画的《{title}》" + (f"，附言：{caption}" if caption else "") + (f"（实际画面：{review}）" if review else "")
                self.ledger.put(
                    (*key_base, dm_scope), at, "paint", dm_scope, IDS.bot_name, "dialogue", dm_body,
                    round_id=rid, item=digest("paint_dm", *key_base, dm_scope),
                    tool="paint_picture", target=title, stage="sent", fields=fields,
                )
        return item_id

    def material(self, entry, at, activity=None):
        if not isinstance(entry, dict):
            return ""
        title = plain(entry.get("title") or "素材图")[:40]
        note = plain(entry.get("note") or "")[:200]
        summary = plain(entry.get("vision_summary") or "")[:240]
        file_path = str(entry.get("file_path") or "").strip()
        mat_id = str(entry.get("material_id") or "").strip()
        source_type = str(entry.get("source_type") or "").strip()
        raw_aud = str(entry.get("audience") or SELF).strip()
        audience_tag = raw_aud if (raw_aud in (SELF, OWNER, "private:qq:owner") or re.fullmatch(r"private:qq:\d+", raw_aud)) else SELF
        rid, parent = action_key(activity)
        key_base = (mat_id or file_path or title, str(entry.get("timestamp") or ""))
        item_id = digest("material", *key_base)
        fields = {
            "material_id": mat_id,
            "title": title,
            "note": note,
            "source_type": source_type,
            "vision_summary": summary,
            "file_path": file_path,
            "audience": audience_tag,
        }
        if parent:
            fields["parent"] = parent
        body = f"收了素材《{title}》" + (f"：{summary}" if summary else "")
        if re.fullmatch(r"private:qq:\d+", audience_tag):
            self.ledger.put(
                (*key_base, audience_tag), at, "paint", audience_tag, IDS.bot_name, "action", body,
                round_id=rid, item=item_id, tool="save_material", target=title,
                stage="saved", fields=fields,
            )
            return item_id
        self.ledger.put(
            (*key_base, SELF), at, "paint", SELF, IDS.bot_name, "action", body,
            round_id=rid, item=item_id, tool="save_material", target=title,
            stage="saved", fields=fields,
        )
        if audience_tag in (OWNER, "private:qq:owner"):
            self.ledger.put(
                (*key_base, "private:qq:owner"), at, "paint", "private:qq:owner", IDS.bot_name, "action", body,
                round_id=rid, item=item_id,
                tool="save_material", target=title, stage="saved", fields=fields,
            )
        return item_id

    def bili(self, record, activity, target, stage, at, attempt="", info=None):
        rid = record["id"]
        parent,own_item = action_key(activity)
        r = parent or rid
        if not VIDEO.fullmatch(target or ""): return
        item = digest("video",rid,target,own_item)
        fields = {"origin":"autonomous" if record.get("origin")=="autonomous" else "other"}
        if own_item:
            fields["parent"]=own_item
        if attempt and stage in ("queued","moving","checkpoint","played","failed","waiting","confirmed"):
            fields["video_item"] = item
            item = digest("play attempt",rid,target,attempt,own_item)
        labels = {**{k:v+"挑中" for k,v in PLACES.items()},"read":"挑了一条视频","desc":"读过简介","sub":"读过字幕",
                  "comments":"翻过评论","queued":"已排队","failed":"播放未完成","waiting":"历史待确认",
                  "confirmed":"账号历史已确认","moving":"播放器已实播","empty":"拿到详情，正文不足","read_failed":"读取失败","read_cancel":"读取被打断"}
        key = (rid,target,attempt,stage,own_item)
        if stage in ("title","evidence"):
            # Only a verified public detail/player response can call these stages.
            self.ledger.put(key,at,"bili",OWNER_MATERIAL,"公开资料","result",plain(info),
                            round_id=r,item=item,tool="browse",target=target,stage=stage,fields=fields)
            return
        if stage in ("played","checkpoint"):
            if not isinstance(info,dict): return
            for name,src in (("play_seconds","played_this"),("start","start_position"),("end","verified_position")):
                n=info.get(src)
                if type(n) in (int,float) and 0<=n<=604800: fields[name]=int(n)
            if not fields.get("play_seconds"): return
            if stage == "checkpoint":
                key = (*key, fields["play_seconds"] // 30)
            body = "本次实播"+str(fields["play_seconds"])+"秒"
            if "end" in fields: body += "，播放到第"+str(fields["end"])+"秒"
            if "start" in fields: body += "，从第"+str(fields["start"])+"秒开始"
        else:
            body=labels.get(stage)
            if not body: return
        self.ledger.put(key,at,"bili",SELF,IDS.bot_name,"action",target+" "+body,
                        round_id=r,item=item,tool="browse",target=target,stage=stage,fields=fields)

    def read(self, record,activity,target,doc,at):
        section=(record.get("play_selection") or {}).get("section")
        if not section:
            candidate = next((c for c in record.get("candidates",[]) if c.get("bvid")==target),{})
            section=candidate.get("section") or candidate.get("source")
        self.bili(record,activity,target,section if section in PLACES else "read",at)
        if doc.get("title"): self.bili(record,activity,target,"title",at,info=doc["title"])
        if not doc.get("readable"): self.bili(record,activity,target,"empty",at)
        for proof in doc.get("evidence",()):
            stage={"description":"desc","subtitle":"sub","comment":"comments"}.get(proof.get("kind"))
            if stage and plain(proof.get("text")):
                self.bili(record,activity,target,stage,at)
                if stage!="comments": self.bili(record,activity,target,"evidence",at,info=proof["text"])
        if (doc.get("comments") or {}).get("status")=="ok" and (doc["comments"].get("items") or doc["comments"].get("rows")):
            self.bili(record,activity,target,"comments",at)

    def play(self,record,activity,play,at,attempt,terminal):
        target=play.get("target","")
        if not terminal:
            section=(record.get("play_selection") or {}).get("section")
            if section in PLACES: self.bili(record,activity,target,section,at)
            self.bili(record,activity,target,"queued",at,attempt)
        if play.get("title"): self.bili(record,activity,target,"title",at,info=play["title"])
        if not terminal: return
        self.bili(record,activity,target,"played",at,attempt,play)
        if play.get("status") not in ("finished","sampled"):
            self.bili(record,activity,target,"failed",at,attempt)
        if play.get("history")=="confirmed":
            self.bili(record,activity,target,"confirmed",at,attempt)
        elif play.get("played_this",0)>0: self.bili(record,activity,target,"waiting",at,attempt)

    def inbox(self,item,status,at,text=""):
        scope=thread(item)
        if not scope: return
        at = item.at if status=="received" else at
        if status not in ("received","sent","uncertain","rejected","risk_control","sent_unlogged"): return
        confirmed=status in ("sent","sent_unlogged")
        note = "收到来信" if status=="received" else "回复已送达" if confirmed else "回复未确认"
        body = item.preview if status=="received" else text if confirmed else ""
        key=(item.key,status,digest(text)) if (confirmed and text) else (item.key,status)
        self.ledger.put(key,at,"bili",scope,"对方" if status=="received" else IDS.bot_name,"dialogue",
                        note+("："+plain(body) if body else ""),stage=status)
        name = item.name if re.fullmatch(r"[\u3400-\u9fffA-Za-z][\u3400-\u9fffA-Za-z0-9 _·-]{0,15}",item.name or "") else ""
        about=topic(item.preview) if status=="received" else ""
        kind={"dm":"B站私信","reply":"B站评论回复"}.get(item.kind,"B站公开提及")
        self.ledger.put(key,at,"contact",OWNER_SUMMARY,"联系","result",
                        kind+"："+(name or "一位用户")+"，"+note+("，主题为"+about if about else ""),stage=status)
