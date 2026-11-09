import asyncio
import errno
import logging
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from tessera.config import get_settings

log = logging.getLogger("tessera.google_login")

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ABOUT_URL = "https://www.googleapis.com/drive/v3/about"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
# Must match the redirect URI registered on the OAuth client exactly.
REDIRECT_URI = "http://localhost:8000/auth/google/callback"
CALLBACK_PATH = urlsplit(REDIRECT_URI).path
ENV_FILE = Path(".env")
LOGIN_TIMEOUT_SECONDS = 300


class LoginError(Exception):
    pass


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


def code_from_callback(target: str, expected_state: str) -> str:
    query = parse_qs(urlsplit(target).query)
    if "error" in query:
        raise LoginError(f"google refused access: {query['error'][0]}")
    # A redirect without our state was not started by this run, so its code is not trusted.
    if not secrets.compare_digest(query.get("state", [""])[0], expected_state):
        raise LoginError("state does not match this login")
    code = query.get("code", [""])[0]
    if not code:
        raise LoginError("redirect has no authorization code")
    return code


async def wait_for_code(expected_state: str) -> str:
    result: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        parts = (await reader.readline()).decode("latin-1").split()
        target = parts[1] if len(parts) == 3 else ""
        if urlsplit(target).path != CALLBACK_PATH or result.done():
            await _respond(writer, "404 Not Found", "Not found")
            return
        try:
            result.set_result(code_from_callback(target, expected_state))
        except LoginError as exc:
            result.set_exception(exc)
            await _respond(writer, "400 Bad Request", f"Login failed: {exc}")
            return
        await _respond(writer, "200 OK", "Tessera can read this Drive now. You can close this tab.")

    try:
        server = await asyncio.start_server(handle, "localhost", 8000)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            raise LoginError(
                "port 8000 is busy, stop the API with `docker compose stop api`"
            ) from None
        raise
    async with server:
        try:
            return await asyncio.wait_for(result, LOGIN_TIMEOUT_SECONDS)
        except TimeoutError:
            raise LoginError(f"no sign-in within {LOGIN_TIMEOUT_SECONDS} seconds") from None


async def _respond(writer: asyncio.StreamWriter, status: str, body: str) -> None:
    payload = body.encode()
    writer.write(
        f"HTTP/1.1 {status}\r\nContent-Type: text/plain; charset=utf-8\r\n"
        f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode()
        + payload
    )
    await writer.drain()
    writer.close()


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


def set_env_value(path: Path, key: str, value: str) -> None:
    lines = path.read_text().splitlines() if path.exists() else []
    entry = f"{key}={value}"
    for i, line in enumerate(lines):
        if line.startswith(f"{key}="):
            lines[i] = entry
            break
    else:
        lines.append(entry)
    path.write_text("\n".join(lines) + "\n")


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
    code = await wait_for_code(state)
    async with httpx.AsyncClient(timeout=10) as client:
        refresh_token, access_token = await exchange_code(
            client,
            code,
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
