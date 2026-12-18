# 0011: Keyword search matches any word, and only answers are reranked

**Status:** accepted, 2026-12-18

## Context

The first run of the golden set (120 questions, 795 documents, 8,131 chunks, decision 0010)
gave keyword search a recall@10 of 0.033. `websearch_to_tsquery` joins every word with AND, so a
full question only matched a chunk that held all of its words. Hybrid search (0.775) scored below
vector search alone (0.783), because the keyword list added nothing but noise.

The roadmap also asks whether a cross-encoder reranker is worth its cost, comparing BGE reranker
v2 m3 against the small multilingual mMiniLM.

## Options

1. Keep AND matching. Rejected: 4 questions of 120 found.
2. Postgres `english` config with stemming. Rejected: it would mangle Hinglish words.
3. OR the meaningful words, dropping English and Hinglish fillers. Chosen.

For reranking: none, the small model, or the large model, on every query or only on answers.

## Decision

Keyword search drops fillers ("how", "does", "kya", "kaise") and joins the remaining words with OR.
Measured on the golden set, as the eval user, on a laptop CPU:

| Setup | recall@10 | p50 | p95 |
| --- | --- | --- | --- |
| Keyword (AND, before) | 0.033 | 42 ms | 96 ms |
| Keyword (OR) | 0.637 | 130 ms | 358 ms |
| Vector, BGE-M3 | 0.783 | 177 ms | 256 ms |
| Hybrid | 0.792 | 342 ms | 987 ms |
| Hybrid + small reranker (top 20) | 0.833 | 2,832 ms | 4,956 ms |

The large reranker was not run on the full set. Scoring the same 20 chunks of 256 tokens took
6.6 s with the large model against 2.7 s with the small one on a 2-core CPU, so it would push an
answer's wait well past the small model's 2.8 s. The small reranker is used.

`/search` stays on plain hybrid, because people expect results at once. `/answer` reranks the top
20 before choosing sources: the LLM already takes seconds, and better sources give better answers.

## Consequences

- OR matching ranks many more chunks, so hybrid p95 rose from 656 ms to 987 ms.
- Postgres ranking has no idea which words are rare, so very common words ("sig",
  "kubernetes") still crowd out the useful ones. The reranker covers part of this.
- Hinglish questions score lower than English ones (11 of 24 missed by vector search). Worth
  a separate look before the embedding benchmark.
- The leak suite gained two cases that mix a public word with a private one, since OR matching
  widens what a query can touch.
