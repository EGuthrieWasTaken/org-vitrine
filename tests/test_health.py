import httpx

import org_vitrine


async def test_health_endpoint_says_only_that_the_process_is_up(
    anon_client: httpx.AsyncClient,
) -> None:
    response = await anon_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_health_endpoint_leaks_no_version_or_server_banner(
    anon_client: httpx.AsyncClient,
) -> None:
    response = await anon_client.get("/health")
    assert org_vitrine.VERSION not in response.text
    assert "server" not in {k.lower() for k in response.headers}


def test_version_constant_is_a_dotted_number() -> None:
    parts = org_vitrine.VERSION.split(".")
    assert len(parts) == 3
    assert all(p.isdigit() for p in parts)
