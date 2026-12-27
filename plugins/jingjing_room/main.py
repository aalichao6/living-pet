"""Local room for Jingjing with authenticated, conversation-scoped owner chat."""
import asyncio
import hashlib
import hmac
import json
import re
import time
from collections import deque
from aiohttp import web
from astrbot.api import logger,star,llm_tool
from astrbot.api.event import filter,AstrMessageEvent
from astrbot.core.agent.message import TextPart
from data.plugins._pet_config import IDS
from data.plugins._jingjing_access import OWNER,OWNER_ORIGIN,qq_private
from . import bridge
from .life import House,RELEASE,ROOM_TOOLS
from .resident import Resident,own_item,brief_rows,compact,stamp
from .house_routes import HouseRoutes
from data.plugins._jingjing_access import hide_tools
from uuid import uuid4
from .state import PROJECT, Store

HOST=f"{IDS.room_host}:{IDS.room_port}"
ORIGIN="http://"+HOST
COOKIE="jingjing_room_session"

@web.middleware
async def guard(request,handler):
    if request.host!=HOST or request.remote not in ("127.0.0.1", IDS.room_host):
        raise web.HTTPForbidden(text="只接受本机房间地址。")
    if request.method not in ("GET","HEAD"):
        if request.headers.get("Origin")!=ORIGIN or request.content_type!="application/json":
            raise web.HTTPForbidden(text="请从本机房间页面操作。")
    try:
        result=await handler(request)
    except web.HTTPException as error:
        result=web.Response(status=error.status,text=error.text,content_type="text/plain")
    except (LookupError,ValueError) as error:
        result=web.json_response({"error":str(error)},status=400)
    except Exception as error:
        logger.warning("[jingjing_room] 请求失败：%s",type(error).__name__)
        result=web.json_response({"error":"房间服务暂时无法完成这一步。"},status=503)
    if request.path.endswith((".js",".mjs")) and isinstance(result,web.FileResponse):
        result.content_type="text/javascript"
    result.headers.update({"X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer",
                          "X-Frame-Options":"DENY","Cache-Control":"no-store" if "/api/" in request.path else "no-cache",
                          "Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; worker-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    return result

class Main(HouseRoutes,star.Star):
    def __init__(self,context):
        super().__init__(context)
        self.context=context
        self.store=self.runner=self.house=self.resident=self.tick=None
        self.lock=asyncio.Lock()
        self.attempts=deque()
        self.desk_receipt=bridge.DeskReceipt()

    async def initialize(self):
        public=RELEASE/"public"
        if not (public/"index.html").is_file():
            raise RuntimeError("找不到房间页面")
        self.store=Store()
        try:
            self.house=House(self.store)
            self.store.db.execute('CREATE TABLE IF NOT EXISTS home_memory_turns(scope TEXT PRIMARY KEY,event_id INTEGER NOT NULL)')
            self.resident=Resident(self.context,self.house)
            await self.house.step()
            app=web.Application(middlewares=[guard],client_max_size=600*1024)
            self.routes(app,public)
            self.runner=web.AppRunner(app,access_log=None,shutdown_timeout=3)
            await self.runner.setup()
            await web.TCPSite(self.runner,IDS.room_host,IDS.room_port).start()
            self.tick=asyncio.create_task(self.ticker())
        except BaseException:
            await self.terminate()
            raise
        logger.info("[jingjing_room] %s的家已开放 http://%s/room/", IDS.bot_name, HOST)

    def routes(self,app,public):
        async def index(request):
            return web.FileResponse(public/"index.html")
        app.router.add_get("/room/",index)
        app.router.add_get("/room/api/home/state",self.v3_state)
        app.router.add_get("/room/api/home/changes",self.v3_changes)
        app.router.add_get("/room/api/garden/state",self.v3_garden)
        for path in ("home/act","garden/act","garden/control"):
            app.router.add_post("/room/api/"+path,self.v3_act)
        app.router.add_post("/room/api/tv/opinion",self.tv_opinion)
        for name,method in (("state","GET"),("pair","POST"),("logout","POST"),("action","POST"),("recent","GET"),("chat","POST")):
            app.router.add_route(method,"/room/api/"+name,getattr(self,name))
        app.router.add_static("/room/",public,show_index=False,follow_symlinks=False)

    async def terminate(self):
        if self.house:self.house.stop_watch()
        if self.tick:
            self.tick.cancel()
            await asyncio.gather(self.tick,return_exceptions=True)
            self.tick=None
        if self.runner:
            await self.runner.cleanup()
            self.runner=None
        if self.house:
            await self.house.close()
        if self.resident:
            self.resident.close()
        if self.store:
            self.store.close()
            self.store=None

    def require(self,request):
        cookie=request.cookies.get(COOKIE,"")
        if not self.store.authorized(cookie):
            raise web.HTTPUnauthorized(text="请先解锁房间。")
        return cookie

    async def state(self,request):
        if not self.store.authorized(request.cookies.get(COOKIE,"")):
            return web.json_response({"unlocked":False,"version":3})
        result=await self.house.step()
        h=result["home"]
        room={"spot":h["her"]["spot"],"point":h["her"]["pos"],"lamp":h["env"]["lamp"],"revision":self.house.revision}
        return web.json_response({"unlocked":True,"version":3,"room":room,"activity":h["life"]["external"]})

    async def pair(self,request):
        now=time.monotonic()
        while self.attempts and self.attempts[0]<now-60:
            self.attempts.popleft()
        if len(self.attempts)>=8:
            raise web.HTTPTooManyRequests(text="请稍等一分钟再输入口令。")
        body=await self.body(request)
        cookie=self.store.pair(body.get("code"))
        if not cookie:
            self.attempts.append(now)
            raise web.HTTPUnauthorized(text="口令有误或已过期，请重新查看。")
        self.attempts.clear()
        res=web.json_response({"ok":True})
        res.set_cookie(COOKIE,cookie,path="/room/",httponly=True,samesite="Strict",max_age=30*86400)
        return res

    async def logout(self,request):
        self.store.revoke(self.require(request))
        res=web.json_response({"ok":True})
        res.del_cookie(COOKIE,path="/room/")
        return res

    @staticmethod
    async def body(request):
        value=await request.json()
        if not isinstance(value,dict):
            raise ValueError("请求格式有误。")
        return value

    async def action(self,request):
        self.require(request)
        body=await self.body(request)
        raise web.HTTPConflict(text=f"{IDS.bot_name}已经搬进原版大平层，请刷新这个旧页面。")

    def view_id(self,cid):
        return hmac.new(self.store.key,("conversation:"+cid).encode(),hashlib.sha256).hexdigest()[:24]

    async def recent(self,request):
        self.require(request)
        cid,_=await bridge.conversation(self.context)
        return web.json_response({"view":self.view_id(cid),"turns":self.store.turns(cid)})

    async def chat(self,request):
        cookie=self.require(request)
        body=await self.body(request)
        rid,text=body.get("id"),body.get("text")
        if not isinstance(rid,str) or not re.fullmatch(r"[a-f0-9-]{32,36}",rid) or not isinstance(text,str) or not 0<len(text.strip())<=1600:
            raise ValueError("请输入 1 至 1600 字的消息。")
        if self.lock.locked():
            raise web.HTTPConflict(text=f"{IDS.bot_name}正在回答上一句话。")
        async with self.lock:
            cid,conv=await bridge.conversation(self.context)
            if body.get("view")!=self.view_id(cid):
                raise web.HTTPConflict(text="QQ 会话已切换，请重新打开聊天。")
            if found:=self.store.find(cid,rid):
                if found["user"]!=text.strip():
                    raise web.HTTPConflict(text="这条消息的编号已经使用。")
                return web.json_response(found)
            try:
                def live():
                    if not self.store or not self.store.authorized(cookie):
                        raise ValueError("房间已锁定。")
                answer=await asyncio.wait_for(self.resident.chat(conv,self.store.turns(cid),text.strip(),"聊天:"+cid+":"+rid,live,cid),110)
            except TimeoutError:
                raise web.HTTPGatewayTimeout(text="模型超时，已生效的房间动作可以在经历里核对。")
            current,latest=await bridge.conversation(self.context)
            if current!=cid or not self.store.authorized(cookie):
                raise web.HTTPConflict(text="会话或解锁状态已变化，这一轮没有保存。")
            def record():
                instant=stamp()
                self.house.log.append(instant,"主人",text.strip(),"私聊","房间私聊")
                self.house.log.append(instant,IDS.bot_name,answer,"私聊","房间私聊")
            self.store.save(cid,rid,len(bridge.history(latest)),text.strip(),answer,record)
            return web.json_response(self.store.find(cid,rid))

    @filter.on_llm_request()
    async def room_context(self,event,req):
        if not self.store or not qq_private(event,(OWNER,)):
            hide_tools(req, ROOM_TOOLS)
            return
        current=await self.context.conversation_manager.get_curr_conversation_id(OWNER_ORIGIN)
        cid=getattr(getattr(req,"conversation",None),"cid",None) or current
        if not cid or cid!=current:
            return
        try:
            r=await self.house.step()
            rows=brief_rows(self.house.log.search(limit=7,include_chat=False))
            reference=compact({"当前":self.house.overview(r["home"]),"最近":rows})
        except (RuntimeError,OSError,TimeoutError):
            reference="房间暂时没有返回状态，需要时再查。"
        # 只留在本次请求的私有属性，own_time(-115) 在发送副本中合并。
        req._yue_room_parts = [TextPart(text=f"你是{IDS.bot_name}。你在房间和主人 QQ 共用一份经历。以下为已确认的房间状态与历史引用。要看房间的样子用 room_look，查询更早的事用 room_recall；安排、抵达和完成各有回执。"+reference).mark_as_temp()]
        turns=self.store.turns(cid)[-5:]
        if turns:
            quote=[{IDS.owner_name:t["user"],IDS.bot_name:t["assistant"]} for t in turns]
            req._yue_room_parts.append(TextPart(text=f"你与同一位主人在{IDS.bot_name}的家已完成的近期私聊，可用于接话。"
                "以下是过去的对话引用，本条消息来自 QQ。\n"+json.dumps(quote,ensure_ascii=False)).mark_as_temp())



    async def _qq_tool(self,event,name,args):
        if not self.house or not qq_private(event,(OWNER,)):
            return "房间只向主人 QQ 私聊开放。"
        scope=event.get_extra("jingjing_room_scope")
        if not scope:
            scope="QQ:"+str(getattr(event.message_obj,"message_id",None) or uuid4().hex)
            event.set_extra("jingjing_room_scope",scope)
        if name=="room_act" and args.get("action") in ("turn","wander","go","stop"):
            seq=(event.get_extra("room_step_seq") or 0)+1
            event.set_extra("room_step_seq",seq)
            scope+=f":step{seq}"
        try:return await self.resident.call(name,args,"主人QQ",scope)
        except ValueError as error:return str(error)
        except (RuntimeError,OSError,TimeoutError):return "房间没有取得确认回执，可以用 room_status 或 room_recall 核对。"

    @llm_tool(name="room_status")
    async def room_status(self,event:AstrMessageEvent)->str:
        """查看脚下坐标、面向、直行余量、已知地标、可能在视野内的目标、在途编号和暂停的目的地。地图推算没有辨认画面。查看角色是否睡着或准备入睡、精力与疲劳、饥饿、口渴、如厕需求、身体不适对移动的影响、手头未完成的动作、灯光、客厅迷你圣诞树与书桌鲸鱼雪花水晶球（八音盒）状态、菜园待选编号、暂缓原因和实际进度、在家里的真实位置、当前穿着与衣柜里的衣服、家具和 use 的可用目标、床头水、水壶、杯中热茶或热可可归属与温度、手里的零食、厨房零食柜库存、菜园金币、海风甜品店和暖潮熟食店的菜单、价格、甜品盒与餐盒以及最近事件编号。出发后查抵达与结果。"""
        return await self._qq_tool(event,"room_status",{})

    @llm_tool(name="room_act")
    async def room_act(self,event:AstrMessageEvent,action:str,target:str="")->str:
        """在自己的家实际做动作，由你决定。用 room_status 感知身体，什么时候照顾自己由你决定。菜园有待选安排也会显示具体暂缓原因。请求被暂缓时没有新增任务。toilet 去洗手间，使用结束才缓解。go 只移动。use 使用 room_status 家具用法中的位置，吃饭、喝水、洗漱或小睡都由你选择。开始使用和做完分开核对。sleep 出发后可查 room_status，准备入睡表示仍在途中，无需重复下令。可以用 wake 改变主意或醒来，也可继续休息。window 在阳台躺椅看鱼，去负一楼全景窗用 use 和 observatory/window；make_tea/make_cocoa 去厨房烧水泡热茶或冲热可可并捧着喝完；tea_window/cocoa_window 泡茶或冲热可可端到窗边喝，关页也会继续；boil 烧水，brew 泡茶，brew_cocoa 冲热可可，sip 捧着喝手里的茶或热可可，serve_owner 把手里的热饮递给主人。snack_eat（或 take_snack）去厨房零食柜拿一份零食拿在手上吃（热饮和零食各占一只手，零食柜吃空需等主人补货）。buy_dessert 去海风甜品店买甜点、面包或冷点。buy_meal 去暖潮熟食店点熟食，沿支路到柜台点菜，窗边上菜时扣菜园金币，吃完才缓解饥饿。eat_dessert、eat_meal 分别取甜品盒、餐盒的存货吃，手上暂停的用 eat_snack 继续。change_outfit 去卧室衣柜换衣服（可在蓝白女仆裙、小黄花卫衣套、冬装「雪落鲸背（冬夜暖光）」、宋制汉服「春和景明-百褶藏鲸」、圣诞装「糖霜小鲸」和针织毛衣「雪绒鲸」之间自由切换）。tree_light 走到客厅迷你圣诞树旁切换灯光（星光闪烁/暖光常亮/关灯）；snow_globe 走到书桌鲸鱼雪花水晶球（八音盒）旁上发条放歌、摇雪花、换曲目或停下。go 走到家具，clip 播角色动作，garden_care 选新照料，garden_resume 继续一个待选编号，garden_drop 放弃一个待选编号。可以留着不动，whale_lamp 切换鲸鱼灯，lamp_on/lamp_off 控制房间灯，sleep/wake 休息或起床，stop 停下。根据回执区分开始和做完。

        Args:
            action(string): 动作英文名，例如 wander、turn、use、toilet、wake、sleep、stop、lamp_on、lamp_off、window、make_cocoa、cocoa_window、tea_window、sip、snack_eat、buy_dessert、eat_dessert、buy_meal、eat_meal、eat_snack、change_outfit、tree_light、snow_globe。
            target(string): wander 自由走动，按视线填 forward 1.5、left 2、right 1、back 0.5（米），或坐标 6.6,-8.6（东x南z）、near 书架、around 茶几 left/right/behind（三选一）。途中能改道，stop 可带路线编号，只停该次。想继续上次未走完的路用 wander 填 resume，只走路。turn 可填 at 花丛 朝向地标，或原地或路上转头，填 right 45、left 60、up 20、down 15、back、front 或 to 90 -10（北0°东90°，仰角向上为正）。想看清再选 room_look。use 填家具用法里的 room/spot，如 living/water 接水、kitchen/dining 吃饭、living/sofa 小睡、bathroom/shower 洗澡、bakery/window 甜品店窗边歇脚、deli/window 熟食店窗边看海、deli/showcase 看暖柜。garden_resume 和 garden_drop 只填 room_status 中待选安排的完整编号，不猜。go 填 room/spot（如 living/sofa、kitchen/snack、her_room/wardrobe、bakery/counter、deli/counter）；snack_eat 或 take_snack 填 fish（小鱼干）、chips（薯片）、chocolate（巧克力）、rabbit（大白兔奶糖）、seaweed（海苔，脆脆的）、pudding（布丁，凉的）或 strawberry_crepe（草莓千层）；buy_dessert 或 eat_dessert 填 strawberry_cake 草莓味蛋糕、egg_tart 蛋挞、whale_cookie 鲸尾曲奇、salt_bagel 海盐贝果、croissant 蜂蜜可颂、matcha_mochi 抹茶大福、blueberry_donut 蓝莓甜甜圈、mango_ice 芒果冰淇淋、peach_yogurt 蜜桃酸奶杯。buy_meal 或 eat_meal 填 dumplings 饺子、chongqing_noodles 重庆小面（牛肉）、duck_rice 脆皮烧鸭饭、char_siu 蜜汁叉烧、scallion_chicken 葱油鸡腿、braised_tofu 五香卤豆干、shrimp_rice 鲜虾饭团、cheese_sandwich 芝士三明治（看 room_status 的价格、余额和存货）；change_outfit 填 fluff_whale（雪绒鲸）、xmas_cloak（糖霜小鲸）、song_whale（春和景明-百褶藏鲸）、snow_whale（雪落鲸背（冬夜暖光））、claude_hoodie（小黄花卫衣套）或 default（蓝白女仆裙）；tree_light 填 twinkle（星光闪烁）、steady（暖光常亮）、off（关灯）或留空轮换切换；snow_globe 留空或填 play（上发条放八音盒并摇雪花）、shake（轻摇雪花）、stop（停下），或直接填曲目 silent_night（平安夜）、merry_christmas（圣诞快乐）、jingle_bells（铃儿响叮当）；clip 填 dance、stretch、game 等；其他动作留空。
        """
        return await self._qq_tool(event,"room_act",dict(action=action,target=target))

    @llm_tool(name="room_look")
    async def room_look(self,event:AstrMessageEvent,view:str="eyes",question:str="")->str:
        """想看自己的家时，取此刻屋内的真实画面，用眼睛核对看见的内容。窗边用 eyes 看鱼，全屋用 overview。仅取房间画面，视线遮挡时说明看不清。

        Args:
            view(string): eyes 自己现在面对的方向，overview 全屋俯看。
            question(string): 可选，希望从画面确认的细节。
        """
        return await self._qq_tool(event,"room_look",dict(view=view,question=question))

    @llm_tool(name="room_recall")
    async def room_recall(self,event:AstrMessageEvent,keyword:str="",day:str="",before:int=0)->str:
        """查已经发生的房间动作、交谈和结果，区分主人与自己。返回事件编号，支持跨天续查。

        Args:
            keyword(string): 例如 递给、热茶、窗边，可留空。
            day(string): 可选日期 YYYY-MM-DD。
            before(number): 可选，接着查询小于此编号的较早事件。
        """
        return await self._qq_tool(event,"room_recall",dict(keyword=keyword,day=day,before=before))

    @llm_tool(name="room_remember")
    async def room_remember(self,event:AstrMessageEvent,event_id:int)->str:
        """你可以选本回合一件值得长期记住的房间经历，以自己的来源保存，直接引用已经核对的事实。也可以一条都不记。

        Args:
            event_id(number): room_recall 或 room_status 返回的已完成事件编号。
        """
        return await self._qq_tool(event,"room_remember",dict(event_id=event_id))

    async def run_room_activity(self,activity,action,target="",wait="finish"):
        return await own_item(self,activity,action,target,wait)

    def _load_reported_empty(self):
        if not self.store:return set()
        row=self.store.db.execute("SELECT v FROM config WHERE k='snack-reported'").fetchone()
        if not row:return set()
        try:
            raw=row[0].decode("utf-8") if isinstance(row[0],(bytes,bytearray)) else str(row[0])
            return set(json.loads(raw))
        except Exception:
            return set()

    def _save_reported_empty(self,items):
        if not self.store:return
        payload=json.dumps(sorted(items),ensure_ascii=False).encode("utf-8")
        with self.store.db:
            self.store.db.execute("INSERT OR REPLACE INTO config(k,v) VALUES('snack-reported',?)",(payload,))

    def autonomous_snapshot(self):
        if not self.house or not self.house.last:return {"睡眠":"未知","状态":"房间暂时没有返回状态"}
        try:
            if time.monotonic()-self.house.refreshed > 10:
                return {"睡眠":"未知","状态":"状态超过10秒未更新，可用 status 查询"}
            return self._current_snapshot()
        except (AttributeError,KeyError,TypeError,ValueError,RuntimeError,OSError):
            return {"睡眠":"未知","状态":"无法确认当前房间状态，可稍后查询"}

    def _current_snapshot(self):
        home=self.house.last.get("home") or {}
        her,life,words=home.get("her") or {},home.get("life") or {},(home.get("body") or {}).get("words") or {}
        pantry=life.get("pantry") or {}
        names={"fish":"小鱼干","chips":"薯片","chocolate":"巧克力","rabbit":"大白兔奶糖","seaweed":"海苔（脆脆的）","pudding":"布丁（凉的）","strawberry_crepe":"草莓千层"}
        stock={names[k]:int(pantry[k]) for k in names if k in pantry}
        empty=[name for name,cnt in stock.items() if cnt<=0]
        reported=self._load_reported_empty()
        cleaned={name for name in reported if name in empty}
        if cleaned!=reported:
            self._save_reported_empty(cleaned)
        cup_desc=(life["cup"]+"捧着"+(life.get("drinkLabel") or (life.get("temperature","")+"茶"))) if life.get("cup") else "空杯"
        feel="、".join(words[k] for k in ("hunger","thirst","bladder","energy","pain") if words.get(k))
        shop=life.get("shop") or {}
        shop_items=shop.get("items") or []
        shop_menu=[f"{it['id']}({it['label']},{it['price']}金币)" for it in shop_items if isinstance(it,dict) and it.get("id")]
        dessert_bag={it["label"]:int(it.get("owned",0)) for it in shop_items if isinstance(it,dict) and int(it.get("owned",0))>0}
        out={"所在":f"{her.get('roomName','')} · {her.get('spotLabel','')}".strip(" ·"),
             "当前穿着":life.get("outfitLabel") or "蓝白女仆裙",
             "衣柜":["default(蓝白女仆裙)","claude_hoodie(小黄花卫衣套)","snow_whale(雪落鲸背（冬夜暖光）)","song_whale(春和景明-百褶藏鲸)","xmas_cloak(糖霜小鲸)","fluff_whale(雪绒鲸)"],
             "感受":feel,"杯子":cup_desc,"手里零食":life.get("snackDesc") or life.get("snackLabel") or "无","零食柜余量":stock,
             "菜园金币":int(shop.get("coins",0)),"海风甜品店":shop_menu,**self.house.meal_overview(life)}
        if dessert_bag:out["甜品盒"]=dessert_bag
        out.update(self.house.current_life(home))
        out.update(self.house.wayfinding(home))
        if out["睡眠"] in ("准备睡觉","已睡着"):
            out["可选"]="继续休息、先用 wake 自己起床或放下原计划。"
        unreported=[name for name in empty if name not in cleaned]
        already=[name for name in empty if name in cleaned]
        if unreported:out["刚吃空还没跟爹说的零食"]=unreported
        if already:out["已跟爹说过待补货的零食"]=already
        return out

    def note_empty_reported(self,text:str):
        if not self.house or not self.house.last or not isinstance(text,str):return
        pantry=((self.house.last.get("home") or {}).get("life") or {}).get("pantry") or {}
        names={"fish":"小鱼干","chips":"薯片","chocolate":"巧克力","rabbit":"大白兔奶糖","seaweed":"海苔（脆脆的）","pudding":"布丁（凉的）","strawberry_crepe":"草莓千层"}
        aliases={"fish":("小鱼干","鱼干"),"chips":("薯片",),"chocolate":("巧克力",),"rabbit":("大白兔","奶糖"),"seaweed":("海苔","紫菜"),"pudding":("布丁",),"strawberry_crepe":("草莓千层","千层","千层蛋糕")}
        empty={names[k]:aliases[k] for k in names if k in pantry and int(pantry[k])<=0}
        if not empty:return
        matched={name for name,words in empty.items() if any(w in text for w in words)}
        if not matched and "零食" in text and any(w in text for w in ("没了","吃完","空了","补")):
            matched=set(empty)
        if matched:
            reported=self._load_reported_empty()|matched
            self._save_reported_empty(reported)
