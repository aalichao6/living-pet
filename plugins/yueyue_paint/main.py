"""yueyue_paint: 角色画笔、画册与素材库插件。

让她用自己的中文口语起意画画、收存和翻看参考素材、把素材喂给画笔写生/图生图，
所有成品画与素材图都经免费 VLM 看图复盘并完整留底，彻底防失忆且严守 audience 隔离。
"""

from __future__ import annotations

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import uuid
from urllib.parse import urlsplit
from .window import PaintClock
import logging
import os
from pathlib import Path
import time
from typing import Any

from astrbot.api import llm_tool, star
from astrbot.api.event import AstrMessageEvent, filter
from data.plugins import _jingjing_short as short
from data.plugins._jingjing_access import (
    OWNER,
    PRIVATE_ONLY,
    AutonomousOwnerEvent,
    private_access,
    qq_private,
)
from data.plugins.own_time.flow import bridge_accepted, mark_reply

from .engine import (
    DEFAULT_ALBUM_DIR,
    DEFAULT_MATERIALS_DIR,
    IMAGE_EXTS,
    append_album_entry,
    append_material_entry,
    describe_material_with_vlm,
    download_public_image,
    find_album_entries_by_title,
    find_local_image_in_roots,
    format_recent_album_catalog,
    GenerationFailed,
    generate_image_with_fallback,
    generate_image_with_reference,
    load_config,
    make_material_id,
    next_image_path,
    now_beijing,
    read_album_entries,
    read_material_entries,
    resolve_reference_from_stores,
    review_image_with_vlm,
    save_png_bytes,
)

logger = logging.getLogger(__name__)
TEMP_IMAGE_DIR = PATHS.astrbot_data / "temp"
CHAT_IMAGE_TTL = 1800  # 30 minutes


def _parse_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes", "y", "是", "发", "要"):
            return True
        if low in ("false", "0", "no", "n", "否", "不发", "不要"):
            return False
    return default


def _event_audience_for_write(event: AstrMessageEvent, *, shared_with_dad: bool | None = None) -> str:
    """Iron Rule 2: determine exact audience tag for stored items."""
    if isinstance(event, AutonomousOwnerEvent):
        return "owner" if shared_with_dad else "self"
    try:
        uid = str(event.get_sender_id() or "").strip()
    except Exception:
        uid = ""
    if uid == OWNER:
        if shared_with_dad is False:
            return "self"
        return "owner"
    if uid.isdecimal():
        return f"private:qq:{uid}"
    return "self"


def _allowed_audiences_for_read(event: AstrMessageEvent) -> set[str]:
    """Iron Rule 2: determine which audience tags this caller may read."""
    if isinstance(event, AutonomousOwnerEvent):
        return {"self", "owner", "private:qq:owner"}
    try:
        uid = str(event.get_sender_id() or "").strip()
    except Exception:
        uid = ""
    if uid == OWNER:
        return {"self", "owner", "private:qq:owner"}
    if uid.isdecimal():
        return {f"private:qq:{uid}"}
    return {"self"}


def _extract_image_from_event(event: AstrMessageEvent) -> tuple[str, str] | None:
    """Return ('file', path) or ('url', url) from current event message components."""
    msg_obj = getattr(event, "message_obj", None)
    comps = getattr(msg_obj, "message", None) or []
    for comp in reversed(comps):
        if "image" not in type(comp).__name__.lower():
            continue
        for attr in ("file", "path"):
            val = getattr(comp, attr, None)
            if isinstance(val, str) and val.strip() and os.path.isfile(val.strip()):
                return "file", val.strip()
        url = getattr(comp, "url", None) or ""
        if isinstance(url, str) and url.strip().startswith(("http://", "https://")):
            return "url", url.strip()
    return None


def _image_ack(result):
    if not isinstance(result,dict) or result.get("status") not in (None,"ok","success") or not bridge_accepted(result):
        return False
    payload = result.get("data",result)
    mid = payload.get("message_id") if isinstance(payload,dict) else None
    if type(mid) is int:
        return mid != 0
    if not isinstance(mid,str) or len(mid)>32:
        return False
    digits = mid.removeprefix("-")
    return digits.isascii() and digits.isdigit() and bool(digits.lstrip("0"))


class Main(star.Star):
    def __init__(self, context: star.Context) -> None:
        super().__init__(context)
        self._lock = asyncio.Lock()
        self._latest_chat_images: dict[str, tuple[str, str, float]] = {}

    def _clock(self, event, *, material=False):
        if isinstance(event,AutonomousOwnerEvent):
            from data.plugins.own_time.actions import TOOL_TIMEOUTS
            total = TOOL_TIMEOUTS["save_material" if material else "paint_picture"]
        else:
            try:
                settings = self.context.get_config(event.unified_msg_origin)
                total = int(settings["agent_runner"]["config"]["misc"]["tool_call_timeout"])
            except Exception:
                total = 120
        return PaintClock(total,material=material)

    @filter.event_message_type(filter.EventMessageType.PRIVATE_MESSAGE, priority=95)
    async def _remember_chat_image(self, event: AstrMessageEvent):
        """Passively cache the latest private-chat image per sender for chat_latest."""
        try:
            uid = str(event.get_sender_id() or "").strip()
            if not uid.isdecimal() or not qq_private(event,(OWNER,)):
                return
            found = _extract_image_from_event(event)
            if found:
                self._latest_chat_images[uid] = (found[0], found[1], time.time())
        except Exception:
            pass

    def recent_album_catalog(self, limit: int = 24) -> str | None:
        """供自主时间低频上下文读取：紧凑列出画册近期画作标题（只读、异常隔离）。"""
        try:
            cfg = load_config()
            return format_recent_album_catalog(cfg, limit=limit)
        except Exception:
            return None

    async def _load_chat_latest_bytes(self, event: AstrMessageEvent) -> tuple[bytes, str] | None:
        """Load bytes of the latest image sent in this private chat."""
        # 1. Current message attachment
        found = _extract_image_from_event(event)
        # 2. Cached recent image from this sender (or OWNER in autonomous/owner session)
        if not found:
            try:
                uid = OWNER if isinstance(event, AutonomousOwnerEvent) else str(event.get_sender_id() or "").strip()
            except Exception:
                uid = ""
            cached = self._latest_chat_images.get(uid)
            if cached and 0 <= time.time() - cached[2] <= CHAT_IMAGE_TTL:
                found = (cached[0], cached[1])
        if found:
            kind, ref = found
            if kind == "file" and os.path.isfile(ref):
                return await asyncio.to_thread(Path(ref).read_bytes), ref
            if kind == "url":
                return await download_public_image(ref), ref
        # 全局临时目录混有别的会话，不能当成指定对话最近的图。
        return None

    async def _send_painting_to_dad(self, event: AstrMessageEvent, image_path: Path) -> tuple[bool, str]:
        """Send local PNG via OneBot-v11 OneBot action. Returns (confirmed, status_code)."""
        bot = getattr(event, "bot", None)
        if bot is None:
            return False, "no_bot"
        try:
            uid = int(OWNER)
            result = await bot.call_action(
                "send_private_msg",
                user_id=uid,
                message=[{"type": "image", "data": {"file": image_path.as_posix()}}],
            )
            if _image_ack(result):
                try:
                    mark_reply(event, result)
                except Exception:
                    pass
                return True, "sent"
            return False, "unconfirmed"
        except PermissionError as exc:
            logger.info("yueyue_paint: send_private_msg blocked (%s)", type(exc).__name__)
            return False, "quiet_or_blocked"
        except Exception as exc:
            logger.warning("yueyue_paint: send_private_msg error (%s)", type(exc).__name__)
            return False, "failed"

    @llm_tool(name="save_material")
    async def save_material(
        self,
        event: AstrMessageEvent,
        source: str = "chat_latest",
        title: str = "",
        note: str = "",
    ) -> str:
        """把喜欢的图片收进自己的素材库（./home/），并亲眼看一眼记下画面细节，以后画画时随时能拿来参考。

        Args:
            source(string): 图片从哪来：填 "chat_latest" 抓取刚在QQ里收到的图片；填本地文件名/路径可从抽屉或画册转存；填 http/https 图片链接可直接下载保存
            title(string): 给这张素材起个好记的名字，比如「爹发的晚霞」「我的自画像设定」
            note(string): 为什么存这张图、以后想怎么用它（用你自己的口语写）
        """
        if not private_access(event, "save_material"):
            return PRIVATE_ONLY

        clock = self._clock(event,material=True)
        src = (source or "chat_latest").strip()
        clean_title = " ".join(str(title or "").split()).strip()[:40]
        clean_note = " ".join(str(note or "").split()).strip()[:200]
        cfg = load_config()
        when = now_beijing()
        mat_dir = Path(str(cfg.get("materials_dir") or DEFAULT_MATERIALS_DIR))

        raw_bytes: bytes | None = None
        source_type = ""
        source_ref = src

        try:
            if src.lower() in ("chat_latest", "latest", "刚发的图", "刚才那张图"):
                loaded = await self._load_chat_latest_bytes(event)
                if not loaded:
                    return "最近聊天里没找到能存的图片，让爹再发一次或者直接给图片链接/文件名。"
                raw_bytes, source_ref = loaded
                source_type = "qq_chat"
            elif src.startswith(("http://", "https://")):
                raw_bytes = await download_public_image(src)
                source_type = "url"
            else:
                found = await asyncio.to_thread(find_local_image_in_roots, src, cfg)
                if not found:
                    return f"在抽屉和画册里没找到「{src}」这张图，先核对一下名字再存。"
                fp, kind = found
                raw_bytes = await asyncio.to_thread(fp.read_bytes)
                source_type = "drawer" if kind == "drawer" else "album"
                source_ref = str(fp)
                if not clean_title:
                    clean_title = fp.stem
        except ValueError as exc:
            return f"这张图片来源暂时不能保存（{exc}）。"
        except Exception as exc:
            logger.warning("yueyue_paint: save_material fetch failed (%s)", type(exc).__name__)
            return f"没拿到这张图片（{type(exc).__name__}），先没存进素材库。"

        if not clean_title:
            clean_title = "素材图"

        try:
            saved_path = await asyncio.to_thread(
                save_png_bytes, raw_bytes, next_image_path(mat_dir, clean_title, when)
            )
        except Exception as exc:
            logger.warning("yueyue_paint: save_material png convert failed (%s)", type(exc).__name__)
            return "这张文件不是有效的图片，没存进素材库。"

        try:
            vision_summary, vlm_used = await clock.call("material_review",
                lambda: describe_material_with_vlm(saved_path,cfg),hold=4.,cap=50.)
        except Exception:
            vision_summary,vlm_used="（本次看图识别未成功，画面未确认）","unavailable"
        audience = _event_audience_for_write(event)
        ts_iso = when.isoformat()
        mat_id = make_material_id(saved_path.name, ts_iso)

        entry = {
            "material_id": mat_id,
            "filename": saved_path.name,
            "file_path": str(saved_path),
            "timestamp": ts_iso,
            "title": clean_title,
            "note": clean_note,
            "source_type": source_type,
            "source_ref": ("chat_latest" if source_type=="qq_chat" else urlsplit(src).hostname if source_type=="url" else source_ref[:300]),
            "vision_summary": vision_summary,
            "vlm_used": vlm_used,
            "audience": audience,
        }
        try:
            await asyncio.to_thread(append_material_entry, cfg, entry)
        except Exception as exc:
            logger.warning("yueyue_paint: failed to write materials.jsonl (%s)", type(exc).__name__)
            return "素材图片已保存，素材目录登记待核对，先别再存。"
        short.emit("material", entry, when, getattr(event, "own_time", None))

        return (
            f"收进素材库了：《{clean_title}》（编号 {mat_id}）\n"
            f"【素材路径】{saved_path}\n"
            f"【你的备忘】{clean_note or '（没写备忘）'}\n"
            f"【自己看一眼的素材画面】{vision_summary}\n"
            f"（以后画画时把 reference_image 填成「{clean_title}」就能拿来参考。）"
        )

    @llm_tool(name="browse_materials")
    async def browse_materials(
        self,
        event: AstrMessageEvent,
        keyword: str = "",
        limit: int = 10,
    ) -> str:
        """翻看自己素材库里存过的参考图（看名字、备忘、亲眼识别过的画面描述与存入时间），画画前可以翻一翻挑参考图。

        Args:
            keyword(string): 可选，按素材名、备忘或画面关键词过滤，留空看最近的
            limit(number): 最多返回几条，默认 10，最多 20
        """
        if not private_access(event, "browse_materials"):
            return PRIVATE_ONLY
        cfg = load_config()
        try:
            n = max(1, min(20, int(limit)))
        except (TypeError, ValueError):
            n = 10
        allowed = _allowed_audiences_for_read(event)
        rows = await asyncio.to_thread(
            read_material_entries, cfg, limit=n, keyword=keyword, allowed_audiences=allowed
        )
        if not rows:
            if (keyword or "").strip():
                return f"素材库里没翻到带「{keyword.strip()}」的参考图。"
            return "素材库里还是空的，你可以用 save_material 把喜欢的图收进来。"
        lines = [f"【我的素材库 · 共 {len(rows)} 张】"]
        for r in reversed(rows):
            ts = str(r.get("timestamp") or "")[:16].replace("T", " ")
            title = r.get("title") or "无题"
            note = r.get("note") or "—"
            summary = r.get("vision_summary") or "（未记录画面描述）"
            src_type = {
                "qq_chat": "QQ聊天",
                "url": "网络链接",
                "drawer": "抽屉",
                "album": "画册",
            }.get(str(r.get("source_type") or ""), "素材")
            fn = r.get("filename") or ""
            lines.append(
                f"- [{ts}] 《{title}》（来源：{src_type}｜文件：{fn}）\n"
                f"  备忘：{note}\n"
                f"  画面：{summary}"
            )
        return "\n".join(lines)

    @llm_tool(name="paint_picture")
    async def paint_picture(
        self,
        event: AstrMessageEvent,
        title: str = "",
        reason: str = "",
        scene: str = "",
        share_with_dad: bool | None = None,
        reference_image: str = "",
        reference_mode: str = "",
    ) -> str:
        """拿起你自己的水彩速写画笔画一张画（也可同时传入参考图和文字想法一起喂给画笔），画完保存到画册。主画笔等得久时会为备用画笔和回看留时间。请区分生成、下载和保存的回执，下载受阻时可稍后再试或改做别的。回看未确认时请只谈构思，分享结果待确认时别重复发。

        如果填了 reference_image，依然要在 scene 里用中文写清楚：想参照这张图画什么、要保留图里的什么主体、或者在原图基础上加点什么新东西、改成什么颜色和氛围。

        Args:
            title(string): 给这张画起个简短的名字，比如「窗边热可可」「雨天小鱼干」
            reason(string): 为什么现在想画这张画（当下的心情或起因）
            scene(string): 用你自己的中文口语描述画面里有什么、是什么颜色和氛围（不要写英文 Tag）；传了 reference_image 时，也要写清要保留原图什么、加什么新东西或改成什么色调
            share_with_dad(boolean): 画完要不要把画发给爹看；跟爹聊天时默认发，在自己时间画时由你自己决定
            reference_image(string): 可选参考图：可填 "chat_latest" 用刚收到的QQ图，或填素材库/画册/抽屉里的名字或文件名（会和 scene 文字一起送给画笔）
            reference_mode(string): 可选参考方式："edit" 直接把参考图和文字一起喂给图生图/图像编辑模型，"sketch" 先看图融合文字再写生；留空默认优先 edit、不通时自动降级 sketch
        """
        if not private_access(event, "paint_picture"):
            return PRIVATE_ONLY

        clean_title = " ".join(str(title or "").split()).strip()[:40]
        clean_reason = " ".join(str(reason or "").split()).strip()[:200]
        clean_scene = " ".join(str(scene or "").split()).strip()[:500]
        clean_ref = (reference_image or "").strip()
        clean_mode = (reference_mode or "").strip().lower()
        if not clean_scene:
            return "还没想好画面里要画什么，先用你自己的话说说想画的内容和颜色。"
        if not clean_title:
            clean_title = clean_scene[:12]

        clock = self._clock(event)
        is_own_time = isinstance(event, AutonomousOwnerEvent)
        default_share = not is_own_time
        want_share = _parse_bool(share_with_dad, default_share)

        if self._lock.locked():
            return "上一张画还在晾干，稍等一会儿再起笔。"

        async with self._lock:
            cfg = {**load_config(), "_paint_clock":clock}
            when = now_beijing()
            album_dir = Path(str(cfg.get("album_dir") or DEFAULT_ALBUM_DIR))
            temp_ref_file: Path | None = None
            ref_info: dict[str, Any] | None = None

            if clean_ref:
                if clean_ref.lower() in ("chat_latest", "latest", "刚发的图", "刚才那张图"):
                    loaded = await self._load_chat_latest_bytes(event)
                    if not loaded:
                        return "最近聊天里没找到可以当参考的图片，让爹再发一次或者从素材库挑一张。"
                    ref_bytes, _ = loaded
                    temp_ref_file = TEMP_IMAGE_DIR / f"paint_ref_{uuid.uuid4().hex}.png"
                    await asyncio.to_thread(save_png_bytes, ref_bytes, temp_ref_file)
                    ref_info = {
                        "path": temp_ref_file,
                        "title": "聊天刚发来的图",
                        "source_kind": "qq_chat",
                        "vision_summary": "",
                        "material_id": "",
                    }
                else:
                    allowed = _allowed_audiences_for_read(event)
                    ref_info = await asyncio.to_thread(
                        resolve_reference_from_stores, clean_ref, cfg, allowed_audiences=allowed
                    )
                    if not ref_info:
                        return f"在素材库、画册和抽屉里没找到「{clean_ref}」这张参考图，先用 browse_materials 翻一眼名字再试。"

            ref_title = str(ref_info["title"]) if ref_info else ""
            ref_mode_used = ""
            try:
                if ref_info:
                    raw_bytes, engine_used, ref_mode_used, _fallback_errs = await clock.call(
                        "generate_ref",lambda: generate_image_with_reference(clean_scene,ref_info,cfg,
                            reference_mode=clean_mode),generation=True)
                else:
                    raw_bytes, engine_used, _fallback_errs = await clock.call(
                        "generate",lambda: generate_image_with_fallback(clean_scene,cfg),generation=True)
                saved_path = await asyncio.to_thread(
                    save_png_bytes, raw_bytes, next_image_path(album_dir, clean_title, when)
                )
            except Exception as exc:
                logger.warning("yueyue_paint: generation failed (%s)",type(exc).__name__)
                if isinstance(exc,GenerationFailed):
                    return "这次没能确认图片已保存。"+exc.describe()+"。未分享。"
                if str(exc) == "reference_not_verified":
                    return "参考图没能送进画笔，也没能核实其内容，未当成无参考的画继续生成。"
                if isinstance(exc,TimeoutError) or any(t[0]=="timeout" for t in clock.timings.values()):
                    return "画笔本次等待时间已用完，还没拿到可保存的图，未分享。"
                return f"这次没能确认图片已保存（{type(exc).__name__}），未分享。"
            finally:
                if temp_ref_file and temp_ref_file.exists():
                    try:
                        temp_ref_file.unlink()
                    except OSError:
                        pass

            try:
                actual_review, vlm_used = await clock.call("review",
                    lambda:review_image_with_vlm(saved_path,clean_scene,cfg,reference_title=ref_title),
                    hold=(12. if want_share else 4.),cap=50.)
            except Exception:
                actual_review,vlm_used="（本次看图复盘未成功，画面未确认）","unavailable"

            shared = False
            share_status = "not_shared"
            if want_share and clock.left() <= 4.:
                share_status = "no_time"
            elif want_share:
                try:
                    shared, share_status = await clock.call("share",
                        lambda:self._send_painting_to_dad(event,saved_path),hold=3.,cap=20.)
                except TimeoutError:
                    share_status = "unconfirmed"

            audience = _event_audience_for_write(event, shared_with_dad=shared)
            entry: dict[str, Any] = {
                "timestamp": when.isoformat(),
                "title": clean_title,
                "reason": clean_reason,
                "intended_scene": clean_scene,
                "actual_vision_review": actual_review,
                "file_path": str(saved_path),
                "engine_used": engine_used,
                "vlm_used": vlm_used,
                "shared_with_dad": shared,
                "share_status": share_status,
                "audience": audience,
            }
            if ref_info:
                entry["reference_title"] = ref_title
                entry["reference_path"] = str(ref_info["path"]) if ref_info["source_kind"] != "qq_chat" else "chat_latest"
                entry["reference_mode_used"] = ref_mode_used
            prior_same: list[dict[str, Any]] = []
            try:
                prior_same = await asyncio.to_thread(find_album_entries_by_title, cfg, clean_title)
            except Exception as exc:
                logger.warning("yueyue_paint: failed to check prior titles (%s)", type(exc).__name__)
            try:
                await asyncio.to_thread(append_album_entry, cfg, entry)
            except Exception as exc:
                logger.warning("yueyue_paint: failed to write album.jsonl (%s)", type(exc).__name__)
                delivery = ("已收到发给爹的回执" if shared else "分享结果待核对"
                            if share_status in ("unconfirmed","failed") else "未分享")
                return f"图片已保存，画册登记待核对。{delivery}，请先核对，不要再发。"
            short.emit("painting", entry, when, getattr(event, "own_time", None))

            if want_share and shared:
                share_note = "已把这张画发给爹看了，也收进了你的画册。"
            elif want_share and share_status in ("no_bot","no_time"):
                share_note = "画已收进画册，未发给爹（发送入口或时间不足）。"
            elif want_share and share_status == "quiet_or_blocked":
                share_note = "画好了已收进你的画册（现在是夜间或发图受限，没发给爹）。"
            elif want_share:
                share_note = "画好了已收进你的画册，但发给爹的结果待确认，先别重复发。"
            else:
                share_note = "画好了，已收进你自己的画册（这次没发给爹）。"

            if vlm_used == "unavailable" or not actual_review:
                review_note = "【复盘状态】未确认，请先只说创作想法。"
            else:
                review_note = "【复盘状态】已看到成图，拿不准的细节请说明。"
            if _fallback_errs:
                review_note += " 这次用了备用画笔或参考方式。"
            ref_line = (
                f"【参考素材】《{ref_title}》（模式：{'直喂图生图' if ref_mode_used == 'edit' else '看图写生'}）\n"
                if ref_info else ""
            )
            dup_line = ""
            if prior_same:
                prior_dates: list[str] = []
                for r in reversed(prior_same[-3:]):
                    ts = str(r.get("timestamp") or "")
                    dt_tag = ts[5:16].replace("T", " ") if len(ts) >= 16 and ts[4] == "-" else ts[:16]
                    if dt_tag:
                        prior_dates.append(dt_tag)
                date_hint = f"（{'、'.join(prior_dates)}）" if prior_dates else ""
                dup_line = (
                    f"【同名提醒】画册里之前已有 {len(prior_same)} 张同名画作{date_hint}，"
                    f"这张是新画的一张，都各自收在画册里；如果想对比或区分可以随时翻画册。\n"
                )
            return (
                f"画好了：《{clean_title}》（{share_note}）\n"
                f"【画册路径】{saved_path}\n"
                f"{ref_line}"
                f"【创作初衷】{clean_reason or '想画就画了'}｜原本想画：{clean_scene}\n"
                f"【自己看一眼的实际画面】{actual_review}\n"
                f"{dup_line}"
                f"{review_note}"
            )

    @llm_tool(name="browse_album")
    async def browse_album(self, event: AstrMessageEvent, limit: int = 5) -> str:
        """翻看自己画册里最近画过的几张画（看画名、起因、原本想画什么、以及亲眼复盘过的实际画面），写日记或给娘写信前随时可以翻一翻。

        Args:
            limit(number): 翻看最近几张画，默认 5，最多 15
        """
        if not private_access(event, "browse_album"):
            return PRIVATE_ONLY
        cfg = load_config()
        try:
            n = max(1, min(15, int(limit)))
        except (TypeError, ValueError):
            n = 5
        rows = await asyncio.to_thread(read_album_entries, cfg, n)
        if not rows:
            return "画册里还是空的，你还没画过第一张画。"
        lines = [f"【我的画册 · 最近 {len(rows)} 张】"]
        for r in reversed(rows):
            ts = str(r.get("timestamp") or "")[:16].replace("T", " ")
            title = r.get("title") or "无题"
            reason = r.get("reason") or ""
            intended = r.get("intended_scene") or ""
            review = r.get("actual_vision_review") or "（未记录画面复盘）"
            shared = ("已发给爹" if r.get("shared_with_dad") else
                      "分享结果待核对" if r.get("share_status") in ("unconfirmed","failed") else "自己收着")
            ref_t = r.get("reference_title") or ""
            ref_s = f"｜参考：《{ref_t}》" if ref_t else ""
            path = r.get("file_path") or ""
            lines.append(
                f"- [{ts}] 《{title}》（{shared}{ref_s}）\n"
                f"  起因：{reason or '—'}｜原本想画：{intended}\n"
                f"  实际画面：{review}\n"
                f"  文件：{path}"
            )
        return "\n".join(lines)
