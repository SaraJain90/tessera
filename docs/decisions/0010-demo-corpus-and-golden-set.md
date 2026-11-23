# 0010: Kubernetes community docs as the demo corpus and eval set

**Status:** accepted, 2026-11-23

## Context

Week 4 publishes recall@10 and compares embedding models. The test workspace (Aditi's Drive and
Notion) has 22 documents and about 24 chunks. With 24 chunks the top 10 is 40% of the corpus,
so a weak search still scores high and two models look the same. The eval needs a corpus of a few
thousand chunks, and the public demo needs a community that anyone can log in to.

## Options

| Option | Problem |
| --- | --- |
| A. Real public community docs | Permissions have to be added, because public docs have none |
| B. Generated documents for a made-up community | Generated text is uniform, and questions written from it are easy |
| C. Grow the Drive and Notion workspace by hand | Weeks of writing to reach a few hundred documents |

Candidates for A, checked 2026-11-23:

| Repo | Licence | Markdown files | Content |
| --- | --- | --- | --- |
| kubernetes/community | Apache-2.0 | 795 without `elections/` | Governance, committees, SIG charters and processes, events, mentoring |
| python/peps | Public domain | 748 | Language proposals, a few governance ones |
| rust-lang/rfcs | Apache-2.0 | 654 | Language proposals |
| nodejs/TSC | None stated | 415 | Meeting notes. No licence, so not reusable |

## Decision

Option A with kubernetes/community, pinned at commit `0d3d743` (2026-11-21), 795 files and
11 MB of Markdown. It reads like a community's own records rather than code documentation,
which is Tessera's audience.

- **Tenant:** loaded into its own tenant, "Kubernetes community (demo)", separate from the dev
  workspace. The public demo login lands here.
- **Left out:** `elections/`, 181 files that are mostly candidate bios. They add personal
  details and nothing to search quality.
- **Permissions, added by path:** `committee-code-of-conduct/` only for
  `group:coc-committee`, `committee-steering/` only for `group:steering-committee`, everything
  else for `group:members`. On GitHub all of it is public. The restrictions are made up so the
  leak suite has something to protect at this scale.
- **Demo users:** a newcomer in `members`, a steering member, and a code-of-conduct committee
  member.
- **Golden set:** questions in a checked-in file, each labelled with the file paths that answer
  it and a short quote. Labels name documents, not chunks, because chunk ids change whenever
  chunking changes. Recall@10 counts distinct documents in the ranked results. Questions are
  phrased the way a newcomer would ask, not copied from the docs, and at least 1 in 5 is
  Hinglish. The eval runs as a user in every group, so it measures search, not permissions.

## Consequences

- The corpus is about 11 MB. Embedding it with BGE-M3 on this CPU at 1 to 2 chunks a second
  takes an estimated hour, so the first load may run on a free notebook GPU.
- Anyone can rerun the eval: the corpus is pinned and public, the questions are in the repo.
- Results on Kubernetes docs say less about chat-style text. Discord (week 8) and real user
  questions (week 7) cover that.
- The dev workspace stays for live connector and permission demos.
