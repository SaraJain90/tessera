import asyncio
import errno
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ENV_FILE = Path(".env")
LOGIN_TIMEOUT_SECONDS = 300


class LoginError(Exception):
    pass


def redirect_params(target: str, expected_state: str) -> dict[str, str]:
    """The redirect's query parameters, once it is known to carry a code for this login."""
    query = {key: values[0] for key, values in parse_qs(urlsplit(target).query).items()}
    if "error" in query:
        raise LoginError(f"access refused: {query['error']}")
    # A redirect without our state was not started by this run, so its code is not trusted.
    if not secrets.compare_digest(query.get("state", ""), expected_state):
        raise LoginError("state does not match this login")
    if not query.get("code"):
        raise LoginError("redirect has no authorization code")
    return query


async def wait_for_redirect(
    expected_state: str, callback_path: str, success: str
) -> dict[str, str]:
    """Serve one OAuth redirect on localhost:8000 and return its query parameters."""
    result: asyncio.Future[dict[str, str]] = asyncio.get_running_loop().create_future()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        parts = (await reader.readline()).decode("latin-1").split()
        target = parts[1] if len(parts) == 3 else ""
        if urlsplit(target).path != callback_path or result.done():
            await _respond(writer, "404 Not Found", "Not found")
            return
        try:
            result.set_result(redirect_params(target, expected_state))
        except LoginError as exc:
            result.set_exception(exc)
            await _respond(writer, "400 Bad Request", f"Login failed: {exc}")
            return
        await _respond(writer, "200 OK", success)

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
