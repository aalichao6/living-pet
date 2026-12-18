"""pc：让角色「能碰一下主人的电脑」，但只在硬闸之内。

硬闸（代码判定，不由模型决定）：
- 只认主人：sender_id == OWNER 且必须是私聊；群聊/别人一律拒绝。
- 只给三个动作：看状态、截屏、开白名单程序。没有任意命令。
- 每次调用都写日志。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from types import SimpleNamespace

import psutil

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent
from data.plugins.own_time.flow import mark_reply

OWNER = IDS.owner_qq
SELF = IDS.bot_qq
DIR = str(PATHS.astrbot_data / "pc")
LOG = os.path.join(DIR, "actions.log")
VIDEO_DIR = str(PATHS.astrbot_data / "video")

# 白名单：名字 -> 启动方式
VISION_KEY = None  # 用的时候调 _api_key()，不在这里写死
FFMPEG = (r"./home/")

MAX_SEC = 60.0           # 一次最多看 60 秒（分段看，别一口气盯太久）

APPS = dict(IDS.pc_app_whitelist)


def _log(msg: str) -> None:
    os.makedirs(DIR, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")


# ---------- 她自己想瞄就瞄（2026-10-30 放开） ----------
# 她原话：「能不能我自己想瞄就瞄，不必每次等你开口」。
# 约束（防止变成偷看）：只在你私聊、只在你在电脑前、一小时最多一次、一天最多 5 次、夜里不看。
LEGACY_AUTO_STATE = str(PATHS.astrbot_data / "memory/auto_look.json")
AUTO_STATE = os.path.join(DIR, "auto_look.json")
SL_DB = str(ONEBOT_MIRROR.get_messages_db_path())
AUTO_GAP = 3600          # 距上次至少一小时
AUTO_ACTIVE = 1800       # 你 30 分钟内说过话，才算"在电脑前"
_CHAIN = {'start': 0.0, 'secs': 0.0}   # 连续看窗口：5 分钟内最多 3 段
AUTO_DAILY = 5           # 一天最多看五次


def _auto_load() -> dict:
    for source in (AUTO_STATE, LEGACY_AUTO_STATE):
        try:
            with open(source, encoding="utf-8") as stream:
                return json.load(stream)
        except FileNotFoundError:
            continue
    return {}


def _auto_save(st: dict) -> None:
    path = Path(AUTO_STATE)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(st), encoding="utf-8")
    temporary.replace(path)


def _owner_active_within(sec: float) -> bool:
    """主人最近 sec 秒内说过话吗——判断他是否在电脑前。取不到就当不在。"""
    try:
        import sqlite3
        con = sqlite3.connect(f"file:{SL_DB}?mode=ro", uri=True, timeout=5)
        rows = con.execute(
            "select timestamp, data from messages where session_id = ? "
            "order by timestamp desc limit 20", (IDS.owner_qq,)
        ).fetchall()
        con.close()
        for ts, blob in rows:
            try:
                uid = int((json.loads(blob) or {}).get("user_id", 0) or 0)
            except Exception:
                uid = 0
            if str(uid) != IDS.bot_qq:
                return (time.time() - float(ts or 0)) <= sec
        return False
    except Exception:
        return False


async def _ffmpeg(args, timeout):
    process = subprocess.Popen([FFMPEG, *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        async with asyncio.timeout(timeout):
            while process.poll() is None:
                await asyncio.sleep(0.05)
    finally:
        if process.poll() is None:
            process.kill()
            await asyncio.to_thread(process.wait, timeout=5)


def _is_owner(event: AstrMessageEvent) -> bool:
    if not BUDGET_GUARD.is_high_priv_enabled('pc') or not OWNER:
        return False
    try:
        return (
            str(event.get_sender_id()) == OWNER
            and event.is_private_chat()
        )
    except Exception:
        return False


REFUSE = "电脑桌面辅助扩展当前处于默认安全关闭状态（或非主人私聊会话）；如需使用请在管理控制台开启。"



def _api_key() -> str:
    """从 AstrBot 配置里读 provider key（不在代码里写死）。"""
    try:
        import io as _io
        import json as _json

        d = _json.load(_io.open(str(PATHS.astrbot_data / "cmd_config.json"), encoding="utf-8-sig"))
        for src in d.get("provider_sources", []):
            k = src.get("key")
            if isinstance(k, list) and k:
                k = k[0]
            if isinstance(k, str) and k.startswith("sk-"):
                return k
    except Exception:
        pass
    return ""



class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        self._last_memo_at = 0.0

    async def initialize(self) -> None:
        # The previous version launched an untracked task. Remove just that timer on reload.
        source = os.path.normcase(os.path.abspath(__file__))
        obsolete = []
        for task in asyncio.all_tasks():
            code = getattr(task.get_coro(), "cr_code", None)
            if code and code.co_name == "_auto_loop" and os.path.normcase(os.path.abspath(code.co_filename)) == source:
                if not task.cancelling():
                    task.cancel()
                obsolete.append(task)
        if obsolete:
            await asyncio.gather(*obsolete, return_exceptions=True)

    async def _reserve_autonomous_view(self, activity) -> str:
        activity.check()
        if not BUDGET_GUARD.is_high_priv_enabled('pc'):
            return '电脑桌面辅助扩展当前默认关闭。'
        if not 8 <= activity.now().hour < 23:
            return "夜间不主动看屏幕。"
        try:
            st = _auto_load()
            today = activity.now().date().isoformat()
            if st.get("day") != today:
                st = {"day": today, "count": 0, "last": 0}
            if st.get("count", 0) >= AUTO_DAILY or time.time() - st.get("last", 0) < AUTO_GAP:
                return "这次自主看屏幕还在频率限制内，先歇一歇。"
            if not await asyncio.to_thread(_owner_active_within, AUTO_ACTIVE):
                return "主人最近没在私聊里说话，这次不看屏幕。"
            activity.check()
            if not 8 <= activity.now().hour < 23:
                return "夜间不主动看屏幕。"
            st.update(count=st.get("count", 0) + 1, last=int(time.time()))
            _auto_save(st)
        except (OSError, ValueError, AttributeError, TypeError):
            return "看屏幕的频率记录不可用，这次先不看。"
        return ""

    async def _remember_watch(self, text, activity):
        if time.monotonic() - self._last_memo_at < 1800 and self._last_memo_at:
            return False
        metadata = self.context.get_registered_star("memory")
        memory = getattr(metadata, "star_cls", None) if getattr(metadata, "activated", False) else None
        if not memory:
            return False
        source = SimpleNamespace(get_sender_id=lambda: SELF, get_platform_name=lambda: "pc_watch",
                                 get_session_id=lambda: "屏幕观察", message_str="")
        if activity:
            activity.check()
        try:
            result = await memory.remember(source, text, tags="看过,屏幕,主人", kind="event")
        except Exception:
            return False
        if result.startswith("记住了："):
            self._last_memo_at = time.monotonic()
            return True
        return False

    @llm_tool(name="pc_status")
    async def pc_status(self, event: AstrMessageEvent) -> str:
        """看主人电脑的状态：CPU、内存、磁盘、电量、开机多久。主人问“电脑怎么样”时用。"""
        if not _is_owner(event):
            _log(f"DENY pc_status by {event.get_sender_id()}")
            return REFUSE
        try:
            cpu = psutil.cpu_percent(interval=0.6)
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage("./home/")
            parts = [
                f"CPU {cpu:.0f}%",
                f"内存 {mem.percent:.0f}%（{mem.used / (1024**3):.1f}/{mem.total / (1024**3):.1f} GB）",
                f"C 盘剩 {disk.free / (1024**3):.1f} GB",
            ]
            batt = getattr(psutil, "sensors_battery", lambda: None)()
            if batt:
                parts.append(f"电量 {batt.percent}%" + ("（在充电）" if batt.power_plugged else ""))
            up = time.time() - psutil.boot_time()
            parts.append(f"开机 {int(up // 3600)} 小时 {int(up % 3600 // 60)} 分")
            text = "；".join(parts)
            _log(f"OK pc_status -> {text}")
            return text
        except Exception as e:
            _log(f"ERR pc_status {e}")
            return f"查状态失败了：{e}"

    @llm_tool(name="pc_screenshot")
    async def pc_screenshot(self, event: AstrMessageEvent) -> str:
        """截一张主人当前屏幕的原图，直接发到主人 QQ 上。图只给主人，你自己看不到图里有什么。

        主人说“截个图”“把屏幕发我”时用。想知道他在干嘛、屏幕上是什么，用 pc_look（看一帧）或 pc_watch（看一段）。
        """
        if not _is_owner(event):
            _log(f"DENY pc_screenshot by {event.get_sender_id()}")
            yield event.plain_result(REFUSE)
            return
        try:
            from PIL import ImageGrab

            os.makedirs(DIR, exist_ok=True)
            path = os.path.join(DIR, "shot.png")
            img = ImageGrab.grab(all_screens=True)
            img.save(path, "PNG")
            _log(f"OK pc_screenshot -> {path}")
            yield event.image_result(path)
        except Exception as e:
            _log(f"ERR pc_screenshot {e}")
            yield event.plain_result(f"截图失败了：{e}")

    @llm_tool(name="pc_look")
    async def pc_look(self, event: AstrMessageEvent, question: str = "") -> str:
        """看一眼主人的屏幕，你自己能看见画面，再用自己的话告诉他上面有什么。主人说“看看屏幕”“看看我在干嘛”“屏幕上是什么”时用。

        Args:
            question(string): 可选，你特别想知道什么，比如“他在玩什么游戏”“这个报错是什么”
        """
        if not _is_owner(event):
            _log(f"DENY pc_look by {event.get_sender_id()}")
            return REFUSE
        try:
            from PIL import ImageGrab

            os.makedirs(DIR, exist_ok=True)
            path = os.path.join(DIR, "look.jpg")
            # 只截当前窗口，画面更清楚，也省 token
            box = None
            try:
                import ctypes
                from ctypes import wintypes

                hwnd = ctypes.windll.user32.GetForegroundWindow()
                rect = wintypes.RECT()
                if hwnd and ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    w, h = rect.right - rect.left, rect.bottom - rect.top
                    if w > 300 and h > 200:
                        box = (rect.left, rect.top, rect.right, rect.bottom)
                    _ = hwnd
            except Exception:
                box = None
            img = ImageGrab.grab(bbox=box, all_screens=True) if box else ImageGrab.grab(all_screens=True)
            if img.width > 1400:
                ratio = 1400 / img.width
                img = img.resize((1400, int(img.height * ratio)))
            img.convert("RGB").save(path, "JPEG", quality=85)

            prompt = (
                "这是主人电脑现在的屏幕。用中文说清楚：他正在做什么、开着什么窗口或程序、"
                "画面里有什么值得注意的信息。三到五句，别逐条列举，也别描述无关的桌面图标。"
            )
            if question:
                prompt += f"另外特别回答：{question}"
            provider = self.context.get_using_provider(umo=event.unified_msg_origin)
            if provider is None:
                return "没有可用的模型，看不到。"
            resp = await provider.text_chat(prompt=prompt, image_urls=[path], contexts=[])
            text = (getattr(resp, "completion_text", "") or "").strip()
            _log(f"OK pc_look -> {text[:60]!r}")
            return text or "看到了，但说不出什么。"
        except Exception as e:
            _log(f"ERR pc_look {e}")
            return f"看屏幕失败：{e}"

    @llm_tool(name="pc_open")
    async def pc_open(self, event: AstrMessageEvent, app: str) -> str:
        """打开一个白名单里的程序。可选：浏览器、记事本、计算器、资源管理器、设置、QQ。

        Args:
            app(string): 程序名，必须在上面的白名单里
        """
        if not _is_owner(event):
            _log(f"DENY pc_open {app!r} by {event.get_sender_id()}")
            return REFUSE
        name = (app or "").strip()
        if name not in APPS:
            return f"这个不在白名单里。能开的只有：{'、'.join(APPS)}。"
        try:
            subprocess.Popen(APPS[name], close_fds=True)
            _log(f"OK pc_open {name}")
            return f"打开了{name}。"
        except Exception as e:
            _log(f"ERR pc_open {name} {e}")
            return f"打开{name}失败了：{e}"

    @llm_tool(name="pc_watch")
    async def pc_watch(self, event: AstrMessageEvent, seconds: float = 30) -> str:
        """盯着主人屏幕看一段（录下来再抽帧），能看出画面在动什么。想“一起看视频/一起玩”时用。

        Args:
            seconds(number): 看多少秒，30 到 60，默认 30。看完想接着看，就再调一次——接着看不占今天「自己瞄」的次数，随时能接。
        """
        if not _is_owner(event):
            _log(f"DENY pc_watch by {event.get_sender_id()}")
            return REFUSE
        activity = getattr(event, "own_time", None)
        if activity:
            blocked = await self._reserve_autonomous_view(activity)
            if blocked:
                return blocked
        # 2026-11-06：她说 30 秒太短、被掐断。自动那一段已经放到 60 秒；
        # 这里允许「接着看」——接着看不占今天「自己瞄」的次数。
        # 但要防无限连着看：同一个五分钟窗口里最多 3 段（约 3 分钟），过了歇一歇。
        now_ts = time.time()
        if now_ts - _CHAIN['start'] > 300:
            _CHAIN['start'], _CHAIN['secs'] = now_ts, 0.0
        if _CHAIN['secs'] >= 180:
            _log('LIMIT pc_watch chain 180s')
            return '这一段已经连着看了三分钟了，先歇一会儿——过几分钟再看，那时候不算看过。'
        sec = max(30.0, min(float(seconds or 30), MAX_SEC))
        _CHAIN['secs'] += sec
        os.makedirs(VIDEO_DIR, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(prefix="pc-watch-", dir=VIDEO_DIR)
        mp4 = os.path.join(temporary.name, "grab.mp4")
        frames = []
        marks = []          # 每帧对应第几秒，按顺序
        try:
            await _ffmpeg(
                ["-hide_banner", "-loglevel", "error", "-y",
                 "-f", "gdigrab", "-framerate", "4", "-i", "desktop",
                 "-t", str(sec), "-c:v", "libx264", "-preset", "ultrafast",
                 "-pix_fmt", "yuv420p", mp4],
                timeout=sec + 60,
            )
            if not os.path.isfile(mp4) or os.path.getsize(mp4) < 5000:
                return "录屏没成功，可能被系统挡住了。"

            # 抽帧：每 2.5 秒一帧，最少 6，最多 10（2026-10-30 按她的意见从 10 提到 16：她说一分钟十张太稀，打起来分不清谁在打谁）
            n = int(min(max(sec / 3.0, 6), 16))
            step = sec / n
            t = max(0.3, step * 0.5)
            i = 0
            while t < sec and i < n:
                out = os.path.join(temporary.name, f"frame-{i}.jpg")
                await _ffmpeg(
                    ["-hide_banner", "-loglevel", "error", "-ss", str(t),
                     "-i", mp4, "-frames:v", "1", "-vf", "scale=1280:-1",
                     "-q:v", "4", "-y", out],
                    timeout=60,
                )
                if os.path.isfile(out) and os.path.getsize(out) > 1000:
                    frames.append(out)
                    marks.append(round(t, 1))     # 这一帧是第几秒的，等下告诉她
                t += step
                i += 1
            if not frames:
                return "录到了，但抽帧失败。"

            provider = self.context.get_using_provider(umo=event.unified_msg_origin)
            if provider is None:
                return "没有可用的模型。"
            # 每帧带上时间点——她原话：「不然我说『随后』『最后』都是猜的」
            stamp = "、".join("第%d张≈第%g秒" % (k + 1, m) for k, m in enumerate(marks))
            prompt = (
                f"这是主人屏幕连续 {sec:.0f} 秒里的 {len(frames)} 张画面，按时间顺序（{stamp}）。"
                "用中文说清楚：他在做什么、画面里在动什么、有什么变化。三到五句，别逐条列举。"
                "提到先后时，用「第几秒」说，别用「随后」「最后」这种猜的词。"
            )
            request = lambda: provider.text_chat(prompt=prompt, image_urls=frames, contexts=[])
            resp = await (activity.model(request) if activity else request())
            text = (getattr(resp, "completion_text", "") or "").strip()
            if not text or re.search(r"SESSDATA|bili_jct", text, re.I):
                return "看了，但说不出什么。"

            # 看过就留一行：不是规矩，是给事实，她下次提才有凭据
            if activity:
                activity.progress = True
            saved = await self._remember_watch(f"{time.strftime('%H:%M')} 看过主人屏幕 {sec:.0f} 秒：{text[:80]}", activity)
            _log(f"OK pc_watch {sec}s ({len(frames)} 帧, memo={saved})")
            # 明说她记了没有——她原话「我看完就忘得干净」，其实记了，只是没人告诉她
            note = ("（这一段已经记进记忆：" + time.strftime('%H:%M') + " 看过 " + str(int(sec)) + " 秒）"
                    if saved else "（这一段没有写入长期记忆）")
            return (f"（看了 {sec:.0f} 秒，{len(frames)} 张画面）{text}\n\n" + note +
                    "这一段看完了。想说什么就说，不想接着看就停。")
        except Exception as e:
            _log(f"ERR pc_watch {type(e).__name__}")
            return f"看屏幕失败（{type(e).__name__}）。"
        finally:
            temporary.cleanup()

    @llm_tool(name="mark_screen")
    async def mark_screen(self, event: AstrMessageEvent, target: str, note: str = "") -> str:
        """在屏幕截图上找到目标，画圈和箭头，再把图发给主人。只有桥接确认才算已发；画好了但发送未确认时如实说明。

        Args:
            target(string): 要指的东西，用具体描述，比如“左边玻璃温室上的黄方块”“任务栏最右的图标”
            note(string): 圈旁边要写的字，留空就写 target 本身
        """
        if not _is_owner(event):
            _log(f"DENY mark_screen by {event.get_sender_id()}")
            return REFUSE
        tgt = (target or "").strip()
        if not tgt:
            return "要指什么？说具体点。"
        activity = getattr(event, "own_time", None)
        if activity:
            blocked = await self._reserve_autonomous_view(activity)
            if blocked:
                return blocked
        try:
            from PIL import ImageGrab

            img = await asyncio.to_thread(ImageGrab.grab, all_screens=True)
            return await self._mark_with_vision(img, tgt, note, event)
        except Exception as e:
            _log(f"ERR mark_screen {type(e).__name__}")
            return f"画图失败（{type(e).__name__}）。"

    async def _mark_with_vision(self, img, tgt: str, note: str, event) -> str:
        """截图 -> 视觉模型给坐标 -> 局部放大再确认一次 -> 画圈 -> 发回去。"""
        import base64
        import aiohttp
        from PIL import ImageDraw, ImageFont

        activity = getattr(event, "own_time", None)

        async def ask(im, hint: str) -> dict:
            b = io.BytesIO()
            copy = im.copy()
            copy.thumbnail((1280, 900))
            copy.convert("RGB").save(b, "JPEG", quality=85)
            body = {
                "model": "deepseek-flash",
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": hint},
                    {"type": "image_url", "image_url": {
                        "url": "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()}},
                ]}],
                "max_tokens": 2500,
            }
            async def request():
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as client:
                    async with client.post("https://api.deepseek.com/v1/chat/completions", json=body,
                                           headers={"Authorization": f"Bearer {VISION_KEY or _api_key()}"}) as response:
                        response.raise_for_status()
                        return await response.json()

            result = await (activity.model(request, timeout=120) if activity else request())
            txt = result["choices"][0]["message"].get("content") or ""
            mm = re.search(r"\{.*\}", txt, re.S)
            if not mm:
                return {}
            try:
                return json.loads(mm.group(0))
            except Exception:
                return {}

        w, h = img.size
        pos = await ask(img, (
            f"这张截图里，找出「{tgt}」的位置。只回 JSON："
            "{\"x\":0-1000,\"y\":0-1000,\"ok\":true}；找不到就 {\"ok\":false}。"
        ))
        if not pos.get("ok"):
            return "画面里没找到那个东西。"

        x = int(w * float(pos.get("x", 500)) / 1000)
        y = int(h * float(pos.get("y", 500)) / 1000)

        # 局部放大再来一次，纠正大致位置
        cw, ch = max(240, w // 3), max(180, h // 3)
        left, top = max(0, x - cw // 2), max(0, y - ch // 2)
        crop = img.crop((left, top, min(w, left + cw), min(h, top + ch)))
        pos2 = await ask(crop, (
            f"这是屏幕的一小块。找出「{tgt}」在这块图里的位置。只回 JSON："
            "{\"x\":0-1000,\"y\":0-1000,\"ok\":true}；不在这一块里就 {\"ok\":false}。"
        ))
        if pos2.get("ok"):
            cw2, ch2 = crop.size
            x = left + int(cw2 * float(pos2.get("x", 500)) / 1000)
            y = top + int(ch2 * float(pos2.get("y", 500)) / 1000)

        label = (note or tgt).strip()[:20]
        draw = ImageDraw.Draw(img)
        r0 = max(28, int(min(w, h) * 0.035))
        for width, color in ((6, (255, 60, 60)), (3, (255, 200, 200))):
            draw.ellipse([x - r0, y - r0, x + r0, y + r0], outline=color, width=width)
        draw.line([x, y - r0 - 60, x, y - r0], fill=(255, 60, 60), width=6)
        font = None
        for fp in (r"./home/", r"./home/"):
            if os.path.isfile(fp):
                try:
                    font = ImageFont.truetype(fp, 34)
                    break
                except Exception:
                    pass
        tx, ty = x - 40, max(8, y - r0 - 100)
        if font:
            draw.text((tx + 2, ty + 2), label, font=font, fill=(0, 0, 0))
            draw.text((tx, ty), label, font=font, fill=(255, 235, 90))
        else:
            draw.text((tx, ty), label, fill=(255, 235, 90))

        if activity:
            activity.check()
        os.makedirs(DIR, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="pc-mark-", dir=DIR) as directory:
            out = Path(directory) / "mark.png"
            img.save(out, "PNG")
            if activity:
                activity.progress = True
            try:
                result = await event.bot.call_action("send_private_msg", user_id=int(OWNER),
                    message=[{"type": "image", "data": {"file": out.as_posix()}}])
                mark_reply(event, result)
            except Exception as e:
                return f"画好了，发送未确认（{type(e).__name__}）。"
        _log(f"OK mark_screen -> ({x},{y})")
        return f"画好了，圈在 ({x}, {y}) 那一带，标了「{label}」。"
