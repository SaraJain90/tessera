# Tessera web

Next.js UI for Tessera: ask a question, read the streamed answer, open its sources.

```bash
npm install
npm run dev        # http://localhost:3000, or `make web` from the repo root
```

The API must be running (`make api`). Requests to `/api/*` are forwarded to `TESSERA_API_URL`,
default `http://localhost:8000`.

Until Google sign-in lands, a dev picker sends `X-Dev-User`. Set the accounts in
`web/.env.local`, which is not committed:

```
NEXT_PUBLIC_DEV_USERS=aditi@example.com,rahul@example.com,zoya@example.com
```
