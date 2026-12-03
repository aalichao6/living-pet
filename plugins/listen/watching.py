"""Watch-only timing and observations; no state outside the listen directory."""
import asyncio
from dataclasses import dataclass
from pathlib import Path
import time


class StaleSegment(RuntimeError):
    pass


@dataclass
class Segment:
    started: float
    folder: Path
    audio: Path
    frames: list[str]
    captured_at: float
    frame_times: list[float]
    capture_work_seconds: float = 0.0
    profile: str = 'phase1'
    profile_epoch: int = 0

    @classmethod
    def from_item(cls, item):
        if isinstance(item, cls):
            return item
        started, folder, audio, frames = item
        # Compatibility for the phase-one isolated fixtures only.
        return cls(started, folder, audio, frames, time.monotonic(),
                   [2.0 * i for i in range(len(frames))])


def remaining(started, limit=60):
    value = limit - (time.monotonic() - started)
    if value <= 0:
        raise StaleSegment('segment deadline exceeded')
    return value


async def within_deadline(started, operation, stage_limit):
    # Take a callable so an already-expired segment never starts an operation.
    timeout = min(stage_limit, remaining(started))
    try:
        return await asyncio.wait_for(operation(), timeout)
    except TimeoutError:
        if time.monotonic() - started >= 60:
            raise StaleSegment('segment deadline exceeded') from None
        raise


def safe_observation(asr, sounds, frame_times):
    # A worker that does not return accepted_segments fails closed. Raw rejected
    # hypotheses remain in the worker's audit log, never in provider context.
    accepted = asr.get('accepted_segments', [])
    return {'time': time.strftime('%H:%M:%S'),
            'speech': asr.get('text', '') if accepted else '',
            'segments': accepted, 'sounds': sounds,
            'frame_times_seconds': frame_times}


def usage_record(response):
    usage = getattr(response, 'usage', None)
    if usage is None:
        return None
    get = (lambda name: usage.get(name, 0)) if isinstance(usage, dict) else (lambda name: getattr(usage, name, 0))
    uncached, cached, output = (int(get(name) or 0) for name in ['input_other', 'input_cached', 'output'])
    return {'input_uncached': uncached, 'input_cached': cached,
            'input_total': uncached + cached, 'output': output,
            'total': uncached + cached + output}
