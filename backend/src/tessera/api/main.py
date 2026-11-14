from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from pydantic import BaseModel

from tessera.acl.principals import UserIdentity, load_identity, set_scope
from tessera.config import get_settings
from tessera.db import make_pool
from tessera.retrieval.embedder import Embedder
from tessera.retrieval.hybrid import hybrid_search


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    pool = make_pool(get_settings().database_url)
    await pool.open()
    app.state.pool = pool
    # Loaded once per process: about 2.4 s and 1.1 GB, then 25 ms per query.
    app.state.embedder = Embedder()
    try:
        yield
    finally:
        await pool.close()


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


# TODO(week 3): replace with Google sign-in, which supplies a verified `hd` claim.
async def current_user(
    request: Request,
    x_dev_user: Annotated[str | None, Header()] = None,
) -> UserIdentity:
    settings = get_settings()
    if not settings.dev_auth:
        raise HTTPException(status_code=401, detail="sign-in is not configured")
    if not x_dev_user or "@" not in x_dev_user:
        raise HTTPException(status_code=401, detail="missing X-Dev-User header")
    # The email domain stands in for `hd` here. It still needs a match in tenants.domains.
    domain = x_dev_user.rsplit("@", 1)[1]
    async with request.app.state.pool.connection() as conn:
        identity = await load_identity(
            conn, UUID(settings.dev_tenant_id), x_dev_user, signed_in_domain=domain
        )
    if identity is None:
        raise HTTPException(status_code=401, detail="unknown user")
    return identity


@app.get("/health")
async def health(request: Request) -> dict[str, str]:
    async with request.app.state.pool.connection() as conn:
        await conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/search")
async def search(
    request: Request,
    user: Annotated[UserIdentity, Depends(current_user)],
    q: Annotated[str, Query(min_length=1, max_length=500)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> SearchResponse:
    # Embedded before taking a connection, so no pooled connection waits on the CPU.
    [embedding] = await request.app.state.embedder.embed([q])
    # The pool's connection block is one transaction, so the scope covers the read and ends
    # at commit, before the connection goes back to the pool.
    async with request.app.state.pool.connection() as conn:
        principals = await set_scope(conn, user)
        hits = await hybrid_search(
            conn,
            tenant_id=user.tenant_id,
            principals=principals,
            query=q,
            embedding=embedding,
            limit=limit,
        )
    return SearchResponse(
        query=q,
        hits=[
            SearchHit(
                doc_id=h.doc_id, title=h.title, url=h.url, snippet=h.text[:300], score=h.score
            )
            for h in hits
        ],
    )
