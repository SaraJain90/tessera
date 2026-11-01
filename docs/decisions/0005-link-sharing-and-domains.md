# 0005: Link sharing and domain principals

**Status:** accepted, 2026-10-29

## Link sharing

Google Drive's "anyone with the link" means anyone who has the URL can open the doc. It does not
mean the owner wanted it found. Indexing it as visible to everyone would let people discover
documents nobody sent them.

**Decision:** `tenants.link_shared_visibility` controls this.

- `explicit_only` (default): link sharing grants no principal. The doc is visible only to people
  with explicit access (a user, group or domain grant).
- `tenant`: link-shared docs map to `anyone`, visible to every member of the tenant. A tenant
  admin opts in.

Docs explicitly published to the whole organization are a separate case and map to `anyone` or
`domain:` as the source states.

## Domain principals

`domain:college.edu` is only added to a user's principals when sign-in proves they belong to
that Workspace domain (Google's `hd` claim in the ID token) and the tenant has listed that domain
in `tenants.domains`. An email address alone never grants a domain principal, so
`someone@gmail.com` can never match a `domain:gmail.com` grant.

In dev mode the email's domain stands in for the `hd` claim. It still has to appear in the
tenant's verified domains.
