"""The client-side rate budget (task 3.2)."""

import asyncio
import logging

import httpx
import pytest
from fastapi import Response

from org_vitrine.backend import errors as e
from org_vitrine.backend.budget import BudgetedClient, RateBudget
from org_vitrine.backend.client import McpClient
from tests.support.scripted_mcp import ScriptedMcp, tool_ok


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def budget_for(limit: int = 600, fraction: float = 0.5, **kw: float) -> tuple[RateBudget, FakeTime]:
    t = FakeTime()
    return RateBudget(limit, fraction, clock=t.clock, sleep=t.sleep, **kw), t  # type: ignore[arg-type]


def max_in_any_window(stamps: list[float], window: float = 60.0) -> int:
    return max(sum(1 for t in stamps if s - window < t <= s) for s in stamps)


async def test_budget_is_half_of_the_backend_limit_by_default() -> None:
    budget, _ = budget_for(600)
    assert budget.budget == 300


async def test_no_minute_ever_exceeds_the_budget() -> None:
    budget, t = budget_for(600)
    stamps: list[float] = []
    for _ in range(1000):
        await budget.acquire()
        stamps.append(t.now)
    assert max_in_any_window(stamps) <= 300
    assert t.now - 1000.0 > 120  # 1000 calls cannot fit in under three minutes at 300 a minute


async def test_a_burst_inside_the_budget_does_not_wait() -> None:
    budget, t = budget_for(600)
    for _ in range(300):
        await budget.acquire()
    assert t.sleeps == []


async def test_429_with_retry_after_is_honored_and_lowers_the_rate() -> None:
    budget, t = budget_for(600)
    start = t.now
    budget.penalize(20.0)
    await budget.acquire()
    assert t.now - start >= 20.0
    resumed = t.now
    stamps = [resumed]
    for _ in range(400):
        await budget.acquire()
        stamps.append(t.now)
    first_minute = [s for s in stamps if s < resumed + 60]
    # halved to 150 a minute, plus a little recovery during that minute; far below the 300 budget
    assert len(first_minute) <= 180


async def test_rate_recovers_after_a_quiet_period() -> None:
    budget, t = budget_for(600)
    budget.penalize(1.0)
    t.now += 900
    stamps = []
    for _ in range(400):
        await budget.acquire()
        stamps.append(t.now)
    assert max_in_any_window(stamps) <= 300
    assert max_in_any_window(stamps) > 150


async def test_429_without_retry_after_still_waits() -> None:
    budget, t = budget_for(600)
    start = t.now
    budget.penalize(None)
    await budget.acquire()
    assert t.now - start >= 1.0


async def test_concurrency_is_bounded() -> None:
    budget, _ = budget_for(600, max_concurrency=2)
    running = 0
    peak = 0

    async def task() -> None:
        nonlocal running, peak
        async with budget.slot():
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            running -= 1

    await asyncio.gather(*(task() for _ in range(10)))
    assert peak == 2


async def test_cycle_call_count_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="org_vitrine.backend")
    budget, _ = budget_for(600)
    budget.begin_cycle()
    for _ in range(7):
        await budget.acquire()
    assert budget.end_cycle() == 7
    assert any("backend_calls" in r.message and "count=7" in r.message for r in caplog.records)


async def test_budgeted_client_penalizes_on_429_and_reraises() -> None:
    server = ScriptedMcp(
        lambda _b, _r: Response("slow", status_code=429, headers={"Retry-After": "5"})
    )
    budget, t = budget_for(600)
    inner = McpClient(
        "http://org-backend.test:8080", "t" * 24, transport=httpx.ASGITransport(app=server.app)
    )
    client = BudgetedClient(inner, budget)
    with pytest.raises(e.RateLimitedError):
        await client.call_tool("x", {})
    before = t.now
    await budget.acquire()
    assert t.now - before >= 5.0 - 1e-9


async def test_budgeted_client_counts_every_call() -> None:
    server = ScriptedMcp(tool_ok({}))
    budget, _ = budget_for(600)
    inner = McpClient(
        "http://org-backend.test:8080", "t" * 24, transport=httpx.ASGITransport(app=server.app)
    )
    client = BudgetedClient(inner, budget)
    budget.begin_cycle()
    await client.call_tool("a", {})
    await client.call_tool("b", {})
    assert budget.end_cycle() == 2


def test_fraction_above_one_half_is_refused() -> None:
    with pytest.raises(ValueError, match="fraction"):
        RateBudget(600, 0.9)
