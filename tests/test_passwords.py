"""Password rules and hashing (task 6.6; app-managed-accounts spec, "Passwords are hashed")."""

from __future__ import annotations

import re
from importlib import resources

import pytest
from argon2 import PasswordHasher as Argon2

from org_vitrine.auth.passwords import (
    MIN_LENGTH,
    PasswordPolicyError,
    Passwords,
    check_policy,
    common_passwords,
)

EMAIL = "advisor@example.org"
CHEAP = Argon2(time_cost=1, memory_cost=8, parallelism=1)


def refused(password: str, email: str = EMAIL) -> str:
    with pytest.raises(PasswordPolicyError) as caught:
        check_policy(password, email)
    return str(caught.value)


# ---- the rules ---------------------------------------------------------------------------


def test_a_long_passphrase_of_ordinary_words_is_accepted() -> None:
    check_policy("purple otters bake bread", EMAIL)  # 24 characters
    check_policy("twenty characters!!!", EMAIL)


def test_the_length_rule_is_twelve_characters_and_nothing_else() -> None:
    assert MIN_LENGTH == 12
    assert "at least 12" in refused("elevenchars")  # 11
    check_policy("twelvecharsx", EMAIL)  # 12, all lower case, no digit: no composition rule
    check_policy("a" * 5 + " " * 7 + "b", EMAIL)  # spaces count


def test_a_common_password_is_refused() -> None:
    assert "too common" in refused("password1234")
    assert "too common" in refused("Password1234")  # case does not rescue it
    assert "too common" in refused("PASSWORD1234")
    assert "too common" in refused("qwertyuiop12")


def test_a_password_equal_to_the_email_is_refused() -> None:
    assert "email" in refused("advisor@example.org")
    assert "email" in refused("Advisor@Example.org")
    check_policy("advisor@example.org!", EMAIL)  # merely containing it is not forbidden here


def test_an_absurdly_long_password_is_refused_before_it_is_hashed() -> None:
    assert "at most" in refused("x" * 100_000)


def test_unicode_is_compared_in_normal_form() -> None:
    fullwidth = "\uff50\uff41\uff53\uff53\uff57\uff4f\uff52\uff44\uff11\uff12\uff13\uff14"
    assert "too common" in refused(fullwidth)  # the same characters, wide: still "password1234"
    passwords = Passwords(CHEAP)
    stored = passwords.hash("p\u00e4ssword-is-fine-1")  # composed
    assert passwords.verify(stored, "pa\u0308ssword-is-fine-1") is True  # decomposed


def test_the_messages_never_echo_the_password() -> None:
    for candidate in ("short", "password1234", "advisor@example.org", "x" * 5000):
        assert candidate not in refused(candidate)


# ---- the bundled list --------------------------------------------------------------------


def test_the_bundled_list_is_a_data_file_with_normalized_unique_entries() -> None:
    text = (resources.files("org_vitrine") / "data" / "common_passwords.txt").read_text("utf-8")
    entries = text.splitlines()
    assert len(entries) >= 300
    assert len(set(entries)) == len(entries)
    assert all(e == e.casefold() and e == e.strip() and e for e in entries)
    assert common_passwords() == frozenset(entries)


def test_the_list_covers_the_usual_twelve_character_choices() -> None:
    needed = {"password1234", "123456789012", "qwertyuiop12", "iloveyou1234", "letmein123456"}
    assert needed <= common_passwords()


# ---- hashing -----------------------------------------------------------------------------


def test_a_password_is_stored_only_as_a_salted_argon2id_hash() -> None:
    passwords = Passwords(CHEAP)
    one, two = (
        passwords.hash("purple otters bake bread"),
        passwords.hash("purple otters bake bread"),
    )
    assert one != two  # a per-password salt
    assert one.startswith("$argon2id$")
    assert "purple" not in one
    assert re.fullmatch(r"\$argon2id\$v=19\$m=\d+,t=\d+,p=\d+\$[\w+/]+\$[\w+/]+", one)


def test_verify_accepts_the_right_password_and_nothing_else() -> None:
    passwords = Passwords(CHEAP)
    stored = passwords.hash("purple otters bake bread")
    assert passwords.verify(stored, "purple otters bake bread") is True
    assert passwords.verify(stored, "purple otters bake bread ") is False
    assert passwords.verify(stored, "") is False
    assert passwords.verify("not a hash at all", "purple otters bake bread") is False
    assert passwords.verify("", "purple otters bake bread") is False


def test_the_default_cost_is_not_the_cheap_test_cost() -> None:
    stored = Passwords().hash("purple otters bake bread")
    memory = int(re.search(r"m=(\d+)", stored).group(1))  # type: ignore[union-attr]
    assert memory >= 19456  # at least the OWASP minimum of 19 MiB


def test_burn_does_the_work_of_a_verification_without_a_real_hash() -> None:
    passwords = Passwords(CHEAP)
    assert passwords.burn("anything at all") is False
