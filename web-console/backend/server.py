#!/usr/bin/env python3
"""Local HTTP server for the living-pet Web Management Console.

Bound to 127.0.0.1:13120 by default, guarded by loopback Origin check + per-session
CSRF token (`X-Console-Token`), and completely decoupled from AstrBot's LLM hot path.
"""

from __future__ import annotations

import argparse
import asyncio
import mimetypes
import os
from pathlib import Path
import secrets
import sys
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

REPO_ROOT = Path(os.environ.get("LIVING_PET_ROOT") or Path(__file__).resolve().parents[2]).resolve()
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
BACKEND_PARENT = Path(__file__).resolve().parents[1]
if str(BACKEND_PARENT) not in sys.path:
    sys.path.insert(0, str(BACKEND_PARENT))

from core import config_loader  # noqa: E402
from backend import bili_auth, services  # noqa: E402

DIST_DIR = Path(__file__).resolve().parents[1] / "dist"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _is_loopback_origin(origin: str) -> bool:
    if not origin:
        return True
    try:
        host = (urlsplit(origin).hostname or "").lower()
        return host in LOOPBACK_HOSTS
    except Exception:
        return False


@web.middleware
async def security_and_error_middleware(request: web.Request, handler):
    # Enforce loopback Origin on all API calls to block cross-site requests
    if request.path.startswith("/api/"):
        origin = request.headers.get("Origin", "")
        if origin and not _is_loopback_origin(origin):
            return web.json_response({"ok": False, "error": "拒绝跨站来源访问本地控制台"}, status=403)

        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            expected = request.app["csrf_token"]
            provided = request.headers.get("X-Console-Token") or request.query.get("token") or ""
            if not secrets.compare_digest(str(provided), str(expected)):
                return web.json_response({"ok": False, "error": "缺少或无效的本地会话令牌 (X-Console-Token)"}, status=403)

    try:
        resp = await handler(request)
        if request.path.startswith("/api/") or request.path == "/" or request.path.endswith((".js", ".css", ".html")):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp
    except ValueError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=400)
    except PermissionError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=403)
    except FileNotFoundError as exc:
        return web.json_response({"ok": False, "error": str(exc)}, status=404)
    except web.HTTPException:
        raise
    except Exception as exc:
        return web.json_response({"ok": False, "error": f"内部错误: {type(exc).__name__}: {exc}"}, status=500)


async def _json_body(request: web.Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception as exc:
        raise ValueError("请求体必须是合法 JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("请求体必须是 JSON 对象")
    return data


# --- Session & Overview ---

async def api_session(request: web.Request) -> web.Response:
    return web.json_response({
        "ok": True,
        "token": request.app["csrf_token"],
        "version": "1.0.0",
    })


async def api_overview(request: web.Request) -> web.Response:
    data = await asyncio.to_thread(services.get_overview)
    return web.json_response({"ok": True, **data})


async def api_panic_stop(request: web.Request) -> web.Response:
    body = await _json_body(request)
    active = bool(body.get("active", True))
    reason = str(body.get("reason") or ("console_panic_button" if active else "console_resume"))
    res = await asyncio.to_thread(services.trigger_panic_stop, active, reason)
    return web.json_response(res)


async def api_preflight(request: web.Request) -> web.Response:
    body = await _json_body(request)
    res = services.run_preflight(str(body.get("api_base") or ""), str(body.get("model") or ""))
    return web.json_response({"ok": True, **res})


# --- Settings ---

async def api_get_settings(request: web.Request) -> web.Response:
    return web.json_response({"ok": True, **services.get_masked_settings()})


async def api_update_settings(request: web.Request) -> web.Response:
    body = await _json_body(request)
    res = await asyncio.to_thread(services.update_settings, body)
    return web.json_response({"ok": True, **res})


# --- Persona & Manual ---

async def api_get_persona_manual(request: web.Request) -> web.Response:
    return web.json_response({"ok": True, **services.get_persona_and_manual()})


async def api_save_persona(request: web.Request) -> web.Response:
    body = await _json_body(request)
    res = await asyncio.to_thread(
        services.save_persona,
        str(body.get("content") or ""),
        bool(body.get("sync_db", False)),
    )
    return web.json_response(res)


async def api_save_manual(request: web.Request) -> web.Response:
    body = await _json_body(request)
    res = await asyncio.to_thread(services.save_manual, str(body.get("content") or ""))
    return web.json_response(res)


# --- Memory, Day Memory, Starsea & Backups ---

async def api_list_memories(request: web.Request) -> web.Response:
    q = request.query.get("q", "")
    kind = request.query.get("kind", "")
    status = request.query.get("status", "")
    pin_only = request.query.get("pin", "") in ("1", "true", "yes")
    res = await asyncio.to_thread(services.list_memories, q, kind, status, pin_only)
    return web.json_response({"ok": True, **res})


async def api_inject_memory(request: web.Request) -> web.Response:
    body = await _json_body(request)
    res = await asyncio.to_thread(
        services.inject_memory,
        str(body.get("text") or ""),
        str(body.get("tags") or ""),
        str(body.get("kind") or "fact"),
        str(body.get("who") or ""),
        bool(body.get("pin", False)),
    )
    return web.json_response(res)


async def api_pin_memory(request: web.Request) -> web.Response:
    idx = int(request.match_info["index"])
    body = await _json_body(request)
    res = await asyncio.to_thread(services.set_memory_pin, idx, bool(body.get("pin", True)))
    return web.json_response(res)


async def api_retire_memory(request: web.Request) -> web.Response:
    idx = int(request.match_info["index"])
    body = await _json_body(request)
    res = await asyncio.to_thread(services.retire_memory, idx, str(body.get("reason") or ""))
    return web.json_response(res)


async def api_restore_memory(request: web.Request) -> web.Response:
    idx = int(request.match_info["index"])
    res = await asyncio.to_thread(services.restore_memory, idx)
    return web.json_response(res)


async def api_save_handnote(request: web.Request) -> web.Response:
    body = await _json_body(request)
    res = await asyncio.to_thread(
        services.save_handnote,
        str(body.get("most") or ""),
        str(body.get("felt") or ""),
        str(body.get("tomorrow") or ""),
    )
    return web.json_response(res)


async def api_day_memory(request: web.Request) -> web.Response:
    scope = request.query.get("scope", "")
    kind = request.query.get("kind", "")
    limit = int(request.query.get("limit", "200"))
    res = await asyncio.to_thread(services.list_day_memory, scope, kind, limit)
    return web.json_response({"ok": True, **res})


async def api_starsea_build(request: web.Request) -> web.Response:
    res = await asyncio.to_thread(services.build_starsea)
    return web.json_response(res)


async def api_starsea_html(request: web.Request) -> web.Response:
    html = await asyncio.to_thread(services.get_starsea_html)
    return web.Response(text=html, content_type="text/html", charset="utf-8")


async def api_list_backups(request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "backups": services.list_backups()})


async def api_create_backup(request: web.Request) -> web.Response:
    res = await asyncio.to_thread(services.create_backup_zip, "manual")
    return web.json_response(res)


async def api_download_backup(request: web.Request) -> web.StreamResponse:
    fn = request.match_info["filename"]
    path = services.get_backup_file(fn)
    return web.FileResponse(
        path=path,
        headers={"Content-Disposition": f'attachment; filename="{path.name}"'},
    )


async def api_restore_backup(request: web.Request) -> web.Response:
    ctype = request.content_type or ""
    raw_bytes: bytes
    if "multipart/" in ctype:
        reader = await request.multipart()
        raw_bytes = b""
        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == "file":
                raw_bytes = await part.read(decode=False)
                break
        if not raw_bytes:
            raise ValueError("未找到上传的 .zip 备份文件")
    else:
        body = await _json_body(request)
        fn = str(body.get("filename") or "")
        if not fn:
            raise ValueError("请上传 .zip 文件或指定已有备份文件名")
        raw_bytes = services.get_backup_file(fn).read_bytes()

    res = await asyncio.to_thread(services.restore_backup_zip, raw_bytes)
    return web.json_response(res)


# --- Room & Wardrobe ---

async def api_get_wardrobe(request: web.Request) -> web.Response:
    res = await asyncio.to_thread(services.get_room_wardrobe)
    return web.json_response({"ok": True, **res})


async def api_switch_outfit(request: web.Request) -> web.Response:
    body = await _json_body(request)
    res = await asyncio.to_thread(services.switch_outfit, str(body.get("outfit_id") or ""))
    return web.json_response(res)


async def api_upload_outfit(request: web.Request) -> web.Response:
    reader = await request.multipart()
    outfit_id = ""
    label = ""
    desc = ""
    files: dict[str, bytes] = {}
    while True:
        part = await reader.next()
        if part is None:
            break
        if part.name == "outfit_id":
            outfit_id = (await part.text()).strip()
        elif part.name == "label":
            label = (await part.text()).strip()
        elif part.name == "desc":
            desc = (await part.text()).strip()
        elif part.name in services.OUTFIT_SLOTS:
            data = await part.read(decode=False)
            if data:
                files[part.name] = data
    res = await asyncio.to_thread(services.upload_custom_outfit, outfit_id, label, desc, files)
    return web.json_response(res)


async def api_upload_glb(request: web.Request) -> web.Response:
    reader = await request.multipart()
    filename = "custom.glb"
    raw = b""
    activate = True
    while True:
        part = await reader.next()
        if part is None:
            break
        if part.name == "file":
            filename = part.filename or filename
            raw = await part.read(decode=False)
        elif part.name == "activate":
            activate = (await part.text()).strip().lower() not in ("0", "false", "no")
    if not raw:
        raise ValueError("未上传 .glb 文件")
    res = await asyncio.to_thread(services.upload_custom_glb, filename, raw, activate)
    return web.json_response(res)


async def api_reset_glb(request: web.Request) -> web.Response:
    res = await asyncio.to_thread(services.reset_custom_glb)
    return web.json_response(res)


# --- Creative Spaces (Home Sandbox, Album, Materials, Stickers) ---

async def api_list_home_files(request: web.Request) -> web.Response:
    area = request.match_info["area"]
    files = await asyncio.to_thread(services.list_home_files, area)
    return web.json_response({"ok": True, "area": area, "files": files})


async def api_read_home_file(request: web.Request) -> web.Response:
    area = request.match_info["area"]
    rel = request.query.get("path", "")
    res = await asyncio.to_thread(services.read_home_file, area, rel)
    return web.json_response({"ok": True, **res})


async def api_write_home_file(request: web.Request) -> web.Response:
    area = request.match_info["area"]
    body = await _json_body(request)
    res = await asyncio.to_thread(
        services.write_home_file,
        area,
        str(body.get("path") or ""),
        str(body.get("content") or ""),
    )
    return web.json_response(res)


async def api_album_materials(request: web.Request) -> web.Response:
    res = await asyncio.to_thread(services.get_album_and_materials)
    return web.json_response({"ok": True, **res})


async def api_upload_material(request: web.Request) -> web.Response:
    reader = await request.multipart()
    filename = "material.png"
    raw = b""
    title = ""
    note = ""
    audience = "self"
    while True:
        part = await reader.next()
        if part is None:
            break
        if part.name == "file":
            filename = part.filename or filename
            raw = await part.read(decode=False)
        elif part.name == "title":
            title = (await part.text()).strip()
        elif part.name == "note":
            note = (await part.text()).strip()
        elif part.name == "audience":
            audience = (await part.text()).strip()
    if not raw:
        raise ValueError("请选择要上传的参考素材图片")
    res = await asyncio.to_thread(services.upload_material, filename, raw, title, note, audience)
    return web.json_response(res)


async def api_list_stickers(request: web.Request) -> web.Response:
    res = await asyncio.to_thread(services.list_stickers)
    return web.json_response({"ok": True, **res})


async def api_upload_sticker(request: web.Request) -> web.Response:
    reader = await request.multipart()
    mood = "cute"
    desc = ""
    filename = "sticker.png"
    raw = b""
    while True:
        part = await reader.next()
        if part is None:
            break
        if part.name == "file":
            filename = part.filename or filename
            raw = await part.read(decode=False)
        elif part.name == "mood":
            mood = (await part.text()).strip()
        elif part.name == "desc":
            desc = (await part.text()).strip()
    if not raw:
        raise ValueError("请选择表情包图片")
    res = await asyncio.to_thread(services.upload_sticker, mood, filename, raw, desc)
    return web.json_response(res)


async def api_media(request: web.Request) -> web.StreamResponse:
    kind = request.match_info["kind"]
    subpath = request.match_info["subpath"]
    target = services.resolve_media_file(kind, subpath)
    ctype, _ = mimetypes.guess_type(str(target))
    return web.FileResponse(path=target, headers={"Content-Type": ctype or "application/octet-stream"})


# --- Bilibili Login & Binding ---

async def api_bili_status(request: web.Request) -> web.Response:
    verify = request.query.get("verify", "") in ("1", "true", "yes")
    res = await bili_auth.get_status(verify_online=verify)
    return web.json_response({"ok": True, **res})


async def api_bili_qr_generate(request: web.Request) -> web.Response:
    res = await bili_auth.generate_qr()
    return web.json_response(res)


async def api_bili_qr_poll(request: web.Request) -> web.Response:
    key = request.query.get("key", "")
    res = await bili_auth.poll_qr(key)
    return web.json_response(res)


async def api_bili_cookie_save(request: web.Request) -> web.Response:
    body = await _json_body(request)
    res = await bili_auth.save_manual_cookie(
        raw_cookie=str(body.get("raw_cookie") or ""),
        fields=body.get("fields") if isinstance(body.get("fields"), dict) else None,
    )
    return web.json_response(res)


async def api_bili_binding_save(request: web.Request) -> web.Response:
    body = await _json_body(request)
    res = await asyncio.to_thread(
        bili_auth.save_binding,
        sender_uid=str(body.get("sender_uid") or ""),
        receiver_uid=str(body.get("receiver_uid") or ""),
        dm=str(body.get("dm") or "enabled"),
        mention=str(body.get("mention") or "enabled"),
    )
    return web.json_response(res)


async def api_bili_logout(request: web.Request) -> web.Response:
    res = await asyncio.to_thread(bili_auth.logout)
    return web.json_response(res)


# --- 36 Plugins Matrix ---

async def api_plugins_list(request: web.Request) -> web.Response:
    res = await asyncio.to_thread(services.get_plugins_matrix)
    return web.json_response({"ok": True, **res})


async def api_plugin_toggle(request: web.Request) -> web.Response:
    name = request.match_info["name"]
    body = await _json_body(request)
    res = await asyncio.to_thread(services.toggle_plugin_flag, name, bool(body.get("enabled", False)))
    return web.json_response(res)


async def api_plugin_reload(request: web.Request) -> web.Response:
    name = request.match_info["name"]
    res = await asyncio.to_thread(services.hot_reload_plugin, name)
    return web.json_response(res)


# --- Static SPA ---

async def spa_index(request: web.Request) -> web.StreamResponse:
    index = DIST_DIR / "index.html"
    if not index.is_file():
        return web.Response(text="web-console/dist/index.html not found", status=404)
    return web.FileResponse(path=index)


def create_app(*, csrf_token: str | None = None) -> web.Application:
    app = web.Application(
        middlewares=[security_and_error_middleware],
        client_max_size=100 * 1024 * 1024,
    )
    app["csrf_token"] = csrf_token or os.environ.get("LIVING_PET_CONSOLE_TOKEN") or secrets.token_urlsafe(24)

    app.router.add_get("/api/session", api_session)
    app.router.add_get("/api/overview", api_overview)
    app.router.add_post("/api/panic-stop", api_panic_stop)
    app.router.add_post("/api/preflight", api_preflight)

    app.router.add_get("/api/settings", api_get_settings)
    app.router.add_post("/api/settings", api_update_settings)

    app.router.add_get("/api/persona-manual", api_get_persona_manual)
    app.router.add_post("/api/persona", api_save_persona)
    app.router.add_post("/api/manual", api_save_manual)

    app.router.add_get("/api/memories", api_list_memories)
    app.router.add_post("/api/memories", api_inject_memory)
    app.router.add_post("/api/memories/{index}/pin", api_pin_memory)
    app.router.add_post("/api/memories/{index}/retire", api_retire_memory)
    app.router.add_post("/api/memories/{index}/restore", api_restore_memory)
    app.router.add_post("/api/handnote", api_save_handnote)

    app.router.add_get("/api/day-memory", api_day_memory)
    app.router.add_post("/api/starsea/build", api_starsea_build)
    app.router.add_get("/api/starsea/html", api_starsea_html)

    app.router.add_get("/api/backups", api_list_backups)
    app.router.add_post("/api/backups", api_create_backup)
    app.router.add_get("/api/backups/{filename}", api_download_backup)
    app.router.add_post("/api/backups/restore", api_restore_backup)

    app.router.add_get("/api/wardrobe", api_get_wardrobe)
    app.router.add_post("/api/wardrobe/switch", api_switch_outfit)
    app.router.add_post("/api/wardrobe/upload-outfit", api_upload_outfit)
    app.router.add_post("/api/wardrobe/upload-glb", api_upload_glb)
    app.router.add_post("/api/wardrobe/reset-glb", api_reset_glb)

    app.router.add_get("/api/home/{area}", api_list_home_files)
    app.router.add_get("/api/home/{area}/file", api_read_home_file)
    app.router.add_post("/api/home/{area}/file", api_write_home_file)

    app.router.add_get("/api/album-materials", api_album_materials)
    app.router.add_post("/api/materials/upload", api_upload_material)

    app.router.add_get("/api/stickers", api_list_stickers)
    app.router.add_post("/api/stickers/upload", api_upload_sticker)
    app.router.add_get("/api/media/{kind}/{subpath:.+}", api_media)

    app.router.add_get("/api/bili/status", api_bili_status)
    app.router.add_post("/api/bili/qr/generate", api_bili_qr_generate)
    app.router.add_get("/api/bili/qr/poll", api_bili_qr_poll)
    app.router.add_post("/api/bili/cookie", api_bili_cookie_save)
    app.router.add_post("/api/bili/binding", api_bili_binding_save)
    app.router.add_post("/api/bili/logout", api_bili_logout)

    app.router.add_get("/api/plugins", api_plugins_list)
    app.router.add_post("/api/plugins/{name}/toggle", api_plugin_toggle)
    app.router.add_post("/api/plugins/{name}/reload", api_plugin_reload)

    app.router.add_get("/", spa_index)
    if DIST_DIR.is_dir():
        app.router.add_static("/", DIST_DIR, show_index=False)

    return app


def main(argv: list[str] | None = None) -> int:
    raw_cfg, _, _, _ = config_loader.get_bundle()
    svc = raw_cfg.get("services") or {}
    parser = argparse.ArgumentParser(description="Run living-pet Web Management Console.")
    parser.add_argument("--host", default=str(svc.get("console_host") or "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(svc.get("console_port") or 13120))
    args = parser.parse_args(argv)

    if args.host not in LOOPBACK_HOSTS:
        print(f"[WARN] Binding console to non-loopback host {args.host} is discouraged for security.", file=sys.stderr)

    print(f"[living-pet] Web Console running at http://{args.host}:{args.port}/")
    web.run_app(create_app(), host=args.host, port=args.port, print=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
