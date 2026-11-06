# Tessera

Permission-aware search over a team's Google Drive, Notion and Slack. Each user only retrieves
content they can open at the source.

## Status

Week 0 of 10. The permission and queue foundation works on seeded test data, with keyword search
behind a dev login. There are no real connectors, embeddings, LLM answers or UI yet. Google Drive
is next. The README reports numbers as they are measured.

## How permissions work

Every chunk of indexed text stores a `principals` array, such as `user:<uuid>`, `group:<uuid>`,
`domain:<domain>` or `anyone`. A user sees a chunk when that array overlaps the user's own
principals.

Two independent layers enforce this on every search:

1. The query includes `ACL_FILTER`, which matches on tenant and principals.
2. Postgres Row Level Security applies the same rule, using settings scoped to one transaction.

Both fail closed. Missing scope returns zero rows, and empty principals means nobody sees the
chunk. The API connects as `tessera_app`, which cannot bypass Row Level Security or write indexed
data.

Source changes go through a queue stored in Postgres. Permission events run before content edits,
failed events retry with exponential backoff, and an event stops after 5 attempts. The queue and
worker loop are built. Handlers that apply changes arrive in week 5.

## Run it

Needs Docker and [uv](https://docs.astral.sh/uv/). Ports 5432, 6379 and 8000 must be free.

```bash
export TESSERA_DATABASE_URL=postgresql://tessera_app:tessera_app@localhost:5432/tessera
export TESSERA_ADMIN_DATABASE_URL=postgresql://tessera:tessera@localhost:5432/tessera

make up
make seed
```

The same search returns different results per user:

```bash
curl -H "X-Dev-User: aditi@college.edu" "localhost:8000/search?q=sponsor"
curl -H "X-Dev-User: zoya.guest@gmail.com" "localhost:8000/search?q=sponsor"
```

| User | Role | Result for "sponsor" |
| --- | --- | --- |
| Aditi | Owner of the contract | `Sponsor contracts 2026` |
| Rahul | Core team member | No hits |
| Zoya | Guest | No hits |

`X-Dev-User` is a local development login. Google sign-in replaces it in week 3.

## Test

```bash
make lint && make test
```

52 tests cover principals, per-user leaks, Row Level Security, the queue, the worker and the API.
47 of them need Postgres and skip if the two database URLs are not set. CI sets both, so all 52
run on every push.

`make test` stops the worker container first, because a running worker claims the events the queue
tests create. Start it again with `make up`.

## Layout

| Path | Contents |
| --- | --- |
| `backend/src/tessera/acl` | Principal resolution and Row Level Security scope |
| `backend/src/tessera/retrieval` | Keyword search and `ACL_FILTER` |
| `backend/src/tessera/api` | FastAPI app |
| `backend/src/tessera/worker` | Change queue and worker loop |
| `backend/src/tessera/connectors` | Interface that each source implements |
| `backend/src/tessera/dev` | Seeded test workspace |
| `infra/migrations` | Roles, schema and Row Level Security policies |

## Design decisions

- [0001: Python backend, TypeScript only for the frontend](docs/decisions/0001-python-backend-nextjs-frontend.md)
- [0002: One Postgres, on the same server as the API](docs/decisions/0002-one-postgres-for-vectors-and-acls.md)
- [0003: Postgres as the change queue](docs/decisions/0003-postgres-as-the-change-queue.md)
- [0004: Row Level Security as a second enforcement layer](docs/decisions/0004-row-level-security.md)
- [0005: Link sharing and domain principals](docs/decisions/0005-link-sharing-and-domains.md)

The full plan is in [docs/plan.md](docs/plan.md).

## License

Apache 2.0. See [LICENSE](LICENSE).
