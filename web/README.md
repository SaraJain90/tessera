# Tessera web

Next.js UI for Tessera: ask a question, read the streamed answer, open its sources.

```bash
npm install
npm run dev        # http://localhost:3000, or `make web` from the repo root
```

The API must be running (`make api`). Requests to `/api/*` are forwarded to `TESSERA_API_URL`,
default `http://localhost:8000`.

Sign-in goes through the API (`/api/auth/google/login`), which sets an `HttpOnly` session
cookie on this origin. The page never sees the token. See `docs/decisions/0009`.
