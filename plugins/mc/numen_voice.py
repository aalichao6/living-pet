"""Numen's push-to-talk and speech endpoints for the local Minecraft client."""

import asyncio
import hmac
import io
import json
import os
import tempfile
import time
import wave
from pathlib import Path

from aiohttp import web
from astrbot.api import logger


RECORD_SECONDS = 60
MAX_RECORD = 16000 * 2 * RECORD_SECONDS + 64_000
MAX_REPLY = 600
VOICE_RATE = 24000
MAX_PENDING_SPEECH = 8
VOICE_DISABLED = "游戏语音已关闭。按 G，打开设置中的「语音」，打开「启用」。"


def is_voice_wav(data):
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            frames = wav.getnframes()
            if (
                wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getframerate() != 16000
                or not 0 < frames <= RECORD_SECONDS * 16000
            ):
                return False
            return len(wav.readframes(frames)) == frames * 2
    except (wave.Error, EOFError, ValueError):
        return False


def to_wav(audio):
    import av

    output = io.BytesIO()
    frames = 0
    resampler = av.AudioResampler(format="s16", layout="mono", rate=VOICE_RATE)
    with av.open(io.BytesIO(audio), mode="r", format="mp3") as source, wave.open(output, "wb") as target:
        target.setparams((1, 2, VOICE_RATE, 0, "NONE", "not compressed"))

        def write(items):
            nonlocal frames
            for frame in items:
                frames += frame.samples
                if frames > VOICE_RATE * 100:
                    raise ValueError("synthesized speech exceeds 100 seconds")
                target.writeframesraw(frame.to_ndarray().tobytes())

        for decoded in source.decode(audio=0):
            write(resampler.resample(decoded))
        write(resampler.resample(None))
    if not frames:
        raise ValueError("synthesizer returned no audio frames")
    return output.getvalue()


class NumenVoice:
    def __init__(self, root, active_world, plugin, preference_file):
        self.root, self.active_world, self.plugin = root, active_world, plugin
        self.preference_file = preference_file
        self.listen_root = root.parent / "listen"
        self.runner = None
        self.authorization = b""
        self.asr_busy = False
        self.tts_lock = asyncio.Lock()
        self.tts_pending = 0
        self.release_task = None
        self.state = {"listening": False, "transcribed": 0, "spoken_audio": 0, "empty": 0}

    def _status(self, **fields):
        self.state.update(fields)
        try:
            file = self.root / "voice_status.json"
            pending = file.with_suffix(".tmp")
            pending.write_text(json.dumps(self.state, ensure_ascii=False) + "\n", encoding="utf-8")
            pending.replace(file)
        except OSError:
            logger.warning("[numen_voice] Could not write voice status")

    async def start(self):
        config = self.root / "voice_bridge.json"
        if not config.is_file():
            return
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
            port, key = data["port"], data["key"]
            if type(port) is not int or not 1024 <= port <= 65535 or not isinstance(key, str) or len(key) < 32:
                raise ValueError("invalid local voice bridge settings")
            self.authorization = ("Bearer " + key).encode("ascii")
            app = web.Application(client_max_size=MAX_RECORD + 16_384)
            app.router.add_post("/v1/audio/transcriptions", self.transcribe)
            app.router.add_post("/v1/audio/speech", self.speech)
            self.runner = web.AppRunner(app, access_log=None, handler_cancellation=True, shutdown_timeout=4)
            await self.runner.setup()
            await web.TCPSite(self.runner, "127.0.0.1", port).start()
            self._status(listening=True, error=None)
        except (OSError, ValueError, TypeError, KeyError) as error:
            self._status(listening=False, error=type(error).__name__)
            logger.warning(f"[numen_voice] Could not start loopback voice: {type(error).__name__}")
            if self.runner:
                await self.runner.cleanup()
                self.runner = None

    def _check(self, request):
        if not hmac.compare_digest(request.headers.get("Authorization", "").encode(), self.authorization):
            raise web.HTTPUnauthorized(text="Local Numen voice authentication failed")
        if not self.active_world():
            raise web.HTTPServiceUnavailable(text="Open the bound local Minecraft world")

    def _voice_revision(self):
        # The game's existing "启用" checkbox saves this setting immediately.
        try:
            with self.preference_file.open(encoding="utf-8-sig") as file:
                revision = os.fstat(file.fileno())
                preference = json.load(file)
                after = os.fstat(file.fileno())
        except (OSError, ValueError):
            return None
        if (
            not isinstance(preference, dict) or preference.get("enabled", True) is not True
            or revision.st_mtime_ns != after.st_mtime_ns or revision.st_size != after.st_size
        ):
            return None
        return after.st_mtime_ns, after.st_size

    def _require_voice(self, revision=None):
        current = self._voice_revision()
        if current is None:
            raise web.HTTPForbidden(text=VOICE_DISABLED)
        if revision is not None and current != revision:
            raise web.HTTPConflict(text="语音设置已更改，请重新说。")
        return current

    async def _read_recording(self, request):
        if request.content_type != "multipart/form-data":
            raise web.HTTPUnsupportedMediaType(text="Expected a Numen WAV recording")
        parts = await request.multipart()
        data = None
        received = 0
        for _ in range(8):
            part = await parts.next()
            if part is None:
                break
            if not hasattr(part, "read_chunk"):
                raise web.HTTPBadRequest(text="Invalid recording fields")
            chunks = bytearray()
            while chunk := await part.read_chunk():
                received += len(chunk)
                if received > MAX_RECORD:
                    raise web.HTTPRequestEntityTooLarge(max_size=MAX_RECORD, actual_size=received)
                if part.name == "file":
                    chunks.extend(chunk)
            if part.name == "file":
                if data is not None:
                    raise web.HTTPBadRequest(text="Expected one recording")
                data = bytes(chunks)
        else:
            raise web.HTTPBadRequest(text="Too many recording fields")
        if data is None or not is_voice_wav(data):
            raise web.HTTPBadRequest(text="Expected a short mono 16 kHz PCM WAV recording")
        return data

    def _release_later(self, listen):
        if self.release_task:
            self.release_task.cancel()
        sequence = listen.inference.sequence

        async def release():
            await asyncio.sleep(35)
            watch = getattr(listen, "watch", None)
            if not self.asr_busy and listen.inference.sequence == sequence and (watch is None or watch.done()):
                await listen.inference.release_when_idle()

        self.release_task = asyncio.create_task(release(), name="numen-release-asr")

        def done(task):
            if not task.cancelled() and (error := task.exception()):
                logger.warning(f"[numen_voice] ASR idle release failed: {type(error).__name__}")

        self.release_task.add_done_callback(done)

    async def transcribe(self, request):
        self._check(request)
        revision = self._require_voice()
        if self.asr_busy:
            raise web.HTTPTooManyRequests(text="Still transcribing the last recording")
        listen = self.plugin("listen")
        if listen is None or not (self.root / "models/whisper-base/model.bin").is_file():
            raise web.HTTPServiceUnavailable(text="Offline speech model unavailable")
        self.asr_busy = True
        submitted = False
        started = time.monotonic()
        try:
            async with asyncio.timeout(8):
                data = await self._read_recording(request)
            self._require_voice(revision)
            with tempfile.TemporaryDirectory(prefix="numen-", dir=self.listen_root / "tmp") as folder:
                recording = Path(folder) / "mic.wav"
                recording.write_bytes(data)
                try:
                    submitted = True
                    result = await listen.inference.submit("game_asr", recording, priority=0, timeout=24)
                finally:
                    await listen.inference.settle_cancelled(background=False)
            self._require_voice(revision)
            text = result["text"].strip()[:1600]
        except web.HTTPException:
            raise
        except Exception as error:
            self._status(asr_error=type(error).__name__)
            raise web.HTTPServiceUnavailable(text="Local transcription failed; try a short recording") from None
        finally:
            self.asr_busy = False
            if submitted:
                self._release_later(listen)
        field = "transcribed" if text else "empty"
        self._status(**{field: self.state[field] + 1}, asr_error=None, asr_ms=round((time.monotonic() - started) * 1000))
        return web.json_response({"text": text})

    async def speech(self, request):
        self._check(request)
        revision = self._require_voice()
        try:
            data = await request.json()
            raw = data["input"]
            text = raw.strip() if isinstance(raw, str) else ""
            if not text or len(text) > MAX_REPLY or data.get("response_format", "wav") != "wav":
                raise ValueError("invalid speech input")
        except (ValueError, TypeError, KeyError):
            raise web.HTTPBadRequest(text="Expected a short reply in WAV format") from None
        if self.tts_pending >= MAX_PENDING_SPEECH:
            raise web.HTTPTooManyRequests(text="Game speech queue is full")
        voice = self.plugin("voice")
        if voice is None:
            raise web.HTTPServiceUnavailable(text="XiaoJingJing's voice is unavailable")

        self.tts_pending += 1
        started = time.monotonic()
        try:
            # Numen requests neighboring sentences together and waits at most 30 seconds.
            async with asyncio.timeout(28):
                async with self.tts_lock:
                    self._require_voice(revision)
                    mp3 = await voice.synthesize_mp3(text)
                    if not mp3 or len(mp3) > 5_000_000:
                        raise ValueError("no usable speech audio")
                    self._require_voice(revision)
                    output = await asyncio.to_thread(to_wav, mp3)
                    self._require_voice(revision)
        except web.HTTPException:
            raise
        except Exception as error:
            self._status(tts_error=type(error).__name__)
            raise web.HTTPServiceUnavailable(text="XiaoJingJing's voice did not return audio") from None
        finally:
            self.tts_pending -= 1
        self._status(spoken_audio=self.state["spoken_audio"] + 1, tts_error=None,
                     tts_ms=round((time.monotonic() - started) * 1000))
        return web.Response(body=output, content_type="audio/wav")

    async def close(self):
        if self.runner:
            await self.runner.cleanup()
            self.runner = None
            self._status(listening=False)
        if self.release_task:
            self.release_task.cancel()
            await asyncio.gather(self.release_task, return_exceptions=True)
            self.release_task = None
