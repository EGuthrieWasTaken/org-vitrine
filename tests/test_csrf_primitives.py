"""The forgery token and the same-origin check (task 6.5, building blocks)."""

import pytest

from org_vitrine.auth.csrf import CsrfProtector, same_origin
from tests.support.access_tokens import make_request

SECRET = "s" * 40


def test_a_token_is_bound_to_the_identity() -> None:
    csrf = CsrfProtector(SECRET)
    token = csrf.token("alex@example.org")
    assert csrf.verify("alex@example.org", token)
    assert not csrf.verify("pat@example.org", token)


def test_tokens_from_another_secret_are_refused() -> None:
    assert not CsrfProtector("t" * 40).verify(
        "a@example.org", CsrfProtector(SECRET).token("a@example.org")
    )


@pytest.mark.parametrize("bad", [None, "", " ", "x", "0" * 64, "A" * 10_000])
def test_missing_or_wrong_tokens_are_refused(bad: str | None) -> None:
    assert not CsrfProtector(SECRET).verify("a@example.org", bad)


def test_the_identity_is_case_insensitive_so_both_providers_agree() -> None:
    csrf = CsrfProtector(SECRET)
    assert csrf.verify("Alex@Example.org", csrf.token("alex@example.org"))


def test_the_secret_is_required_to_be_long_enough() -> None:
    with pytest.raises(ValueError, match="secret"):
        CsrfProtector("short")


def headers(**kw: str) -> object:
    return make_request({k.replace("_", "-"): v for k, v in kw.items()})


BASE = "https://vitrine.example.org"


@pytest.mark.parametrize(
    ("hdrs", "ok"),
    [
        ({"sec-fetch-site": "same-origin"}, True),
        ({"origin": BASE}, True),
        ({"origin": BASE, "sec-fetch-site": "same-origin"}, True),
        ({"sec-fetch-site": "cross-site"}, False),
        ({"sec-fetch-site": "same-site"}, False),
        ({"sec-fetch-site": "none"}, False),
        ({"origin": "https://evil.example"}, False),
        ({"origin": "null"}, False),
        ({"origin": "http://vitrine.example.org"}, False),
        ({"origin": "https://vitrine.example.org:8443"}, False),
        ({"origin": BASE, "sec-fetch-site": "cross-site"}, False),
        ({"origin": "https://evil.example", "sec-fetch-site": "same-origin"}, False),
        ({}, False),
    ],
)
def test_same_origin_check(hdrs: dict[str, str], ok: bool) -> None:
    assert same_origin(make_request(hdrs), BASE) is ok


def test_without_a_public_address_the_host_header_is_the_reference() -> None:
    good = make_request({"origin": "https://testserver", "host": "testserver"})
    assert same_origin(good, None)
    bad = make_request({"origin": "https://evil.example", "host": "testserver"})
    assert not same_origin(bad, None)
    other_port = make_request({"origin": "https://testserver:8443", "host": "testserver"})
    assert not same_origin(other_port, None)
