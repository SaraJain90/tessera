from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from tessera.dev.notion_install import authorization_url, exchange_code
from tessera.dev.oauth import LoginError


def test_install_asks_for_a_token_owned_by_the_user() -> None:
    query = parse_qs(urlsplit(authorization_url("client-1", "state-1")).query)
    assert query["owner"] == ["user"]
    assert query["state"] == ["state-1"]


async def _exchange(response: dict) -> dict:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=response))
    async with httpx.AsyncClient(transport=transport) as client:
        return await exchange_code(client, "code-1", "client-1", "secret-1")


async def test_install_keeps_the_refresh_token() -> None:
    token = await _exchange({"access_token": "a1", "refresh_token": "r1"})
    assert token["refresh_token"] == "r1"


async def test_install_without_refresh_token_fails() -> None:
    with pytest.raises(LoginError, match="refresh token"):
        await _exchange({"access_token": "a1"})
