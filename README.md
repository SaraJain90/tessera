# Tessera

Permission-aware search for communities such as open-source projects and clubs, over their
Google Drive and Notion records, GitHub and Discord. Each user only retrieves content they can
open at the source.

## Status

Week 1 of 10. Tessera crawls Google Drive with each file's sharing, chunks the text, embeds it
with BGE-M3 and searches by keyword or meaning, with permissions enforced in both. There are no
LLM answers, UI, incremental sync, Discord or GitHub yet. The README reports numbers as they are
measured.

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

Drive sharing maps to principals when a doc is indexed. A grant to someone Tessera doesn't know is
dropped, and "anyone with the link" grants nothing unless the tenant opts in
([0005](docs/decisions/0005-link-sharing-and-domains.md)). A doc's ACL and its chunks are written
in one transaction, so they can never disagree.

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

## Search your own Drive

Create an OAuth client in Google Cloud with the `drive.readonly` scope and the redirect URI
`http://localhost:8000/auth/google/callback`, then put its ID and secret in `backend/.env` (see
`.env.example`).

```bash
make google-login                                  # sign in as the Drive admin, saves a token
make drive-users EMAILS="you@gmail.com friend@gmail.com"
make crawl                                         # docs, ACLs, chunks and embeddings
make compare Q="who is the title sponsor"          # the same query as every user
```

On the test workspace (10 Google Docs, 3 users), vector search returns:

| User | Can open | Top results for "who is the title sponsor" |
| --- | --- | --- |
| Admin | All 10 docs | Sponsor contract (0.53), pitch notes, budget |
| Core team member | 6 docs | Pitch notes (0.42), budget, vendor list |
| Guest | 2 docs | Welcome pack (0.27), venue map |

Keyword search finds nothing for that question, because no chunk contains every word. Hybrid
search arrives in week 3.

| Measurement | Result |
| --- | --- |
| Embedding, 1,500-character chunks, 12-core x86 laptop | 1.2 chunks/s |
| Embedding one query | 47 ms |
| Full crawl of the test workspace | 22 s |
| Model | BGE-M3 int8 ONNX, 568 MB, 1024 dimensions |

## Test

```bash
make lint && make test
```

88 tests cover principals, per-user leaks for keyword and vector search, Row Level Security,
indexing, chunking, the Drive connector, the queue, the worker and the API. 60 need Postgres and
skip if the two database URLs are not set. 3 need the BGE-M3 model and skip until `make crawl` has
downloaded it. CI sets the database URLs but has no model, so it runs 85.

`make test` stops the worker container first, because a running worker claims the events the queue
tests create. Start it again with `make up`.

## Layout

| Path | Contents |
| --- | --- |
| `backend/src/tessera/acl` | User principals, doc principals and Row Level Security scope |
| `backend/src/tessera/retrieval` | Keyword search, vector search, embedder and `ACL_FILTER` |
| `backend/src/tessera/api` | FastAPI app |
| `backend/src/tessera/worker` | Indexing, chunking, change queue and worker loop |
| `backend/src/tessera/connectors` | Source interface and the Google Drive connector |
| `backend/src/tessera/dev` | Seed data, Google login, crawl and compare commands |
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
