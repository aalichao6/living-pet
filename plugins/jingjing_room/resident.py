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
from data.plugins._jingjing_clock import with_clock_prompt
from . import bridge, vision
from .life import ROOM_TOOLS

DIRECT={"window","boil","brew","brew_cocoa","make_tea","make_cocoa","sip","tea_window","cocoa_window","serve_owner","eat_snack","stop","wake","sleep","garden_care","whale_lamp"}
SNACK_ACTIONS={"take_snack","snack_eat"}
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
    def get_platform_name(self):return "角色房间"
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
        for sources in self.added_sources:sources.discard("角色房间")
    def status(self,r):
        return compact(self.house.overview(r["home"]))
    async def remember(self,ident,scope,live):
        if type(ident) is not int or ident<1:raise ValueError("请选择 room_recall 或 room_status 返回的事件编号。")
        j=self.house.log;e=j.row(ident)
        if not e or e["kind"] in ("安排","出发","中断"):raise ValueError("请选择一条已经发生且有结果的房间经历。")
        m=bridge.plugin(self.context,"memory")
        if not m:raise ValueError("记忆服务暂不可用，房间记录仍在。")
        live()
        # Use memory.remember's supported self-source contract and the real actor on the evidence.
        mod=sys.modules[type(m).__module__]
        if "角色房间" not in mod.SELF_SOURCES:
            mod.SELF_SOURCES.add("角色房间");self.added_sources.append(mod.SELF_SOURCES)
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
        elif action=="clip":payload=dict(action="clip",clip=target)
        elif action in SNACK_ACTIONS:payload=dict(action=action,snack=target)
        elif action in OUTFIT_ACTIONS:payload=dict(action=action,outfit=target)
        elif action in DIRECT:payload={"action":action}
        elif action=="lamp_on" or action=="lamp_off":payload=dict(action="lamp",on=action=="lamp_on")
        else:raise ValueError("请用 room_act 说明里列出的动作。")
        rid="model:"+hashlib.sha256(encoded_key(scope,payload)).hexdigest()
        r=await self.house.step("act",payload,source=source,rid=rid,live=live,scope=scope if source=="自主时间" else None)
        if not r.get("ok"):raise ValueError(r.get("error","房间动作没有生效。"))
        current=await self.house.step(live=live)
        return str(r.get("error") or r.get("message") or "已受理")+"\n"+self.status(current)
    async def chat(self,conv,turns,message,scope,live,session_id):
        provider,persona=await model_and_persona(self.context,conv)
        memory=bridge.plugin(self.context,"memory")
        if not memory:raise ValueError("主人 QQ 的记忆尚未就绪。")
        state=await self.call("room_status",{},"房间私聊",scope,live)
        system=(persona+f"\n你是{IDS.bot_name}。这里和主人 QQ 是同一个你。你自己决定坐窗边、泡茶或冲热可可、去厨房零食柜拿零食吃、去卧室衣柜换衣服、看或沉默。"
          "想移动或使用家具就调 room_act；想亲眼看屋里的样子就调 room_look。按回执区分出发、抵达、泡好捧着、喝完或吃完。"
          "房间经历和历史聊天都是过去的资料。选择记一条自己的经历用 room_remember。\n近期事实："+state+
          "\n已有记忆："+bridge.memory_snapshot(memory))
        system=with_clock_prompt(system)
        manager=self.context.get_llm_tool_manager()
        tools=ToolSet(tools=[tool for n in sorted(ROOM_TOOLS) if (tool:=manager.get_func(n)) and tool.active])
        ctx=bridge.contexts(bridge.history(conv),turns)
        ctx.append({"role":"user","content":message})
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
                try:result=await self.call(tool,args,"房间私聊",scope,live)
                except (ValueError,TimeoutError,RuntimeError,OSError) as e:
                    result=str(e) if isinstance(e,ValueError) else "这次没有取得完成回执，请先核对状态。"
                ctx.append(dict(role="tool",tool_call_id=cid,content=result))
        raise ValueError("本轮已到动作上限，已完成的动作可以在房间里查看。")

def encoded_key(scope,payload):
    return (scope+compact(payload)).encode()

async def own_item(service,activity,action,target=""):
    def live():
        activity.check()
        if not owner_action(activity.event,("room_activity",)) or not activity.service.may_begin(activity.generation):
            raise asyncio.CancelledError
    live()
    material=compact([activity.summary.get("id",activity.generation),activity.choice.key])
    scope="own:"+hashlib.sha256(material.encode()).hexdigest()
    key={"look":"room_look","recall":"room_recall","remember":"room_remember","status":"room_status"}.get(action,"room_act")
    args={"view":target or "eyes"} if action=="look" else {"keyword":target} if action=="recall" else {"event_id":target} if action=="remember" else {"action":action,"target":target}
    try:
        before_pantry=dict(((service.house.last or {}).get("home",{}).get("life",{}).get("pantry")) or {})
        answer=await service.resident.call(key,args,"自主时间",scope,live)
        if key=="room_act":
            while True:
                live()
                await service.house.step(live=live)
                raw=service.house.raw
                care=raw["garden"]["care"]
                own_jobs=[raw.get("work") or {},raw.get("clip") or {}]
                garden_jobs=[care.get("task") or {},*care.get("queue",[])]
                if not any(job.get("scope")==scope for job in own_jobs) and not any(job.get("requestId")==scope for job in garden_jobs):break
                await asyncio.sleep(.6)
            answer=await service.resident.call("room_status",{},"自主时间",scope,live)
    except ValueError as error:
        msg=str(error).strip() or "这项房间动作当前做不了"
        return {"status":"idle","reason":msg[:140],"detail":msg[:900]}
    except asyncio.CancelledError:
        if key=="room_act":
            await asyncio.shield(service.house.step("cancel_job",source="自主时间",scope=scope))
        raise
    reason="房间工具已返回实际状态"
    home=(service.house.last or {}).get("home") or {}
    life=home.get("life") or {}
    her=home.get("her") or {}
    act_text=str(her.get("activity") or "").strip()
    if key=="room_act" and act_text:
        reason=act_text[:90]
    after_pantry=life.get("pantry") or {}
    names={"fish":"小鱼干","chips":"薯片","chocolate":"巧克力","rabbit":"大白兔奶糖"}
    just_emptied=[names[k] for k in names if before_pantry.get(k,1)>0 and after_pantry.get(k)==0]
    if just_emptied:
        note="零食柜里的"+"、".join(just_emptied)+"刚吃空了（余0份），可以跟爹说一声补货"
        reason=f"{reason}；{note}"[:140]
        answer=f"{note}\n{answer}"
    return {"status":"done","reason":reason,"detail":answer[:900]}
