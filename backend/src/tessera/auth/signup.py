"""Sign-up: a Google account that belongs to no community can create one (docs/decisions/0015).

The callback hands such a person a short-lived ticket instead of a session. Creating the
community uses it up inside the database, so the API can't make a community for an email that
Google didn't just verify.
"""

import secrets
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from psycopg import AsyncConnection, errors

from tessera.auth.sessions import token_hash

TICKET_LIFETIME = timedelta(minutes=30)


class SignupExpired(Exception):
    pass


class BadName(Exception):
    pass


class TooMany(Exception):
    pass


@dataclass(frozen=True)
class NewCommunity:
    tenant_id: UUID
    user_id: UUID
    signed_in_domain: str | None


async def create_ticket(conn: AsyncConnection, email: str, signed_in_domain: str | None) -> str:
    """A new cookie value for an email Google just verified. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    await conn.execute(
        "INSERT INTO signup_tickets (token_hash, email, signed_in_domain, expires_at) "
        "VALUES (%s, %s, %s, now() + %s)",
        (token_hash(token), email.lower(), signed_in_domain, TICKET_LIFETIME),
    )
    return token


async def ticket_email(conn: AsyncConnection, token: str) -> str | None:
    cur = await conn.execute("SELECT tessera_signup_email(%s) AS email", (token_hash(token),))
    return (await cur.fetchone())["email"]


async def create_community(conn: AsyncConnection, token: str, name: str) -> NewCommunity:
    """Uses up the ticket and makes its email the new community's admin."""
    try:
        cur = await conn.execute(
            "SELECT * FROM tessera_signup_create_community(%s, %s)", (token_hash(token), name)
        )
    except errors.InsufficientPrivilege as e:
        raise SignupExpired from e
    except errors.InvalidParameterValue as e:
        raise BadName(e.diag.message_primary) from e
    except errors.CheckViolation as e:
        raise TooMany(e.diag.message_primary) from e
    return NewCommunity(**await cur.fetchone())
