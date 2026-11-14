import asyncio
import logging
import secrets
from urllib.parse import urlencode, urlsplit

import httpx

from tessera.config import get_settings
from tessera.dev.oauth import ENV_FILE, LoginError, set_env_value, wait_for_redirect

log = logging.getLogger("tessera.google_login")

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ABOUT_URL = "https://www.googleapis.com/drive/v3/about"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
# Must match the redirect URI registered on the OAuth client exactly.
REDIRECT_URI = "http://localhost:8000/auth/google/callback"
CALLBACK_PATH = urlsplit(REDIRECT_URI).path


def authorization_url(client_id: str, state: str) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPE,
        # Google returns a refresh token only for offline access, and on repeat logins only
        # when consent is shown again.
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def exchange_code(
    client: httpx.AsyncClient, code: str, client_id: str, client_secret: str
) -> tuple[str, str]:
    """Return the refresh token and a short-lived access token."""
    r = await client.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        },
    )
    if r.is_error:
        raise LoginError(f"token exchange failed: {r.status_code} {r.json().get('error')}")
    token = r.json()
    if "refresh_token" not in token:
        raise LoginError("google returned no refresh token")
    return token["refresh_token"], token["access_token"]


async def drive_account(client: httpx.AsyncClient, access_token: str) -> str:
    r = await client.get(
        ABOUT_URL,
        params={"fields": "user(emailAddress)"},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    r.raise_for_status()
    return r.json()["user"]["emailAddress"]


async def login() -> None:
    settings = get_settings()
    if not (settings.google_client_id and settings.google_client_secret):
        raise LoginError(
            "set TESSERA_GOOGLE_CLIENT_ID and TESSERA_GOOGLE_CLIENT_SECRET in backend/.env"
        )
    state = secrets.token_urlsafe(32)
    log.info(
        "Open this link and sign in as the Drive admin:\n\n%s\n",
        authorization_url(settings.google_client_id, state),
    )
    params = await wait_for_redirect(
        state, CALLBACK_PATH, "Tessera can read this Drive now. You can close this tab."
    )
    async with httpx.AsyncClient(timeout=10) as client:
        refresh_token, access_token = await exchange_code(
            client,
            params["code"],
            settings.google_client_id,
            settings.google_client_secret.get_secret_value(),
        )
        email = await drive_account(client, access_token)
    set_env_value(ENV_FILE, "TESSERA_GOOGLE_REFRESH_TOKEN", refresh_token)
    log.info("Saved a Drive refresh token for %s to backend/.env", email)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        asyncio.run(login())
    except LoginError as exc:
        log.error("Login failed: %s", exc)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
