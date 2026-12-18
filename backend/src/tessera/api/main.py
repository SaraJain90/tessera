import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel

from tessera.acl.principals import UserIdentity, load_identity, set_scope
from tessera.answers.prompt import select_sources
from tessera.answers.stream import answer_events
from tessera.auth.google_signin import LoginAttempt, SignInFailed, authorize_url, exchange_code
from tessera.auth.id_token import GoogleKeys, InvalidIdToken, verify_id_token
from tessera.auth.sessions import SESSION_LIFETIME, create_session, end_session, session_user
from tessera.config import get_settings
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
async def google_login() -> RedirectResponse:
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
    return response


@app.get("/auth/google/callback")
async def google_callback(
    request: Request,
    code: str,
    state: str,
    tessera_login: Annotated[str | None, Cookie()] = None,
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
        user = await load_identity(conn, UUID(get_settings().tenant_id), google.email)
        if user is None:
            raise HTTPException(status_code=403, detail="not a member of this community")
        session = await create_session(conn, user.user_id, google.hosted_domain)

    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        session,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=secure_cookies(),
    )
    response.delete_cookie(LOGIN_COOKIE)
    return response


class Me(BaseModel):
    email: str


@app.get("/auth/me")
async def me(user: Annotated[UserIdentity, Depends(current_user)]) -> Me:
    return Me(email=user.email)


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
