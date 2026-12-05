"""Invitations, sessions and login throttling, below the web layer (tasks 6.6 and 6.8)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from org_vitrine.auth.invitations import InvitationStore
from org_vitrine.auth.permissions import Role
from org_vitrine.auth.sessions import SessionStore
from org_vitrine.auth.throttle import ACCOUNT, ADDRESS, Throttle
from org_vitrine.store.audit import AuditLog
from org_vitrine.store.db import Database
from tests.support.webrig import Clock

HOUR = 3600
DAY = 24 * HOUR


@pytest.fixture
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "a.db")


@pytest.fixture
def clock() -> Clock:
    return Clock(2_000_000.0)


def database_bytes(db: Database) -> bytes:
    """The database file and its write-ahead log, which is where fresh rows first land."""
    found = b""
    for suffix in ("", "-wal", "-shm"):
        part = Path(str(db.path) + suffix)
        if part.exists():
            found += part.read_bytes()
    return found


# ---- invitations -------------------------------------------------------------------------


@pytest.fixture
def invitations(db: Database, clock: Clock) -> InvitationStore:
    return InvitationStore(db, audit=AuditLog(db), clock=clock, ttl_seconds=72 * HOUR)


def issue(store: InvitationStore, email: str = "advisor@example.org") -> str:
    return store.issue(
        actor="owner@example.org", email=email, role=Role.COMMENTER, display_name="Ada Advisor"
    )


def test_an_invitation_token_is_long_random_and_url_safe(invitations: InvitationStore) -> None:
    first, second = issue(invitations), issue(invitations, "other@example.org")
    assert first != second
    assert len(first) >= 40 and all(c.isalnum() or c in "-_" for c in first)


def test_an_open_invitation_names_the_email_and_role(invitations: InvitationStore) -> None:
    token = issue(invitations)
    found = invitations.peek(token)
    assert found is not None
    assert (found.email, found.role, found.display_name) == (
        "advisor@example.org",
        Role.COMMENTER,
        "Ada Advisor",
    )


def test_an_unknown_or_malformed_token_finds_nothing(invitations: InvitationStore) -> None:
    issue(invitations)
    for bad in ("", "nope", "x" * 5000, "../../etc/passwd", "a b", "é" * 50):
        assert invitations.peek(bad) is None
        assert invitations.consume(bad) is None


def test_an_invitation_can_be_used_once(invitations: InvitationStore) -> None:
    token = issue(invitations)
    assert invitations.consume(token) is not None
    assert invitations.consume(token) is None
    assert invitations.peek(token) is None


def test_an_invitation_expires_after_its_lifetime(
    invitations: InvitationStore, clock: Clock
) -> None:
    token = issue(invitations)
    clock.now += 72 * HOUR - 1
    assert invitations.peek(token) is not None
    clock.now += 2
    assert invitations.peek(token) is None
    assert invitations.consume(token) is None


def test_the_lifetime_follows_the_setting(db: Database, clock: Clock) -> None:
    short = InvitationStore(db, audit=AuditLog(db), clock=clock, ttl_seconds=HOUR)
    token = issue(short)
    clock.now += HOUR + 1
    assert short.peek(token) is None


def test_the_secret_part_is_nowhere_in_the_database_file(
    db: Database, invitations: InvitationStore
) -> None:
    token = issue(invitations)
    assert token.encode() not in database_bytes(db)
    stored = db.one("SELECT token_hash FROM invitations")
    assert stored is not None
    assert stored["token_hash"] == hashlib.sha256(token.encode()).hexdigest()


def test_a_newer_invitation_replaces_an_older_unused_one(invitations: InvitationStore) -> None:
    old = issue(invitations)
    new = issue(invitations)
    assert invitations.peek(old) is None
    assert invitations.peek(new) is not None


def test_an_invitation_for_another_person_is_left_alone(invitations: InvitationStore) -> None:
    mine = issue(invitations)
    issue(invitations, "other@example.org")
    assert invitations.peek(mine) is not None


def test_issuing_and_using_are_audited_without_the_token(
    db: Database, invitations: InvitationStore
) -> None:
    token = issue(invitations)
    invitations.consume(token)
    events = AuditLog(db).recent(10)
    assert [e.action for e in events] == ["invitation.use", "invitation.issue"]
    assert all(token not in f"{e.actor} {e.detail}" for e in events)
    assert "advisor@example.org" in events[0].detail


def test_two_people_cannot_both_consume_the_same_token(
    db: Database, invitations: InvitationStore
) -> None:
    token = issue(invitations)
    results = [invitations.consume(token) for _ in range(5)]
    assert sum(r is not None for r in results) == 1


def test_forgetting_a_person_removes_their_open_invitations(invitations: InvitationStore) -> None:
    token = issue(invitations)
    invitations.forget("advisor@example.org")
    assert invitations.peek(token) is None


def test_pending_lists_open_invitations_only(invitations: InvitationStore, clock: Clock) -> None:
    open_one = issue(invitations)
    used = issue(invitations, "used@example.org")
    gone = issue(invitations, "gone@example.org")
    invitations.consume(used)
    clock.now += 100 * HOUR
    again = issue(invitations, "again@example.org")
    assert open_one and gone and again
    assert [p.email for p in invitations.pending()] == ["again@example.org"]


# ---- sessions ----------------------------------------------------------------------------


@pytest.fixture
def sessions(db: Database, clock: Clock) -> SessionStore:
    return SessionStore(db, clock=clock, idle_seconds=12 * HOUR, max_seconds=7 * DAY)


def test_a_session_identifier_is_random_and_only_its_hash_is_stored(
    db: Database, sessions: SessionStore
) -> None:
    one, two = sessions.create("a@example.org"), sessions.create("a@example.org")
    assert one != two and len(one) >= 40
    assert one.encode() not in database_bytes(db)
    rows = db.query("SELECT id_hash FROM sessions")
    assert {r["id_hash"] for r in rows} == {
        hashlib.sha256(one.encode()).hexdigest(),
        hashlib.sha256(two.encode()).hexdigest(),
    }


def test_a_live_session_gives_the_email(sessions: SessionStore) -> None:
    sid = sessions.create("a@example.org")
    assert sessions.lookup(sid) == "a@example.org"


def test_an_unknown_identifier_gives_nothing(sessions: SessionStore) -> None:
    sessions.create("a@example.org")
    for bad in ("", "nope", "x" * 10_000, "é" * 60):
        assert sessions.lookup(bad) is None


def test_a_session_ends_after_the_idle_time(sessions: SessionStore, clock: Clock) -> None:
    sid = sessions.create("a@example.org")
    clock.now += 12 * HOUR - 5
    assert sessions.lookup(sid) == "a@example.org"  # and that use restarts the idle clock
    clock.now += 12 * HOUR - 5
    assert sessions.lookup(sid) == "a@example.org"
    clock.now += 12 * HOUR + 5
    assert sessions.lookup(sid) is None


def test_a_session_ends_after_the_absolute_time_however_busy(
    sessions: SessionStore, clock: Clock
) -> None:
    sid = sessions.create("a@example.org")
    start = clock.now
    for hours in range(11, 7 * 24, 11):  # used every 11 hours: never idle for 12
        clock.now = start + hours * HOUR
        assert sessions.lookup(sid) == "a@example.org"
    clock.now = start + 7 * DAY + 1  # the last use was 3 hours earlier, so only the cap ends it
    assert sessions.lookup(sid) is None


def test_an_expired_session_is_deleted_when_it_is_found(
    db: Database, sessions: SessionStore, clock: Clock
) -> None:
    sid = sessions.create("a@example.org")
    clock.now += 8 * DAY
    assert sessions.lookup(sid) is None
    assert db.query("SELECT 1 FROM sessions") == []


def test_revoking_a_session_ends_it(sessions: SessionStore) -> None:
    sid = sessions.create("a@example.org")
    assert sessions.revoke(sid) is True
    assert sessions.lookup(sid) is None
    assert sessions.revoke(sid) is False


def test_revoking_everything_for_a_person_leaves_others(sessions: SessionStore) -> None:
    mine = [sessions.create("a@example.org") for _ in range(3)]
    other = sessions.create("b@example.org")
    assert sessions.revoke_all("a@example.org") == 3
    assert all(sessions.lookup(s) is None for s in mine)
    assert sessions.lookup(other) == "b@example.org"


def test_expired_sessions_are_purged(db: Database, sessions: SessionStore, clock: Clock) -> None:
    sessions.create("a@example.org")
    clock.now += 8 * DAY
    live = sessions.create("b@example.org")
    assert sessions.purge_expired() == 1
    assert sessions.lookup(live) == "b@example.org"


# ---- throttling --------------------------------------------------------------------------


@pytest.fixture
def throttle(db: Database, clock: Clock) -> Throttle:
    return Throttle(db, clock=clock)


def fail(throttle: Throttle, rule: object, who: str, times: int) -> None:
    for _ in range(times):
        throttle.record_failure(rule, who)  # type: ignore[arg-type]


def test_four_failures_do_not_delay_anyone(throttle: Throttle) -> None:
    fail(throttle, ACCOUNT, "a@example.org", 4)
    assert throttle.wait_for(ACCOUNT, "a@example.org") == 0


def test_the_fifth_failure_starts_a_delay_that_grows(throttle: Throttle, clock: Clock) -> None:
    fail(throttle, ACCOUNT, "a@example.org", 5)
    first = throttle.wait_for(ACCOUNT, "a@example.org")
    assert first >= 30
    clock.now += first + 1
    assert throttle.wait_for(ACCOUNT, "a@example.org") == 0
    fail(throttle, ACCOUNT, "a@example.org", 1)  # a sixth failure
    second = throttle.wait_for(ACCOUNT, "a@example.org")
    assert second > first


def test_the_delay_is_capped_at_fifteen_minutes(throttle: Throttle, clock: Clock) -> None:
    for _ in range(30):
        clock.now += throttle.wait_for(ACCOUNT, "a@example.org") + 1
        fail(throttle, ACCOUNT, "a@example.org", 1)
    assert throttle.wait_for(ACCOUNT, "a@example.org") == 15 * 60


def test_a_success_clears_the_account_count(throttle: Throttle, clock: Clock) -> None:
    fail(throttle, ACCOUNT, "a@example.org", 4)
    throttle.record_success(ACCOUNT, "a@example.org")
    fail(throttle, ACCOUNT, "a@example.org", 4)
    assert throttle.wait_for(ACCOUNT, "a@example.org") == 0


def test_failures_far_apart_do_not_add_up(throttle: Throttle, clock: Clock) -> None:
    fail(throttle, ACCOUNT, "a@example.org", 4)
    clock.now += 2 * HOUR
    fail(throttle, ACCOUNT, "a@example.org", 4)
    assert throttle.wait_for(ACCOUNT, "a@example.org") == 0


def test_accounts_and_addresses_are_counted_apart(throttle: Throttle) -> None:
    fail(throttle, ACCOUNT, "a@example.org", 5)
    assert throttle.wait_for(ACCOUNT, "a@example.org") > 0
    assert throttle.wait_for(ACCOUNT, "b@example.org") == 0
    assert throttle.wait_for(ADDRESS, "a@example.org") == 0  # the same text, a different kind


def test_an_address_is_limited_at_a_higher_count_than_an_account(throttle: Throttle) -> None:
    fail(throttle, ADDRESS, "203.0.113.9", 19)
    assert throttle.wait_for(ADDRESS, "203.0.113.9") == 0
    fail(throttle, ADDRESS, "203.0.113.9", 1)
    assert throttle.wait_for(ADDRESS, "203.0.113.9") > 0


def test_the_name_being_counted_is_stored_only_as_a_hash(db: Database, throttle: Throttle) -> None:
    fail(throttle, ACCOUNT, "someone.private@example.org", 1)
    assert b"someone.private" not in database_bytes(db)
    fail(throttle, ADDRESS, "203.0.113.77", 1)
    assert b"203.0.113.77" not in database_bytes(db)


def test_recording_a_failure_says_when_a_block_began(throttle: Throttle) -> None:
    started = [throttle.record_failure(ACCOUNT, "a@example.org") for _ in range(6)]
    assert started == [False, False, False, False, True, False]


def test_old_rows_are_purged(db: Database, throttle: Throttle, clock: Clock) -> None:
    fail(throttle, ACCOUNT, "a@example.org", 1)
    clock.now += 3 * DAY
    assert throttle.purge() == 1
    assert db.query("SELECT 1 FROM account_throttle") == []


def test_one_address_hammering_many_emails_blocks_the_address_not_the_accounts(
    throttle: Throttle,
) -> None:
    for n in range(25):
        fail(throttle, ACCOUNT, f"person{n}@example.org", 1)
        fail(throttle, ADDRESS, "203.0.113.9", 1)
    assert throttle.wait_for(ADDRESS, "203.0.113.9") > 0
    assert all(throttle.wait_for(ACCOUNT, f"person{n}@example.org") == 0 for n in range(25))
