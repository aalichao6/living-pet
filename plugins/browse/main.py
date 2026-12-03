"""Compatible browsing tools; Bilibili delegates to the bounded bili service.

Bilibili entries start a background public-text reading round. They do not
 download videos, extract frames, use login cookies, or hold the chat open.
The separate Douyin hot-list tool retains its previous behavior.
"""
from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import time
from pathlib import Path

import requests

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent

OWNER = IDS.owner_qq
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
CACHE_TTL = 600


def _fmt_num(n) -> str:
    try:
        n = int(n)
    except Exception:
        return "?"
    if n >= 100000000:
        return f"{n / 100000000:.1f}亿"
    if n >= 10000:
        return f"{n / 10000:.1f}万"
    return str(n)


def _douyin_words():
    response = requests.get(
        "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/",
        headers={"User-Agent": UA},
        timeout=15,
    )
    response.raise_for_status()
    return response.json().get("word_list") or []


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        self.context = context
        self._cache: dict[str, tuple[float, str]] = {}

    async def initialize(self):
        # One-time local dependency load. reload('unknown') in this AstrBot
        # version would reload every plugin, so never use that API for bili.
        marker = Path(__file__).resolve().parents[2] / 'bili/setup/load-once.json'
        if marker.is_file():
            if self.context.get_registered_star('bili') is None:
                manager = getattr(self.context, '_star_manager', None)
                if manager is None:
                    raise RuntimeError('plugin loader unavailable')
                success, _ = await manager.load(specified_dir_name='bili')
                if not success:
                    raise RuntimeError('bili dependency load failed')
            marker.unlink()

    def _cached(self, key: str):
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]
        return None

    def _store(self, key: str, text: str) -> str:
        self._cache[key] = (time.time(), text)
        return text

    async def _delegate(self, event, action, **params):
        if not event.is_private_chat() or str(event.get_sender_id()) != OWNER:
            return "B站阅读首版只在跟爹的私聊里使用。"
        metadata = self.context.get_registered_star("bili")
        service = getattr(metadata, "star_cls", None)
        if not service or not getattr(metadata, "activated", False):
            return "B站公开阅读还没准备好，暂时开不了。"
        return await service.legacy(event, action, **params)

    @llm_tool(name="bilibili_hot")
    async def bilibili_hot(
        self, event: AstrMessageEvent, limit: float = 8, page: float = 1
    ) -> str:
        """从B站热门的一页进入小鲸鲸账号的浏览会话。可挑选、只读材料、实际播放或跳过。

        “已安排”表示等这条QQ回复确认送出；热门候选不算读到。查状态、停止或继续原轮用bili_explore。

        Args:
            limit(number): 本页候选数量，1到10，默认8；仍受每轮总预算限制
            page(number): 热门第1页或第2页，默认1
        """
        return await self._delegate(event, "hot", limit=limit, page=page)

    @llm_tool(name="douyin_hot")
    async def douyin_hot(self, event: AstrMessageEvent, limit: float = 10) -> str:
        """看看抖音热榜现在在聊什么，适合找话题或者想吐槽一下当下的事。

        Args:
            limit(number): 要看几条，1到20，默认10
        """
        n = max(1, min(int(limit or 10), 20))
        key = f"dy_hot_{n}"
        cached = self._cached(key)
        if cached:
            return cached
        try:
            words = await asyncio.to_thread(_douyin_words)
            if not words:
                return "抖音热榜没拿到，可能接口变了，回头再试。"
            lines = [f"抖音热榜前 {min(n, len(words))} 条："]
            for i, word in enumerate(words[:n], 1):
                lines.append(f"{i}. {word.get('word')}（热度 {_fmt_num(word.get('hot_value'))}）")
            lines.append("提醒：里面要是灾难、伤亡、事故之类的，别拿来开玩笑，也别硬聊。")
            return self._store(key, "\n".join(lines))
        except Exception as error:
            return f"刷抖音失败（{type(error).__name__}），这次没拿到内容。"

    @llm_tool(name="bilibili_search")
    async def bilibili_search(
        self, event: AstrMessageEvent, keyword: str, limit: float = 5, page: float = 1
    ) -> str:
        """用自己想到的关键词进入小鲸鲸账号的B站搜索。结果可作为挑片候选，只有实际播放后才查B站进度。

        “已安排”表示等这条QQ回复确认送出。读到有依据的材料后可分享或沉默；用bili_explore查状态、停止或续做。

        Args:
            keyword(string): 要搜的公开主题，不包含账号、机器路径或私人聊天原句
            limit(number): 本页候选数量，1到10，默认5；仍受每轮总预算限制
            page(number): 搜索第1页或第2页，默认1
        """
        return await self._delegate(event, "search", keyword=keyword, limit=limit, page=page)

    @llm_tool(name="bilibili_watch")
    async def bilibili_watch(
        self, event: AstrMessageEvent, bvid: str, question: str = "", mode: str = "read", length: str = "sample"
    ) -> str:
        """安排小鲸鲸打开指定B站视频。默认read查看公开材料，play使用账号后台实际播放并核对B站历史。

        “已安排”表示等这条QQ回复确认送出。字幕缺失时后台有时会参考少量公开预览图。简介不是看完视频，评论只是观众看法。字段受限时保留已读内容，不反复请求。
        专门看预览画面用 bili_look，明确留言或回复用 bili_comment 或 bili_reply。

        Args:
            bvid(string): 要读的视频BV号或B站链接
            question(string): 旧参数，后台按取得的材料自主阅读，可留空
            mode(string): read只看简介、字幕等材料，play实际播放
            length(string): play用sample试看30秒，end看到片尾
        """
        if mode not in ("read", "play"):
            return "请选read或play。"
        return await self._delegate(event, "read", bvid=bvid, question=question, mode=mode, length=length)
