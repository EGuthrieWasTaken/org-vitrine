"""Delays for repeated failed logins, per account and per client address.

After a number of failures in a row the account (or address) is refused for a while, and each
further failure doubles the wait up to a cap. A wait is imposed before the password is looked at,
so a correct password during the wait is refused too. Failures are counted for the *name tried*,
whether or not such an account exists, so the delays tell a caller nothing about which emails are
real. The names are stored only as hashes.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable
from dataclasses import dataclass

from org_vitrine.store.db import Database

QUIET_RESET_SECONDS = 3600


@dataclass(frozen=True)
class Rule:
    kind: str
    threshold: int  # failures in a row before the first wait
    base_delay: int  # seconds for the first wait; doubles with each further failure
    max_delay: int


ACCOUNT = Rule("acct", threshold=5, base_delay=30, max_delay=15 * 60)
ADDRESS = Rule("addr", threshold=20, base_delay=60, max_delay=15 * 60)


def _key(rule: Rule, name: str) -> str:
    digest = hashlib.sha256(f"{rule.kind}\0{name.strip().casefold()}".encode()).hexdigest()
    return f"{rule.kind}:{digest}"


class Throttle:
    def __init__(self, db: Database, *, clock: Callable[[], float]) -> None:
        self._db = db
        self._clock = clock

    def wait_for(self, rule: Rule, name: str) -> int:
        """Whole seconds this name must still wait, or 0."""
        row = self._db.one(
            "SELECT blocked_until FROM account_throttle WHERE key = ?", (_key(rule, name),)
        )
        if row is None or row["blocked_until"] is None:
            return 0
        return max(0, math.ceil(float(row["blocked_until"]) - self._clock()))

    def record_failure(self, rule: Rule, name: str) -> bool:
        """Count a failure. True when this one started the name's first wait."""
        key = _key(rule, name)
        now = int(self._clock())
        with self._db.transaction():
            row = self._db.one(
                "SELECT failures, window_start FROM account_throttle WHERE key = ?", (key,)
            )
            # ``window_start`` is the time of the latest failure: a quiet hour forgives the count.
            failures = 1
            if row is not None and now - row["window_start"] <= QUIET_RESET_SECONDS:
                failures = row["failures"] + 1
            blocked_until = None
            if failures >= rule.threshold:
                delay = min(rule.base_delay * 2 ** (failures - rule.threshold), rule.max_delay)
                blocked_until = now + delay
            self._db.execute(
                "INSERT INTO account_throttle (key, failures, window_start, blocked_until) "
                "VALUES (?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET failures = excluded.failures, "
                "window_start = excluded.window_start, blocked_until = excluded.blocked_until",
                (key, failures, now, blocked_until),
            )
            return failures == rule.threshold

    def record_success(self, rule: Rule, name: str) -> None:
        self._db.execute("DELETE FROM account_throttle WHERE key = ?", (_key(rule, name),))

    def purge(self) -> int:
        """Forget names that have been quiet for a day and are not waiting."""
        now = int(self._clock())
        return self._db.execute(
            "DELETE FROM account_throttle WHERE window_start <= ? "
            "AND (blocked_until IS NULL OR blocked_until <= ?)",
            (now - 86400, now),
        )
