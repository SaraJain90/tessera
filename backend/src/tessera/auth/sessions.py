import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from psycopg import AsyncConnection

SESSION_LIFETIME = timedelta(days=7)


@dataclass(frozen=True)
class SessionUser:
    user_id: UUID
    tenant_id: UUID
    email: str
    signed_in_domain: str | None


def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


async def create_session(conn: AsyncConnection, user_id: UUID, signed_in_domain: str | None) -> str:
    """A new cookie value. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    await conn.execute(
        "INSERT INTO sessions (token_hash, user_id, signed_in_domain, expires_at) "
        "VALUES (%s, %s, %s, now() + %s)",
        (token_hash(token), user_id, signed_in_domain, SESSION_LIFETIME),
    )
    return token


async def session_user(conn: AsyncConnection, token: str) -> SessionUser | None:
    """The signed-in user, or None for an unknown, expired or ended session."""
    cur = await conn.execute(
        """
        SELECT u.id AS user_id, u.tenant_id, u.email, s.signed_in_domain
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = %s AND s.expires_at > now()
        """,
        (token_hash(token),),
    )
    row = await cur.fetchone()
    return SessionUser(**row) if row else None


async def end_session(conn: AsyncConnection, token: str) -> None:
    await conn.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash(token),))
