"""Routes on the existing, paired loopback origin."""
import asyncio
import base64
import re
import time
from uuid import uuid4
from aiohttp import web
from astrbot.api import logger
from data.plugins._pet_config import IDS
from . import bridge
from .resident import model_and_persona

def browser_id(obj):
    identity=obj.pop("id",None)
    if not isinstance(identity,str) or not re.fullmatch(r"[0-9a-fA-F-]{32,36}",identity):
        raise ValueError("缺少本次操作编号，请刷新房间。")
    return "web:"+identity

class HouseRoutes:
    async def v3_state(self,request):
        if not self.store.authorized(request.cookies.get("jingjing_room_session","")):
            return web.json_response((await self.house.sample())["home"])
        r=await self.house.step()
        h=dict(r["home"],unlocked=True,watch=True)
        # Public event board displays actions; it never renders private chat text onto the walls.
        now=h["now"]
        latest=self.house.log.search(limit=5,include_chat=False)
        h["events"]=[dict(text=e["actor"]+" · "+e["text"][:90],ago=max(0,(now-int(time.mktime(time.strptime(e["time"],"%Y-%m-%d %H:%M:%S"))*1000))//60000)) for e in reversed(latest)]
        return web.json_response(h)
    async def v3_changes(self,request):
        # No polling the engine or touching the log. Recheck the session on return.
        self.require(request)
        house=self.house
        if not house or house.closing:raise web.HTTPServiceUnavailable()
        after=request.query.get("after","")
        if not re.fullmatch(r"[0-9]{1,18}",after):raise web.HTTPBadRequest()
        if house.revision==int(after):
            try:await asyncio.wait_for(house.changed.wait(),16)
            except asyncio.TimeoutError:pass
        if house.closing:raise web.HTTPServiceUnavailable()
        self.require(request)
        return web.json_response({"revision":house.revision})
    async def v3_garden(self,request):
        if not self.store.authorized(request.cookies.get("jingjing_room_session","")):
            return web.json_response({"ok":True,"garden":(await self.house.sample())["garden"]})
        r=await self.house.step()
        return web.json_response({"ok":True,"garden":dict(r["garden"],revision=self.house.revision)})
    async def v3_act(self,request):
        self.require(request);body=await self.body(request)
        identity=browser_id(body);expected=body.pop("revision",None)
        if type(expected) is not int:raise ValueError("请等房间状态加载后再操作。")
        op={"/room/api/home/act":"act","/room/api/garden/act":"garden","/room/api/garden/control":"garden_control"}[request.path]
        if "requestId" in body:body.pop("requestId")
        if op=="garden_control":body["requestId"]=identity
        r=await self.house.step(op,body,actor="主人",source="房间互动",rid=identity,expected=expected)
        view=await self.house.step()
        out={**r,"home":dict(view["home"],unlocked=True),"garden":dict(view["garden"],revision=self.house.revision)}
        return web.json_response(out,status=200 if r["ok"] else 409)
    async def tv_opinion(self,request):
        self.require(request)
        body=await self.body(request)
        image=body.get("image","")
        if not isinstance(image,str) or not image.startswith("data:image/jpeg;base64,") or len(image)>550000:
            raise ValueError("电视没有一张可读的投屏画面。")
        raw=base64.b64decode(image.partition(",")[2],validate=True)
        if not raw.startswith(b"\xff\xd8\xff"):raise ValueError("共享画面格式不正确。")
        _,conv=await bridge.conversation(self.context)
        provider,persona=await model_and_persona(self.context,conv)
        result=await asyncio.wait_for(provider.text_chat(prompt="主人这次手动共享的电视单帧。只描述画面确实看见的事，看不清就说看不清。",
            system_prompt=persona,contexts=[],image_urls=[image],func_tool=None,request_max_retries=1),35)
        self.require(request)
        reply=(result.completion_text or "").strip()[:600]
        if not reply:raise ValueError("没有取得清楚的画面描述。")
        with self.store.db:self.house.log.append(int(time.time()*1000),IDS.bot_name,"看了主人授权的电视画面："+reply,"电视","房间互动")
        return web.json_response({"ok":True,"reply":reply})
    async def ticker(self):
        while True:
            busy=self.house.raw and (self.house.raw.get("work") or self.house.raw.get("snack") or (self.house.raw.get("cup") or {}).get("drinkUntil") or self.house.raw.get("clip") or self.house.raw.get("boilsAt") or self.house.raw.get("garden",{}).get("care",{}).get("task"))
            await asyncio.sleep(1 if busy else 2.5)
            try:
                active=bridge.activity(self.context)
                desk=self.desk_receipt.sample(self.context)
                await self.house.step(external=active if active!="idle" else (desk or "idle"))
            except (OSError,RuntimeError,ValueError) as exc:
                logger.warning("[jingjing_room] 房间进度未确认：%s",type(exc).__name__)
                await asyncio.sleep(5)
