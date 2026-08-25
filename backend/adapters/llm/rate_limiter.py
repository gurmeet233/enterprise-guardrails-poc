"""
Shared outbound rate limiter for LLM vendor adapters (`OpenAIAdapter`,
`GeminiAdapter`, and future providers) — extracted once a second adapter
needed the identical behavior, rather than duplicated per adapter.
"""

import asyncio
import time
from collections import deque


class RateLimiter:
    """Process-wide sliding-window limiter: at most `requests_per_minute`
    calls started in any trailing 60s window, and at most `max_concurrent`
    calls in flight at once."""

    def __init__(self, requests_per_minute: int, max_concurrent: int) -> None:
        self._requests_per_minute = max(requests_per_minute, 1)
        self._semaphore = asyncio.Semaphore(max(max_concurrent, 1))
        self._lock = asyncio.Lock()
        self._call_times: deque[float] = deque()

    async def __aenter__(self) -> "RateLimiter":
        await self._semaphore.acquire()
        await self._wait_for_pacing_slot()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        self._semaphore.release()

    async def _wait_for_pacing_slot(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                while self._call_times and now - self._call_times[0] >= 60:
                    self._call_times.popleft()
                if len(self._call_times) < self._requests_per_minute:
                    self._call_times.append(now)
                    return
                wait_seconds = 60 - (now - self._call_times[0])
            await asyncio.sleep(max(wait_seconds, 0))
