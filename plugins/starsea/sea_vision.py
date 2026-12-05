"""Take a local photograph of the same offline viewer the owner opens."""
from data.plugins._pet_config import BINS, BUDGET_GUARD, IDS, ONEBOT_MIRROR, PATHS, Path, RAW_CFG, SANDBOX
import asyncio
import base64
import hmac
import json
import os
import secrets
from pathlib import Path
import shutil
import subprocess
import tempfile

ELECTRON = Path(BINS.electron)
TEMP = PATHS.astrbot_data / "starsea" / "visual-access" / "tmp"
RENDERER = Path(__file__).with_name("capture.cjs")
VIEWS = {"sphere": "球形", "people": "按人", "time": "时间"}


def requested_view(what):
    text = (what or "").strip().lower()
    if text in VIEWS:
        return text
    if text in ("按人", "人物分布"):
        return "people"
    if text in ("时间", "时间轴"):
        return "time"
    if not any(word in text for word in ("图", "样子", "画面", "长相", "长什么样", "长啥样", "外观", "亲眼", "视图", "球形")):
        return None
    if any(word in text for word in ("时间", "日期", "时间轴")):
        return "time"
    if any(word in text for word in ("按人", "人物", "分组", "按谁")):
        return "people"
    return "sphere"


def viewer_page(calc):
    payload = calc.build()
    if not payload.get("nodes"):
        return None
    # The canonical viewer derives star positions from the real snapshot.
    # The page stays in local memory. Only the chart pixels go to the model.
    blob = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return calc.HTML_TEMPLATE.replace("__DATA__", blob).encode("utf-8")


async def capture(page, view):
    if view not in VIEWS:
        raise ValueError("不支持的星图视图")
    TEMP.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="chart-", dir=TEMP))
    env = {**os.environ, "TEMP": str(folder), "TMP": str(folder), "TMPDIR": str(folder)}
    env.pop("ELECTRON_RUN_AS_NODE", None)
    process = None
    server = None
    clients = set()
    access_key = secrets.token_hex(32)

    async def send_page(reader, writer):
        clients.add(writer)
        try:
            supplied = await asyncio.wait_for(reader.readexactly(64), 2)
            if hmac.compare_digest(supplied, access_key.encode("ascii")):
                writer.write(page)
                await writer.drain()
        except (OSError, TimeoutError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            clients.discard(writer)

    try:
        server = await asyncio.start_server(send_page, "127.0.0.1", 0)
        env["STARSEA_PORT"] = str(server.sockets[0].getsockname()[1])
        env["STARSEA_KEY"] = access_key
        process = await asyncio.create_subprocess_exec(
            str(ELECTRON), str(RENDERER), str(folder), view, "--disable-crash-reporter",
            "--user-data-dir="+str(folder/"profile"), cwd=str(folder), env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        await asyncio.wait_for(process.wait(), 21)
        if process.returncode:
            raise RuntimeError(f"星图未完成绘制 ({process.returncode})")
        frame = (folder/"chart.jpg").read_bytes()
        if not (5000 <= len(frame) <= 2_000_000 and frame.startswith(b"\xff\xd8")):
            raise ValueError("星图取景失败")
        return frame
    finally:
        if server is not None:
            server.close()
            await server.wait_closed()
        for writer in tuple(clients):
            writer.close()
        if process and process.returncode is None:
            process.kill()
            await process.wait()
        for attempt in range(10):
            try:
                await asyncio.to_thread(shutil.rmtree, folder)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                await asyncio.sleep(.18)


from data.plugins._pet_config import IDS


async def describe(provider, frame):
    result = await provider.text_chat(
        prompt="请用两三句话描述这张图里星点主要的颜色、聚散和连线形状。只说看得清的特征，略去小字、微小符号及其含义。",
        system_prompt=f"你正在帮{IDS.bot_name}看她的识海。只根据图片作答。星点对应的具体记忆和人物身份不能从外观推断。",
        image_urls=["base64://"+base64.b64encode(frame).decode("ascii")],
        contexts=[], func_tool=None, request_max_retries=1,
    )
    return result
