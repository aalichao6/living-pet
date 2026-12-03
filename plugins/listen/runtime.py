"""One local worker. Owner voice can interrupt watch inference, never other voice."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
import psutil

ROOT = Path(__file__).resolve().parents[2] / 'listen'


def audit(kind, **fields):
    try:
        ROOT.mkdir(exist_ok=True)
        log = ROOT / 'listen.jsonl'
        if log.exists() and log.stat().st_size > 5_000_000:
            log.replace(ROOT / 'listen.previous.jsonl')
        with log.open('a', encoding='utf8') as f:
            f.write(json.dumps({'time': datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds'),
                                'kind': kind, **fields}, ensure_ascii=False) + '\n')
    except OSError:
        # A full disk/read-only log must never break the message pipeline.
        pass


class InferenceBusy(RuntimeError):
    pass


class InferenceUnavailable(RuntimeError):
    pass


class UnreadableAudio(ValueError):
    pass


class WatchPreempted(RuntimeError):
    pass


class Inference:
    def __init__(self):
        self.queue = asyncio.PriorityQueue(maxsize=6)
        self.sequence = 0
        self.process = None
        self.task = None
        self.closed = False
        self.active = None
        self.active_priority = None
        self.preempt_watch = None
        self.release_requested = False
        self.worker_lock = asyncio.Lock()
        self.reaping = []

    async def submit(self, op, path, priority=0, timeout=90):
        if self.closed:
            raise InferenceUnavailable('worker closed')
        # Leave a slot for voice, even if several background requests arrive.
        if priority > 0 and self.queue.qsize() >= self.queue.maxsize - 1:
            raise WatchPreempted('voice capacity reserved')
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._loop())
        self.sequence += 1
        future = asyncio.get_running_loop().create_future()
        try:
            self.queue.put_nowait((priority, self.sequence, future, {'op': op, 'path': str(path)}))
        except asyncio.QueueFull:
            raise InferenceBusy('inference queue full') from None
        if priority == 0 and self.preempt_watch is not None:
            self.preempt_watch.set()
        try:
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            if self.active is not future:
                raise InferenceBusy('inference queue timeout') from None
            raise InferenceUnavailable('inference execution timeout') from None
        finally:
            if not future.done():
                future.cancel()

    async def _kill(self):
        async with self.worker_lock:
            process = self.process
            if process and process.returncode is None:
                # The Windows venv launcher can wrap the actual interpreter.
                # Reap both before letting the next request spawn a worker.
                try:
                    self.reaping = psutil.Process(process.pid).children(recursive=True) or self.reaping
                except psutil.NoSuchProcess:
                    pass
                for child in reversed(self.reaping):
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            if process:
                await process.wait()
                self.process = None
            if self.reaping:
                _, self.reaping = await asyncio.to_thread(psutil.wait_procs, self.reaping, 5)
                if self.reaping:
                    raise InferenceUnavailable('previous worker still exiting')

    async def _get_worker(self):
        async with self.worker_lock:
            if self.reaping:
                raise InferenceUnavailable('previous worker still exiting')
            if self.process and self.process.returncode is None:
                return self.process
            temp = ROOT / 'tmp/runtime'
            temp.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8',
                       PYTHONDONTWRITEBYTECODE='1', TEMP=str(temp), TMP=str(temp),
                       HF_HOME=str(ROOT / 'cache/huggingface'),
                       TORCH_HOME=str(ROOT / 'cache/torch'), XDG_CACHE_HOME=str(ROOT / 'cache'))
            async def spawn():
                self.process = await asyncio.create_subprocess_exec(
                    sys.executable, '-B', '-u', str(Path(__file__).with_name('worker.py')),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, env=env,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)

            start = asyncio.create_task(spawn())
            try:
                await asyncio.shield(start)
            except asyncio.CancelledError:
                # Keep the process handle even when the first request is interrupted.
                await asyncio.gather(start, return_exceptions=True)
                raise
            return self.process

    async def _exchange(self, request):
        process = await self._get_worker()
        process.stdin.write((json.dumps(request) + '\n').encode())
        await process.stdin.drain()
        raw = await process.stdout.readline()
        if not raw:
            raise RuntimeError('worker exited')
        result = json.loads(raw)
        if not result['ok']:
            reason = result.get('error', 'inference failed')
            if request['op'] in ('asr', 'watch_asr') and reason in ('InvalidDataError', 'EOFError', 'ValueError'):
                raise UnreadableAudio(reason)
            raise InferenceUnavailable(reason)
        audit(request['op'], elapsed=result['elapsed'], result=result['result'])
        return result['result']

    async def _loop(self):
        while True:
            priority, _, future, request = await self.queue.get()
            self.active = future
            self.active_priority = priority
            self.preempt_watch = asyncio.Event() if priority > 0 else None
            exchange = preempt = None
            try:
                if future.cancelled():
                    continue
                exchange = asyncio.create_task(self._exchange(request))
                if self.preempt_watch:
                    preempt = asyncio.create_task(self.preempt_watch.wait())
                # A cancelled or timed-out caller also terminates active native inference.
                pending = [exchange, future] + ([preempt] if preempt else [])
                done, _ = await asyncio.wait(pending, timeout=90, return_when=asyncio.FIRST_COMPLETED)
                interrupted = self.preempt_watch is not None and self.preempt_watch.is_set()
                if exchange in done and not interrupted and not future.cancelled():
                    result = await exchange
                    if not future.done():
                        future.set_result(result)
                else:
                    exchange.cancel()
                    await asyncio.gather(exchange, return_exceptions=True)
                    await self._kill()
                    if not future.done():
                        error = WatchPreempted('owner voice queued') if interrupted else InferenceUnavailable('worker timeout')
                        future.set_exception(error)
            except asyncio.CancelledError:
                if exchange and not exchange.done():
                    exchange.cancel()
                    await asyncio.gather(exchange, return_exceptions=True)
                if not future.done():
                    future.cancel()
                await self._kill()
                raise
            except UnreadableAudio as error:
                if not future.done():
                    future.set_exception(error)
            except Exception as error:
                audit('worker_error', error=type(error).__name__)
                try:
                    await self._kill()
                except (OSError, InferenceUnavailable, psutil.Error) as cleanup_error:
                    audit('worker_cleanup_failed', error=type(cleanup_error).__name__)
                if not future.done():
                    future.set_exception(InferenceUnavailable(type(error).__name__))
            finally:
                self.preempt_watch = None
                if preempt:
                    preempt.cancel()
                    await asyncio.gather(preempt, return_exceptions=True)
                self.active = None
                self.active_priority = None
                self.queue.task_done()
                if self.release_requested and self.queue.empty():
                    try:
                        await self._kill()
                    except (OSError, InferenceUnavailable, psutil.Error) as cleanup_error:
                        audit('worker_cleanup_failed', error=type(cleanup_error).__name__)
                    finally:
                        self.release_requested = False

    async def release_when_idle(self):
        self.release_requested = True
        await self.settle_cancelled(background=True)
        if self.active is None and self.queue.empty():
            await self._kill()
            self.release_requested = False

    async def settle_cancelled(self, *, background):
        active = self.active
        if self.active_priority is None or (self.active_priority > 0) != background:
            return
        while active is not None and active.cancelled() and self.active is active:
            await asyncio.sleep(.01)

    async def close(self):
        self.closed = True
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        while not self.queue.empty():
            _, _, future, _ = self.queue.get_nowait()
            future.cancel()
            self.queue.task_done()
        await self._kill()
