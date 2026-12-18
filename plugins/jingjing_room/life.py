"""One transactional room shared by the browser, QQ and autonomous activity."""
from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import hashlib
import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

from .state import decrypt, seal

RELEASE = PATHS.room_root
NODE = Path(BINS.node)
ROOM_TOOLS = frozenset({"room_act","room_status","room_recall","room_look","room_remember"})
def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf8")

class Journal:
    def __init__(self, store):
        self.db, self.cipher = store.db, store.cipher
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS home_events(
                id INTEGER PRIMARY KEY, at INTEGER NOT NULL, payload BLOB NOT NULL);
            CREATE INDEX IF NOT EXISTS home_events_at ON home_events(at);
            CREATE TABLE IF NOT EXISTS home_receipts(
                rid TEXT PRIMARY KEY, signature TEXT NOT NULL, result BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS home_memories(
                event_id INTEGER PRIMARY KEY, status TEXT NOT NULL);
        """)
    def box(self, obj):
        return seal(self.cipher, encoded(obj))
    def open(self, blob):
        return json.loads(decrypt(self.cipher, blob))
    def state(self):
        row=self.db.execute("SELECT v FROM config WHERE k='home-v3'").fetchone()
        return self.open(row[0]) if row else None
    def append(self, at, actor, text, kind, source):
        return self.db.execute("INSERT INTO home_events(at,payload) VALUES(?,?)",
            (at,self.box(dict(actor=actor,text=text,kind=kind,source=source)))).lastrowid
    def format_row(self, row):
        ident, at, blob=row
        return dict(id=ident,time=datetime.fromtimestamp(at/1000).strftime("%Y-%m-%d %H:%M:%S"),**self.open(blob))
    def row(self, ident):
        row=self.db.execute("SELECT id,at,payload FROM home_events WHERE id=?", (ident,)).fetchone()
        return self.format_row(row) if row else None
    def search(self, keyword="", day="", limit=8, before=0, *, include_chat=True):
        sql,params="SELECT id,at,payload FROM home_events WHERE 1=1",[]
        if day:
            begin=datetime.strptime(day,"%Y-%m-%d")
            sql+=" AND at>=? AND at<?"
            params.extend((int(begin.timestamp()*1000),int((begin+timedelta(days=1)).timestamp()*1000)))
        if before: sql+=" AND id<?";params.append(before)
        if not keyword and include_chat: sql+=" ORDER BY id DESC LIMIT ?";params.append(limit)
        else: sql+=" ORDER BY id DESC"
        found=[]
        for row in self.db.execute(sql,params):
            entry=self.format_row(row)
            if not include_chat and entry["kind"]=="私聊":continue
            if keyword.casefold() in " ".join(entry[k] for k in ("actor","text","kind","source")).casefold():
                found.append(entry)
                if len(found)>=limit:break
        return found

class House:
    def __init__(self, store):
        self.store=store
        self.log=Journal(store)
        disk=self.log.state() or {}
        self.raw=disk.get("state")
        self.revision=disk.get("revision",0)
        self.checkpoint=0
        self.process=None
        self.lock=asyncio.Lock()
        self.last=None
        self.preview=None
        self.refreshed=0
        self.finished={}  # 仅本进程的近期动作回执，避免把任务消失当作完成。
    async def _close_worker(self):
        p,self.process=self.process,None
        if p:
            if p.stdin:p.stdin.close()
            try:await asyncio.wait_for(p.wait(),2)
            except TimeoutError:
                if p.returncode is None:p.kill()
                await p.wait()
    async def close(self):
        async with self.lock:
            await self._close_worker()
    async def _compute(self, q):
        if self.process is None or self.process.returncode is not None:
            temp=str(RELEASE/"tmp")
            self.process=await asyncio.create_subprocess_exec(str(NODE),str(RELEASE/"engine/house.mjs"),
                cwd=RELEASE,env={**os.environ,"TEMP":temp,"TMP":temp,"TMPDIR":temp,"NODE_DISABLE_COMPILE_CACHE":"1",
                                 "LIVING_PET_BOT_NAME":IDS.bot_name,"LIVING_PET_OWNER_NAME":IDS.owner_name},
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,limit=1048576,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        p=self.process
        try:
            p.stdin.write(encoded(q)+b"\n")
            await p.stdin.drain()
            line=await asyncio.wait_for(p.stdout.readline(),7)
            if not line:raise RuntimeError("房间动作引擎离线。")
            result=json.loads(line)
            if "fault" in result:raise RuntimeError("房间状态没有推进。")
            return result
        except BaseException:
            await self._close_worker()
            raise
    async def step(self, op="state", args=None, *, actor=IDS.bot_name, source="房间", rid=None,
                   expected=None, external=None, now=None, live=None, scope=None):
        async with self.lock:
            if live:live()
            moment=int(time.time()*1000) if now is None else now
            args=args or {}
            signature=hashlib.sha256(encoded([source,actor,op,sorted(args.items())])).hexdigest()
            if rid:
                hit=self.store.db.execute("SELECT signature,result FROM home_receipts WHERE rid=?",(rid,)).fetchone()
                if hit:
                    if hit[0]!=signature:raise ValueError("同一操作编号不能提交不同动作。")
                    return self.log.open(hit[1])
            if expected is not None and expected!=self.revision:
                raise ValueError("房间状态已更新，请看一下当前状态再操作。")
            q=dict(op=op,args=args,actor=actor,source=source,state=self.raw,external=external,now=moment,scope=scope,
                   botName=IDS.bot_name,ownerName=IDS.owner_name)
            if self.raw is None:q["legacy"]=self.store.room()
            r=await self._compute(q)
            if live:live()
            revision=self.revision+int(bool(r["events"]) or (op!="state" and "error" not in r["result"]))
            home=r["home"];home["revision"]=revision
            care=r["garden"].get("care") or {}
            task=care.get("task") or {}
            choices=[]
            for entry in home["life"].pop("gardenOptions",[]):
                when=entry.get("createdAt",0)
                try: stamp=datetime.fromtimestamp(when/1000).strftime("%Y-%m-%d %H:%M:%S") if when else "时间未知"
                except (ValueError,OSError,OverflowError):stamp="时间未知"
                choices.append({"编号":entry["id"],"内容":entry["action"],"安排时间":stamp,
                                "事项核对":entry.get("why") or "事项仍适用，能否出发另看身体和手头安排"})
            home["life"]["gardenStatus"]={"自主照料暂缓原因":home["life"].get("gardenWait") or "",
                "进行中":bool(task),"进行中编号":task.get("id"),"阶段":task.get("phase"),"待选安排":choices,
                "事项":(task.get("action") or {}).get("type") if isinstance(task.get("action"),dict) else None,
                "排队":len(care.get("queue") or []),"待选说明":"未出发，可选一件、暂时放下或按编号放弃" if care.get("queue") else "没有待选旧安排","自主照料":care.get("autoEnabled")}
            res=dict(home=home,garden=r["garden"],**r["result"])
            res["ok"]="error" not in res
            if r["events"] or rid or self.raw is None or moment-self.checkpoint>=45000 or revision!=self.revision:
                with self.store.db:
                    for e in r["events"]:
                        self.log.append(**e,source=source if op!="state" else "房间进度")
                    self.store.db.execute("INSERT OR REPLACE INTO config(k,v) VALUES('home-v3',?)",
                        (self.log.box(dict(state=r["state"],revision=revision)),))
                    if rid:self.store.db.execute("INSERT INTO home_receipts VALUES(?,?,?)",
                        (rid,signature,self.log.box({k:v for k,v in res.items() if k not in ("home","garden")} | {"revision":revision})))
                self.checkpoint=moment
            self.raw,self.revision,self.last=r["state"],revision,res
            self.refreshed=time.monotonic()
            for scope,stage,reason in r.get("finished",()):
                self.finished[scope]=(stage,reason)
                if len(self.finished)>32:self.finished.pop(next(iter(self.finished)))
            return res
    async def sample(self):
        async with self.lock:
            if self.preview is None:
                r=await self._compute({"op":"state","now":int(time.time()*1000),"botName":IDS.bot_name,"ownerName":IDS.owner_name})
                self.preview={"home":dict(r["home"],unlocked=False),"garden":r["garden"]}
            return self.preview
    @staticmethod
    def current_life(home):
        h,l,b=home["her"],home["life"],home["body"]
        words=b.get("words") or {}
        sleep=("已睡着" if h.get("asleep") is True else "准备睡觉" if h.get("sleepPending") is True
               else "清醒" if h.get("asleep") is False and h.get("sleepPending") is False else "未知")
        def measure(key):
            value=b.get(key)
            if not isinstance(value,(float,int)) or not 0<=value<=1:return "未知"
            return f"{value:.0%} {words.get(key,'')}".strip()
        garden=l.get("gardenStatus") or {}
        task=l.get("work") or (l.get("clip") or {}).get("label")
        using=l.get("workPhase")=="using"
        holding=[]
        if (l.get("cupOwner")=="pet" if l.get("cupOwner") else (bool(l.get("cup")) and l.get("cup") not in (IDS.owner_name,"主人"))):holding.append(l.get("drinkLabel") or "杯子")
        if l.get("snack"):holding.append(l.get("snackDesc") or l.get("snackLabel") or "零食")
        moving=bool(h.get("walking"))
        pending=bool(task or moving or h.get("sleepPending") or garden.get("进行中")
                     or l.get("drinking") or l.get("eating") or l.get("kettle")=="boiling")
        lamp=(home.get("env") or {}).get("lamp")
        return {"睡眠":sleep,"精力":measure("energy"),"身体不适":measure("pain"),
                "活动影响":{True:"目前不能走动",False:"身体没有限制走动"}.get(h.get("immobile"),"未知"),
                "饥饿":measure("hunger"),"口渴":measure("thirst"),"如厕需求":measure("bladder"),"所在":room_label(h),
                "当前动作":h.get("activity") or "未知","尚未结束":pending,"手头安排":task or "无",
                "动作阶段":{"arriving":"在路上","using":"正在使用"}.get(l.get("workPhase"),l.get("workPhase") or "无"),
                "当前阶段剩余秒":round(l.get("workLeftMs",0)/1000,1),
                "手里":holding or ["空手"],"在喝":l.get("drinking") or (using and h.get("kind")=="drink"),"在吃":l.get("eating") or (using and h.get("kind")=="eat"),
                "床头水":{True:"有半杯",False:"已喝完"}.get(h.get("bedsideWater"),"未知"),
                "水壶":{"empty":"空","boiling":"正在加热","boiled":"水已烧开"}.get(l.get("kettle"),"未知"),
                "烧水剩余秒":l.get("remaining"),"杯中饮品":l.get("drinkLabel") or "无",
                "饮品温度":l.get("temperature") or "未知","房间灯":{True:"开",False:"关"}.get(lamp,"未知"),
                "鲸鱼灯":{True:"开",False:"关"}.get(l.get("whaleLamp"),"未知"),
                "菜园":garden,"其他活动":l.get("external") or "无","还在走":moving,
                "预计抵达秒":round(h.get("etaMs",0)/1000,1) if moving else 0}

    def overview(self,home):
        h,l=home["her"],home["life"]
        cup_desc=(l["cup"]+"捧着"+(l.get("drinkLabel") or (l["temperature"]+"茶"))) if l["cup"] else "空杯"
        pantry=l.get("pantry") or {}
        names={"fish":"小鱼干","chips":"薯片","chocolate":"巧克力","rabbit":"大白兔奶糖","seaweed":"海苔（脆脆的）","pudding":"布丁（凉的）"}
        stock={names.get(k,k):v for k,v in pantry.items()} if pantry else {}
        return {"位置":h["pos"],"所在":room_label(h),"姿势":h["pose"],"当前动作":h["activity"],
                "还在走":h["walking"],"预计抵达秒":round(h["etaMs"]/1000,1),"手头安排":l["work"],
                "当前穿着":l.get("outfitLabel") or "蓝白女仆裙",
                "衣柜衣服":[f"{o['id']}({o['label']})" for o in (l.get("outfits") or [])] or ["default(蓝白女仆裙)","claude_hoodie(小黄花卫衣套)","snow_whale(雪落鲸背（冬夜暖光）)","song_whale(春和景明-百褶藏鲸)"],
                "水壶":{"empty":"空","boiling":"正在加热","boiled":"水已烧开"}[l["kettle"]],
                "还有几秒烧开":l["remaining"],"杯子状态":cup_desc,"茶杯在谁手里":l["cup"] or "空杯",
                "杯中饮品":{"cocoa":"热可可","tea":"茶"}.get(l.get("drink"),"无"),"茶温":l["temperature"],
                "手里零食":l.get("snackDesc") or l.get("snackLabel") or "无","零食柜库存":stock,
                "鲸鱼灯":"开" if l["whaleLamp"] else "关","真实活动":l["external"],
                **self.current_life(home),
                "家具用法（use 的 target）":l.get("uses",{}),
                "家具":{room:"/".join(spots) for room,spots in home["layout"]["spots"].items()}}
def room_label(h):
    return ("前往" if h["walking"] else "")+h["roomName"]+" · "+h["spotLabel"]
