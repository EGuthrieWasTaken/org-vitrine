"""Sync states, how failures map to them, and when to try again (design.md decision 9).

``docs/sync.md`` has the table of these states; a test keeps the two in step. Only the owner is
ever shown a state or a code, and a code is one of a short fixed set of words, never backend
text.
"""

from __future__ import annotations

import math
import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from org_vitrine.backend import errors as e

#: The code the startup check leaves in the stored state; the pages withhold data on it.
CONTRACT_MISMATCH = e.CONTRACT_MISMATCH


class SyncState(StrEnum):
    OK = "ok"
    LOADING = "loading"
    DEGRADED = "degraded"
    CONFLICT = "conflict"
    BEHIND_OUTSIDE_SCOPE = "behind_outside_scope"
    UNEXPECTED_CHANGES = "unexpected_changes"
    AUTH_FAILED = "auth_failed"
    MISCONFIGURED = "misconfigured"


FAILURE_STATES = frozenset(SyncState) - {SyncState.OK, SyncState.LOADING}

SYNC_NOW_MIN_GAP_SECONDS = 30
BACKOFF_CAP_SECONDS = 900.0
_SLOW_CAPS = {
    SyncState.CONFLICT: 300.0,
    SyncState.BEHIND_OUTSIDE_SCOPE: 300.0,
    SyncState.UNEXPECTED_CHANGES: 300.0,
    SyncState.AUTH_FAILED: 600.0,
}
_CODE_RE = re.compile(r"^[a-z0-9_]{1,40}$")


@dataclass(frozen=True)
class Classification:
    state: SyncState
    code: str
    retry_after: float | None = None


def code_of(exc: e.BackendError) -> str:
    """The short fixed code of a backend error, or ``unknown`` when it is not one."""
    return exc.code if _CODE_RE.match(exc.code) else "unknown"


_code = code_of


def classify(exc: BaseException) -> Classification:
    """The state a failed cycle leaves the service in. Never carries the exception's text."""
    if isinstance(exc, e.ConflictError):
        return Classification(SyncState.CONFLICT, _code(exc))
    if isinstance(exc, e.OutsideScopeError):
        return Classification(SyncState.BEHIND_OUTSIDE_SCOPE, _code(exc))
    if isinstance(exc, e.OutsideScopeCommitsError | e.DirtyWorktreeError):
        return Classification(SyncState.UNEXPECTED_CHANGES, _code(exc))
    if isinstance(exc, e.AuthFailedError):
        return Classification(SyncState.AUTH_FAILED, _code(exc))
    if isinstance(exc, e.HostRejectedError | e.NotFoundError | e.ContractMismatchError):
        return Classification(SyncState.MISCONFIGURED, _code(exc))
    if isinstance(exc, e.RateLimitedError):
        return Classification(SyncState.DEGRADED, "rate_limited", exc.retry_after)
    if isinstance(exc, e.BackendError):
        return Classification(SyncState.DEGRADED, _code(exc))
    return Classification(SyncState.DEGRADED, "internal")


def delay_for(
    state: SyncState,
    failures: int,
    interval: float,
    *,
    retry_after: float | None = None,
    rng: Callable[[], float] = random.random,
) -> float | None:
    """Seconds until the next attempt, or None when the worker should stop trying by itself.

    Failures back off exponentially from the normal interval, with +/-20% jitter so a restart of
    the backend is not met by a synchronized burst. States that need a person poll more slowly
    but never stop, except a wrong configuration, which only "sync now" or a restart retries.
    """
    if state is SyncState.MISCONFIGURED:
        return None
    if state in (SyncState.OK, SyncState.LOADING):
        return interval
    cap = _SLOW_CAPS.get(state, BACKOFF_CAP_SECONDS)
    exponent = min(max(failures, 1) - 1, 16)
    jitter = 0.8 + 0.4 * rng()
    delay = min(cap, interval * (2**exponent) * jitter)
    if retry_after is not None:
        delay = max(delay, retry_after)
    return float(math.floor(delay * 1000) / 1000)
