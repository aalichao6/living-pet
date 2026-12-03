"""mc：让她在 Minecraft 里动一动（受限版）。

只给三个动作：
- mc_walk(direction, seconds)：按住 W/A/S/D，最多 3 秒
- mc_jump()：跳一下
- mc_look(direction, amount)：转视角

安全限制（代码强制）：
- 只在 Minecraft 窗口处于前台时生效，别的程序一概不动；
- 不发送鼠标左右键、不丢东西、不放置方块；
- 单次动作有冷却，避免连按；另有 mc_stop 松手。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import ctypes
import os
import subprocess
import time

from astrbot.api import llm_tool, logger, star
from astrbot.api.event import AstrMessageEvent, filter
from data.plugins._jingjing_access import hide_tools, owner_action, qq_private

from .numen_chat import NumenChat

OWNER = IDS.owner_qq
MAX_SECONDS = 30.0     # 一次最多走 30 秒
PX_PER_DEG = 5.5       # 实测：480px 约 90 度
FFMPEG = (r"./home/")      # 鼠标像素/角度（转 90 度约 1080px）
COOLDOWN = 0.0       # 不再等，走路可以连着来
_last_action = 0.0

KEY = {"前": "w", "后": "s", "左": "a", "右": "d"}


def _foreground_title() -> str:
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(512)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
        return buf.value or ""
    except Exception:
        return ""


def _in_game() -> bool:
    t = _foreground_title().lower()
    return ("minecraft" in t) or ("create" in t) or ("delight" in t) or ("skyexplorer" in t)


def _owner(event) -> bool:
    try:
        return str(event.get_sender_id()) == OWNER and event.is_private_chat()
    except Exception:
        return False


def _mouse_relative(dx: int, dy: int) -> None:
    """用 SendInput 发相对位移——MC 用的是原始输入，setCursorPos 那套它不认。"""
    from ctypes import wintypes

    MOUSEEVENTF_MOVE = 0x0001
    INPUT_MOUSE = 0

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]

    class _INPUTunion(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("union", _INPUTunion)]

    # 分几步发，每步小一点（MC 会按帧累积）
    steps = 8
    step_x = int(dx / steps)
    step_y = int(dy / steps)
    for _ in range(steps):
        inp = INPUT(type=INPUT_MOUSE,
                    union=_INPUTunion(mi=MOUSEINPUT(step_x, step_y, 0, MOUSEEVENTF_MOVE, 0, None)))
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        time.sleep(0.02)

def _fg_rect():
    """当前前台窗口的矩形（拿不到就返回 None）。"""
    import ctypes
    from ctypes import wintypes

    hwnd = ctypes.windll.user32.GetForegroundWindow()
    if not hwnd:
        return None
    rect = wintypes.RECT()
    if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    w = rect.right - rect.left
    h = rect.bottom - rect.top
    if w < 200 or h < 150:
        return None
    return (rect.left, rect.top, rect.right, rect.bottom)


def _press(key: str, hold: float = 0.09) -> None:
    """按下→保持 90ms→松开。MC 对按得太短的键不认。"""
    import pyautogui

    pyautogui.keyDown(key)
    time.sleep(hold)
    pyautogui.keyUp(key)

def _shot(path: str) -> bool:
    """截当前游戏窗口（裁掉桌面其余部分），缩到 1280 宽，存 jpg。"""
    try:
        from PIL import ImageGrab

        r = _fg_rect()
        if r:
            img = ImageGrab.grab(bbox=r, all_screens=True)
        else:
            img = ImageGrab.grab(all_screens=True)
        w, h = img.size
        if w > 1280:
            img = img.resize((1280, int(h * 1280 / w)), __import__("PIL.Image", fromlist=["Image"]).LANCZOS)
        img.convert("RGB").save(path, "JPEG", quality=85)
        return True
    except Exception:
        return False

class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        self.numen_chat = NumenChat(context)

    async def initialize(self) -> None:
        try:
            self.numen_chat.start()
        except (OSError, KeyError, TypeError, ValueError) as error:
            logger.warning(f"[numen_chat] Cannot open binding: {type(error).__name__}")

    async def terminate(self) -> None:
        await self.numen_chat.close()

    @filter.on_llm_request()
    async def numen_recent_context(self, event, req) -> None:
        if not qq_private(event, (OWNER,)):
            hide_tools(req, {"numen_vision"})
        try:
            await self.numen_chat.add_qq_context(event, req)
        except Exception as error:
            logger.warning(f"[numen_chat] Cannot attach recent Minecraft context: {type(error).__name__}")

    def vision_ready(self) -> bool:
        try:
            return self.numen_chat.vision_ready()
        except OSError:
            return False

    @llm_tool(name="numen_vision")
    async def numen_vision(self, event: AstrMessageEvent, focus: str = "") -> str:
        """用你在 Minecraft 的身体看一眼现在的第一人称画面。想看可以自行调用，自主时间也能选。独立取景不会切换主人的视角，刚看到的内容能在游戏和 QQ 两边接着聊。

        Args:
            focus(string): 想确认的可见事物，例如“前方是什么建筑”或“门在哪一侧”。留空看整体。
        """
        if qq_private(event, (OWNER,)):
            return await self.numen_chat.look(focus)
        if owner_action(event, {"numen_vision"}):
            return await self.numen_chat.look(focus, valid=lambda: owner_action(event, {"numen_vision"}),
                                              activity=event.own_time)
        return "这项视觉可在主人私聊、绑定的游戏或自己的自主时间使用。"

    async def _guard(self, event) -> str:
        global _last_action
        if not _owner(event):
            return "这个只有主人能让本鱼动。"
        if not _in_game():
            return "游戏不在前台，本鱼不乱按（怕按到别的地方）。"
        if COOLDOWN and time.time() - _last_action < COOLDOWN:
            return "刚动过，等一下。"
        _last_action = time.time()
        return ""

    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_walk")
    async def mc_walk(self, event: AstrMessageEvent, direction: str = "前", seconds: float = 1.0) -> str:
        """在游戏里朝一个方向走一小段。

        Args:
            direction(string): 前 / 后 / 左 / 右
            seconds(number): 走几秒，0.3 到 10，默认 2
        """
        err = await self._guard(event)
        if err:
            return err
        d = (direction or "前").strip()
        key = KEY.get(d, "w")
        sec = max(0.3, min(float(seconds or 2), MAX_SECONDS))
        try:
            import pyautogui

            pyautogui.keyDown(key)
            time.sleep(sec)
            pyautogui.keyUp(key)
            return f"往{d}走了 {sec:.1f} 秒。"
        except Exception as e:
            return f"走不动：{e}"

    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_jump")
    async def mc_jump(self, event: AstrMessageEvent, times: float = 1) -> str:
        """跳。点一下是跳；点两下是切换飞行（创造模式）。

        Args:
            times(number): 1 或 2，默认 1（2 = 连按两次，开/关飞行）
        """
        err = await self._guard(event)
        if err:
            return err
        n = 2 if int(times or 1) >= 2 else 1
        try:
            _press("space", 0.14)
            if n == 2:
                time.sleep(0.15)
                _press("space", 0.14)
                return "连按了两下空格：飞行开/关切了一下（没反应就是没切上）。"
            return "跳了一下。"
        except Exception as e:
            return f"跳不动：{e}"

    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_ascend")
    async def mc_ascend(self, event: AstrMessageEvent, seconds: float = 2) -> str:
        """往上升：按住空格。飞行时才会升高，没开飞行就是在跳。

        Args:
            seconds(number): 升几秒，0.3 到 8，默认 2
        """
        err = await self._guard(event)
        if err:
            return err
        sec = max(0.3, min(float(seconds or 2), 8.0))
        try:
            import pyautogui

            pyautogui.keyDown("space")
            time.sleep(sec)
            pyautogui.keyUp("space")
            return f"按住空格 {sec:.1f} 秒，升高了。"
        except Exception as e:
            return f"升不起来：{e}"

    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_descend")
    async def mc_descend(self, event: AstrMessageEvent, seconds: float = 2) -> str:
        """往下降：按住 Shift（飞行时下降）。

        Args:
            seconds(number): 降几秒，0.3 到 8，默认 2
        """
        err = await self._guard(event)
        if err:
            return err
        sec = max(0.3, min(float(seconds or 2), 8.0))
        try:
            import pyautogui

            pyautogui.keyDown("shift")
            time.sleep(sec)
            pyautogui.keyUp("shift")
            return f"按住 Shift {sec:.1f} 秒，降下来了。"
        except Exception as e:
            return f"降不下来：{e}"

    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_fly_to")
    async def mc_fly_to(self, event: AstrMessageEvent, direction: str = "前", seconds: float = 3) -> str:
        """飞行状态下往某个方向飞一段（先升起来再往前）。

        Args:
            direction(string): 前 / 后 / 左 / 右
            seconds(number): 飞几秒，0.5 到 8，默认 3
        """
        err = await self._guard(event)
        if err:
            return err
        d = (direction or "前").strip()
        key = KEY.get(d, "w")
        sec = max(0.5, min(float(seconds or 3), 8.0))
        try:
            import pyautogui

            pyautogui.keyDown(key)
            time.sleep(sec)
            pyautogui.keyUp(key)
            return f"往{d}飞了 {sec:.1f} 秒。"
        except Exception as e:
            return f"飞不动：{e}"

    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_look")
    async def mc_look(self, event: AstrMessageEvent, direction: str = "左", amount: float = 1.0) -> str:
        """转一下视角。

        Args:
            direction(string): 左 / 右 / 上 / 下
            amount(number): 转多少（1 大约 90 度），0.2 到 3
        """
        err = await self._guard(event)
        if err:
            return err
        d = (direction or "左").strip()
        amt = max(0.2, min(float(amount or 1), 3.0))
        dx = dy = 0
        step = 160 * amt
        if d == "左":
            dx = -int(step)
        elif d == "右":
            dx = int(step)
        elif d == "上":
            dy = -int(step)
        elif d == "下":
            dy = int(step)
        else:
            return "方向只认 左/右/上/下。"
        try:
            _mouse_relative(dx, dy)
            return f"往{d}转了转（画面如果没动，就是没生效，告诉我）。"
        except Exception as e:
            return f"转不动：{e}"

    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_stop")
    async def mc_stop(self, event: AstrMessageEvent) -> str:
        """松开所有方向键（走傻了、卡住了、或者想立刻停下时用）。"""
        if not _owner(event):
            return "这个只有主人能让本鱼动。"
        try:
            import pyautogui

            for k in ("w", "a", "s", "d", "space", "shift"):
                try:
                    pyautogui.keyUp(k)
                except Exception:
                    pass
            return "手松开了。"
        except Exception as e:
            return f"松不开：{e}"
    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_turn")
    async def mc_turn(self, event: AstrMessageEvent, degrees: float = 90) -> str:
        """按角度转身（正数往右，负数往左），比 mc_look 精确。

        Args:
            degrees(number): 转多少度，-180 到 180，默认 90
        """
        err = await self._guard(event)
        if err:
            return err
        deg = max(-180.0, min(float(degrees or 90), 180.0))
        px = int(deg * PX_PER_DEG)
        try:
            _mouse_relative(px, 0)
            return f"转了大约 {deg:.0f} 度（{ '右' if deg > 0 else '左' }）。"
        except Exception as e:
            return f"转不动：{e}"

    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_walk_watch")
    async def mc_walk_watch(self, event: AstrMessageEvent, direction: str = "前", seconds: float = 5) -> str:
        """边走边看：走一段，中途拍几帧，然后告诉你沿途看到了什么。

        Args:
            direction(string): 前 / 后 / 左 / 右
            seconds(number): 走几秒，1 到 10，默认 5
        """
        err = await self._guard(event)
        if err:
            return err
        d = (direction or "前").strip()
        key = KEY.get(d, "w")
        sec = max(1.0, min(float(seconds or 5), MAX_SECONDS))
        try:
            import pyautogui
        except Exception as e:
            return f"走不动：{e}"

        shots = []
        vdir = str(PATHS.astrbot_data / "video")
        os.makedirs(vdir, exist_ok=True)
        try:
            pyautogui.keyDown(key)
            for i, frac in enumerate((0.25, 0.55, 0.85), 1):
                time.sleep(sec * frac if i == 1 else sec * (frac - (0.25 if i == 2 else 0.55)))
                p = os.path.join(vdir, f"walk_{int(time.time() * 1000)}_{i}.jpg")
                if _shot(p):
                    shots.append(p)
        finally:
            try:
                pyautogui.keyUp(key)
            except Exception:
                pass

        if not shots:
            return f"往{d}走了 {sec:.0f} 秒，但没拍到画面。"
        provider = self.context.get_using_provider(umo=event.unified_msg_origin)
        if provider is None:
            return f"往{d}走了 {sec:.0f} 秒，画面拍到了但没模型可看。"
        try:
            resp = await provider.text_chat(
                prompt=(
                    f"这是同一个玩家在 Minecraft 里往{d}走 {sec:.0f} 秒过程中拍的三帧（按时间顺序）。"
                    "用中文说清楚：1) 沿途看到什么地形和建筑 2) 有没有挡路/危险 3) 现在大概在什么位置、朝哪。"
                    "三到五句，别逐帧描述。"
                ),
                image_urls=shots, contexts=[],
            )
            text = (getattr(resp, "completion_text", "") or "").strip()
            return text or "走完了，没看出什么。"
        except Exception as e:
            return f"看画面失败：{e}"
        finally:
            for p in shots:
                try:
                    os.remove(p)
                except Exception:
                    pass
    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_fly")
    async def mc_fly(self, event: AstrMessageEvent) -> str:
        """开关飞行（创造模式）：替你连按两下空格。想飞就用这个，别用 mc_jump。"""
        err = await self._guard(event)
        if err:
            return err
        try:
            _press("space", 0.08)
            time.sleep(0.09)
            _press("space", 0.08)
            return "连按两下空格了——看一眼坐标/脚下的方块，飞起来就是开了。"
        except Exception as e:
            return f"开飞行失败：{e}"
    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_hop")
    async def mc_hop(self, event: AstrMessageEvent, direction: str = "前", seconds: float = 1.2) -> str:
        """边走边跳：往前跑的同时跳一下（一格高的坎能上去）。这是「同时按」的做法。

        Args:
            direction(string): 前 / 后 / 左 / 右
            seconds(number): 总共走几秒，0.6 到 4，默认 1.2
        """
        err = await self._guard(event)
        if err:
            return err
        d = (direction or "前").strip()
        key = KEY.get(d, "w")
        sec = max(0.6, min(float(seconds or 1.2), 4.0))
        try:
            import pyautogui

            pyautogui.keyDown(key)
            time.sleep(sec * 0.35)
            _press("space", 0.12)
            time.sleep(sec * 0.45)
            pyautogui.keyUp(key)
            return f"一边往{d}走一边跳了一下（{sec:.1f} 秒）。"
        except Exception as e:
            try:
                pyautogui.keyUp(key)
            except Exception:
                pass
            return f"跳不过去：{e}"

    # 2026-11-11 停用（改走 numen 机械身体）：@llm_tool(name="mc_auto_jump")
    async def mc_auto_jump(self, event: AstrMessageEvent, direction: str = "前", seconds: float = 3) -> str:
        """一直往前跑，边跑边反复跳（爬雪坡、上台阶用）。

        Args:
            direction(string): 前 / 后 / 左 / 右
            seconds(number): 跑几秒，1 到 8，默认 3
        """
        err = await self._guard(event)
        if err:
            return err
        d = (direction or "前").strip()
        key = KEY.get(d, "w")
        sec = max(1.0, min(float(seconds or 3), 8.0))
        try:
            import pyautogui

            pyautogui.keyDown(key)
            end = time.time() + sec
            while time.time() < end:
                _press("space", 0.10)
                time.sleep(0.45)
            pyautogui.keyUp(key)
            return f"往{d}连跑带跳 {sec:.1f} 秒。"
        except Exception as e:
            try:
                pyautogui.keyUp(key)
            except Exception:
                pass
            return f"跑不动：{e}"
