from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from tessera.dev.google_login import authorization_url
from tessera.dev.oauth import LoginError, redirect_params, set_env_value

CALLBACK = "/auth/google/callback"


def test_login_asks_for_read_only_offline_access() -> None:
    query = parse_qs(urlsplit(authorization_url("client-1", "state-1")).query)
    assert query["scope"] == ["https://www.googleapis.com/auth/drive.readonly"]
    assert query["access_type"] == ["offline"]
    assert query["state"] == ["state-1"]


def test_callback_returns_code_and_issuer_when_state_matches() -> None:
    params = redirect_params(f"{CALLBACK}?state=s1&code=abc&iss=https://idp", "s1")
    assert params["code"] == "abc"
    assert params["iss"] == "https://idp"


def test_callback_with_foreign_state_is_rejected() -> None:
    with pytest.raises(LoginError, match="state"):
        redirect_params(f"{CALLBACK}?state=attacker&code=abc", "s1")


def test_refused_consent_is_reported() -> None:
    with pytest.raises(LoginError, match="access_denied"):
        redirect_params(f"{CALLBACK}?error=access_denied&state=s1", "s1")


def test_saving_token_replaces_only_its_own_line(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("TESSERA_DEV_AUTH=true\nTESSERA_GOOGLE_REFRESH_TOKEN=old\n")
    set_env_value(env, "TESSERA_GOOGLE_REFRESH_TOKEN", "new")
    assert env.read_text() == "TESSERA_DEV_AUTH=true\nTESSERA_GOOGLE_REFRESH_TOKEN=new\n"
