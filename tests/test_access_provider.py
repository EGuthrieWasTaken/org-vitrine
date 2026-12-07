"""The Cloudflare Access provider (task 6.2, advisor-access spec token requirements)."""

import time

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from org_vitrine.auth.access import HEADER, AccessProvider
from tests.support import access_tokens as t

KEY = t.new_key()
OTHER = t.new_key()


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def keyset() -> t.KeySetServer:
    return t.KeySetServer(keys=[t.jwk_for(KEY, "k1")])


def provider(keyset: t.KeySetServer, clock: Clock, **kw: object) -> AccessProvider:
    return AccessProvider(
        team_domain=t.TEAM,
        audience=t.AUD,
        http=keyset.client(),
        clock=clock,
        **kw,  # type: ignore[arg-type]
    )


def req(token: str | None, **kw: object) -> object:
    return t.make_request({HEADER: token} if token is not None else {}, **kw)  # type: ignore[arg-type]


async def identify(p: AccessProvider, token: str | None) -> str | None:
    return await p.identify(req(token))  # type: ignore[arg-type]


# ---- accepted --------------------------------------------------------------------------------


async def test_a_valid_token_names_the_person_lowercased(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    assert await identify(provider(keyset, clock), t.sign(KEY, "k1")) == "advisor@example.org"


async def test_the_audience_may_be_one_of_several(keyset: t.KeySetServer, clock: Clock) -> None:
    token = t.sign(KEY, "k1", aud=["other-app", t.AUD])
    assert await identify(provider(keyset, clock), token) == "advisor@example.org"


async def test_a_token_a_little_expired_is_accepted_within_the_leeway(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    token = t.sign(KEY, "k1", exp=int(time.time()) - 20)
    assert await identify(provider(keyset, clock), token) == "advisor@example.org"


# ---- refused ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "overrides"),
    [
        ("expired", {"exp": int(time.time()) - 120}),
        ("not yet valid", {"nbf": int(time.time()) + 120}),
        ("issued in the future", {"iat": int(time.time()) + 120}),
        ("wrong audience", {"aud": ["b" * 64]}),
        ("no audience", {"aud": None}),
        ("wrong issuer", {"iss": "https://evil.cloudflareaccess.com"}),
        ("no issuer", {"iss": None}),
        ("no expiry", {"exp": None}),
        ("no email", {"email": None}),
        ("empty email", {"email": ""}),
        ("email not a string", {"email": ["a@example.org"]}),
        ("a service token", {"email": None, "type": "service", "common_name": "abc.access"}),
    ],
)
async def test_a_token_that_fails_a_check_is_refused(
    keyset: t.KeySetServer, clock: Clock, label: str, overrides: dict[str, object]
) -> None:
    assert await identify(provider(keyset, clock), t.sign(KEY, "k1", **overrides)) is None, label


async def test_a_token_signed_by_another_key_is_refused(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    assert await identify(provider(keyset, clock), t.sign(OTHER, "k1")) is None


async def test_alg_none_is_refused(keyset: t.KeySetServer, clock: Clock) -> None:
    assert await identify(provider(keyset, clock), t.unsigned_token("k1")) is None


async def test_an_hmac_token_signed_with_the_public_key_is_refused(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    token = t.hmac_token(t.public_pem(KEY), "k1")
    assert await identify(provider(keyset, clock), token) is None


async def test_only_rs256_is_accepted(keyset: t.KeySetServer, clock: Clock) -> None:
    import jwt

    token = jwt.encode(t.claims(), t.private_pem(KEY), algorithm="RS384", headers={"kid": "k1"})
    assert await identify(provider(keyset, clock), token) is None


async def test_a_token_with_no_key_id_is_refused(keyset: t.KeySetServer, clock: Clock) -> None:
    import jwt

    token = jwt.encode(t.claims(), t.private_pem(KEY), algorithm="RS256")
    assert await identify(provider(keyset, clock), token) is None


@pytest.mark.parametrize(
    "junk", ["", "abc", "a.b.c", "....", "x" * 20_000, "\x00\x01", "Bearer abc"]
)
async def test_junk_is_refused_without_raising(
    keyset: t.KeySetServer, clock: Clock, junk: str
) -> None:
    assert await identify(provider(keyset, clock), junk) is None


# ---- only the signed assertion counts --------------------------------------------------------


async def test_no_header_means_unauthenticated(keyset: t.KeySetServer, clock: Clock) -> None:
    assert await identify(provider(keyset, clock), None) is None


async def test_a_bare_identity_header_is_not_trusted(keyset: t.KeySetServer, clock: Clock) -> None:
    request = t.make_request({"Cf-Access-Authenticated-User-Email": "owner@example.org"})
    assert await provider(keyset, clock).identify(request) is None


async def test_an_email_in_the_query_or_a_cookie_is_ignored(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    request = t.make_request(query="email=owner@example.org", cookies="email=owner@example.org")
    assert await provider(keyset, clock).identify(request) is None


async def test_a_token_in_the_query_is_not_read(keyset: t.KeySetServer, clock: Clock) -> None:
    request = t.make_request(query=f"{HEADER}={t.sign(KEY, 'k1')}")
    assert await provider(keyset, clock).identify(request) is None


async def test_token_headers_that_point_elsewhere_are_never_followed(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    import jwt

    token = jwt.encode(
        t.claims(),
        t.private_pem(OTHER),
        algorithm="RS256",
        headers={"kid": "k1", "jku": "https://evil.example/keys", "x5u": "https://evil.example/c"},
    )
    assert await identify(provider(keyset, clock), token) is None
    assert all("evil.example" not in url for url in keyset.fetches)


# ---- the key set -----------------------------------------------------------------------------


async def test_keys_are_fetched_from_the_teams_published_address_and_cached(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    p = provider(keyset, clock)
    await identify(p, t.sign(KEY, "k1"))
    await identify(p, t.sign(KEY, "k1"))
    assert keyset.fetches == [f"https://{t.TEAM}/cdn-cgi/access/certs"]


async def test_an_unreachable_key_set_with_nothing_cached_fails_closed(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    keyset.up = False
    assert await identify(provider(keyset, clock), t.sign(KEY, "k1")) is None


async def test_a_cached_key_still_works_while_the_key_set_is_down(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    p = provider(keyset, clock)
    assert await identify(p, t.sign(KEY, "k1")) is not None
    keyset.up = False
    clock.now += 7200  # long past the refresh timer
    assert await identify(p, t.sign(KEY, "k1")) is not None


async def test_forged_key_ids_cause_at_most_one_refresh_per_interval(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    p = provider(keyset, clock, min_refresh_seconds=60)
    await identify(p, t.sign(KEY, "k1"))
    fetched = len(keyset.fetches)
    for n in range(200):
        assert await identify(p, t.forged_token(f"forged-{n}")) is None
    assert len(keyset.fetches) - fetched <= 1
    clock.now += 61
    for n in range(200):
        await identify(p, t.forged_token(f"again-{n}"))
    assert len(keyset.fetches) - fetched <= 2


async def test_forged_ids_while_the_key_set_is_down_do_not_hammer_it(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    keyset.up = False
    p = provider(keyset, clock, min_refresh_seconds=60)
    for n in range(100):
        await identify(p, t.forged_token(f"forged-{n}"))
    assert len(keyset.fetches) == 1


async def test_a_rotated_key_is_picked_up_after_the_interval(
    keyset: t.KeySetServer, clock: Clock
) -> None:
    p = provider(keyset, clock, min_refresh_seconds=60)
    assert await identify(p, t.sign(KEY, "k1")) is not None
    keyset.keys = [t.jwk_for(KEY, "k1"), t.jwk_for(OTHER, "k2")]
    assert await identify(p, t.sign(OTHER, "k2")) is None  # inside the floor: no refresh yet
    clock.now += 61
    assert await identify(p, t.sign(OTHER, "k2")) == "advisor@example.org"


async def test_keys_are_refreshed_on_a_timer_too(keyset: t.KeySetServer, clock: Clock) -> None:
    p = provider(keyset, clock, refresh_after_seconds=3600)
    await identify(p, t.sign(KEY, "k1"))
    clock.now += 3601
    await identify(p, t.sign(KEY, "k1"))
    assert len(keyset.fetches) == 2


async def test_a_key_that_is_not_rsa_is_ignored(keyset: t.KeySetServer, clock: Clock) -> None:
    keyset.keys = [{"kty": "oct", "kid": "k1", "k": "c2VjcmV0"}, t.jwk_for(KEY, "k2")]
    p = provider(keyset, clock)
    assert await identify(p, t.sign(KEY, "k1")) is None
    assert await identify(p, t.sign(KEY, "k2")) is not None


async def test_a_malformed_key_set_does_not_raise(keyset: t.KeySetServer, clock: Clock) -> None:
    keyset.keys = [{"kid": "k1"}, "nonsense", {"kty": "RSA", "kid": "k3", "n": "!", "e": "!"}]  # type: ignore[list-item]
    assert await identify(provider(keyset, clock), t.sign(KEY, "k1")) is None


def test_the_team_domain_is_the_issuer_and_the_audience_is_required() -> None:
    with pytest.raises(ValueError, match="audience"):
        AccessProvider(team_domain=t.TEAM, audience="", http=t.KeySetServer().client())
    with pytest.raises(ValueError, match="team"):
        AccessProvider(team_domain="", audience=t.AUD, http=t.KeySetServer().client())


def test_the_rsa_helper_makes_real_keys() -> None:
    assert isinstance(KEY, rsa.RSAPrivateKey)
