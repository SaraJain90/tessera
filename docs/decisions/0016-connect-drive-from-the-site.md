# 0016. Admins connect Google Drive from the site, and only the worker can read the login

Status: accepted, 2026-12-21

## Context

Drive logins came from the operator's laptop (`make google-login`) into the server's settings,
so only the one community the server was set up for could sync Drive. Communities created
through sign-up (0015) need their own admin to connect their own Drive. Decision 0013 says the
API must never be able to read saved logins, yet the API is what Google sends the new login to.

## Decision

- **Connect flow.** `/admin/drive/connect` sends an admin to Google asking for
  `drive.readonly` with a refresh token (`access_type=offline`, `prompt=consent`). It reuses the
  sign-in OAuth client, with the extra redirect `/api/admin/drive/callback`. A cookie ties the
  attempt to the admin's community (state, nonce, PKCE), so switching communities part way can't
  connect the wrong one. The callback refuses if the admin unticked the Drive box.
- **The API locks, the worker unlocks.** The API holds only a public key
  (`TESSERA_CONNECT_PUBLIC_KEY`). It seals `{client_id, refresh_token}` with it: RSA-OAEP wraps
  a one-time Fernet key that encrypts the login. The worker holds the private key
  (`TESSERA_CONNECT_PRIVATE_KEY`), opens it on the next sync, and moves it into
  `connector_secrets` under its own key. A fully compromised API still can't read any saved login.
- **Saved through an admin function.** `tessera_admin_connect_source` checks admin rights,
  stores the sealed login with the account email (`source_connections`), and queues a sync. The
  API role can't read `source_connections`.
- **The server's own login stays with its own community.** The Drive login in the server's
  settings is imported only for `TESSERA_SYNC_TENANT_ID`. Any other community syncs Drive only
  with a login its own admin connected, so it can never read someone else's Drive.
- **The worker refreshes with the app that issued the login**: the sign-in client for logins
  connected on the site, the Drive client for the server's own login.

## Consequences

- The worker needs `TESSERA_SIGNIN_CLIENT_ID` and `TESSERA_SIGNIN_CLIENT_SECRET` too, and the
  Drive API must be enabled in the sign-in client's Google Cloud project.
- `drive.readonly` is a restricted scope. While the app is in Testing mode, only test users can
  connect. Real public use needs Google's verification and a security assessment.
- **Every connected community is scheduled.** The worker's list of due syncs is the server's
  own community plus every row in `source_connections`. The one that has waited longest goes
  first, and "Sync now" requests still go before all of them, so one community can't starve
  another.
- **At most 500 Google Docs per community** (`TESSERA_DRIVE_DOCUMENT_LIMIT`). Drive lists docs
  newest first and the crawl stops at the limit. The card then says so and points to choosing
  folders. Docs past the limit leave the index through the usual cleanup, so a 2-CPU server
  stays responsive when someone connects a big Drive.
