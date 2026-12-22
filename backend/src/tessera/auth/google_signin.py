import base64
import hashlib
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_READONLY = "https://www.googleapis.com/auth/drive.readonly"


class SignInFailed(Exception):
    pass


@dataclass(frozen=True)
class LoginAttempt:
    """Kept in the browser between the redirect to Google and the callback."""

    state: str
    nonce: str
    verifier: str

    @classmethod
    def new(cls) -> "LoginAttempt":
        return cls(secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48))

    def to_cookie(self) -> str:
        # token_urlsafe never produces a dot.
        return f"{self.state}.{self.nonce}.{self.verifier}"

    @classmethod
    def from_cookie(cls, value: str | None) -> "LoginAttempt | None":
        parts = (value or "").split(".")
        return cls(*parts) if len(parts) == 3 and all(parts) else None


def code_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def authorize_url(attempt: LoginAttempt, client_id: str, redirect_uri: str) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": attempt.state,
        "nonce": attempt.nonce,
        "code_challenge": code_challenge(attempt.verifier),
        "code_challenge_method": "S256",
        # Shared and test machines often have several Google accounts signed in.
        "prompt": "select_account",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def drive_authorize_url(attempt: LoginAttempt, client_id: str, redirect_uri: str) -> str:
    """Asks for read-only Drive access that lasts (a refresh token), for connecting Drive."""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": f"openid email {DRIVE_READONLY}",
        "state": attempt.state,
        "nonce": attempt.nonce,
        "code_challenge": code_challenge(attempt.verifier),
        "code_challenge_method": "S256",
        # offline gives a refresh token. consent makes Google send one even if this account
        # connected before, and lets the admin pick which account.
        "access_type": "offline",
        "prompt": "consent select_account",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def exchange_code(
    http: httpx.AsyncClient,
    code: str,
    verifier: str,
    *,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
) -> str:
    """The ID token for a one-time code from Google's redirect."""
    id_token = (
        await exchange_for_tokens(
            http,
            code,
            verifier,
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
        )
    ).get("id_token")
    if not isinstance(id_token, str):
        raise SignInFailed("no id_token in token response")
    return id_token


async def exchange_for_tokens(
    http: httpx.AsyncClient,
    code: str,
    verifier: str,
    *,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
) -> dict:
    """Google's whole token response for a one-time code."""
    response = await http.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
        },
    )
    if response.status_code != 200:
        raise SignInFailed(f"token exchange returned {response.status_code}")
    return response.json()
