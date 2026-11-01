# 0001: Python backend, TypeScript only for the frontend

**Status:** accepted, 2026-10-28

## Context

Tessera needs embeddings, a reranker, LLM calls, eval tooling and API connectors on the backend,
plus a streaming search UI on the frontend.

## Decision

- Backend in Python 3.12: FastAPI for the API, an async worker for sync and indexing.
- Frontend in TypeScript with Next.js.
- One Python package (`tessera`) with subpackages instead of several packages, so modules import
  each other without workspace tooling.

## Why

- Embedding models, rerankers, eval libraries and LLM SDKs are most mature in Python.
- Next.js is the standard for streaming UIs and deploys free on Vercel.
- One package keeps the code easy to navigate while the system is small.

## Consequences

- Two languages in one repo. The API contract between them is the OpenAPI schema FastAPI
  generates, so the frontend can generate types from it.
