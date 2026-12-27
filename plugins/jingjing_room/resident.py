"""Owner-scoped actions and the private conversation's actual AstrBot tool loop."""
import asyncio
import hashlib
import json
import sys
import time
from uuid import uuid4

from astrbot.core.agent.tool import ToolSet
from data.plugins._pet_config import IDS
from data.plugins._jingjing_access import OWNER_ORIGIN, owner_action
from data.plugins._jingjing_clock import CLOCK_RULE, clock_text
from . import bridge, vision
from .life import ROOM_TOOLS

DIRECT={"window","boil","brew","brew_cocoa","make_tea","make_cocoa","sip","tea_window","cocoa_window","serve_owner","eat_snack","stop","wake","sleep","toilet","garden_care","whale_lamp"}
SNACK_ACTIONS={"take_snack","snack_eat"}
SHOP_ACTIONS={"buy_dessert","shop_buy","eat_dessert","buy_meal","eat_meal"}
OUTFIT_ACTIONS={"change_outfit","switch_outfit"}
def stamp():return int(time.time()*1000)
def compact(obj):return json.dumps(obj,ensure_ascii=False,separators=(",",":"))
def brief_rows(rows):
    return [{**e,"text":e["text"][:680]} for e in rows]

class Experience:
    message_str=""
    def __init__(self,who,e):
        self.who=who;self.e=e
        self.message_str=f"房间记录 #{e['id']}，{e['time']}，{e['actor']}：{e['text']}"[:120]
    def get_sender_id(self):return self.who
    def get_platform_name(self):return f"{IDS.bot_name}的房间"
    def get_session_id(self):return "亲历#"+str(self.e["id"])

async def model_and_persona(context,conv):
    provider=await context.get_using_provider_async(OWNER_ORIGIN)
    _,persona,_,_=await context.persona_manager.resolve_selected_persona(
        umo=OWNER_ORIGIN,conversation_persona_id=conv.persona_id,platform_name="aiocqhttp",
        provider_settings=context.get_config(OWNER_ORIGIN).get("provider_settings",{}))
    if not provider or not persona:raise ValueError("主人当前 QQ 的模型或人设尚未就绪。")
    return provider,persona["prompt"]

class Resident:
    def __init__(self,context,house):
        self.context,self.house=context,house
        self.camera=asyncio.Lock()
        self.added_sources=[]
    def close(self):
        for sources in self.added_sources:sources.discard(f"{IDS.bot_name}的房间")
    def status(self,r):
        return compact({**self.house.wayfinding(r["home"],full=True),**self.house.overview(r["home"])})
    async def remember(self,ident,scope,live):
        if type(ident) is not int or ident<1:raise ValueError("请选择 room_recall 或 room_status 返回的事件编号。")
        j=self.house.log;e=j.row(ident)
        if not e or e["kind"] in ("安排","出发","中断"):raise ValueError("请选择一条已经发生且有结果的房间经历。")
        m=bridge.plugin(self.context,"memory")
        if not m:raise ValueError("记忆服务暂不可用，房间记录仍在。")
        live()
        # Use memory.remember's supported self-source contract and the real actor on the evidence.
        mod=sys.modules[type(m).__module__]
        room_src = f"{IDS.bot_name}的房间"
        if room_src not in mod.SELF_SOURCES:
            mod.SELF_SOURCES.add(room_src);self.added_sources.append(mod.SELF_SOURCES)
        with j.db:
            if j.db.execute("SELECT 1 FROM home_memories WHERE event_id=?",(ident,)).fetchone():
                return "这条经历已有提交记录，可以在房间经历里核对。"
            if j.db.execute("SELECT 1 FROM home_memory_turns WHERE scope=?",(scope,)).fetchone():
                return "这个回合已经选过一条经历。"
            j.db.execute("INSERT INTO home_memory_turns VALUES(?,?)",(scope,ident))
            j.db.execute("INSERT INTO home_memories VALUES(?,'提交中')",(ident,))
        evidence=Experience(mod.SELF,e)
        fact=f"我在{IDS.bot_name}的家经历的事（{e['time']}，#{ident}）：{e['actor']} · {e['text']}"[:200]
        reply=await m.remember(evidence,fact,tags="房间,自己的经历",kind="event")
        with j.db:j.db.execute("UPDATE home_memories SET status=? WHERE event_id=?",("已确认" if reply.startswith("记住了") else "未确认",ident))
        return reply
    async def see(self,view,question,source,live):
        if view not in ("overview","eyes"):raise ValueError("视角请用 eyes 或 overview。")
        if self.camera.locked():return "正在取另一张房间画面，稍后再看。"
        async with self.camera:
            current=await self.house.step(live=live)
            frame=await vision.render(current["home"],current["garden"],view)
            live()
            _,conv=await bridge.conversation(self.context)
            provider,persona=await model_and_persona(self.context,conv)
            text=await vision.describe_frame(provider,frame,question,persona)
            live()
            at=current["home"]["now"]
            with self.house.store.db:
                i=self.house.log.append(at,IDS.bot_name,("从自己的眼睛" if view=="eyes" else "从全屋视角")+"看见："+text,"取景",source)
            return f"房间画面 #{i}（取景时刻 {self.house.log.row(i)['time']}）：{text}"
    async def call(self,name,args,source,scope,live=lambda:None):
        live()
        if name=="room_recall":
            key=str(args.get("keyword",""))[:120];day=str(args.get("day",""));before=int(args.get("before",0))
            return compact(brief_rows(self.house.log.search(key,day,8,before))) or "[]"
        if name=="room_look":return await self.see(args.get("view","eyes"),str(args.get("question","")),source,live)
        if name=="room_remember":return await self.remember(int(args.get("event_id",0)),scope,live)
        if name=="room_status":
            r=await self.house.step(live=live)
            return self.status(r)+"\n最近房间经历 "+compact(brief_rows(self.house.log.search(limit=4,include_chat=False)))
        if name!="room_act":raise ValueError("这项工具不属于房间。")
        action=str(args.get("action",""));target=str(args.get("target",""))[:100]
        if action=="go":
            parts=target.split("/")
            if len(parts)!=2:raise ValueError("家具位置写成 room/spot，例如 living/sofa。")
            payload=dict(action="command",room=parts[0],spot=parts[1])
        elif action in ("wander","turn","stop","use","garden_resume","garden_drop","tree_light","snow_globe"):payload=dict(action=action,target=target)
        elif action=="clip":payload=dict(action="clip",clip=target)
        elif action in SNACK_ACTIONS:payload=dict(action=action,snack=target)
        elif action in SHOP_ACTIONS:
            payload={"action":action,("meal" if action in ("buy_meal","eat_meal") else "dessert"):target}
        elif action in OUTFIT_ACTIONS:payload=dict(action=action,outfit=target)
        elif action in DIRECT:payload={"action":action}
        elif action=="lamp_on" or action=="lamp_off":payload=dict(action="lamp",on=action=="lamp_on")
        else:raise ValueError("请用 room_act 说明里列出的动作。")
        rid="model:"+hashlib.sha256(encoded_key(scope,payload)).hexdigest()
        r=await self.house.step("act",payload,source=source,rid=rid,live=live,scope=scope if source=="自主时间" else rid if action in ("wander","turn","go") else None)
        if not r.get("ok"):raise ValueError(r.get("error","房间动作没有生效。"))
        current=await self.house.step(live=live)
        return str(r.get("error") or r.get("message") or "已受理")+"\n"+self.status(current)
    async def chat(self,conv,turns,message,scope,live,session_id):
        provider,persona=await model_and_persona(self.context,conv)
        memory=bridge.plugin(self.context,"memory")
        if not memory:raise ValueError("主人 QQ 的记忆尚未就绪。")
        state=await self.call("room_status",{},"房间私聊",scope,live)
        yday_block,today_block="",""
        try:
            own=bridge.plugin(self.context,"own_time")
            fn=getattr(own,"chat_timeline_blocks",None)
            if callable(fn):
                yday_block,today_block,_=fn()
        except Exception:
            yday_block,today_block="",""
        # Strict static -> daily-immutable -> low-freq order so prefix cache stays hot across turns
        static_head=(
            persona+f"\n你是{IDS.bot_name}。这里和主人 QQ 是同一个你。你自己决定坐窗边、泡茶或冲热可可、去厨房零食柜拿零食吃、去海风甜品店买甜品或到暖潮熟食店点菜看海、去卧室衣柜换衣服、看或沉默。"
            "看睡眠和体力用 room_status。你可以继续休息，或自己用 wake 起床；sleep 去睡、stop 停下手上的动作。room_act 里用 wander 自由走动、turn 转头，地图只指路，亲眼看用 room_look。用 go 只移动，用 use 和家具用法中的 target 才使用，做完再说结果；想亲眼看屋里的样子就调 room_look。按回执区分出发、抵达、泡好捧着、喝完或吃完。"
            "房间经历和历史聊天都是过去的资料。选择记一条自己的经历用 room_remember。\n\n"+CLOCK_RULE
        )
        mem_snap=bridge.memory_snapshot(memory)
        sys_parts=[static_head]
        if yday_block:sys_parts.append(yday_block)
        if mem_snap:sys_parts.append("已有记忆："+mem_snap)
        system="\n\n".join(sys_parts)
        manager=self.context.get_llm_tool_manager()
        tools=ToolSet(tools=[tool for n in sorted(ROOM_TOOLS) if (tool:=manager.get_func(n)) and tool.active])
        ctx=bridge.contexts(bridge.history(conv),turns)
        # Keep dynamic per-turn context (live room state, today's timeline, live clock) at the ephemeral tail
        ephemeral_parts=[message]
        tail_notes=[f"近期房间状态：{state}"]
        if today_block:tail_notes.append(today_block)
        tail_notes.append(clock_text())
        ephemeral_parts.append("[本轮实时参考，仅供接话与核对，不要复述标记]\n"+"\n\n".join(tail_notes))
        ctx.append({"role":"user","content":"\n\n".join(ephemeral_parts)})
        for i in range(5):
            live()
            reply=await provider.text_chat(prompt=None,contexts=ctx,system_prompt=system,
                func_tool=tools if i<4 else None,request_max_retries=1)
            live()
            if not reply.tools_call_name:
                answer=(reply.completion_text or "").strip()
                if not answer:raise ValueError(f"{IDS.bot_name}这一轮没有返回文字。")
                return answer[:4000]
            calls=[c.model_dump(exclude_none=True) for c in reply.to_openai_tool_calls_model()]
            assistant={"role":"assistant","content":reply.completion_text or None,"tool_calls":calls}
            reasoning=getattr(reply,"reasoning_content",None)
            if reasoning:assistant["reasoning_content"]=reasoning
            ctx.append(assistant)
            for cid,tool,args in zip(reply.tools_call_ids,reply.tools_call_name,reply.tools_call_args):
                if await self.context.conversation_manager.get_curr_conversation_id(OWNER_ORIGIN)!=session_id:
                    raise ValueError("QQ 会话已切换，这次房间请求到此为止。")
                call_scope=scope+":"+str(cid) if tool=="room_act" and args.get("action") in ("turn","wander","go","stop") else scope
                try:result=await self.call(tool,args,"房间私聊",call_scope,live)
                except (ValueError,TimeoutError,RuntimeError,OSError) as e:
                    result=str(e) if isinstance(e,ValueError) else "这次没有取得完成回执，请先核对状态。"
                ctx.append(dict(role="tool",tool_call_id=cid,content=result))
        raise ValueError("本轮已到动作上限，已完成的动作可以在房间里查看。")

def encoded_key(scope,payload):
    return (scope+compact(payload)).encode()

async def own_item(service,activity,action,target="",wait="finish"):
    def live():
        activity.check()
        if not owner_action(activity.event,("room_activity",)) or not activity.service.may_begin(activity.generation):
            raise asyncio.CancelledError
    live()
    identity=[activity.summary.get("id",activity.generation),activity.choice.key]
    # 再选同一个动作有新回执，同一次调用重入仍复用该回执。
    if action!="remember":
        identity.append(activity.attempt)
    material=compact(identity)
    scope="own:"+hashlib.sha256(material.encode()).hexdigest()
    key={"look":"room_look","recall":"room_recall","remember":"room_remember","status":"room_status"}.get(action,"room_act")
    args={"view":target or "eyes"} if action=="look" else {"keyword":target} if action=="recall" else {"event_id":target} if action=="remember" else {"action":action,"target":target}
    try:
        before_pantry=dict(((service.house.last or {}).get("home",{}).get("life",{}).get("pantry")) or {})
        answer=await service.resident.call(key,args,"自主时间",scope,live)
        if key=="room_act":
            initial=answer.splitlines()[0]
            if initial=="这一项已在进行":
                return {"status":"idle","reason":"这一项已经在进行，没有再启动","detail":answer[:900]}
            if action=="sleep" and initial=="已经睡着":
                return {"status":"idle","cause":"waiting","reason":"已在床上睡着，没有重复请求。","detail":answer[:900]}
            until=time.monotonic()+90
            while True:
                live()
                await service.house.step(live=live)
                if action=="sleep":
                    view=service.house.last["home"]
                    her=view.get("her") or {}
                    if service.house.sleep_scope!=scope:
                        return {"status":"idle","cause":"waiting","reason":"这次回床已中断或有新安排，可查看现在的状态。"}
                    if her.get("asleep") is True:
                        break
                    if not her.get("sleepPending"):
                        return {"status":"idle","cause":"waiting","reason":"现在没有回床安排，未确认睡着。"}
                    if wait=="check" or time.monotonic()>=until:
                        return {"status":"partial","cause":"progress","reason":"还在回床途中，未确认入睡。可以查 status，想改变安排可用 wake 或 stop。","detail":service.resident.status(service.house.last)[:900]}
                    await asyncio.sleep(.6)
                    continue
                raw=service.house.raw
                care=raw["garden"]["care"]
                own_jobs=[raw.get("work") or {},raw.get("clip") or {}]
                if action=="turn":own_jobs.append((raw.get("sight") or {}).get("pending") or {})
                garden_jobs=[care.get("task") or {},*care.get("queue",[])]
                selected=raw.get("gardenSelection") or {}
                if selected.get("scope")==scope and selected.get("id")==target and (care.get("task") or {}).get("id")==target:
                    own_jobs.append(selected)
                if not any(job.get("scope")==scope for job in own_jobs) and not any(job.get("requestId")==scope for job in garden_jobs):break
                if action=="garden_care" and not (care.get("task") or {}).get("requestId")==scope:
                    # 即使条件在入队与调度之间变化，也只撤掉自己这一项，不在后台偷偷重跑。
                    await service.house.step("cancel_job", source="自主时间", scope=scope)
                    return {"status":"idle","cause":"waiting","reason":"本次菜园安排未启动，已撤下，可查看状态后再决定。"}
                if wait=="check" or time.monotonic()>=until:
                    return {"status":"partial","reason":"已开始，尚在进行。可以查 status 或用 stop 停下",
                            "detail":service.resident.status(service.house.last)[:900]}
                await asyncio.sleep(.6)
            answer=await service.resident.call("room_status",{},"自主时间",scope,live)
    except ValueError as error:
        msg=str(error).strip() or "这项房间动作当前做不了"
        if action in ("garden_care","garden_resume","garden_drop"):
            return {"status":"idle","cause":"waiting","reason":msg[:140],"detail":msg[:900]}
        if "正在休息" in msg or "等醒来" in msg or "在休息" in msg:
            msg="现在正在休息。可以继续休息、先选 wake 自己起床，或暂时放下这件事。"
        return {"status":"idle","reason":msg[:140],"detail":msg[:900]}
    except asyncio.CancelledError:
        if key=="room_act":
            await asyncio.shield(service.house.step("cancel_job",source="自主时间",scope=scope))
        raise
    reason="房间工具已返回实际状态"
    home=(service.house.last or {}).get("home") or {}
    life=home.get("life") or {}
    her=home.get("her") or {}
    if key=="room_status":
        if her.get("walking"):
            reason="仍在途中，尚未抵达"
        elif her.get("asleep"):
            reason="房间状态为已睡着"
        else:
            reason="查到当前在"+str(her.get("roomName") or "家里")[:28]
    if key=="room_remember" and not answer.startswith("记住了"):
        return {"status":"idle","reason":"没有确认新增房间记忆","detail":answer[:900]}
    if key=="room_act":
        finished=service.house.finished.get(scope)
        if finished and finished[0]=="interrupted":
            return {"status":"partial","reason":"房间动作中断，"+finished[1][:80],"detail":answer[:900]}
        if action=="sleep":
            if service.house.sleep_scope!=scope or not her.get("asleep"):
                return {"status":"partial","reason":"回床状态有变化，未确认本次入睡，可查 status。","detail":answer[:900]}
            reason="已在床上睡着"
        elif action=="wake":
            if her.get("asleep") or her.get("sleepPending"):
                return {"status":"idle","reason":"尚未确认醒来","detail":answer[:900]}
            reason="自己选择醒来，已清醒"
        elif action in ("lamp_on","lamp_off"):
            if (home.get("env") or {}).get("lamp") is not (action=="lamp_on"):
                return {"status":"idle","reason":"房间灯没有切到要求的状态","detail":answer[:900]}
            reason="已开房间灯" if action=="lamp_on" else "已关房间灯"
        elif action=="garden_care":
            receipts=service.house.raw["garden"]["care"].get("receipts") or []
            delivery=next((x for x in receipts if x.get("requestId")==scope),{})
            if delivery.get("status") in ("cancelled","failed"):
                return {"status":"idle","cause":"waiting","reason":delivery.get("message") or "照料条件变了，未完成。"}
            if delivery.get("status")!="completed":
                return {"status":"partial","reason":"菜园行动未确认完成","detail":answer[:900]}
            reason=delivery.get("message") or "完成照料菜园"
        elif action in ("garden_resume","garden_drop") and not finished:
            return {"status":"uncertain","reason":"没有本次安排的完成回执，先核对菜园状态"}
        elif finished:
            reason=finished[1] or "已完成房间行动"
        elif action in ("stop","switch_outfit","whale_lamp","change_outfit","eat_dessert","eat_meal","tree_light","snow_globe"):
            reason=initial
        else:
            return {"status":"uncertain","reason":"未取得这一项的完成回执，可查房间经历","detail":answer[:900]}
        reason=reason[:90]
    after_pantry=life.get("pantry") or {}
    names={"fish":"小鱼干","chips":"薯片","chocolate":"巧克力","rabbit":"大白兔奶糖","seaweed":"海苔（脆脆的）","pudding":"布丁（凉的）","strawberry_crepe":"草莓千层"}
    just_emptied=[names[k] for k in names if before_pantry.get(k,1)>0 and after_pantry.get(k)==0]
    if just_emptied:
        note="零食柜里的"+"、".join(just_emptied)+"刚吃空了（余0份），可以跟爹说一声补货"
        answer=f"{note}\n{answer}"
    return {"status":"done","reason":reason,"detail":answer[:900]}
