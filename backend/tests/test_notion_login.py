import json

import pytest
from mcp_types import CallToolResult, TextContent
from pydantic import SecretStr

from tessera.dev.notion_login import BrowserLogin, member_email, with_token
from tessera.dev.oauth import LoginError


def _result(payload: dict, is_error: bool = False) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload))], is_error=is_error
    )


def test_member_email_is_read_from_get_self_and_lowercased() -> None:
    payload = {"user": {"email": "Rahul@Gmail.com"}, "workspace": {}}
    assert member_email(_result(payload)) == "rahul@gmail.com"


def test_member_email_inside_person_is_found() -> None:
    payload = {"user": {"person": {"email": "aditi@gmail.com"}}, "workspace": {}}
    assert member_email(_result(payload)) == "aditi@gmail.com"


def test_get_self_without_email_is_rejected() -> None:
    with pytest.raises(LoginError, match="no email"):
        member_email(_result({"user": {"name": "Rahul"}, "workspace": {}}))


def test_failed_get_self_is_rejected() -> None:
    with pytest.raises(LoginError, match="failed"):
        member_email(_result({}, is_error=True))


def test_new_token_keeps_other_members_and_replaces_the_same_member() -> None:
    tokens = {"aditi@gmail.com": SecretStr("a1"), "rahul@gmail.com": SecretStr("r1")}
    value = with_token(tokens, "rahul@gmail.com", "r2")
    assert json.loads(value.strip("'")) == {"aditi@gmail.com": "a1", "rahul@gmail.com": "r2"}


async def test_login_never_reuses_a_saved_token() -> None:
    assert await BrowserLogin(client_info=None).get_tokens() is None
