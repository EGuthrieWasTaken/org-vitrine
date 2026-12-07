"""One-time codes and the sealed secret (task 6.7; RFC 6238 and RFC 4226)."""

from __future__ import annotations

import base64

import pytest

from org_vitrine.auth.secretbox import SecretBox
from org_vitrine.auth.totp import (
    STEP_SECONDS,
    code_for,
    new_secret,
    provisioning_uri,
    step_of,
    verify,
)

# RFC 6238 appendix B: 8-digit codes, with each algorithm's own ASCII secret.
SHA1 = b"12345678901234567890"
SHA256 = b"12345678901234567890123456789012"
SHA512 = b"1234567890123456789012345678901234567890123456789012345678901234"
VECTORS = [
    (59, "94287082", "46119246", "90693936"),
    (1111111109, "07081804", "68084774", "25091201"),
    (1111111111, "14050471", "67062674", "99943326"),
    (1234567890, "89005924", "91819424", "93441116"),
    (2000000000, "69279037", "90698825", "38618901"),
    (20000000000, "65353130", "77737706", "47863826"),
]


@pytest.mark.parametrize(("at", "sha1", "sha256", "sha512"), VECTORS)
def test_the_rfc_6238_test_vectors(at: int, sha1: str, sha256: str, sha512: str) -> None:
    counter = at // STEP_SECONDS
    assert code_for(SHA1, counter, digits=8, algorithm="sha1") == sha1
    assert code_for(SHA256, counter, digits=8, algorithm="sha256") == sha256
    assert code_for(SHA512, counter, digits=8, algorithm="sha512") == sha512


def test_the_rfc_4226_counter_vectors() -> None:
    expected = ["755224", "287082", "359152", "969429", "338314", "254676", "287922", "162583"]
    assert [code_for(SHA1, i) for i in range(8)] == expected


def secret_bytes(b32: str) -> bytes:
    return base64.b32decode(b32 + "=" * (-len(b32) % 8))


def test_a_new_secret_is_160_random_bits_in_base32_without_padding() -> None:
    first, second = new_secret(), new_secret()
    assert first != second
    assert len(secret_bytes(first)) == 20
    assert "=" not in first and first == first.upper()


def at(secret: str, when: float, offset: int = 0) -> str:
    return code_for(secret_bytes(secret), step_of(when) + offset)


def test_a_code_from_the_current_step_is_accepted() -> None:
    secret = new_secret()
    assert verify(secret, at(secret, 1_000_000), now=1_000_000, last_step=None) == step_of(
        1_000_000
    )


def test_one_step_of_tolerance_each_way_and_no_more() -> None:
    secret, now = new_secret(), 1_000_000.0
    for offset in (-1, 1):
        assert verify(secret, at(secret, now, offset), now=now, last_step=None) is not None
    for offset in (-2, 2, 10):
        assert verify(secret, at(secret, now, offset), now=now, last_step=None) is None


def test_a_code_is_accepted_once_only() -> None:
    secret, now = new_secret(), 1_000_000.0
    code = at(secret, now)
    first = verify(secret, code, now=now, last_step=None)
    assert first is not None
    assert verify(secret, code, now=now, last_step=first) is None  # same step again
    assert verify(secret, code, now=now + 1, last_step=first) is None


def test_an_older_code_is_refused_after_a_newer_one_was_used() -> None:
    secret, now = new_secret(), 1_000_000.0
    newer = verify(secret, at(secret, now, 1), now=now, last_step=None)
    assert newer is not None
    assert verify(secret, at(secret, now, -1), now=now, last_step=newer) is None
    assert verify(secret, at(secret, now, 0), now=now, last_step=newer) is None


FULLWIDTH = "".join(chr(0xFF10 + int(d)) for d in "123456")  # digits that are not ASCII


@pytest.mark.parametrize("bad", ["", "12345", "1234567", "abcdef", "12 34", FULLWIDTH, "0" * 1000])
def test_a_malformed_code_is_refused(bad: str) -> None:
    secret = new_secret()
    assert verify(secret, bad, now=1_000_000, last_step=None) is None


def test_spaces_typed_in_the_middle_of_a_code_are_tolerated() -> None:
    secret, now = new_secret(), 1_000_000.0
    code = at(secret, now)
    assert verify(secret, f"{code[:3]} {code[3:]}", now=now, last_step=None) is not None


def test_the_provisioning_address_names_the_service_and_the_account() -> None:
    uri = provisioning_uri("advisor@example.org", "JBSWY3DPEHPK3PXP", issuer="Task progress")
    assert uri == (
        "otpauth://totp/Task%20progress:advisor%40example.org"
        "?secret=JBSWY3DPEHPK3PXP&issuer=Task%20progress&algorithm=SHA1&digits=6&period=30"
    )


# ---- the sealed secret -------------------------------------------------------------------

KEY = "k" * 40


def test_a_sealed_secret_opens_only_with_the_same_key_and_account() -> None:
    box = SecretBox(KEY)
    sealed = box.seal("JBSWY3DPEHPK3PXP", context="advisor@example.org")
    assert "JBSWY3DPEHPK3PXP" not in sealed
    assert box.open(sealed, context="advisor@example.org") == "JBSWY3DPEHPK3PXP"
    assert box.open(sealed, context="other@example.org") is None  # moved to another account
    assert SecretBox("j" * 40).open(sealed, context="advisor@example.org") is None


def test_sealing_twice_gives_different_text() -> None:
    box = SecretBox(KEY)
    assert box.seal("same", context="a") != box.seal("same", context="a")


@pytest.mark.parametrize("damaged", ["", "not base64 !!", "AAAA", "x" * 200])
def test_a_damaged_or_foreign_value_opens_to_nothing(damaged: str) -> None:
    assert SecretBox(KEY).open(damaged, context="a") is None


def test_a_flipped_byte_is_detected() -> None:
    box = SecretBox(KEY)
    raw = bytearray(base64.urlsafe_b64decode(box.seal("JBSWY3DPEHPK3PXP", context="a")))
    raw[-1] ^= 1
    assert box.open(base64.urlsafe_b64encode(bytes(raw)).decode(), context="a") is None
