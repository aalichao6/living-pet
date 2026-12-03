from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
from pathlib import Path
"""starsea：识海——让她看见自己在记什么、在忘什么。

设计（方案 M5 + 06 号技术意见）：
- 星数、余烬数、最亮的五颗：**纯计算，不调模型**；
- 不只是"有什么"，还给三样：快掉的、最久没想起的、连着最多线的；
- 星图是镜子，不写回账本——这个插件只读 `data\\memory\\*.jsonl`。

崩了不影响回话：工具整体 try/except，出错就老实说"图暂时画不出来"。
"""

import asyncio
import importlib.util
import io
import json
import os
import sys
import time

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent
from data.plugins._jingjing_access import PRIVATE_ONLY, private_access
from . import sea_vision

STARSEA_DIR = str(PATHS.astrbot_data / "starsea")
STARSEA_PY = str(Path(__file__).resolve().parent / "viewer" / "starsea.py")
LATEST = os.path.join(STARSEA_DIR, "latest.json")
SEA_HTML = os.path.join(STARSEA_DIR, "sea.html")

CACHE_SEC = 60          # 一分钟内重复问，不重算
_cache = {"at": 0.0, "payload": None}


def _load_module():
    """**按文件路径**加载计算模块。

    不能 `import starsea`：本插件所在的包就叫 starsea，sys.modules 里会先有它，
    按名字 import 拿到的可能是插件本身（没有 build()）。用 spec 按路径取，绕开撞名。
    """
    spec = importlib.util.spec_from_file_location("starsea_calc", STARSEA_PY)
    if spec is None or spec.loader is None:
        raise RuntimeError("找不到计算模块 %s" % STARSEA_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _payload():
    """算一遍（带 60 秒缓存）。"""
    if _cache["payload"] is not None and time.time() - _cache["at"] < CACHE_SEC:
        return _cache["payload"]
    mod = _load_module()
    payload = mod.build()
    mod.write_json(payload)
    try:
        mod.write_html(payload)
    except Exception:
        pass                      # 图写不出来不影响给她看摘要
    _cache["payload"] = payload
    _cache["at"] = time.time()
    return payload


def _brief(text, n=30):
    t = (text or "").strip().replace("\n", " ")
    return t[:n] + ("…" if len(t) > n else "")


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        super().__init__(context)
        self.camera = asyncio.Lock()

    async def _see(self, event, view):
        if self.camera.locked():
            return "识海暂时画不出来，上一张图还在取景。"
        async with self.camera:
            activity = getattr(event, "own_time", None)
            try:
                page = await asyncio.to_thread(lambda: sea_vision.viewer_page(_load_module()))
                if page is None:
                    return "识海是空的，现在没有星点可看。"
                frame = await sea_vision.capture(page, view)
                if not private_access(event, "look_at_my_sea"):
                    return PRIVATE_ONLY
                if activity is not None:
                    response = await activity.model(lambda: sea_vision.describe(activity.provider, frame), timeout=26)
                else:
                    provider = await self.context.get_using_provider_async(event.unified_msg_origin)
                    response = await asyncio.wait_for(sea_vision.describe(provider, frame), 26)
                if not private_access(event, "look_at_my_sea"):
                    return PRIVATE_ONLY
                answer = (response.completion_text or "").strip()
                if answer:
                    return f"本次识海实景（{sea_vision.VIEWS[view]}视图）\n{answer[:1000]}"
                return "识海暂时画不出来。已经取得截图，这次看图没有返回描述。"
            except TimeoutError:
                return "识海暂时画不出来，这次取景或看图超时了。"
            except Exception as error:
                return f"识海暂时画不出来，这次没有得到画面描述（{type(error).__name__}）。"

    @llm_tool(name="look_at_my_sea")
    async def look_at_my_sea(self, event: AstrMessageEvent, what: str = "") -> str:
        """在主人私聊或自主时间亲眼看自己的识海星图，也能查询记忆的强弱和分布。

        Args:
            what(string): 看外观填“球形星图”“按人星图”或“时间星图”，会取当下画面。查文字填“总览”“快掉的”“钉住的”或“谁的多”。自主时间留空看球形，私聊留空查总览。
        """
        if not private_access(event, "look_at_my_sea"):
            return PRIVATE_ONLY
        view = sea_vision.requested_view(what)
        if view is None and not (what or "").strip() and getattr(event, "own_time", None):
            view = "sphere"
        if view:
            return await self._see(event, view)
        try:
            payload = _payload()
        except Exception as e:
            return "识海暂时画不出来（%s）。账本没动，等会儿再看。" % e

        nodes = payload.get("nodes") or []
        if not nodes:
            return "识海是空的——一条记忆都还没有。"

        links = payload.get("links") or []
        want = (what or "").strip()

        # ---- 分块回答
        if "钉" in want or "根" in want:
            pins = [n for n in nodes if n["star"] == "pin"]
            lines = ["钉住的有 %d 颗（它们永不衰减）：" % len(pins)]
            for n in pins:
                lines.append("- %s" % _brief(n["text"], 46))
            return "\n".join(lines)

        if "掉" in want or "忘" in want or "余烬" in want:
            embers = [n for n in nodes if n["star"] == "ember"]
            dim = sorted([n for n in nodes if not n["pin"]], key=lambda n: n["weight"])[:5]
            if embers:
                lines = ["有 %d 颗快掉进余烬了（想看就留着，pin 一下就永不衰减）：" % len(embers)]
                for n in embers[:5]:
                    lines.append("- %s（强度 %.2f）" % (_brief(n["text"], 40), n["weight"]))
            else:
                lines = ["现在一颗余烬都没有。"]
            lines.append("最暗的五颗（先掉的会是它们）：")
            for n in dim:
                lines.append("- %s（强度 %.2f · %s）" % (_brief(n["text"], 40), n["weight"], n["kind"]))
            return "\n".join(lines)

        if "谁" in want or "人" in want:
            import collections
            c = collections.Counter(n["sector"] for n in nodes)
            lines = ["识海按人分："]
            for s in payload.get("sectors") or []:
                if c.get(s):
                    lines.append("- %s：%d 颗" % (s, c[s]))
            return "\n".join(lines)

        # ---- 总览：摘要 + 三样「该回看的」
        lines = [payload.get("summary", "")]
        lines.append("")

        # ① 最久没被想起的（born 最早且 refs=0）
        old = sorted([n for n in nodes if not n["pin"] and n.get("born")],
                     key=lambda n: n["born"])[:1]
        # ② 连着最多线的（枢纽：牵动最多记忆的那颗）
        deg = {}
        for l in links:
            deg[l["a"]] = deg.get(l["a"], 0) + 1
            deg[l["b"]] = deg.get(l["b"], 0) + 1
        hub = max(nodes, key=lambda n: deg.get(n["id"], 0)) if nodes else None
        # ③ 最暗的一颗（最先掉）——避开已经出现的，别让三条重复说同一颗
        picked = set()
        if old:
            picked.add(old[0]["id"])
        if hub:
            picked.add(hub["id"])
        dims = [n for n in sorted([n for n in nodes if not n["pin"]], key=lambda n: n["weight"])
                if n["id"] not in picked][:1]

        lines.append("今天最该回看的：")
        if old:
            lines.append("1. 最早的那颗：%s（%s，这么久没人提过）" % (_brief(old[0]["text"], 34), old[0]["born"][:10]))
        if hub and deg.get(hub["id"], 0) > 0:
            lines.append("2. 牵得最多的那颗：%s（连着 %d 条线）" % (_brief(hub["text"], 34), deg[hub["id"]]))
        if dims:
            lines.append("3. 最暗的那颗：%s（强度 %.2f）" % (_brief(dims[0]["text"], 34), dims[0]["weight"]))

        lines.append("")
        lines.append("想亲眼看这些星怎么排列，可以用 look_at_my_sea 查看球形星图、按人星图或时间星图。")
        return "\n".join(lines)
