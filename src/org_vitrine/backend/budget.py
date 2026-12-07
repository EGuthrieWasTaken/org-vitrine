"""The client-side rate budget (design.md decision 11).

The backend has one rate limit shared by everything that calls it, checked before
authentication. The service therefore spends at most a fraction (never more than half) of it,
bounds concurrency, and backs off on 429.

The limiter is a sliding one-minute window rather than a token bucket: a bucket allows a burst
plus the refill inside the same minute, which can exceed the budget, while a window log cannot.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from org_vitrine.backend import errors as e
from org_vitrine.backend.client import McpClient

log = logging.getLogger("org_vitrine.backend")

_WINDOW_SECONDS = 60.0
_DEFAULT_429_WAIT = 5.0
_RECOVERY_SECONDS = 600.0
_MIN_SCALE = 0.1


class RateBudget:
    """Allows at most ``budget`` calls in any 60-second window, and bounds concurrency."""

    def __init__(
        self,
        limit_per_minute: int,
        fraction: float = 0.5,
        *,
        max_concurrency: int = 4,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not 0 < fraction <= 0.5:
            raise ValueError("budget fraction must be above 0 and at most 0.5")
        self.budget = max(1, math.floor(limit_per_minute * fraction))
        self._clock = clock
        self._sleep = sleep
        self._calls: deque[float] = deque()
        self._blocked_until = 0.0
        self._scale = 1.0
        self._scale_set_at = 0.0
        self._gate = asyncio.Semaphore(max_concurrency)
        self._cycle_calls = 0

    def _effective_budget(self, now: float) -> int:
        recovered = min(1.0, self._scale + (now - self._scale_set_at) / _RECOVERY_SECONDS)
        return max(1, math.floor(self.budget * recovered))

    def penalize(self, retry_after: float | None) -> None:
        """Called on a 429: wait at least ``retry_after`` and halve the rate for a while."""
        now = self._clock()
        wait = _DEFAULT_429_WAIT if retry_after is None else max(retry_after, 1.0)
        self._blocked_until = max(self._blocked_until, now + wait)
        recovered = min(1.0, self._scale + (now - self._scale_set_at) / _RECOVERY_SECONDS)
        self._scale = max(_MIN_SCALE, recovered / 2)
        self._scale_set_at = now
        log.warning("backend_rate_limited wait=%.1f scale=%.2f", wait, self._scale)

    async def acquire(self) -> None:
        """Wait until one more call fits in the budget, then count it."""
        while True:
            now = self._clock()
            if now < self._blocked_until:
                wait = self._blocked_until - now
            else:
                while self._calls and self._calls[0] <= now - _WINDOW_SECONDS:
                    self._calls.popleft()
                if len(self._calls) < self._effective_budget(now):
                    self._calls.append(now)
                    self._cycle_calls += 1
                    return
                wait = self._calls[0] + _WINDOW_SECONDS - now
            await self._sleep(max(wait, 0.001))

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        """One bounded-concurrency slot that has also been counted against the budget."""
        async with self._gate:
            await self.acquire()
            yield

    def begin_cycle(self) -> None:
        self._cycle_calls = 0

    def end_cycle(self) -> int:
        """Return and log the number of calls made since ``begin_cycle``."""
        count = self._cycle_calls
        log.info("backend_calls count=%d budget=%d", count, self.budget)
        return count


class BudgetedClient:
    """An ``McpClient`` whose every call goes through a ``RateBudget``."""

    def __init__(self, client: McpClient, budget: RateBudget) -> None:
        self._client = client
        self._budget = budget

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        async with self._budget.slot():
            try:
                return await self._client.call_tool(name, arguments)
            except e.RateLimitedError as exc:
                self._budget.penalize(exc.retry_after)
                raise

    async def list_tools(self) -> list[dict[str, Any]]:
        async with self._budget.slot():
            try:
                return await self._client.list_tools()
            except e.RateLimitedError as exc:
                self._budget.penalize(exc.retry_after)
                raise

    async def aclose(self) -> None:
        await self._client.aclose()
