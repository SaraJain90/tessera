# 0002: One Postgres, on the same server as the API

**Status:** accepted, 2026-10-28. Revised 2026-10-29: Postgres moved from Neon to the app server.

## Context

Search needs vector similarity, keyword matching and a permission filter on every query.
Permissions change independently of content and must take effect fast.

## Decision

- Store everything in Postgres 16 with pgvector: `documents`, `doc_acl`, `chunks` (with
  `embedding`, a generated `tsv` column and a `principals` array), plus groups and membership.
- Run Postgres in Docker on the same Oracle VM as the API and worker, with nightly `pg_dump`
  backups.
- Use Neon only for CI, where each pull request gets a throwaway database branch.

## Why

- A permission change and a search read the same rows in the same transaction. A separate
  vector database would need its own copy of the ACLs kept in sync, which is a second place to
  leak.
- Co-location: Neon's nearest region is Singapore, and the app server is in India. Every search
  makes several queries, and each would cross countries. Neon's free tier also scales to zero,
  adding cold starts.
- The VM has 24 GB of RAM, enough to keep the vector index in memory at our scale.

## Consequences

- We own backups and upgrades. Nightly `pg_dump` to object storage covers the first.
- Filtered HNSW search can return fewer than `k` results when the ACL filter is very selective,
  because the index filters after scanning. pgvector 0.8 iterative scans
  (`hnsw.iterative_scan = relaxed_order`) fix this. At under ~100k chunks an exact scan may be
  fast enough. Benchmark both in week 4.
- Capacity: roughly 1 to 3M chunks fit in RAM. Beyond that: `halfvec`, a bigger box, then
  partitioning by tenant.
