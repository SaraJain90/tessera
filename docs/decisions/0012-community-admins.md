# 0012: Community admins, checked by the site and again by the database

**Status:** accepted, 2026-12-21

## Context

Adding members and seeing what is indexed took terminal commands on the server. A community needs
someone who can do this from the site. Until now the API role could not write to `users` or
`group_members` at all, and that was a property worth keeping: a bug in an endpoint could never
add someone to a community.

## Options

1. Grant the API role INSERT and DELETE on `users` and `group_members`, and check `is_admin` in
   the endpoints. Rejected: one forgotten check, or one query that forgets its tenant filter,
   lets anyone change any community's members.
2. RLS write policies on both tables. Rejected: `group_members` has no `tenant_id`, so the policy
   would need a join, and it would still grant the API a direct write path.
3. `SECURITY DEFINER` functions that check, inside the database, that the scoped caller is an
   admin of the scoped tenant. The API role gets EXECUTE on them and still no table writes. Chosen.

## Decision

- `users.is_admin` marks admins. Only the operator sets it (`make admin`), never the site.
- `infra/migrations/005_admin.sql` adds functions for the members list, groups, per-source counts,
  adding or updating a member, and removing one. Each starts with `tessera_admin_caller()`, which
  finds a user who is an admin of `tessera.tenant_id` and whose `user:` principal is in
  `tessera.principals`, the settings `set_scope` puts on the transaction. It raises otherwise.
- The API checks `is_admin` first and answers 403, so the database check is a second lock.
- Admins see document and chunk counts per source and the last full crawl time.
- Updated 2026-12-21: admins also see every document's **title** and **who can open it**, like a
  Google Workspace admin, including documents they can't open themselves
  (`006_admin_documents.sql`). They never see document **text**: that still only reaches people
  the ACL allows, through search. Chosen so an admin can check that sharing came through as
  intended; the cost is that a private title ("Hostel warden contacts") is visible to admins.
- Adding someone is an **invite** (`008_member_status.sql`). Tessera can't check that an email
  exists (Google doesn't say, or anyone could test addresses), so a member counts as joined only
  once a Google sign-in has proven the account is real and theirs (`users.last_signed_in_at`). A
  typo stays Invited and can never sign in. The API may update that one column and nothing else.
- Admins can't be removed through the site, so a community can't lose its last admin by accident.
- A full crawl that finishes records `sync_cursors.last_success_at`. A crawl that fails part way
  does not.

## Consequences

- Membership added on the site sits next to membership from the sources: a Drive member added by
  an admin still only reads files Drive shares with them, or with groups the admin put them in.
- Removing a member deletes the user row, which ends their sessions (`sessions.user_id` cascades).
- Making someone an admin needs the server. That's deliberate for now; a second admin role or an
  invite flow can come later.
