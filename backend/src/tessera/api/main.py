import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse, StreamingResponse
from psycopg import AsyncConnection
from pydantic import BaseModel, Field

from tessera import admin
from tessera.acl.principals import UserIdentity, load_identity, set_scope
from tessera.answers.prompt import select_sources
from tessera.answers.stream import answer_events
from tessera.auth.communities import Community, communities_for
from tessera.auth.google_signin import (
    DRIVE_READONLY,
    LoginAttempt,
    SignInFailed,
    authorize_url,
    drive_authorize_url,
    exchange_code,
    exchange_for_tokens,
)
from tessera.auth.id_token import GoogleKeys, InvalidIdToken, verify_id_token
from tessera.auth.sessions import SESSION_LIFETIME, create_session, end_session, session_user
from tessera.auth.signup import (
    TICKET_LIFETIME,
    BadName,
    SignupExpired,
    TooMany,
    create_community,
    create_ticket,
    ticket_email,
)
from tessera.config import get_settings
from tessera.connectors.sealed import seal
from tessera.db import make_pool
from tessera.retrieval.embedder import Embedder
from tessera.retrieval.hybrid import hybrid_search
from tessera.retrieval.keyword import Hit
from tessera.retrieval.reranker import Reranker


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    pool = make_pool(get_settings().database_url)
    await pool.open()
    app.state.pool = pool
    # Loaded once per process: about 2.4 s and 1.1 GB, then 25 ms per query.
    app.state.embedder = Embedder()
    # Only /answer reranks: about 2.8 s per query (docs/decisions/0011), fine next to the LLM.
    app.state.reranker = Reranker("small")
    app.state.http = httpx.AsyncClient(timeout=httpx.Timeout(10, read=60))
    app.state.google_keys = GoogleKeys(app.state.http)
    try:
        yield
    finally:
        await app.state.http.aclose()
        await pool.close()


logger = logging.getLogger(__name__)

app = FastAPI(title="Tessera", version="0.1.0", lifespan=lifespan)


class SearchHit(BaseModel):
    doc_id: UUID
    title: str
    url: str | None
    snippet: str
    score: float


class SearchResponse(BaseModel):
    query: str
    hits: list[SearchHit]


SESSION_COOKIE = "tessera_session"
LOGIN_COOKIE = "tessera_login"
SIGNUP_COOKIE = "tessera_signup"
CONNECT_COOKIE = "tessera_connect"
# Set by the Sign up button, so the callback lands on "Create your community" even for someone
# already in a community.
INTENT_COOKIE = "tessera_intent"
LOGIN_LIFETIME_SECONDS = 600


async def current_user(
    request: Request,
    tessera_session: Annotated[str | None, Cookie()] = None,
    x_dev_user: Annotated[str | None, Header()] = None,
) -> UserIdentity:
    settings = get_settings()
    async with request.app.state.pool.connection() as conn:
        if tessera_session:
            session = await session_user(conn, tessera_session)
            if session is None:
                raise HTTPException(status_code=401, detail="not signed in")
            identity = await load_identity(
                conn, session.tenant_id, session.email, session.signed_in_domain
            )
        elif settings.dev_auth and x_dev_user and "@" in x_dev_user:
            # The email domain stands in for `hd` here. It still needs a match in
            # tenants.domains.
            domain = x_dev_user.rsplit("@", 1)[1]
            identity = await load_identity(
                conn, UUID(settings.tenant_id), x_dev_user, signed_in_domain=domain
            )
        else:
            raise HTTPException(status_code=401, detail="not signed in")
    if identity is None:
        raise HTTPException(status_code=401, detail="not signed in")
    return identity


def signin_client() -> tuple[str, str]:
    settings = get_settings()
    if not (settings.signin_client_id and settings.signin_client_secret):
        raise HTTPException(status_code=503, detail="sign-in is not configured")
    return settings.signin_client_id, settings.signin_client_secret.get_secret_value()


def secure_cookies() -> bool:
    return get_settings().signin_redirect_uri.startswith("https://")


@app.get("/auth/google/login")
async def google_login(signup: bool = False) -> RedirectResponse:
    client_id, _ = signin_client()
    attempt = LoginAttempt.new()
    response = RedirectResponse(
        authorize_url(attempt, client_id, get_settings().signin_redirect_uri)
    )
    # Lax still sends this cookie on Google's top-level redirect back to the callback.
    response.set_cookie(
        LOGIN_COOKIE,
        attempt.to_cookie(),
        max_age=LOGIN_LIFETIME_SECONDS,
        httponly=True,
        samesite="lax",
        secure=secure_cookies(),
    )
    if signup:
        response.set_cookie(
            INTENT_COOKIE,
            "signup",
            max_age=LOGIN_LIFETIME_SECONDS,
            httponly=True,
            samesite="lax",
            secure=secure_cookies(),
        )
    else:
        response.delete_cookie(INTENT_COOKIE)
    return response


@app.get("/auth/google/callback")
async def google_callback(
    request: Request,
    code: str,
    state: str,
    tessera_login: Annotated[str | None, Cookie()] = None,
    tessera_intent: Annotated[str | None, Cookie()] = None,
) -> RedirectResponse:
    client_id, client_secret = signin_client()
    attempt = LoginAttempt.from_cookie(tessera_login)
    # The state ties Google's redirect to the browser that started the login.
    if attempt is None or not secrets.compare_digest(attempt.state, state):
        raise HTTPException(status_code=400, detail="sign-in expired, try again")
    try:
        token = await exchange_code(
            request.app.state.http,
            code,
            attempt.verifier,
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=get_settings().signin_redirect_uri,
        )
        google = await verify_id_token(
            token, keys=request.app.state.google_keys, client_id=client_id, nonce=attempt.nonce
        )
    except (SignInFailed, InvalidIdToken) as e:
        logger.warning("google sign-in rejected: %s", e)
        raise HTTPException(status_code=401, detail="sign-in failed") from e

    async with request.app.state.pool.connection() as conn:
        # A member of several communities starts in the first one the site lists.
        communities = await communities_for(conn, google.email)
        if not communities:
            # No community yet: they may create one (docs/decisions/0015). No session, so
            # they can't read anything until they do.
            ticket = await create_ticket(conn, google.email, google.hosted_domain)
            response = RedirectResponse("/start", status_code=303)
            response.set_cookie(
                SIGNUP_COOKIE,
                ticket,
                max_age=int(TICKET_LIFETIME.total_seconds()),
                httponly=True,
                samesite="lax",
                secure=secure_cookies(),
            )
            response.delete_cookie(LOGIN_COOKIE)
            response.delete_cookie(INTENT_COOKIE)
            return response
        user = await load_identity(conn, communities[0].tenant_id, google.email)
        if user is None:
            raise HTTPException(status_code=403, detail="not a member of this community")
        session = await create_session(conn, user.user_id, google.hosted_domain)
        # Google has now proven this account exists and is theirs: invited becomes joined.
        await conn.execute(
            "UPDATE users SET last_signed_in_at = now() WHERE id = %s", (user.user_id,)
        )

    # Came through Sign up while already in a community: offer to create another one.
    response = RedirectResponse("/start" if tessera_intent == "signup" else "/", status_code=303)
    response.delete_cookie(INTENT_COOKIE)
    set_session_cookie(response, session)
    response.delete_cookie(LOGIN_COOKIE)
    return response


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=secure_cookies(),
    )


class CommunityOut(BaseModel):
    tenant_id: UUID
    name: str
    current: bool
    is_admin: bool


class Me(BaseModel):
    email: str
    is_admin: bool
    community: str
    # Every community this email can switch to, the current one included.
    communities: list[CommunityOut]


@app.get("/auth/me")
async def me(request: Request, user: Annotated[UserIdentity, Depends(current_user)]) -> Me:
    async with request.app.state.pool.connection() as conn:
        communities = await communities_for(conn, user.email)
    current = next((c.name for c in communities if c.tenant_id == user.tenant_id), "")
    return Me(
        email=user.email,
        is_admin=user.is_admin,
        community=current,
        communities=outs(communities, user),
    )


def outs(communities: list[Community], user: UserIdentity) -> list[CommunityOut]:
    return [
        CommunityOut(
            tenant_id=c.tenant_id,
            name=c.name,
            current=c.tenant_id == user.tenant_id,
            is_admin=c.is_admin,
        )
        for c in communities
    ]


class SwitchRequest(BaseModel):
    tenant_id: UUID


@app.post("/auth/switch", status_code=204)
async def switch_community(
    request: Request,
    response: Response,
    body: SwitchRequest,
    tessera_session: Annotated[str | None, Cookie()] = None,
) -> None:
    """Moves a signed-in member into another served community they belong to.

    A new session replaces the old one, so a session only ever names one tenant.
    """
    if not tessera_session:
        raise HTTPException(status_code=401, detail="not signed in")
    async with request.app.state.pool.connection() as conn:
        old = await session_user(conn, tessera_session)
        if old is None:
            raise HTTPException(status_code=401, detail="not signed in")
        allowed = {c.tenant_id for c in await communities_for(conn, old.email)}
        # 404 rather than 403: a member of one community learns nothing about another's id.
        if body.tenant_id not in allowed:
            raise HTTPException(status_code=404, detail="no such community")
        user = await load_identity(conn, body.tenant_id, old.email)
        if user is None:
            raise HTTPException(status_code=404, detail="no such community")
        token = await create_session(conn, user.user_id, old.signed_in_domain)
        await end_session(conn, tessera_session)
    set_session_cookie(response, token)


class SignupOut(BaseModel):
    email: str


@app.get("/auth/signup")
async def signup_status(
    request: Request, tessera_signup: Annotated[str | None, Cookie()] = None
) -> SignupOut:
    """Who is part way through sign-up. 401 when there is no live ticket."""
    if not tessera_signup:
        raise HTTPException(status_code=401, detail="sign in first")
    async with request.app.state.pool.connection() as conn:
        email = await ticket_email(conn, tessera_signup)
    if email is None:
        raise HTTPException(status_code=401, detail="sign-up expired, sign in again")
    return SignupOut(email=email)


class CreateCommunity(BaseModel):
    name: str = Field(max_length=200)


@app.post("/communities", status_code=201)
async def new_community(
    request: Request,
    response: Response,
    body: CreateCommunity,
    tessera_signup: Annotated[str | None, Cookie()] = None,
    tessera_session: Annotated[str | None, Cookie()] = None,
) -> dict[str, UUID]:
    """Creates a community with the caller as its admin, and signs them into it.

    Works part way through sign-up, or for a member who wants another community. Either way
    the email is one Google verified: the sign-up ticket's, or the session's.
    """
    async with request.app.state.pool.connection() as conn:
        ticket = tessera_signup
        old = await session_user(conn, tessera_session) if tessera_session else None
        if old is not None:
            ticket = await create_ticket(conn, old.email, old.signed_in_domain)
        if not ticket:
            raise HTTPException(status_code=401, detail="sign in first")
        try:
            made = await create_community(conn, ticket, body.name)
        except SignupExpired as e:
            raise HTTPException(status_code=401, detail="sign-up expired, sign in again") from e
        except BadName as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        except TooMany as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        session = await create_session(conn, made.user_id, made.signed_in_domain)
        if old is not None and tessera_session:
            await end_session(conn, tessera_session)
    set_session_cookie(response, session)
    response.delete_cookie(SIGNUP_COOKIE)
    return {"tenant_id": made.tenant_id}


@app.post("/auth/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    tessera_session: Annotated[str | None, Cookie()] = None,
) -> None:
    if tessera_session:
        async with request.app.state.pool.connection() as conn:
            await end_session(conn, tessera_session)
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(SIGNUP_COOKIE)


class SourceOut(BaseModel):
    source: str
    documents: int
    chunks: int
    last_synced: datetime | None
    last_attempt: datetime | None
    last_error: str | None
    notice: str | None
    sync_pending: bool


class GroupOut(BaseModel):
    group_id: UUID
    name: str


class MemberOut(BaseModel):
    user_id: UUID
    email: str
    is_admin: bool
    group_ids: list[UUID]
    last_signed_in_at: datetime | None


class ConnectionOut(BaseModel):
    source: str
    account_email: str
    connected_at: datetime


class AdminOverview(BaseModel):
    community: str
    sources: list[SourceOut]
    groups: list[GroupOut]
    members: list[MemberOut]
    connections: list[ConnectionOut]


class SetMember(BaseModel):
    email: str
    group_ids: list[UUID] = []


def admin_only(user: Annotated[UserIdentity, Depends(current_user)]) -> UserIdentity:
    # The site's own check. The database checks again inside every admin function.
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="admins only")
    return user


@asynccontextmanager
async def admin_scope(request: Request, user: UserIdentity) -> AsyncIterator[AsyncConnection]:
    async with request.app.state.pool.connection() as conn:
        await set_scope(conn, user)
        try:
            yield conn
        except admin.NotAdmin as e:
            raise HTTPException(status_code=403, detail="admins only") from e
        except admin.BadRequest as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        except admin.NotFound as e:
            raise HTTPException(status_code=404, detail="no such member") from e
        except admin.Refused as e:
            raise HTTPException(status_code=409, detail=str(e)) from e


@app.get("/admin/overview")
async def admin_overview(
    request: Request, user: Annotated[UserIdentity, Depends(admin_only)]
) -> AdminOverview:
    async with admin_scope(request, user) as conn:
        found = await admin.overview(conn)
        cur = await conn.execute("SELECT name FROM tenants WHERE id = %s", (user.tenant_id,))
        community = (await cur.fetchone())["name"]
    return AdminOverview(
        community=community,
        sources=[SourceOut(**vars(s)) for s in found.sources],
        groups=[GroupOut(group_id=g.group_id, name=g.name) for g in found.groups],
        members=[MemberOut(**{**vars(m), "group_ids": list(m.group_ids)}) for m in found.members],
        connections=[ConnectionOut(**vars(c)) for c in found.connections],
    )


class AdminDocumentOut(BaseModel):
    doc_id: UUID
    title: str
    url: str | None
    updated_at: datetime | None
    access: list[str]


@app.get("/admin/sources/{source}/documents")
async def admin_source_documents(
    request: Request, source: str, user: Annotated[UserIdentity, Depends(admin_only)]
) -> list[AdminDocumentOut]:
    async with admin_scope(request, user) as conn:
        found = await admin.documents(conn, source)
    return [AdminDocumentOut(**{**vars(d), "access": list(d.access)}) for d in found]


@app.post("/admin/sources/{source}/sync", status_code=202)
async def admin_request_sync(
    request: Request, source: str, user: Annotated[UserIdentity, Depends(admin_only)]
) -> dict[str, bool]:
    async with admin_scope(request, user) as conn:
        queued = await admin.request_sync(conn, source)
    return {"queued": queued}


def drive_connect_redirect_uri() -> str:
    # Same site and proxy as sign-in, so the admin's session cookie comes along.
    return get_settings().signin_redirect_uri.replace(
        "/auth/google/callback", "/admin/drive/callback"
    )


def back_to_admin(outcome: str) -> RedirectResponse:
    response = RedirectResponse(f"/admin?drive={outcome}", status_code=303)
    response.delete_cookie(CONNECT_COOKIE)
    return response


@app.get("/admin/drive/connect")
async def connect_drive(user: Annotated[UserIdentity, Depends(admin_only)]) -> RedirectResponse:
    """Sends an admin to Google to give this community read-only access to their Drive."""
    if not get_settings().connect_public_key:
        return back_to_admin("unavailable")
    client_id, _ = signin_client()
    attempt = LoginAttempt.new()
    response = RedirectResponse(
        drive_authorize_url(attempt, client_id, drive_connect_redirect_uri())
    )
    # Tied to the community, so switching communities part way can't connect the wrong one.
    response.set_cookie(
        CONNECT_COOKIE,
        f"{user.tenant_id}.{attempt.to_cookie()}",
        max_age=LOGIN_LIFETIME_SECONDS,
        httponly=True,
        samesite="lax",
        secure=secure_cookies(),
    )
    return response


@app.get("/admin/drive/callback")
async def connect_drive_callback(
    request: Request,
    user: Annotated[UserIdentity, Depends(admin_only)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    tessera_connect: Annotated[str | None, Cookie()] = None,
) -> RedirectResponse:
    if error or not code or not state:
        return back_to_admin("cancelled")
    tenant, _, rest = (tessera_connect or "").partition(".")
    attempt = LoginAttempt.from_cookie(rest)
    if (
        attempt is None
        or tenant != str(user.tenant_id)
        or not secrets.compare_digest(attempt.state, state)
    ):
        return back_to_admin("expired")
    public_key = get_settings().connect_public_key
    if not public_key:
        return back_to_admin("unavailable")
    client_id, client_secret = signin_client()
    try:
        tokens = await exchange_for_tokens(
            request.app.state.http,
            code,
            attempt.verifier,
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=drive_connect_redirect_uri(),
        )
        google = await verify_id_token(
            tokens.get("id_token", ""),
            keys=request.app.state.google_keys,
            client_id=client_id,
            nonce=attempt.nonce,
        )
    except (SignInFailed, InvalidIdToken) as e:
        logger.warning("drive connect rejected: %s", e)
        return back_to_admin("failed")
    # Google lets people untick the Drive box on its consent screen.
    if DRIVE_READONLY not in str(tokens.get("scope", "")).split():
        return back_to_admin("no-drive")
    refresh = tokens.get("refresh_token")
    if not isinstance(refresh, str):
        return back_to_admin("failed")
    sealed = seal(public_key, {"client_id": client_id, "refresh_token": refresh})
    async with admin_scope(request, user) as conn:
        await admin.connect_source(conn, "google", google.email, sealed)
    return back_to_admin("connected")


class FolderOut(BaseModel):
    folder_id: str
    name: str | None
    parent_ids: list[str]
    chosen: bool


class SetFolders(BaseModel):
    # Empty: read the whole Drive.
    folder_ids: list[str] = Field(default=[], max_length=500)


@app.get("/admin/drive/folders")
async def admin_drive_folders(
    request: Request, user: Annotated[UserIdentity, Depends(admin_only)]
) -> list[FolderOut]:
    async with admin_scope(request, user) as conn:
        found = await admin.drive_folders(conn)
    return [FolderOut(**{**vars(f), "parent_ids": list(f.parent_ids)}) for f in found]


@app.put("/admin/drive/folders")
async def admin_set_drive_folders(
    request: Request, body: SetFolders, user: Annotated[UserIdentity, Depends(admin_only)]
) -> dict[str, bool]:
    async with admin_scope(request, user) as conn:
        queued = await admin.set_drive_folders(conn, body.folder_ids)
    return {"queued": queued}


@app.put("/admin/members")
async def admin_set_member(
    request: Request, body: SetMember, user: Annotated[UserIdentity, Depends(admin_only)]
) -> dict[str, UUID]:
    async with admin_scope(request, user) as conn:
        member = await admin.set_member(conn, body.email, body.group_ids)
    return {"user_id": member}


@app.delete("/admin/members/{user_id}", status_code=204)
async def admin_remove_member(
    request: Request, user_id: UUID, user: Annotated[UserIdentity, Depends(admin_only)]
) -> None:
    async with admin_scope(request, user) as conn:
        await admin.remove_member(conn, user_id)


@app.get("/health")
async def health(request: Request) -> dict[str, str]:
    async with request.app.state.pool.connection() as conn:
        await conn.execute("SELECT 1")
    return {"status": "ok"}


async def retrieve(request: Request, user: UserIdentity, q: str, limit: int) -> list[Hit]:
    # Embedded before taking a connection, so no pooled connection waits on the CPU.
    [embedding] = await request.app.state.embedder.embed([q])
    # The pool's connection block is one transaction, so the scope covers the read and ends
    # at commit, before the connection goes back to the pool.
    async with request.app.state.pool.connection() as conn:
        principals = await set_scope(conn, user)
        return await hybrid_search(
            conn,
            tenant_id=user.tenant_id,
            principals=principals,
            query=q,
            embedding=embedding,
            limit=limit,
        )


@app.get("/search")
async def search(
    request: Request,
    user: Annotated[UserIdentity, Depends(current_user)],
    q: Annotated[str, Query(min_length=1, max_length=500)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> SearchResponse:
    hits = await retrieve(request, user, q, limit)
    return SearchResponse(
        query=q,
        hits=[
            SearchHit(
                doc_id=h.doc_id, title=h.title, url=h.url, snippet=h.text[:300], score=h.score
            )
            for h in hits
        ],
    )


@app.get("/answer")
async def answer(
    request: Request,
    user: Annotated[UserIdentity, Depends(current_user)],
    q: Annotated[str, Query(min_length=1, max_length=500)],
) -> StreamingResponse:
    settings = get_settings()
    if not (settings.groq_api_key and settings.groq_model):
        raise HTTPException(status_code=503, detail="answers are not configured")
    # Retrieval finishes, and its connection goes back to the pool, before reranking and the
    # slow stream. Reranking only reorders what the ACL filter already allowed.
    hits = await request.app.state.reranker.rerank(q, await retrieve(request, user, q, limit=20))
    sources = select_sources(hits)
    # TODO(week 6): live-check each source with the user's own token before the LLM sees it.
    return StreamingResponse(
        answer_events(
            request.app.state.http,
            settings.groq_api_key.get_secret_value(),
            settings.groq_model,
            q,
            sources,
        ),
        media_type="text/event-stream",
        # no-transform stops proxies from gzipping the stream, which holds every token until the
        # end. Measured through the Next.js proxy: 2 reads with gzip, 303 without.
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
