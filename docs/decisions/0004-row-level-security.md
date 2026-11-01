# 0004: Row Level Security as a second enforcement layer

**Status:** accepted, 2026-10-29

## Context

Every retrieval query includes an ACL filter. That works only as long as every query, written by
any future code path (vector search, hybrid search, the agent's tools), remembers to include it.
One forgotten clause is a leak.

## Decision

- The API connects as `tessera_app`: not a superuser, no `BYPASSRLS`, read-only on indexed data.
- RLS policies on `chunks`, `documents` and `doc_acl` compare rows against two transaction-local
  settings, `tessera.tenant_id` and `tessera.principals`, set by `acl.principals.set_scope`.
- If the settings are missing, the policies return nothing. Forgetting to set the scope fails
  closed.
- The worker uses the owner role, which RLS doesn't apply to, because it must write the index.

## Why

- Defense in depth: application code filters, the database enforces it again.
  `tests/test_rls.py` simulates a buggy query passing the wrong principals and shows the
  database still blocks it.
- Settings are transaction-local, so a pooled connection can't carry one user's scope into the
  next request (also tested).

## Consequences

- Every API read that touches indexed data must run inside a transaction that called
  `set_scope` first.
- RLS adds a small per-row check. Measure its cost in the week 9 scale benchmark.
- `users`, `groups` and `group_members` aren't under RLS yet because the API reads them before
  it knows the caller's principals. They're scoped by tenant in queries. Revisit when adding a
  second tenant.
