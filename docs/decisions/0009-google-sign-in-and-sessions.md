# 0009: Google sign-in through the API, with server-side sessions

**Status:** accepted, 2026-11-23. Proposed 2026-11-17.

## Context

Every permission check starts from who the user is: `set_scope` turns that identity into
principals and RLS does the rest. Until now the API trusted an `X-Dev-User` header, so anyone
could claim to be anyone. Sign-in has to replace that with an identity the API proves itself,
and the `domain:` principal needs Google's `hd` claim from a verified sign-in (0005).

## Options

| Option | How the API learns who you are | Problem |
| --- | --- | --- |
| A. Sign-in library in Next.js | Next.js signs in and tells the API in a header | The API trusts the frontend. A bug or a direct call to the API skips the check |
| B. Google ID token on every request | The browser keeps the token and sends it as a bearer header | Readable by JavaScript, so a script injected into the page can steal it. Expires after an hour, so the browser must refresh it |
| C. API signs in, keeps sessions in Postgres | The API runs the OAuth flow, verifies the ID token once and sets an `HttpOnly` cookie | One more table. Every request reads a session row |

## Decision

Option C.

- **Flow:** `/auth/google/login` redirects to Google with `state`, PKCE and a `nonce`, kept in
  a short-lived `HttpOnly` cookie. `/auth/google/callback` exchanges the code and verifies the ID
  token: Google's signature, `iss` is Google, `aud` is our client id, not expired, `nonce`
  matches, `email_verified` is true. A token from Google's own token endpoint over TLS could be
  trusted without the signature check. It is checked anyway, so the code stays safe if the
  token ever arrives some other way.
- **Scopes:** `openid email profile`. Drive access for the live check is asked for separately
  in week 6.
- **Membership:** the verified email must match a user in the tenant. Otherwise sign-in fails
  with no session. One tenant per deployment for now, from settings.
- **Domain:** `hd` from the verified token is stored on the session and passed to
  `load_identity`, which still requires it to be listed in `tenants.domains`.
- **Sessions:** a random 32-byte token in a `tessera_session` cookie: `HttpOnly`,
  `SameSite=Lax`, `Secure` outside local development, 7 days. Postgres stores only its SHA-256
  hash, the user and the `hd` claim. Logout deletes the row, and removing a user deletes their
  sessions.
- **The API role** gets `SELECT, INSERT, DELETE` on `sessions` and nothing more. It still
  cannot write indexed data or ACLs.
- **Dev header:** `X-Dev-User` keeps working only while `TESSERA_DEV_AUTH=true`, for tests and
  scripts. It is off in production.

## Tests

Each must end with no session and no results: a token signed by another key, the wrong `aud`,
an expired token, a wrong `nonce`, `email_verified` false, an email that is not a tenant user,
a callback whose `state` doesn't match, a missing cookie, an unknown token, and a session
deleted by logout. A user signed in from a domain not in `tenants.domains` gets no `domain:`
principal.

## Consequences

- Revoking access is one `DELETE`, effective on the next request.
- A stolen database gives hashes, not working cookies.
- Each request costs one indexed session lookup, a primary-key read.
- `SameSite=Lax` keeps the cookie off cross-site requests made by other pages. Logout is a POST,
  so another site can't sign a user out.
- Multi-tenant sign-in, where one email belongs to several communities, needs a tenant picker
  later.
