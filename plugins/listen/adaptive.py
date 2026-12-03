"""Bounded motion selection and watch-only load adaptation."""
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Settings:
    extra_limit: int = 4
    min_score: float = .12
    separation_seconds: float = 2.0


def motion_score(previous, current):
    if previous is None:
        return 0.0
    delta = np.abs(current.astype(np.float32) - previous.astype(np.float32))
    return max(float(delta[y:y+15, x:x+20].mean())
               for y in range(0, 90, 15) for x in range(0, 160, 20)) / 255.0


def select(times, scores, settings=Settings()):
    if len(times) != len(scores):
        raise ValueError('time/score length mismatch')
    if not times:
        return [], [], []
    nearest = lambda value: min(range(len(times)), key=lambda i: abs(times[i] - value))
    anchors = {nearest(i * 2.0) for i in range(10)}
    extras = []
    for index in sorted(range(len(times)), key=lambda i: (-scores[i], times[i])):
        if scores[index] < settings.min_score:
            break
        if index in anchors:
            continue
        if any(abs(times[index] - times[j]) < settings.separation_seconds for j in extras):
            continue
        extras.append(index)
        if len(extras) >= settings.extra_limit:
            break
    return sorted(anchors | set(extras)), sorted(anchors), sorted(extras)


class BacklogPressure(RuntimeError):
    pass


class AdaptiveState:
    def __init__(self):
        self.mode = 'a2'
        self.epoch = 0
        self.slow_streak = 0
        self.growing_streak = 0
        self.previous_wait = 0.0

    def observe(self, elapsed, backlog, queue_wait, profile, epoch):
        # Queue waiting time distinguishes growing work from a single slow API
        # call. Never interpret elapsed (which includes capture) as throughput.
        growing = queue_wait >= 1 and queue_wait > self.previous_wait + .5
        self.growing_streak = self.growing_streak + 1 if growing else 0
        self.previous_wait = queue_wait
        if self.growing_streak >= 3:
            raise BacklogPressure('queue waiting time grew for three segments')
        if profile != self.mode or epoch != self.epoch:
            return None  # already queued/capturing old-profile work
        if self.mode == 'a2':
            self.slow_streak = self.slow_streak + 1 if elapsed > 30 else 0
            if self.slow_streak < 3:
                return None
            self.mode = 'phase1'
            kind, reason = 'adaptive_fallback', 'three consecutive A2 segments elapsed >30s'
        elif elapsed <= 30 and backlog == 0 and queue_wait < 1:
            self.mode = 'a2'
            kind, reason = 'adaptive_recovered', 'full phase1 segment <=30s and queue drained'
        else:
            return None
        self.slow_streak = 0
        self.epoch += 1
        return {'kind': kind, 'reason': reason, 'mode': self.mode, 'epoch': self.epoch}
