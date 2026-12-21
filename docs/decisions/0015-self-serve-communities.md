# 0015. Anyone can sign up and create a community

Status: accepted, 2026-12-21

## Context

Communities existed only if the operator created them and listed them in
`TESSERA_TENANT_IDS`. A Google sign-in from an email in no community got a 403. New people
need to sign up and start their own community without the operator.

## Decision

- **A sign-up ticket, not a session.** A verified Google sign-in from an email in no community
  gets a 30-minute ticket cookie and lands on `/start`. Like sessions, only a SHA-256 hash is
  stored. A ticket reads nothing: search and admin pages still need a session.
- **The database creates the community.** `tessera_signup_create_community` (SECURITY
  DEFINER) uses up the ticket, checks the name (2 to 60 characters), allows at most 3
  communities per email, creates the tenant and makes the email its first admin. The API role
  can add tickets but can't read them or create tenants, so a bug in the API can't create a
  community for an email Google didn't just verify.
- **A bad name doesn't use up the ticket.** The checks raise inside the function, which undoes
  the ticket's deletion.
- **Members can create more communities** from the home page. The API issues a ticket from
  their session and calls the same function, so there is one path and one set of checks.
- **Served communities**: those in `TESSERA_TENANT_IDS`, in that order, then every community
  created through sign-up (`tenants.self_serve`), oldest first.
- **No domain on new communities.** `tenants.domains` stays empty, so no `domain:` grant
  applies until an operator sets it. Docs shared with a whole Workspace domain stay closed
  rather than open to anyone who signs in from that domain.

## Consequences

- While the Google OAuth app is in Testing mode, only its test users can sign in at all. Open
  sign-up needs Google's app verification, and Drive's restricted scope needs a security review.
- A new community has no sources until its admin can connect Google Drive from the site (next
  step), and the worker syncs every connected community with a 500-document cap.
