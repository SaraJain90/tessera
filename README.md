# Tessera

Ask your community's documents a question and get an answer with citations, built only from
pages you can already open. Tessera reads a community's Google Drive and Notion, keeps each
file's sharing, and enforces it on every search, in the API and again in Postgres.

**Live:** [tessera-lemon-ten.vercel.app](https://tessera-lemon-ten.vercel.app). Sign up with
Google, create a community, connect its Drive and invite people. While the Google app is in
testing mode, only accounts on its test-user list can sign in.

## What it does

- **Answers with citations.** Hybrid search (keywords plus BGE-M3 vectors), a cross-encoder
  reranker, then an LLM on Groq that may only use the retrieved passages and cites each fact
  as [1], [2]. If the passages don't answer it, it says so instead of guessing. It replies in
  English, Hindi or Hinglish, matching the question.
- **Permissions at the source.** Two members asking the same question get different answers,
  because each only retrieves passages from files their own Drive or Notion lets them open.
- **Communities.** Anyone can sign up and create a community, and becomes its admin. One
  person can belong to several communities and switch between them.
- **Admin dashboard.** Invite members by Google email (they stay Invited until a real Google
  sign-in), put them in groups, connect Google Drive, choose which folders Tessera reads, see
  every document's title and who can open it, and sync on demand.
- **Sync on its own.** The server re-reads every connected Drive hourly and on request, picks
  up new docs and sharing changes, and drops docs that were deleted or unshared.

## How permissions work

Every indexed passage carries a `principals` array, such as `user:<uuid>`, `group:<uuid>`,
`domain:<domain>` or `anyone`. A member sees a passage only when that array overlaps their own
principals. Two independent layers check this on every query:

1. Each search adds `ACL_FILTER`, which matches on community and principals.
2. Postgres Row Level Security applies the same rule from settings scoped to one transaction.

Both fail closed: no scope returns nothing, and a passage with no principals is visible to
nobody. The API connects as `tessera_app`, a role that can't bypass Row Level Security, write
indexed data or read saved logins. A document's sharing and its passages are written in one
transaction, so they never disagree.

Admin actions go through `SECURITY DEFINER` functions that check admin rights inside the
database ([0012](docs/decisions/0012-community-admins.md)). Admins see titles and who can open
each one, never the text of documents they can't open themselves.

A suite of 100 adversarial queries runs on every test run. Each one tries to pull a private
passage into the wrong member's results, including queries that mix a public word with a private
one.

## Logins only the worker can read

Drive and Notion logins live in the database, encrypted with a key that only the worker holds
([0013](docs/decisions/0013-server-side-sync.md)). When an admin connects Drive on the site,
Google hands the login to the API. The API seals it with the worker's **public** key and can
never open it again. Only the worker's private key can
([0016](docs/decisions/0016-connect-drive-from-the-site.md)). A fully compromised API still
can't read anyone's Drive.

A community only ever syncs with a login its own admin connected. The server's own login is
never copied into another community.

## Search quality

Measured on a golden set of 120 questions (24 in Hinglish) over the Kubernetes community docs:
795 documents, 8,131 passages, laptop CPU
([0010](docs/decisions/0010-demo-corpus-and-golden-set.md),
[0011](docs/decisions/0011-keyword-or-and-small-reranker.md)).

| Setup | recall@10 | p50 | p95 |
| --- | --- | --- | --- |
| Keyword, all words (first try) | 0.033 | 42 ms | 96 ms |
| Keyword, meaningful words OR'd | 0.637 | 130 ms | 358 ms |
| Vector, BGE-M3 | 0.783 | 177 ms | 256 ms |
| Hybrid | 0.792 | 342 ms | 987 ms |
| Hybrid + small reranker, top 20 | **0.833** | 2,832 ms | 4,956 ms |

`/search` uses plain hybrid so results feel instant. `/answer` adds the reranker, since the LLM
takes seconds anyway and better passages give better answers. Run it yourself with
`make eval MODE=hybrid`.

## Architecture

```
Browser ── Next.js on Vercel ── /api/* ── Caddy (HTTPS) ── FastAPI ── Postgres 16 + pgvector
                                                            (tessera_app,   (Row Level Security,
                                                             no RLS bypass)  sessions, queue)
                                                                               │
              Google Drive, Notion ── Worker (owner role, holds the keys) ─────┘
                                      sync, chunk, embed with BGE-M3 (ONNX, CPU)
API ── Groq (LLM answers, streamed)
```

One Postgres holds documents, vectors, permissions, sessions and the change queue
([0002](docs/decisions/0002-one-postgres-for-vectors-and-acls.md),
[0003](docs/decisions/0003-postgres-as-the-change-queue.md)). Everything runs with Docker
Compose on one 2-CPU, 4 GB AWS instance in Mumbai. The embedding and reranking models run on
the CPU.

## Run it locally

Needs Docker, [uv](https://docs.astral.sh/uv/) and Node 22. Ports 5432, 6379, 8000 and 3000
must be free.

```bash
export TESSERA_DATABASE_URL=postgresql://tessera_app:tessera_app@localhost:5432/tessera
export TESSERA_ADMIN_DATABASE_URL=postgresql://tessera:tessera@localhost:5432/tessera

make up      # Postgres, Redis, API and worker
make seed    # a test community: Aditi (owner), Rahul (core team), Zoya (guest)
make web     # the site on localhost:3000
```

The same search gives each member different results:

```bash
curl -H "X-Dev-User: aditi@college.edu" "localhost:8000/search?q=sponsor"
curl -H "X-Dev-User: zoya.guest@gmail.com" "localhost:8000/search?q=sponsor"
```

Aditi gets the sponsor contract. Zoya gets nothing. `X-Dev-User` is a development login that
only works when `TESSERA_DEV_AUTH` is on, never in production.

To index your own Drive or Notion, or the Kubernetes demo community, each target in the
[Makefile](Makefile) has a one-line comment: `google-login`, `crawl`, `notion-install`,
`demo-load`.

## Test

```bash
make lint && make test
```

391 tests: per-member leak checks for keyword, vector and hybrid search, Row Level Security,
the admin functions, sign-up, invites, Google sign-in and sessions, sealed logins, Drive folder
choice, scheduled sync, the connectors, chunking, the queue and the API. Database tests skip
when the two database URLs aren't set. Model tests skip until the models are downloaded.

`make test` stops the worker container first, because a running worker would claim the events
the queue tests create.

## Deploy

[docs/deploy.md](docs/deploy.md) goes from an empty server to the live site: Docker, HTTPS with
Caddy, secrets, Vercel, nightly backups, automatic sync and the connect keys.

## Layout

| Path | Contents |
| --- | --- |
| `backend/src/tessera/api` | FastAPI app: sign-in, sign-up, communities, admin, search, answers |
| `backend/src/tessera/auth` | Google sign-in, sessions, sign-up tickets, communities |
| `backend/src/tessera/acl` | Member principals, document principals, Row Level Security scope |
| `backend/src/tessera/retrieval` | Keyword, vector and hybrid search, reranker, `ACL_FILTER` |
| `backend/src/tessera/answers` | Prompt, source budget and streaming from Groq |
| `backend/src/tessera/connectors` | Google Drive, Notion, encrypted and sealed logins |
| `backend/src/tessera/worker` | Sync scheduling, indexing, chunking, change queue |
| `backend/src/tessera/admin.py` | Calls to the admin database functions |
| `backend/evals` | The 120-question golden set |
| `infra/migrations` | Roles, schema, Row Level Security and admin functions, in order |
| `web/src/app` | Next.js site: landing, sign-up, home, Ask, Manage, Help |

## Design decisions

- [0001: Python backend, TypeScript only for the frontend](docs/decisions/0001-python-backend-nextjs-frontend.md)
- [0002: One Postgres, on the same server as the API](docs/decisions/0002-one-postgres-for-vectors-and-acls.md)
- [0003: Postgres as the change queue](docs/decisions/0003-postgres-as-the-change-queue.md)
- [0004: Row Level Security as a second enforcement layer](docs/decisions/0004-row-level-security.md)
- [0005: Link sharing and domain principals](docs/decisions/0005-link-sharing-and-domains.md)
- [0006: Notion content from an admin's connection, access from each member's Notion token](docs/decisions/0006-notion-permissions.md)
- [0007: Discord channels as groups, membership from roles and overrides](docs/decisions/0007-discord-permissions.md)
- [0008: Drive folder sharing needs no fan-out in Tessera](docs/decisions/0008-drive-folder-inheritance.md)
- [0009: Google sign-in through the API, with server-side sessions](docs/decisions/0009-google-sign-in-and-sessions.md)
- [0010: Kubernetes community docs as the demo corpus and eval set](docs/decisions/0010-demo-corpus-and-golden-set.md)
- [0011: Keyword search matches any word, and only answers are reranked](docs/decisions/0011-keyword-or-and-small-reranker.md)
- [0012: Community admins, checked by the site and again by the database](docs/decisions/0012-community-admins.md)
- [0013: The server syncs Drive and Notion itself, with logins encrypted in the database](docs/decisions/0013-server-side-sync.md)
- [0014: Admins choose which Drive folders Tessera reads](docs/decisions/0014-drive-folder-choice.md)
- [0015: Anyone can sign up and create a community](docs/decisions/0015-self-serve-communities.md)
- [0016: Admins connect Google Drive from the site, and only the worker can read the login](docs/decisions/0016-connect-drive-from-the-site.md)

## Known limits

- **Google testing mode.** Only test users can sign in. Opening it to everyone needs Google's
  app verification, and Drive's `drive.readonly` scope needs a security assessment.
- **Notion is connected by the operator,** not yet from the site, and only for the server's own
  community.
- **Google Docs only** from Drive. Sheets, Slides and PDFs aren't read yet.
- **Up to 500 Google Docs per community,** newest first, to keep a small server responsive.
  Choosing folders picks which ones.
- **Hinglish recall trails English.** Vector search missed 11 of the 24 Hinglish questions.
- **Discord and live GitHub sync** are designed (0007) but not built. The Kubernetes demo is
  loaded from GitHub once.

## License

Apache 2.0. See [LICENSE](LICENSE).
