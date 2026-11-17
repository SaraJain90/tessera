from uuid import UUID

from psycopg import AsyncConnection

from tessera.auth.sessions import create_session, end_session, session_user, token_hash
from tessera.dev.drive_users import add_users
from tessera.dev.seed import ADITI, TENANT

from .conftest import requires_db

pytestmark = requires_db


async def test_session_cookie_identifies_its_user(app_conn: AsyncConnection) -> None:
    token = await create_session(app_conn, ADITI, "college.edu")
    user = await session_user(app_conn, token)
    assert user is not None
    assert (user.user_id, user.tenant_id, user.email) == (ADITI, TENANT, "aditi@college.edu")
    assert user.signed_in_domain == "college.edu"


async def test_unknown_cookie_signs_in_nobody(app_conn: AsyncConnection) -> None:
    assert await session_user(app_conn, "made-up-token") is None


async def test_only_the_hash_is_stored(app_conn: AsyncConnection) -> None:
    token = await create_session(app_conn, ADITI, None)
    cur = await app_conn.execute("SELECT token_hash FROM sessions WHERE user_id = %s", (ADITI,))
    stored = [bytes(r["token_hash"]) for r in await cur.fetchall()]
    assert token_hash(token) in stored
    assert token.encode() not in stored


async def test_stolen_hash_does_not_work_as_a_cookie(app_conn: AsyncConnection) -> None:
    token = await create_session(app_conn, ADITI, None)
    assert await session_user(app_conn, token_hash(token).hex()) is None


async def test_expired_session_signs_in_nobody(app_conn: AsyncConnection) -> None:
    await app_conn.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) "
        "VALUES (%s, %s, now() - interval '1 second')",
        (token_hash("old-token"), ADITI),
    )
    assert await session_user(app_conn, "old-token") is None


async def test_logout_ends_the_session(app_conn: AsyncConnection) -> None:
    token = await create_session(app_conn, ADITI, None)
    await end_session(app_conn, token)
    assert await session_user(app_conn, token) is None


async def test_removing_a_user_ends_their_sessions(
    admin_conn: AsyncConnection, tenant_id: UUID
) -> None:
    await add_users(admin_conn, tenant_id, ["leaver@college.edu"])
    cur = await admin_conn.execute("SELECT id FROM users WHERE tenant_id = %s", (tenant_id,))
    user_id = (await cur.fetchone())["id"]
    token = await create_session(admin_conn, user_id, None)
    await admin_conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
    assert await session_user(admin_conn, token) is None
