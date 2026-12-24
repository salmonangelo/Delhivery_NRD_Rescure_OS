from __future__ import annotations

import asyncio
import hashlib
import time
from collections import deque
from typing import Awaitable, Callable


class KeyedRateLimiter:
    """Async sliding-window rate limiter keyed by hashed API key.

    Default cap is 26 requests per 60s window (safely under the 30 req/min TMS limit).
    Supports injectable monotonic clock and async sleep for deterministic unit tests.
    """

    def __init__(
        self,
        max_requests: int = 26,
        window_seconds: float = 60.0,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock or time.monotonic
        self._sleep = sleeper or asyncio.sleep
        self._buckets: dict[str, deque[float]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def _bucket_id(api_key: str) -> str:
        # Never keep raw API keys in memory maps or logs.
        return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]

    async def acquire(self, api_key: str = "default") -> float:
        """Acquire a single request slot, sleeping if the window is full.

        Returns the total seconds waited.
        """
        key = self._bucket_id(api_key or "default")
        lock = self._locks.setdefault(key, asyncio.Lock())
        waited_total = 0.0

        async with lock:
            bucket = self._buckets.setdefault(key, deque())
            while True:
                now = self._clock()
                cutoff = now - self.window_seconds
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()

                if len(bucket) < self.max_requests:
                    bucket.append(now)
                    return waited_total

                wait_for = max(0.01, (bucket[0] + self.window_seconds) - now)
                await self._sleep(wait_for)
                waited_total += wait_for

    def current_usage(self, api_key: str = "default") -> int:
        key = self._bucket_id(api_key or "default")
        bucket = self._buckets.get(key)
        if not bucket:
            return 0
        now = self._clock()
        cutoff = now - self.window_seconds
        return sum(1 for ts in bucket if ts > cutoff)
