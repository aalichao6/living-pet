"""Render a frozen copy of room geometry. The ephemeral origin serves no chat or cast."""
import asyncio
import base64
import copy
import hmac
import json
import os
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

import aiohttp
from aiohttp import web
from .life import RELEASE

def _detect_edge() -> Path:
    candidates = [
        os.environ.get("LIVING_PET_EDGE_BIN", ""),
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
        shutil.which("msedge") or "",
        shutil.which("microsoft-edge") or "",
        shutil.which("chromium") or "",
        shutil.which("google-chrome") or "",
    ]
    for item in candidates:
        if item and Path(item).is_file():
            return Path(item)
    return Path("msedge")


EDGE = _detect_edge()
async def describe_frame(provider,frame,question,persona):
    prompt="这是你家里此刻的一张画面。只从画面描述确实看见的东西，遮挡或看不清的直接说明。"
    result=await asyncio.wait_for(provider.text_chat(prompt=prompt+"\n"+question[:240],
        system_prompt=persona,contexts=[],image_urls=["base64://"+base64.b64encode(frame).decode()],
        func_tool=None,request_max_retries=1),35)
    answer=(result.completion_text or "").strip()[:900]
    if not answer:raise ValueError("视觉接口没有给出可用描述。")
    return answer

def visual_state(home):
    safe={k:copy.deepcopy(home[k]) for k in ("ok","now","clock","hour","daypart","night","layout","her","env","life","body") if k in home}
    safe.update(room={"notes":[]},events=[],unlocked=True)
    safe["life"]["external"]=""
    if "recent" in safe["her"]:safe["her"].pop("recent")
    return safe

async def render(home,garden,view,*,public=None,normal=False,prepare=None,width=1056,height=688):
    if view not in ("eyes","overview"):raise ValueError("视角可选 eyes 或 overview。")
    site_dir=(public or RELEASE/"public").resolve()
    temp=(RELEASE/"tmp").resolve()
    profile=Path(tempfile.mkdtemp(prefix="room-view-",dir=temp)).resolve()
    if profile.parent!=temp:raise RuntimeError("取景目录超出临时区")
    token=secrets.token_urlsafe(24)
    @web.middleware
    async def readonly(request,handler):
        if request.method not in ("GET","HEAD") or not hmac.compare_digest(request.headers.get("X-Room-View",""),token):
            raise web.HTTPForbidden()
        reply=await handler(request)
        if request.path.endswith((".js",".mjs")) and isinstance(reply,web.FileResponse):
            reply.content_type="text/javascript"
        reply.headers["X-Content-Type-Options"]="nosniff"
        reply.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; worker-src 'self' blob:; connect-src 'self'; form-action 'none'"
        return reply
    app=web.Application(middlewares=[readonly])
    safe=visual_state(home)
    async def state(_):return web.json_response(safe)
    async def plots(_):return web.json_response({"ok":True,"garden":garden})
    async def index(_):return web.FileResponse(site_dir/"index.html")
    for prefix in ("/api","/room/api"):
        app.router.add_get(prefix+"/home/state",state)
        app.router.add_get(prefix+"/garden/state",plots)
    app.router.add_get("/room/",index)
    app.router.add_static("/room/",site_dir,show_index=False)
    runner=web.AppRunner(app,access_log=None)
    process=None
    try:
        await runner.setup();site=web.TCPSite(runner,"127.0.0.1",0);await site.start()
        port=runner.addresses[0][1]
        env={**os.environ,"TEMP":str(temp),"TMP":str(temp),"TMPDIR":str(temp)}
        process=await asyncio.create_subprocess_exec(str(EDGE),"--headless=new","--no-first-run","--disable-sync",
            "--disable-background-networking","--disable-component-update","--disable-breakpad","--disable-crash-reporter",
            "--use-angle=swiftshader","--enable-unsafe-swiftshader","--remote-debugging-address=127.0.0.1","--remote-debugging-port=0",
            "--user-data-dir="+str(profile),"--disk-cache-dir="+str(profile/"cache"),"--crash-dumps-dir="+str(profile/"crashes"),
            "about:blank",env=env,creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        async with asyncio.timeout(45),aiohttp.ClientSession(trust_env=False) as client:
            pf=profile/"DevToolsActivePort"
            while not pf.exists():
                if process.returncode is not None:raise RuntimeError("房间取景浏览器未启动")
                await asyncio.sleep(.12)
            address="http://127.0.0.1:"+pf.read_text().splitlines()[0]
            async with client.get(address+"/json/list") as response:targets=await response.json()
            target=next(t for t in targets if t["type"]=="page")
            async with client.ws_connect(target["webSocketDebuggerUrl"],max_msg_size=8*1024*1024) as ws:
                seq=0
                async def call(method,params=None):
                    nonlocal seq
                    seq+=1
                    await ws.send_json({"id":seq,"method":method,"params":params or {}})
                    while True:
                        row=await ws.receive_json()
                        if row.get("id")==seq:
                            if "error" in row:raise RuntimeError("房间取景命令失败")
                            return row["result"]
                async def js(expr):
                    r=await call("Runtime.evaluate",{"expression":expr,"returnByValue":True,"awaitPromise":True})
                    if "exceptionDetails" in r:raise RuntimeError("房间取景页面运行失败")
                    return r["result"].get("value")
                await call("Network.enable")
                await call("Network.setExtraHTTPHeaders",{"headers":{"X-Room-View":token}})
                await call("Page.enable")
                await call("Emulation.setDeviceMetricsOverride",{"width":width,"height":height,"deviceScaleFactor":1,"mobile":False})
                params="" if normal else "?shot=1&q=balanced&shotView="+view+"&shotLook=forward"
                await call("Page.navigate",{"url":f"http://127.0.0.1:{port}/room/"+params})
                condition="document.getElementById('loading')?.classList.contains('hide')" if normal else "document.title==='HOME_READY'"
                while not await js(condition):
                    if await js("Boolean(window.__homeErrors?.length)"):raise RuntimeError("房间场景无法渲染")
                    await asyncio.sleep(.2)
                if prepare:await prepare(js)
                await asyncio.sleep(.8)
                shot=await call("Page.captureScreenshot",{"format":"jpeg","quality":90,"captureBeyondViewport":False})
                frame=base64.b64decode(shot["data"],validate=True)
                if len(frame)<7000:raise ValueError("房间画面尚未准备好。")
                try:await call("Browser.close")
                except (aiohttp.ClientError,ValueError,TypeError):pass
                return frame
    finally:
        if process and process.returncode is None:
            try:await asyncio.wait_for(process.wait(),2)
            except TimeoutError:
                if process.returncode is None:process.terminate()
                await process.wait()
        await runner.cleanup()
        if profile.parent==temp and profile.name.startswith("room-view-"):
            for attempt in range(5):
                try:await asyncio.to_thread(shutil.rmtree,profile);break
                except OSError:await asyncio.sleep(.18*(attempt+1))
