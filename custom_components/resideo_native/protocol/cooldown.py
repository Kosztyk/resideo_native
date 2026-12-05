"""Account-specific Retry-After windows that can survive process restarts."""

from __future__ import annotations

import time
from collections.abc import Callable
from math import isfinite

from .errors import RateLimited

# First epoch second beyond the range of Python UTC datetimes.
_MAX_EPOCH = 253_402_300_800


class Cooldown:
    """Persist epoch seconds but use a monotonic clock for active waits."""

    def __init__(self) -> None:
        self.deadline = 0.0
        self.until = 0.0
        self.read: Callable[[], object] | None = None
        self.save: Callable[[float], None] | None = None

    def _restore(self) -> None:
        # An older in-flight request can receive a 429 after an entry reload.
        # Consult current entry data before dispatch, including on the first GET.
        saved = self.read() if self.read else None
        if type(saved) not in (int, float) or not self.until < saved < _MAX_EPOCH:
            return
        self.until = saved
        self.deadline = max(self.deadline, time.monotonic() + saved - time.time())

    def check(self) -> None:
        self._restore()
        remaining = self.deadline - time.monotonic()
        if remaining > 0:
            raise RateLimited(remaining)

    def limited(self, seconds: float) -> RateLimited:
        """Keep the longest deadline if concurrent requests were throttled."""
        self._restore()
        if not isfinite(seconds) or time.time() + seconds >= _MAX_EPOCH:
            seconds = 60
        now = time.monotonic()
        if now + seconds > self.deadline:
            self.deadline = now + seconds
            self.until = time.time() + seconds
            if self.save:
                self.save(self.until)
        return RateLimited(self.deadline - now)
