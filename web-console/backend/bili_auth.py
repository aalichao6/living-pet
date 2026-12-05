"""Local Bilibili login (official Web QR / Cookie paste) and UID binding manager.

Stores credentials strictly inside gitignored `runtime/astrbot/data/bili/cookie.json`
and `owner-contact.json`, never echoing raw `SESSDATA` or `bili_jct` back to the UI.
"""

from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit
import uuid

import aiohttp

from core import config_loader

BILI_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)
BILI_HEADERS = {
    "User-Agent": BILI_UA,
    "Referer": "https://www.bilibili.com/",
    "Origin": "https://www.bilibili.com",
}
ALLOWED_COOKIE_KEYS = (
    "SESSDATA",
    "bili_jct",
    "DedeUserID",
    "DedeUserID__ckMd5",
    "sid",
    "buvid3",
    "b_nut",
    "buvid4",
    "LIVE_BUVID",
)
VALID_MODES = ("enabled", "verify", "off")


def _bili_dir() -> Path:
    _, paths, _, _ = config_loader.get_bundle()
    d = paths.astrbot_data / "bili"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cookie_path() -> Path:
    return _bili_dir() / "cookie.json"


def _binding_path() -> Path:
    return _bili_dir() / "owner-contact.json"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _positive_uid(val: Any) -> str:
    s = str(val or "").strip()
    return s if re.fullmatch(r"[1-9][0-9]{0,19}", s) else ""


def _render_qr_data_url(text: str) -> str:
    """Render QR code locally as PNG base64 data URL (zero third-party QR servers)."""
    try:
        import qrcode  # type: ignore

        qr = qrcode.QRCode(box_size=6, border=2)
        qr.add_data(text)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"
    except Exception:
        return ""


def parse_raw_cookie_string(raw: str) -> dict[str, str]:
    """Parse browser `Cookie:` header string into clean Bilibili cookie dict."""
    text = (raw or "").strip()
    if text.lower().startswith("cookie:"):
        text = text.split(":", 1)[1].strip()
    found: dict[str, str] = {}
    for part in re.split(r"[;\r\n]+", text):
        piece = part.strip()
        if "=" not in piece:
            continue
        k, v = piece.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"')
        if k in ALLOWED_COOKIE_KEYS and v:
            found[k] = v
    return found


async def _fetch_buvid_fallback(session: aiohttp.ClientSession) -> dict[str, str]:
    """Fetch official Bilibili device fingerprint (buvid3/buvid4) to prevent 412 on search."""
    out: dict[str, str] = {}
    try:
        async with session.get("https://api.bilibili.com/x/frontend/finger/spi", headers=BILI_HEADERS) as resp:
            if resp.status == 200:
                payload = await resp.json()
                data = payload.get("data") or {}
                if data.get("b_3"):
                    out["buvid3"] = str(data["b_3"])
                if data.get("b_4"):
                    out["buvid4"] = str(data["b_4"])
    except Exception:
        pass
    return out


def _sync_uid_to_settings(*, sender_uid: str = "", receiver_uid: str = "") -> None:
    if not sender_uid and not receiver_uid:
        return
    try:
        cfg, _, _, _ = config_loader.get_bundle()
        ident = cfg.setdefault("identity", {})
        changed = False
        if sender_uid and ident.get("bili_self_uid") != sender_uid:
            ident["bili_self_uid"] = sender_uid
            changed = True
        if receiver_uid and ident.get("bili_owner_uid") != receiver_uid:
            ident["bili_owner_uid"] = receiver_uid
            changed = True
        if changed:
            _atomic_write_json(config_loader.USER_SETTINGS_PATH, cfg)
            config_loader.reload_all()
    except Exception:
        pass


def save_binding(
    *,
    sender_uid: str = "",
    receiver_uid: str = "",
    dm: str = "enabled",
    mention: str = "enabled",
) -> dict[str, Any]:
    existing = _read_json(_binding_path())
    s_uid = _positive_uid(sender_uid) or _positive_uid(existing.get("sender_uid")) or _positive_uid(_read_json(_cookie_path()).get("DedeUserID"))
    r_uid = _positive_uid(receiver_uid) or _positive_uid(existing.get("receiver_uid"))

    if not s_uid:
        raise ValueError("缺少角色 B 站账号 UID（请先扫码/保存 Cookie，或手动填写角色 B 站 UID）")
    if not r_uid:
        raise ValueError("请填写主人 B 站账号 UID（纯数字）")
    if s_uid == r_uid:
        raise ValueError("角色 B 站 UID 与主人 B 站 UID 不能相同（否则无法给主人发私信或 @）")

    dm_mode = dm if dm in VALID_MODES else "enabled"
    mention_mode = mention if mention in VALID_MODES else "enabled"
    device_id = str(existing.get("dm_device_id") or "").upper()
    if not re.fullmatch(r"[0-9A-F-]{36}", device_id):
        device_id = str(uuid.uuid4()).upper()

    payload = {
        "sender_uid": s_uid,
        "receiver_uid": r_uid,
        "dm_device_id": device_id,
        "dm": dm_mode,
        "mention": mention_mode,
    }
    _atomic_write_json(_binding_path(), payload)
    _sync_uid_to_settings(sender_uid=s_uid, receiver_uid=r_uid)
    return {"ok": True, "binding": payload}


async def generate_qr() -> dict[str, Any]:
    timeout = aiohttp.ClientTimeout(total=12)
    async with aiohttp.ClientSession(timeout=timeout) as sess:
        async with sess.get(
            "https://passport.bilibili.com/x/passport-login/web/qrcode/generate",
            headers=BILI_HEADERS,
        ) as resp:
            if resp.status != 200:
                raise RuntimeError(f"B 站二维码接口返回 HTTP {resp.status}")
            payload = await resp.json()
    if payload.get("code") != 0:
        raise RuntimeError(f"生成二维码失败：{payload.get('message') or payload.get('code')}")
    data = payload.get("data") or {}
    url = str(data.get("url") or "")
    qrcode_key = str(data.get("qrcode_key") or "")
    if not url or not qrcode_key:
        raise RuntimeError("B 站未返回有效的二维码参数")
    return {
        "ok": True,
        "qrcode_key": qrcode_key,
        "url": url,
        "qr_image": _render_qr_data_url(url),
    }


async def poll_qr(qrcode_key: str) -> dict[str, Any]:
    key = str(qrcode_key or "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{16,64}", key):
        raise ValueError("无效的 qrcode_key")

    timeout = aiohttp.ClientTimeout(total=12)
    async with aiohttp.ClientSession(timeout=timeout) as sess:
        async with sess.get(
            "https://passport.bilibili.com/x/passport-login/web/qrcode/poll",
            params={"qrcode_key": key},
            headers=BILI_HEADERS,
        ) as resp:
            if resp.status != 200:
                raise RuntimeError(f"轮询接口返回 HTTP {resp.status}")
            payload = await resp.json()
            data = payload.get("data") or {}
            code = int(data.get("code", -1))
            msg = str(data.get("message") or "")

            if code == 86101:
                return {"ok": True, "state": "waiting", "code": code, "message": "等待手机 B 站扫码…"}
            if code == 86090:
                return {"ok": True, "state": "scanned", "code": code, "message": "已扫码，请在手机上点击确认登录…"}
            if code == 86038:
                return {"ok": True, "state": "expired", "code": code, "message": "二维码已过期，请重新生成"}
            if code != 0:
                return {"ok": True, "state": "error", "code": code, "message": msg or f"登录状态码 {code}"}

            # Collect cookies from response cookies + redirect URL query params
            cookies: dict[str, str] = {}
            for name, morsel in resp.cookies.items():
                if name in ALLOWED_COOKIE_KEYS and morsel.value:
                    cookies[name] = morsel.value
            redir = str(data.get("url") or "")
            if redir:
                qs = parse_qs(urlsplit(redir).query)
                for name in ALLOWED_COOKIE_KEYS:
                    if name in qs and qs[name] and not cookies.get(name):
                        cookies[name] = qs[name][0]

            if not cookies.get("buvid3"):
                cookies.update({k: v for k, v in (await _fetch_buvid_fallback(sess)).items() if v})

    if not cookies.get("SESSDATA"):
        raise RuntimeError("扫码成功但未提取到 SESSDATA，请尝试浏览器 Cookie 粘贴方式")

    _atomic_write_json(_cookie_path(), cookies)
    uid = _positive_uid(cookies.get("DedeUserID"))
    _sync_uid_to_settings(sender_uid=uid)
    status = await get_status(verify_online=True)
    return {"ok": True, "state": "confirmed", "code": 0, "message": "B 站扫码登录成功！", "status": status}


async def save_manual_cookie(raw_cookie: str = "", fields: dict[str, Any] | None = None) -> dict[str, Any]:
    existing = _read_json(_cookie_path())
    parsed: dict[str, str] = {}
    if raw_cookie:
        parsed.update(parse_raw_cookie_string(raw_cookie))
    if isinstance(fields, dict):
        for k in ALLOWED_COOKIE_KEYS:
            v = str(fields.get(k) or "").strip()
            if v:
                parsed[k] = v

    merged = {k: str(v) for k, v in existing.items() if k in ALLOWED_COOKIE_KEYS and v}
    merged.update(parsed)

    if not merged.get("SESSDATA"):
        raise ValueError("未识别到有效的 SESSDATA，请从浏览器复制完整 Cookie（至少包含 SESSDATA、bili_jct、DedeUserID）")

    if not merged.get("buvid3"):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as sess:
                merged.update({k: v for k, v in (await _fetch_buvid_fallback(sess)).items() if v})
        except Exception:
            pass

    _atomic_write_json(_cookie_path(), merged)
    uid = _positive_uid(merged.get("DedeUserID"))
    _sync_uid_to_settings(sender_uid=uid)
    status = await get_status(verify_online=False)
    return {"ok": True, "message": "B 站 Cookie 已保存至本机忽略目录（不会上传 Git）", "status": status}


def logout() -> dict[str, Any]:
    cp = _cookie_path()
    removed = False
    if cp.is_file():
        cp.unlink()
        removed = True
    return {"ok": True, "removed": removed}


async def get_status(*, verify_online: bool = False) -> dict[str, Any]:
    c = _read_json(_cookie_path())
    b = _read_json(_binding_path())
    _, _, ids, _ = config_loader.get_bundle()

    has_sess = bool(c.get("SESSDATA"))
    has_csrf = bool(c.get("bili_jct"))
    has_buvid = bool(c.get("buvid3"))
    uid = _positive_uid(c.get("DedeUserID")) or ids.bili_self_uid

    online_verified = None
    uname = ""
    verify_note = ""

    if verify_online and has_sess:
        cookie_hdr = "; ".join(f"{k}={v}" for k, v in c.items() if isinstance(v, str) and v)
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as sess:
                async with sess.get(
                    "https://api.bilibili.com/x/web-interface/nav",
                    headers={**BILI_HEADERS, "Cookie": cookie_hdr},
                ) as resp:
                    payload = await resp.json()
                    data = payload.get("data") or {}
                    if payload.get("code") == 0 and data.get("isLogin"):
                        online_verified = True
                        uname = str(data.get("uname") or "")
                        mid = _positive_uid(data.get("mid"))
                        if mid:
                            uid = mid
                            if not c.get("DedeUserID"):
                                c["DedeUserID"] = mid
                                _atomic_write_json(_cookie_path(), c)
                            _sync_uid_to_settings(sender_uid=mid)
                    else:
                        online_verified = False
                        verify_note = "Cookie 已失效或未登录，请重新扫码或更新 Cookie"
        except Exception as exc:
            verify_note = f"联网校验失败：{type(exc).__name__}"

    return {
        "has_cookie_file": _cookie_path().is_file(),
        "has_sessdata": has_sess,
        "has_csrf": has_csrf,
        "has_buvid3": has_buvid,
        "uid": uid,
        "uname": uname,
        "online_verified": online_verified,
        "verify_note": verify_note,
        "binding": {
            "configured": bool(_positive_uid(b.get("sender_uid")) and _positive_uid(b.get("receiver_uid"))),
            "sender_uid": _positive_uid(b.get("sender_uid")) or uid,
            "receiver_uid": _positive_uid(b.get("receiver_uid")) or ids.bili_owner_uid,
            "dm": b.get("dm") or "enabled",
            "mention": b.get("mention") or "enabled",
        },
    }
