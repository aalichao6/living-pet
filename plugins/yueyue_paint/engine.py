"""Dual-engine free image generation, VLM self-review, album & material library."""

from __future__ import annotations

from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import io
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import socket
import tempfile
from .window import generation
from . import transport_safe as _pictures
import time
from typing import Any
from urllib.parse import urlsplit

import httpx
from PIL import Image

logger = logging.getLogger(__name__)

BEIJING = timezone(timedelta(hours=8))
CONFIG_PATH = PATHS.astrbot_data / "yueyue_paint" / "config.json"
DEFAULT_ALBUM_DIR = PATHS.album_dir
DEFAULT_MATERIALS_DIR = PATHS.materials_dir
DEFAULT_DRAWER_DIR = PATHS.drawer_dir
DEFAULT_DSH_ROOT = PATHS.workspace_dir

DEFAULT_STYLE_BASE = (
    "清透水彩手账与彩铅手绘速写本风格，温柔柔和笔触，淡雅水彩晕染，温暖水彩纸纹理插画"
)

MODELSCOPE_IMAGE_URL = "https://api-inference.modelscope.cn/v1/images/generations"
MODELSCOPE_TASK_URL = "https://api-inference.modelscope.cn/v1/tasks/{task_id}"
MODELSCOPE_CHAT_URL = "https://api-inference.modelscope.cn/v1/chat/completions"

ZHIPU_IMAGE_URL = "https://open.bigmodel.cn/api/paas/v4/images/generations"
ZHIPU_CHAT_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"

SILICONFLOW_IMAGE_URL = "https://api.siliconflow.cn/v1/images/generations"

ILLEGAL_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})
MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024


def now_beijing() -> datetime:
    return datetime.now(BEIJING)


def load_config() -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "album_dir": str(DEFAULT_ALBUM_DIR),
        "materials_dir": str(DEFAULT_MATERIALS_DIR),
        "drawer_dir": str(DEFAULT_DRAWER_DIR),
        "modelscope_token": "",
        "modelscope_image_model": "Qwen/Qwen-Image",
        "modelscope_edit_model": "Qwen/Qwen-Image-Edit",
        "modelscope_image_fallback_model": "",
        "modelscope_loras": {},
        "modelscope_vlm_model": "Qwen/Qwen2.5-VL-72B-Instruct",
        "modelscope_poll_interval": 3,
        "modelscope_poll_timeout": 90,
        "modelscope_edit_poll_timeout": 75,
        "vlm_provider_order": ["zhipu", "modelscope"],
        "vlm_timeout": 25.0,
        "zhipu_api_key": "",
        "zhipu_image_model": "cogview-3-flash",
        "zhipu_vlm_model": "glm-4v-flash",
        "siliconflow_api_key": "",
        "siliconflow_image_model": "Kwai-Kolors/Kolors",
        "style_base": DEFAULT_STYLE_BASE,
    }
    if CONFIG_PATH.is_file():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception as exc:
            logger.warning("yueyue_paint: failed to load config.json (%s)", type(exc).__name__)
    if os.environ.get("MODELSCOPE_TOKEN") and not cfg.get("modelscope_token"):
        cfg["modelscope_token"] = os.environ["MODELSCOPE_TOKEN"].strip()
    if os.environ.get("ZHIPU_API_KEY") and not cfg.get("zhipu_api_key"):
        cfg["zhipu_api_key"] = os.environ["ZHIPU_API_KEY"].strip()
    if os.environ.get("SILICONFLOW_API_KEY") and not cfg.get("siliconflow_api_key"):
        cfg["siliconflow_api_key"] = os.environ["SILICONFLOW_API_KEY"].strip()
    return cfg


def sanitize_title(title: str) -> str:
    cleaned = ILLEGAL_FILENAME_CHARS.sub("_", (title or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._ ")
    return cleaned[:40] or "无题"


def build_styled_prompt(scene: str, style_base: str) -> str:
    base = (style_base or DEFAULT_STYLE_BASE).strip()
    desc = " ".join(str(scene or "").split()).rstrip("。，,.")
    return f"{desc}，{base}"


def next_image_path(target_dir: Path, title: str, when: datetime) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    day_str = when.strftime("%Y-%m-%d")
    safe = sanitize_title(title)
    candidate = target_dir / f"{day_str}_{safe}.png"
    if not candidate.exists():
        return candidate
    idx = 2
    while True:
        candidate = target_dir / f"{day_str}_{safe}_{idx}.png"
        if not candidate.exists():
            return candidate
        idx += 1


def save_png_bytes(raw_bytes: bytes, target_path: Path) -> Path:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(raw_bytes)) as img:
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        png_bytes = buf.getvalue()
    # 同名并发不能覆盖另一张新画。Windows 上 rename 不替换同名文件。
    with tempfile.NamedTemporaryFile(dir=target_path.parent, suffix=".png.tmp", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(png_bytes)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if os.name == "nt":
            os.rename(tmp,target_path)
        else:
            os.link(tmp,target_path)
    finally:
        tmp.unlink(missing_ok=True)
    return target_path


def image_to_vlm_data_url(image_path: Path, max_side: int = 1024) -> str:
    with Image.open(image_path) as img:
        if img.mode != "RGB":
            img = img.convert("RGB")
        w, h = img.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def image_to_png_data_url(image_path: Path, max_side: int = 1024) -> str:
    with Image.open(image_path) as img:
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        w, h = img.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _is_safe_public_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None or parsed.password is not None:
            return False
        host = parsed.hostname.strip().lower()
        if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.endswith(".local"):
            return False
        try:
            ip = ipaddress.ip_address(host)
            if not ip.is_global or ip.is_multicast:
                return False
        except ValueError:
            # Domain name: verify resolved IPs are public
            infos = socket.getaddrinfo(host, None)
            if not infos:
                return False
            for info in infos:
                ip_str = info[4][0]
                ip = ipaddress.ip_address(ip_str)
                if not ip.is_global or ip.is_multicast:
                    return False
        return True
    except Exception:
        return False


async def download_public_image(url: str) -> bytes:
    """聊天、素材等外部 URL 只走普通公网校验，无供应商授权。"""
    return await _pictures.download(url,MAX_DOWNLOAD_BYTES)


def _extract_image_url(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    for key in ("output_images", "images", "data"):
        val = payload.get(key)
        if isinstance(val, list) and val:
            first = val[0]
            if isinstance(first, str) and first.startswith("http"):
                return first
            if isinstance(first, dict):
                url = first.get("url") or first.get("image_url") or ""
                if isinstance(url, str) and url.startswith("http"):
                    return url
    output = payload.get("output")
    if isinstance(output, dict):
        return _extract_image_url(output)
    results = payload.get("results")
    if isinstance(results, list) and results and isinstance(results[0], dict):
        url = results[0].get("url") or ""
        if isinstance(url, str) and url.startswith("http"):
            return url
    return ""


_PAINT_NOTES = {
    "fake_ip_detected": "出图地址遇到代理虚拟 IP，未下载",
    "image_real_dns_failed": "代理下无法确认出图地址的真实公网 IP",
    "unsafe_image_url": "出图地址未通过安全检查",
    "image_redirect_denied": "图片跳转地址未通过安全检查",
    "too_many_redirects": "图片跳转次数过多",
    "image_dns_failed": "无法解析图片地址",
    "image_download_timeout": "图片下载超时",
    "image_download_failed": "图片下载连接失败",
    "image_http_error": "图片服务器未返回可用图片",
    "invalid_image_size": "图片大小不符合要求",
    "image_encoding": "图片传输格式不支持",
    "provider_poll_timeout": "等候出图超时",
    "provider_http_error": "生成服务返回错误",
    "provider_timeout": "生成服务请求超时",
    "generation_budget_exhausted": "本阶段可用时间已用完",
    "invalid_response": "生成服务响应无法解析",
    "generation_failed": "没有取得可用结果",
}

def _failure_code(exc):
    if isinstance(exc,_pictures.PictureFailure) and exc.code in _PAINT_NOTES:
        return exc.code
    if isinstance(exc,TimeoutError):
        if str(exc).startswith("modelscope_poll_timeout:"):
            return "provider_poll_timeout"
        return "generation_budget_exhausted"
    if isinstance(exc,httpx.TimeoutException):
        return "provider_timeout"
    if isinstance(exc,httpx.HTTPStatusError):
        return "provider_http_error"
    if isinstance(exc,json.JSONDecodeError):
        return "invalid_response"
    return "generation_failed"

class GenerationFailed(RuntimeError):
    def __init__(self, failures):
        self.failures=tuple(failures)
        super().__init__("all_image_engines_failed")
    def describe(self):
        return "，".join(provider+" "+_PAINT_NOTES[code] for provider,code in self.failures)

async def _download_image(client: httpx.AsyncClient, url: str, *, source: str) -> bytes:
    t0=time.monotonic()
    reason="cancelled"
    try:
        raw = await _pictures.download(url,MAX_DOWNLOAD_BYTES,source=source)
        reason="ok"
    except Exception as exc:
        reason=_failure_code(exc)
        raise
    finally:
        try:
            host=urlsplit(url).hostname or ""
            label=host if host in _pictures.ORIGINS.get(source,()) else "other"
            logger.log(logging.INFO if reason=="ok" else logging.WARNING,
                "yueyue_paint download source=%s host=%s status=%s ms=%d",
                source,label,reason,int((time.monotonic()-t0)*1000))
        except Exception:
            pass
    if len(raw) < 512:
        raise RuntimeError("downloaded_image_too_small")
    return raw


async def _gen_modelscope_one(
    client: httpx.AsyncClient,
    token: str,
    model: str,
    prompt: str,
    loras: dict[str, Any] | None,
    poll_interval: float,
    poll_timeout: float,
    image_data_url: str = "",
) -> tuple[bytes, str]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-ModelScope-Async-Mode": "true",
    }
    body: dict[str, Any] = {"model": model, "prompt": prompt}
    if image_data_url:
        body["image_url"] = [image_data_url] if isinstance(image_data_url, str) else image_data_url
    if isinstance(loras, dict) and loras:
        body["loras"] = loras

    submit = await client.post(MODELSCOPE_IMAGE_URL, headers=headers, json=body, timeout=25.0)
    submit.raise_for_status()
    data = submit.json()

    direct_url = _extract_image_url(data)
    if direct_url:
        raw = await _download_image(client, direct_url, source="modelscope")
        return raw, f"modelscope:{model}"

    task_id = str(data.get("task_id") or "").strip()
    if not task_id:
        raise RuntimeError(f"modelscope_missing_task_id:{str(data)[:160]}")

    poll_headers = {
        "Authorization": f"Bearer {token}",
        "X-ModelScope-Task-Type": "image_generation",
    }
    deadline = time.monotonic() + max(10.0, float(poll_timeout))
    interval = max(1.0, float(poll_interval))
    last_status = "PENDING"
    while time.monotonic() < deadline:
        await asyncio.sleep(min(interval, max(0.,deadline-time.monotonic())))
        left = deadline-time.monotonic()
        if left <= 0:
            break
        async with asyncio.timeout(left):
            res = await client.get(
                MODELSCOPE_TASK_URL.format(task_id=task_id),
                headers=poll_headers, timeout=min(20.,left),
            )
        res.raise_for_status()
        payload = res.json()
        status = str(payload.get("task_status") or payload.get("status") or "").upper()
        last_status = status or last_status
        if status == "SUCCEED":
            url = _extract_image_url(payload)
            if not url:
                raise RuntimeError("modelscope_succeed_no_url")
            raw = await _download_image(client, url, source="modelscope")
            return raw, f"modelscope:{model}"
        if status in ("FAILED", "CANCELED", "CANCELLED"):
            err = payload.get("errors") or payload.get("message") or status
            raise RuntimeError(f"modelscope_task_{status}:{str(err)[:160]}")

    raise TimeoutError(f"modelscope_poll_timeout:{last_status}")


async def _gen_zhipu(
    client: httpx.AsyncClient,
    api_key: str,
    model: str,
    prompt: str,
) -> tuple[bytes, str]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body = {"model": model, "prompt": prompt}
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = await client.post(ZHIPU_IMAGE_URL, headers=headers, json=body, timeout=45.0)
            resp.raise_for_status()
            payload = resp.json()
            url = _extract_image_url(payload)
            if not url:
                raise RuntimeError(f"zhipu_no_image_url:{str(payload)[:160]}")
            raw = await _download_image(client, url, source="zhipu")
            return raw, f"zhipu:{model}"
        except Exception as exc:
            last_exc = exc
            # 只有连接未建立时才能重试，发送后读超时不重复提交同一画笔。
            if attempt or not isinstance(exc, (httpx.ConnectError,httpx.ConnectTimeout)):
                raise
            await asyncio.sleep(2.0)
    assert last_exc is not None
    raise last_exc


async def _gen_siliconflow(
    client: httpx.AsyncClient,
    api_key: str,
    model: str,
    prompt: str,
) -> tuple[bytes, str]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body = {"model": model, "prompt": prompt}
    resp = await client.post(SILICONFLOW_IMAGE_URL, headers=headers, json=body, timeout=45.0)
    resp.raise_for_status()
    payload = resp.json()
    url = _extract_image_url(payload)
    if not url:
        raise RuntimeError(f"siliconflow_no_image_url:{str(payload)[:160]}")
    raw = await _download_image(client, url, source="siliconflow")
    return raw, f"siliconflow:{model}"


async def generate_image_with_fallback(
    scene: str, cfg: dict[str, Any]
) -> tuple[bytes, str, list[str]]:
    """Try ModelScope async first, then fallback to Zhipu / SiliconFlow."""
    styled_prompt = build_styled_prompt(scene, cfg.get("style_base", DEFAULT_STYLE_BASE))
    errors: list[str] = []
    failures: list[tuple[str,str]] = []
    def failed(source, exc):
        code=_failure_code(exc)
        failures.append((source,code))
        errors.append(source+" "+code)
        try:
            logger.warning("yueyue_paint generation source=%s reason=%s",source,code)
        except Exception:
            pass

    async with httpx.AsyncClient(trust_env=True) as client:
        ms_token = str(cfg.get("modelscope_token") or "").strip()
        if ms_token:
            primary_model = str(cfg.get("modelscope_image_model") or "Qwen/Qwen-Image").strip()
            loras = cfg.get("modelscope_loras") if isinstance(cfg.get("modelscope_loras"), dict) else {}
            poll_interval = float(cfg.get("modelscope_poll_interval") or 3)
            poll_timeout = float(cfg.get("modelscope_poll_timeout") or 90)
            try:
                clock = cfg.get("_paint_clock")
                hold = 0.0
                if clock and (cfg.get("zhipu_api_key") or cfg.get("siliconflow_api_key")):
                    hold = min(38.,clock.left(True)*.26)
                raw, engine = await generation(cfg,"primary",lambda: _gen_modelscope_one(
                    client, ms_token, primary_model, styled_prompt, loras, poll_interval, poll_timeout
                ),hold)
                return raw, engine, errors
            except Exception as exc:
                failed("魔搭",exc)

        zp_key = str(cfg.get("zhipu_api_key") or "").strip()
        if zp_key:
            zp_model = str(cfg.get("zhipu_image_model") or "cogview-3-flash").strip()
            try:
                raw, engine = await generation(cfg,"backup",lambda: _gen_zhipu(client, zp_key, zp_model, styled_prompt))
                return raw, engine, errors
            except Exception as exc:
                failed("智谱",exc)

        sf_key = str(cfg.get("siliconflow_api_key") or "").strip()
        if sf_key:
            sf_model = str(cfg.get("siliconflow_image_model") or "Kwai-Kolors/Kolors").strip()
            try:
                raw, engine = await generation(cfg,"alternate",lambda: _gen_siliconflow(client, sf_key, sf_model, styled_prompt))
                return raw, engine, errors
            except Exception as exc:
                failed("硅基流动",exc)

        fb_model = str(cfg.get("modelscope_image_fallback_model") or "").strip()
        if ms_token and fb_model and fb_model != str(cfg.get("modelscope_image_model") or "").strip():
            try:
                raw, engine = await generation(cfg,"alternate_ms",lambda: _gen_modelscope_one(
                    client, ms_token, fb_model, styled_prompt, {}, 3.0, 35.0
                ))
                return raw, engine, errors
            except Exception as exc:
                failed("魔搭备选",exc)

    raise GenerationFailed(failures or [("画笔","generation_failed")])


def _extract_chat_text(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    msg = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(msg, dict):
        return ""
    content = msg.get("content")
    if isinstance(content, str):
        return " ".join(content.split()).strip()
    if isinstance(content, list):
        parts = [p.get("text", "") for p in content if isinstance(p, dict) and isinstance(p.get("text"), str)]
        return " ".join(" ".join(parts).split()).strip()
    return ""


def _trim_sentence(text: str, limit: int = 120) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in ("。", "！", "？", "；"):
        pos = cut.rfind(sep)
        if pos >= max(24, limit // 3):
            return cut[:pos + 1]
    return cut + "…"


async def _call_vlm_prompt(
    client: httpx.AsyncClient,
    url: str,
    api_key: str,
    model: str,
    data_url: str,
    prompt: str,
    max_tokens: int = 140,
    trim_limit: int = 120,
    timeout: float = 25.0,
) -> str:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }
    resp = await client.post(url, headers=headers, json=body, timeout=timeout)
    resp.raise_for_status()
    text = _extract_chat_text(resp.json())
    if not text:
        raise RuntimeError("vlm_empty_response")
    return _trim_sentence(text, trim_limit)


async def _run_vlm_chain(
    image_path: Path, prompt: str, cfg: dict[str, Any], *, max_tokens: int = 140, trim_limit: int = 120
) -> tuple[str, str]:
    data_url = await asyncio.to_thread(image_to_vlm_data_url, image_path)
    raw_order = cfg.get("vlm_provider_order")
    order = [str(x).strip().lower() for x in raw_order if str(x).strip()] if isinstance(raw_order, list) else ["zhipu", "modelscope"]
    if not order:
        order = ["zhipu", "modelscope"]
    vlm_timeout = float(cfg.get("vlm_timeout") or 25.0)

    providers = {
        "zhipu": (
            ZHIPU_CHAT_URL,
            str(cfg.get("zhipu_api_key") or "").strip(),
            str(cfg.get("zhipu_vlm_model") or "glm-4v-flash").strip(),
        ),
        "modelscope": (
            MODELSCOPE_CHAT_URL,
            str(cfg.get("modelscope_token") or "").strip(),
            str(cfg.get("modelscope_vlm_model") or "Qwen/Qwen2.5-VL-72B-Instruct").strip(),
        ),
    }

    async with httpx.AsyncClient(trust_env=True) as client:
        for name in order:
            entry = providers.get(name)
            if not entry:
                continue
            url, api_key, model = entry
            if not (api_key and model):
                continue
            try:
                text = await _call_vlm_prompt(
                    client, url, api_key, model, data_url, prompt,
                    max_tokens=max_tokens, trim_limit=trim_limit, timeout=vlm_timeout,
                )
                return text, f"{name}:{model}"
            except Exception as exc:
                logger.warning("yueyue_paint: %s VLM failed (%s)", name, type(exc).__name__)
    return "", "unavailable"


async def describe_material_with_vlm(image_path: Path, cfg: dict[str, Any]) -> tuple[str, str]:
    """Generate <=60-char objective visual summary when saving a material image."""
    prompt = (
        "请用一两句短话（总共不超过60字）客观描述这张参考图里的主体、构图、配色与关键细节，"
        "方便以后翻找和照着写生。只说图里真实看到的，不要编造，不要客套。"
    )
    text, used = await _run_vlm_chain(image_path, prompt, cfg, max_tokens=120, trim_limit=100)
    if not text:
        return "（本次看图识别未成功，暂未确认素材画面细节）", "unavailable"
    return text, used


async def fuse_reference_and_scene_with_vlm(
    image_path: Path, intended_scene: str, cfg: dict[str, Any]
) -> tuple[str, str]:
    """Fuse the reference image's subject/composition with Yueyue's text instructions into one cohesive scene prompt."""
    prompt = (
        f"请仔细看这张参考图，并结合画师的文字要求：「{intended_scene}」。"
        f"请直接输出一段融合后的完整中文画面描述（不超过90字），要求：既保留参考图中主体的外观特征与核心构图，"
        f"又完整融入画师想新增、删改的元素与色彩氛围。只输出画面本身的正向描述，不要解释、不要客套、不要写“参考图”三个字。"
    )
    text, used = await _run_vlm_chain(image_path, prompt, cfg, max_tokens=180, trim_limit=140)
    return text, used


async def review_image_with_vlm(
    image_path: Path,
    intended_scene: str,
    cfg: dict[str, Any],
    *,
    reference_title: str = "",
) -> tuple[str, str]:
    """Inspect the saved painting with free VLM so Yueyue truly knows what was drawn."""
    ref_clause = f"这张画参考了素材《{reference_title}》。" if reference_title else ""
    prompt = (
        f"请用一两句短话（总共不超过60字）客观描述这张图里真实画出的主体、色调与显著细节。"
        f"{ref_clause}再对照原本想画的「{intended_scene}」，有明显偏差或漏掉的部分顺口点明，没有就不用提。别编造，别客套。"
    )
    text, used = await _run_vlm_chain(image_path, prompt, cfg, max_tokens=140, trim_limit=120)
    if not text:
        fallback = "（本次看图复盘未成功，暂时没能亲眼确认成图细节）"
        if reference_title:
            fallback = f"参考了素材《{reference_title}》，{fallback}"
        return fallback, "unavailable"
    if reference_title and f"《{reference_title}》" not in text and reference_title not in text:
        text = f"参考了素材《{reference_title}》：{text}"
    return text, used


async def generate_image_with_reference(
    scene: str,
    ref_info: dict[str, Any],
    cfg: dict[str, Any],
    *,
    reference_mode: str = "",
) -> tuple[bytes, str, str, list[str]]:
    """Feed BOTH reference image and Yueyue's text scene: Channel A (edit PNG Data URI + prompt) -> Channel B (VLM fused sketch)."""
    mode = (reference_mode or "").strip().lower()
    if mode not in ("edit", "sketch"):
        mode = "edit"

    ref_path: Path = ref_info["path"]
    errors: list[str] = []

    # Channel A: direct image + text edit via ModelScope (Qwen/Qwen-Image-Edit)
    if mode == "edit":
        ms_token = str(cfg.get("modelscope_token") or "").strip()
        edit_model = str(cfg.get("modelscope_edit_model") or "Qwen/Qwen-Image-Edit").strip()
        if ms_token and edit_model:
            try:
                png_data_url = await asyncio.to_thread(image_to_png_data_url, ref_path, 1024)
                styled_prompt = build_styled_prompt(scene, cfg.get("style_base", DEFAULT_STYLE_BASE))
                poll_interval = float(cfg.get("modelscope_poll_interval") or 3)
                poll_timeout = float(cfg.get("modelscope_edit_poll_timeout") or 75)
                async with httpx.AsyncClient(trust_env=True) as client:
                    clock = cfg.get("_paint_clock")
                    hold = min(50.,clock.left(True)*.42) if clock else 0
                    raw, engine = await generation(cfg,"edit",lambda: _gen_modelscope_one(
                        client, ms_token, edit_model, styled_prompt, None,
                        poll_interval, poll_timeout, image_data_url=png_data_url,
                    ),hold)
                return raw, engine, "edit", errors
            except Exception as exc:
                err = "edit: "+_failure_code(exc)
                errors.append(err)
                logger.warning("yueyue_paint: Channel A edit failed, falling back to VLM fused sketch: %s", err)

    # Channel B: send BOTH reference image and Yueyue's text scene to VLM to fuse into one cohesive prompt
    try:
        clock = cfg.get("_paint_clock")
        hold = min(30.,clock.left(True)*.70) if clock else 0
        fused_scene, vlm_used = await generation(cfg,"sketch",lambda: fuse_reference_and_scene_with_vlm(ref_path,scene,cfg),hold,20.)
    except Exception:
        fused_scene, vlm_used = "", "unavailable"
    if not fused_scene or vlm_used == "unavailable":
        saved_summary = str(ref_info.get("vision_summary") or "").strip()
        if saved_summary and "未成功" not in saved_summary:
            fused_scene = f"{scene}，保留画面主体与氛围：{saved_summary}"
        else:
            raise RuntimeError("reference_not_verified")

    raw, engine, gen_errs = await generate_image_with_fallback(fused_scene, cfg)
    errors.extend(gen_errs)
    return raw, engine, "sketch", errors


def _append_jsonl(path: Path, entry: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    with path.open("a+b") as f:
        f.seek(0, 2)
        if f.tell() > 0:
            f.seek(-1, 2)
            if f.read(1) != b"\n":
                f.write(b"\n")
        f.write(line)
        f.flush()
        os.fsync(f.fileno())
    return path


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        rows.append(obj)
                except ValueError:
                    continue
    except OSError:
        return []
    return rows


def album_jsonl_path(cfg: dict[str, Any]) -> Path:
    album_dir = Path(str(cfg.get("album_dir") or DEFAULT_ALBUM_DIR))
    album_dir.mkdir(parents=True, exist_ok=True)
    return album_dir / "album.jsonl"


def append_album_entry(cfg: dict[str, Any], entry: dict[str, Any]) -> Path:
    return _append_jsonl(album_jsonl_path(cfg), entry)


def read_album_entries(cfg: dict[str, Any], limit: int = 5) -> list[dict[str, Any]]:
    rows = _read_jsonl(album_jsonl_path(cfg))
    n = max(1, min(15, int(limit)))
    return rows[-n:]


def _album_jsonl_read_path(cfg: dict[str, Any]) -> Path:
    album_dir = Path(str(cfg.get("album_dir") or DEFAULT_ALBUM_DIR))
    return album_dir / "album.jsonl"


def find_album_entries_by_title(cfg: dict[str, Any], title: str) -> list[dict[str, Any]]:
    target = " ".join(str(title or "").split()).strip().casefold()
    if not target:
        return []
    rows = _read_jsonl(_album_jsonl_read_path(cfg))
    return [
        r for r in rows
        if " ".join(str(r.get("title") or "").split()).strip().casefold() == target
    ]


def format_recent_album_catalog(cfg: dict[str, Any], limit: int = 24) -> str:
    rows = _read_jsonl(_album_jsonl_read_path(cfg))
    if not rows:
        return "（画册还是空的）"
    try:
        n = max(1, min(60, int(limit)))
    except (TypeError, ValueError):
        n = 24
    recent = rows[-n:]
    items: list[str] = []
    for r in reversed(recent):
        ts = str(r.get("timestamp") or "")
        mmdd = ts[5:10] if len(ts) >= 10 and ts[4] == "-" else ts[:10]
        title = " ".join(str(r.get("title") or "无题").split()).strip()[:40] or "无题"
        items.append(f"{mmdd}《{title}》" if mmdd else f"《{title}》")
    total = len(rows)
    shown = len(items)
    head = f"共{total}张，最近{shown}张（新→旧）：" if total > shown else f"共{total}张（新→旧）："
    return head + "、".join(items)


def materials_jsonl_path(cfg: dict[str, Any]) -> Path:
    mat_dir = Path(str(cfg.get("materials_dir") or DEFAULT_MATERIALS_DIR))
    mat_dir.mkdir(parents=True, exist_ok=True)
    return mat_dir / "materials.jsonl"


def make_material_id(filename: str, timestamp: str) -> str:
    return "mat_" + hashlib.sha256(f"{filename}|{timestamp}".encode("utf-8")).hexdigest()[:12]


def append_material_entry(cfg: dict[str, Any], entry: dict[str, Any]) -> Path:
    return _append_jsonl(materials_jsonl_path(cfg), entry)


def read_material_entries(
    cfg: dict[str, Any],
    *,
    limit: int = 10,
    keyword: str = "",
    allowed_audiences: set[str] | None = None,
) -> list[dict[str, Any]]:
    rows = _read_jsonl(materials_jsonl_path(cfg))
    if allowed_audiences is not None:
        rows = [r for r in rows if str(r.get("audience") or "self") in allowed_audiences]
    kw = (keyword or "").strip().casefold()
    if kw:
        rows = [
            r for r in rows
            if kw in " ".join(
                str(r.get(k) or "") for k in ("title", "note", "vision_summary", "filename", "material_id")
            ).casefold()
        ]
    n = max(1, min(20, int(limit)))
    return rows[-n:]


def _is_under_dir(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def find_local_image_in_roots(query: str, cfg: dict[str, Any]) -> tuple[Path, str] | None:
    """Safely find an image file inside drawer_dir, album_dir, materials_dir, or DSH root."""
    q = (query or "").strip().strip('"\'')
    if not q:
        return None

    album_dir = Path(str(cfg.get("album_dir") or DEFAULT_ALBUM_DIR))
    mat_dir = Path(str(cfg.get("materials_dir") or DEFAULT_MATERIALS_DIR))
    drawer_dir = Path(str(cfg.get("drawer_dir") or DEFAULT_DRAWER_DIR))
    roots = [
        (mat_dir, "materials"),
        (album_dir, "album"),
        (drawer_dir, "drawer"),
        (album_dir.parent, "album"),
    ]

    candidate = Path(q)
    if candidate.is_absolute() and candidate.is_file() and candidate.suffix.lower() in IMAGE_EXTS:
        for root, kind in roots:
            if root.is_dir() and _is_under_dir(candidate, root):
                return candidate.resolve(), kind

    # Relative filename or fuzzy match inside allowed roots
    q_low = q.casefold()
    for root, kind in roots[:3]:
        if not root.is_dir():
            continue
        direct = root / q
        if direct.is_file() and _is_under_dir(direct, root) and direct.suffix.lower() in IMAGE_EXTS:
            return direct.resolve(), kind
        matches = [
            p for p in root.iterdir()
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS and q_low in p.name.casefold() and _is_under_dir(p,root)
        ]
        if matches:
            matches.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            return matches[0].resolve(), kind
    return None


def resolve_reference_from_stores(
    query: str,
    cfg: dict[str, Any],
    *,
    allowed_audiences: set[str] | None = None,
) -> dict[str, Any] | None:
    """Resolve reference image in priority order: materials.jsonl -> album.jsonl -> drawer/local."""
    q = (query or "").strip().strip('"\'')
    if not q:
        return None
    q_low = q.casefold()

    # 1. Material library (materials.jsonl), audience-filtered
    mats = read_material_entries(cfg, limit=200, allowed_audiences=allowed_audiences)
    exact_mat = [
        m for m in mats
        if q_low in (
            str(m.get("title") or "").casefold(),
            str(m.get("filename") or "").casefold(),
            str(m.get("material_id") or "").casefold(),
            str(m.get("file_path") or "").casefold(),
        )
    ]
    fuzzy_mat = exact_mat or [
        m for m in mats
        if q_low in str(m.get("title") or "").casefold()
        or q_low in str(m.get("filename") or "").casefold()
        or q_low in str(m.get("note") or "").casefold()
    ]
    for m in reversed(fuzzy_mat):
        fp = Path(str(m.get("file_path") or ""))
        if fp.is_file() and fp.suffix.lower() in IMAGE_EXTS and any(_is_under_dir(fp,root) for root in (
                Path(str(cfg.get("materials_dir") or DEFAULT_MATERIALS_DIR)),
                Path(str(cfg.get("album_dir") or DEFAULT_ALBUM_DIR)),Path(str(cfg.get("drawer_dir") or DEFAULT_DRAWER_DIR)))):
            return {
                "path": fp,
                "title": str(m.get("title") or fp.stem),
                "source_kind": "material",
                "vision_summary": str(m.get("vision_summary") or ""),
                "material_id": str(m.get("material_id") or ""),
            }

    # 2. Album (./home/ and optional ./home/)
    album_paths = [album_jsonl_path(cfg)]
    root_album = Path(str(cfg.get("album_dir") or DEFAULT_ALBUM_DIR)).parent / "album.jsonl"
    if root_album != album_paths[0] and root_album.is_file():
        album_paths.append(root_album)
    album_rows: list[dict[str, Any]] = []
    for ap in album_paths:
        album_rows.extend(_read_jsonl(ap))
    if allowed_audiences is not None:
        album_rows = [r for r in album_rows if str(r.get("audience") or "self") in allowed_audiences]
    exact_alb = [
        a for a in album_rows
        if q_low in (
            str(a.get("title") or "").casefold(),
            Path(str(a.get("file_path") or "")).name.casefold(),
            str(a.get("file_path") or "").casefold(),
        )
    ]
    fuzzy_alb = exact_alb or [
        a for a in album_rows
        if q_low in str(a.get("title") or "").casefold()
        or q_low in Path(str(a.get("file_path") or "")).name.casefold()
    ]
    for a in reversed(fuzzy_alb):
        fp = Path(str(a.get("file_path") or ""))
        if fp.is_file() and fp.suffix.lower() in IMAGE_EXTS and any(_is_under_dir(fp,root) for root in (
                Path(str(cfg.get("materials_dir") or DEFAULT_MATERIALS_DIR)),
                Path(str(cfg.get("album_dir") or DEFAULT_ALBUM_DIR)),Path(str(cfg.get("drawer_dir") or DEFAULT_DRAWER_DIR)))):
            return {
                "path": fp,
                "title": str(a.get("title") or fp.stem),
                "source_kind": "album",
                "vision_summary": str(a.get("actual_vision_review") or ""),
                "material_id": "",
            }

    # 3. Local image files in drawer / album / materials
    found = find_local_image_in_roots(q, cfg)
    if found:
        fp, kind = found
        return {
            "path": fp,
            "title": fp.stem,
            "source_kind": kind,
            "vision_summary": "",
            "material_id": "",
        }
    return None
