"""videolook：让她能「看」QQ 里收到的视频。

AstrBot 收到视频时会落到 data\\temp\\media_video_*.mp4，这里直接拿那条路径：
抽 4 帧 → 交给视觉模型 → 返回一段人话。
"""

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import glob
import os
import re
import subprocess
import time

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent

OWNER = IDS.owner_qq
TEMP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "temp")
TEMP = os.path.abspath(TEMP)
OUT = str(PATHS.astrbot_data / "video/frames")
FFMPEG = BINS.ffmpeg


def _probe_duration(path: str) -> float:
    try:
        r = subprocess.run([FFMPEG, "-i", path], capture_output=True, text=True,
                           encoding="utf-8", errors="ignore", timeout=30)
        m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr or "")
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass
    return 15.0


def _frames(path: str, dur: float, limit: int = 4) -> list:
    os.makedirs(OUT, exist_ok=True)
    picks = []
    span = min(max(dur, 3.0), 90.0)
    for i, ratio in enumerate((0.05, 0.3, 0.55, 0.8)[:limit], 1):
        t = max(0.3, span * ratio)
        out = os.path.join(OUT, f"v_{int(time.time() * 1000)}_{i}.jpg")
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", str(t),
                        "-i", path, "-frames:v", "1", "-vf", "scale=480:-1",
                        "-q:v", "4", "-y", out],
                       timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os.path.isfile(out) and os.path.getsize(out) > 1000:
            picks.append(out)
    return picks


def _latest_video() -> str:
    files = glob.glob(os.path.join(TEMP, "media_video_*.mp4"))
    if not files:
        return ""
    files.sort(key=os.path.getmtime, reverse=True)
    return files[0]


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context

    @staticmethod
    def _allowed(event: AstrMessageEvent) -> bool:
        try:
            if event.is_private_chat():
                return str(event.get_sender_id()) == OWNER
            return str(event.get_group_id()) in IDS.allowed_groups
        except Exception:
            return False

    @llm_tool(name="watch_video")
    async def watch_video(self, event: AstrMessageEvent, question: str = "") -> str:
        """看懂别人刚发来的视频（抽几帧看画面）。主人发视频过来、或者群里有人发视频让你点评时用。

        Args:
            question(string): 可选，特别想知道什么，比如“他在打什么游戏”“战况怎么样”
        """
        if not self._allowed(event):
            return "视频只给主人和那个群看。"

        path = ""
        try:
            for comp in event.message_obj.message:
                if "video" not in type(comp).__name__.lower():
                    continue
                for attr in ("file", "path"):
                    v = getattr(comp, attr, None)
                    if isinstance(v, str) and os.path.isfile(v):
                        path = v
        except Exception:
            pass
        if not path:
            path = _latest_video()
        if not path or not os.path.isfile(path):
            return "这条消息里没有能看的视频。"

        dur = await asyncio.to_thread(_probe_duration, path)
        frames = await asyncio.to_thread(_frames, path, dur)
        if not frames:
            return "视频拿到了，但抽帧失败，看不了。"

        prompt = (
            f"这是一个视频的几帧画面（视频约 {dur:.0f} 秒），按时间顺序。"
            "用中文说清楚：画面里在发生什么、是什么场景、能看出来的关键信息。三到五句，别分段列举。"
        )
        if question:
            prompt += f"另外特别回答：{question}"

        provider = self.context.get_using_provider(umo=event.unified_msg_origin)
        if provider is None:
            return "没有可用的模型，看不了。"
        try:
            resp = await provider.text_chat(prompt=prompt, image_urls=frames, contexts=[])
            text = (getattr(resp, "completion_text", "") or "").strip()
            return text or "看完了，但说不出什么。"
        except Exception as e:
            return f"看视频失败：{e}"
        finally:
            for f in frames:
                try:
                    os.remove(f)
                except Exception:
                    pass
