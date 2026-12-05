"""The accounts provider's rules, below the web layer (tasks 6.6 to 6.9).

Each test names a scenario of the app-managed-accounts spec.
"""

from __future__ import annotations

import logging
import statistics
import time
from pathlib import Path

import pytest

from org_vitrine.auth.accounts import AcceptError, InvitationInvalid
from org_vitrine.auth.people import PeopleError
from org_vitrine.auth.permissions import Role
from tests.support.accounts_rig import (
    GOOD_PASSWORD,
    OTHER_PASSWORD,
    Harness,
    code_now,
)
from tests.support.webrig import OWNER

HOUR = 3600
ADDRESS = "203.0.113.9"
EMAIL = "advisor@example.org"


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


@pytest.fixture
def no_totp(tmp_path: Path) -> Harness:
    return Harness(tmp_path, ACCOUNTS_REQUIRE_TOTP="false")


def login(
    h: Harness,
    email: str = EMAIL,
    password: str = GOOD_PASSWORD,
    code: str = "",
    address: str = ADDRESS,
    previous: str | None = None,
):  # type: ignore[no-untyped-def]
    return h.service.login(
        email=email, password=password, code=code, address=address, previous_session=previous
    )


# ---- invitations -------------------------------------------------------------------------


def test_the_owner_invites_a_person_with_a_role(h: Harness) -> None:
    token = h.invite()
    user = h.people.lookup(EMAIL)
    assert user is not None and user.role is Role.COMMENTER and user.display_name == "Ada Advisor"
    assert h.service.link_for(token) == f"https://vitrine.example.org/accept/{token}"
    assert h.service.open_invitation(token) is not None


def test_inviting_someone_already_on_the_list_is_refused(h: Harness) -> None:
    h.invite()
    with pytest.raises(PeopleError):
        h.invite()


def test_inviting_with_a_bad_name_or_role_creates_no_invitation(h: Harness) -> None:
    with pytest.raises(PeopleError):
        h.service.invite(actor=OWNER, email=EMAIL, display_name="Bad [name]", role=Role.COMMENTER)
    with pytest.raises(PeopleError):
        h.service.invite(actor=OWNER, email=EMAIL, display_name="Ada", role=Role.OWNER)
    assert h.service.invitations.pending() == []
    assert h.people.lookup(EMAIL) is None


def test_a_link_used_twice_is_refused_the_second_time(no_totp: Harness) -> None:
    h = no_totp
    token = h.invite()
    h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD)
    with pytest.raises(InvitationInvalid):
        h.service.set_password(token, OTHER_PASSWORD, OTHER_PASSWORD)
    assert login(h).session  # and the first password still stands, not the second
    assert login(h, password=OTHER_PASSWORD).session is None


def test_an_expired_link_is_refused_and_a_new_one_can_be_issued(h: Harness) -> None:
    token = h.invite()
    h.clock.now += 72 * HOUR + 1
    with pytest.raises(InvitationInvalid):
        h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD)
    fresh = h.service.reissue(actor=OWNER, email=EMAIL)
    assert h.service.set_password(fresh, GOOD_PASSWORD, GOOD_PASSWORD).enrollment is not None


def test_a_link_for_a_person_who_has_since_been_removed_is_refused(h: Harness) -> None:
    token = h.invite()
    h.people.remove(actor=OWNER, email=EMAIL)
    with pytest.raises(InvitationInvalid):
        h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD)


def test_a_link_is_refused_when_the_role_was_removed_by_some_other_route(h: Harness) -> None:
    token = h.invite()
    h.db.execute("DELETE FROM users WHERE email = ?", (EMAIL,))  # not through the store's hook
    with pytest.raises(InvitationInvalid):
        h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD)


def test_an_unknown_link_is_refused_the_same_way_as_a_used_one(h: Harness) -> None:
    for bad in ("", "short", "x" * 43, "a" * 5000):
        with pytest.raises(InvitationInvalid):
            h.service.set_password(bad, GOOD_PASSWORD, GOOD_PASSWORD)
        assert h.service.open_invitation(bad) is None


# ---- passwords at acceptance -------------------------------------------------------------


def test_a_weak_password_is_refused_and_the_link_stays_usable(h: Harness) -> None:
    token = h.invite()
    for weak, fragment in (
        ("password1234", "too common"),
        ("short", "at least 12"),
        (EMAIL, "email"),
    ):
        with pytest.raises(AcceptError) as caught:
            h.service.set_password(token, weak, weak)
        assert fragment in str(caught.value)
        assert weak not in str(caught.value)
    assert h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD).enrollment is not None


def test_two_different_passwords_are_refused(h: Harness) -> None:
    token = h.invite()
    with pytest.raises(AcceptError) as caught:
        h.service.set_password(token, GOOD_PASSWORD, OTHER_PASSWORD)
    assert "not the same" in str(caught.value)
    assert h.db.query("SELECT 1 FROM credentials") == []


def test_a_long_passphrase_is_accepted(h: Harness) -> None:
    token = h.invite()
    phrase = "correct purple battery"  # ordinary words, 22 characters
    assert h.service.set_password(token, phrase, phrase).enrollment is not None


# ---- the second factor at enrollment -----------------------------------------------------


def test_enrollment_shows_the_secret_and_the_account_is_not_usable_until_a_code_is_entered(
    h: Harness,
) -> None:
    token = h.invite()
    accepted = h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD)
    assert accepted.session is None and accepted.enrollment is not None
    enrollment = accepted.enrollment
    assert enrollment.uri.startswith("otpauth://totp/") and enrollment.secret in enrollment.uri
    # right password and a right code, but the enrollment was never confirmed
    assert login(h, code=code_now(enrollment.secret, h.clock)).session is None
    assert login(h).session is None


def test_a_wrong_code_at_enrollment_leaves_the_link_open_for_another_try(h: Harness) -> None:
    token = h.invite()
    secret = h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD).enrollment.secret  # type: ignore[union-attr]
    assert h.service.confirm_code(token, "000000") is None
    assert h.service.pending_enrollment(token) is not None
    assert h.service.pending_enrollment(token).secret == secret  # type: ignore[union-attr]
    assert h.service.confirm_code(token, code_now(secret, h.clock)) is not None


def test_a_confirmed_enrollment_uses_the_link_up_and_signs_the_person_in(h: Harness) -> None:
    token = h.invite()
    secret = h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD).enrollment.secret  # type: ignore[union-attr]
    session = h.service.confirm_code(token, code_now(secret, h.clock))
    assert session is not None and h.service.sessions.lookup(session) == EMAIL
    with pytest.raises(InvitationInvalid):
        h.service.confirm_code(token, code_now(secret, h.clock, 1))
    with pytest.raises(InvitationInvalid):
        h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD)


def test_the_code_that_finished_enrollment_cannot_be_used_to_log_in(h: Harness) -> None:
    token = h.invite()
    secret = h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD).enrollment.secret  # type: ignore[union-attr]
    spent = code_now(secret, h.clock)
    h.service.confirm_code(token, spent)
    assert login(h, code=spent).session is None  # a code is accepted once only
    h.clock.now += 31
    assert login(h, code=code_now(secret, h.clock)).session is not None


def test_the_secret_is_stored_encrypted(h: Harness) -> None:
    token = h.invite()
    secret = h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD).enrollment.secret  # type: ignore[union-attr]
    row = h.db.one("SELECT totp_secret_enc FROM credentials")
    assert row is not None and secret not in row["totp_secret_enc"]
    from tests.test_account_stores import database_bytes

    assert secret.encode() not in database_bytes(h.db)


# ---- logging in --------------------------------------------------------------------------


def test_a_correct_password_and_code_log_in(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    result = login(h, code=code_now(secret, h.clock))
    assert result.status == "ok" and result.session is not None
    assert h.service.sessions.lookup(result.session) == EMAIL


def test_a_second_login_with_the_same_code_is_refused(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    code = code_now(secret, h.clock)
    assert login(h, code=code).status == "ok"
    assert login(h, code=code).status == "failed"  # a code is accepted once only
    h.clock.now += 5
    assert login(h, code=code).status == "failed"


def test_an_earlier_step_is_refused_after_a_later_one_was_used(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    assert login(h, code=code_now(secret, h.clock, 1)).status == "ok"
    assert login(h, code=code_now(secret, h.clock, 0)).status == "failed"


def test_with_the_second_factor_disabled_a_password_is_enough(no_totp: Harness) -> None:
    h = no_totp
    assert h.enrolled() is None
    assert login(h).status == "ok"
    assert login(h, password=OTHER_PASSWORD).status == "failed"
    assert h.db.one("SELECT totp_secret_enc FROM credentials")["totp_secret_enc"] is None  # type: ignore[index]


def test_an_account_made_without_the_second_factor_must_enroll_once_it_is_required(
    h: Harness, no_totp: Harness
) -> None:
    no_totp.enrolled()
    # the same rows read by a service that requires the second factor
    from org_vitrine.auth.accounts import AccountService

    strict = AccountService(
        settings=h.settings, db=no_totp.db, audit=no_totp.audit, people=no_totp.people,
        clock=no_totp.clock, passwords=no_totp.service.passwords,
    )  # fmt: skip
    assert (
        strict.login(
            email=EMAIL,
            password=GOOD_PASSWORD,
            code="123456",
            address=ADDRESS,
            previous_session=None,
        ).status
        == "failed"
    )


def test_the_failure_is_the_same_for_every_kind_of_failure(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    cases = [
        login(h, email="nobody@example.org", code=code_now(secret, h.clock)),  # unknown email
        login(h, password=OTHER_PASSWORD, code=code_now(secret, h.clock)),  # wrong password
        login(h, code="000000"),  # wrong code
        login(h, code=""),  # no code
        login(h, email="not an email", code="1"),  # malformed
    ]
    assert {(r.status, r.session, r.wait_seconds) for r in cases} == {("failed", None, 0)}


def test_six_wrong_passwords_delay_the_sixth_even_when_it_is_right(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    for _ in range(5):
        assert login(h, password=OTHER_PASSWORD).status == "failed"
    delayed = login(h, code=code_now(secret, h.clock))  # the right password and code
    assert delayed.status == "wait" and delayed.session is None and delayed.wait_seconds > 0
    h.clock.now += delayed.wait_seconds + 1
    assert login(h, code=code_now(secret, h.clock)).status == "ok"


def test_a_wait_applies_to_an_unknown_email_exactly_as_to_a_real_one(h: Harness) -> None:
    h.enrolled()
    for email in (EMAIL, "ghost@example.org"):
        for _ in range(5):
            login(h, email=email, password=OTHER_PASSWORD, address="198.51.100.1")
        again = login(h, email=email, password=OTHER_PASSWORD, address="198.51.100.2")
        assert (again.status, again.session) == ("wait", None), email


def test_one_address_trying_many_emails_is_limited_without_locking_any_account(
    h: Harness,
) -> None:
    secret = h.enrolled()
    assert secret is not None
    for n in range(20):
        login(h, email=f"guess{n}@example.org", password=OTHER_PASSWORD, address="198.51.100.7")
    blocked = login(h, address="198.51.100.7", code=code_now(secret, h.clock))
    assert blocked.status == "wait"
    # the real account, reached from elsewhere, is not locked
    assert login(h, address="192.0.2.55", code=code_now(secret, h.clock)).status == "ok"


def test_a_success_does_not_reset_an_address_count(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    for n in range(19):
        login(h, email=f"guess{n}@example.org", password=OTHER_PASSWORD, address="198.51.100.7")
    assert login(h, address="198.51.100.7", code=code_now(secret, h.clock)).status == "ok"
    h.clock.now += 31
    login(h, email="more@example.org", password=OTHER_PASSWORD, address="198.51.100.7")
    assert login(h, address="198.51.100.7").status == "wait"  # the count was not forgiven


def test_a_login_starts_a_new_session_and_ends_the_one_it_replaces(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    old = h.service.sessions.create(EMAIL)
    result = login(h, code=code_now(secret, h.clock), previous=old)
    assert result.session is not None and result.session != old
    assert h.service.sessions.lookup(old) is None


def test_an_identifier_chosen_before_login_is_not_valid_after_it(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    chosen = "attacker-chosen-identifier-0123456789"
    result = login(h, code=code_now(secret, h.clock), previous=chosen)
    assert result.session != chosen
    assert h.service.sessions.lookup(chosen) is None


def test_timing_does_not_tell_an_unknown_email_from_a_wrong_password(tmp_path: Path) -> None:
    from argon2 import PasswordHasher as Argon2

    from org_vitrine.auth.accounts import AccountService
    from org_vitrine.auth.passwords import Passwords

    h = Harness(tmp_path, ACCOUNTS_REQUIRE_TOTP="false")
    # a cost that takes a measurable few milliseconds
    h.service = AccountService(
        settings=h.settings, db=h.db, audit=h.audit, people=h.people, clock=h.clock,
        passwords=Passwords(Argon2(time_cost=2, memory_cost=19456, parallelism=1)),
    )  # fmt: skip
    h.enrolled()

    def median_ms(email: str) -> float:
        samples = []
        for n in range(12):
            h.clock.now += 5000  # far apart, so no wait is ever imposed
            started = time.perf_counter()
            h.service.login(
                email=email, password=OTHER_PASSWORD, code="", address=f"192.0.2.{n + 1}",
                previous_session=None,
            )  # fmt: skip
            samples.append((time.perf_counter() - started) * 1000)
        return statistics.median(samples)

    real, unknown = median_ms(EMAIL), median_ms("ghost@example.org")
    assert real > 2.0, "the hash must take measurable time for this test to mean anything"
    assert abs(real - unknown) <= 0.5 * max(real, unknown), (real, unknown)


# ---- ending sessions ---------------------------------------------------------------------


def test_removing_a_role_ends_the_session_and_the_account(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    session = login(h, code=code_now(secret, h.clock)).session
    assert session is not None
    h.people.remove(actor=OWNER, email=EMAIL)
    assert h.service.sessions.lookup(session) is None
    assert h.db.query("SELECT 1 FROM sessions") == []
    assert h.db.query("SELECT 1 FROM credentials") == []


def test_logout_ends_the_session_for_good(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    session = login(h, code=code_now(secret, h.clock)).session
    assert session is not None
    h.service.logout(session)
    assert h.service.sessions.lookup(session) is None
    h.service.logout(session)  # twice is harmless


# ---- recovery ----------------------------------------------------------------------------


def test_reissuing_ends_the_old_password_secret_and_sessions(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    session = login(h, code=code_now(secret, h.clock)).session
    assert session is not None
    h.clock.now += 31
    link = h.service.reissue(actor=OWNER, email=EMAIL)
    assert h.service.sessions.lookup(session) is None
    assert login(h, code=code_now(secret, h.clock)).status == "failed"  # old password and secret
    new_secret = h.service.set_password(link, OTHER_PASSWORD, OTHER_PASSWORD).enrollment.secret  # type: ignore[union-attr]
    assert new_secret != secret
    assert h.service.confirm_code(link, code_now(new_secret, h.clock)) is not None
    h.clock.now += 31
    assert login(h, password=OTHER_PASSWORD, code=code_now(new_secret, h.clock)).status == "ok"
    h.clock.now += 31
    assert login(h, password=GOOD_PASSWORD, code=code_now(secret, h.clock)).status == "failed"


def test_reissuing_for_someone_with_no_role_is_refused(h: Harness) -> None:
    with pytest.raises(PeopleError):
        h.service.reissue(actor=OWNER, email="stranger@example.org")


def test_the_configured_owner_can_be_reissued_to_without_a_table_row(h: Harness) -> None:
    link = h.service.reissue(actor="operator", email=OWNER)
    invitation = h.service.open_invitation(link)
    assert invitation is not None and invitation.role is Role.OWNER
    accepted = h.service.set_password(link, GOOD_PASSWORD, GOOD_PASSWORD)
    assert accepted.enrollment is not None
    session = h.service.confirm_code(link, code_now(accepted.enrollment.secret, h.clock))
    assert session is not None and h.service.sessions.lookup(session) == OWNER


# ---- the audit list ----------------------------------------------------------------------


def test_account_events_are_recorded_without_any_secret(
    h: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    token = h.invite()
    accepted = h.service.set_password(token, GOOD_PASSWORD, GOOD_PASSWORD)
    assert accepted.enrollment is not None
    secret = accepted.enrollment.secret
    enroll_code = code_now(secret, h.clock)
    session = h.service.confirm_code(token, enroll_code)
    assert session is not None
    h.service.logout(session)
    h.clock.now += 31
    login_code = code_now(secret, h.clock)
    login(h, password=OTHER_PASSWORD, code=login_code)  # a failure
    login(h, code=login_code)  # a success
    reissued = h.service.reissue(actor=OWNER, email=EMAIL)

    events = h.audit.recent(100)
    actions = [e.action for e in events]
    for expected in (
        "invitation.issue", "invitation.use", "login.success", "login.failure", "logout",
        "credentials.reset", "session.revoke",
    ):  # fmt: skip
        assert expected in actions, expected
    failure = next(e for e in events if e.action == "login.failure")
    assert failure.actor == EMAIL and "password" in failure.detail
    everything = " ".join(f"{e.actor} {e.action} {e.detail}" for e in events) + caplog.text
    for secret_text in (
        GOOD_PASSWORD,
        OTHER_PASSWORD,
        secret,
        enroll_code,
        login_code,
        token,
        reissued,
    ):
        assert secret_text not in everything, secret_text
    from tests.test_account_stores import database_bytes

    stored = database_bytes(h.db)
    for secret_text in (GOOD_PASSWORD, OTHER_PASSWORD, token, reissued):
        assert secret_text.encode() not in stored


def test_a_failure_for_an_address_that_is_not_an_email_is_recorded_without_the_text(
    h: Harness,
) -> None:
    login(h, email="<script>alert(1)</script> " + "x" * 400)
    event = h.audit.recent(1)[0]
    assert event.action == "login.failure"
    assert "script" not in event.actor and len(event.actor) < 60


def test_the_start_of_a_wait_is_recorded_once(h: Harness) -> None:
    h.enrolled()
    for _ in range(8):
        login(h, password=OTHER_PASSWORD)
    actions = [e.action for e in h.audit.recent(50)]
    assert actions.count("login.blocked") == 1
    assert actions.count("login.failure") == 5  # waits are not recorded as failures


# ---- housekeeping ------------------------------------------------------------------------


def test_expired_sessions_and_old_throttle_rows_are_cleared_as_logins_come_in(h: Harness) -> None:
    secret = h.enrolled()
    assert secret is not None
    stale = h.service.sessions.create(EMAIL)
    login(h, email="ghost@example.org", password=OTHER_PASSWORD)  # leaves a throttle row
    assert len(h.db.query("SELECT 1 FROM account_throttle")) == 2
    h.clock.now += 8 * 24 * HOUR
    login(h, code=code_now(secret, h.clock))  # any attempt after the interval tidies up
    assert h.service.sessions.lookup(stale) is None
    assert len(h.db.query("SELECT 1 FROM sessions")) == 1  # only the one just made
    assert h.db.query("SELECT 1 FROM account_throttle WHERE failures > 0") == []
