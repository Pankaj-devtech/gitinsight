# RAG evaluation

This document reports **measured** retrieval quality for the current implementation. Numbers come
from the reproducible offline benchmark in `backend/evaluation/`; the raw result document is
`docs/rag_eval_results.json`. No figures are estimated or invented.

## 1. What is measured

Retrieval quality at the **file level**: for each question with known ground-truth file(s), a mode is
correct at rank *k* if any of its top-*k* chunks comes from an expected file.

| Metric | Definition |
|--------|------------|
| `hit@k` | Fraction of queries with a relevant file in the top *k* |
| `MRR` | Mean reciprocal rank of the first relevant chunk |
| `miss` | Queries with no relevant file in the top 8 |
| Citation accuracy | Fraction of hybrid answers whose server-built citations include an expected file |

The same fixed query set (`backend/evaluation/queries.json`, 24 questions) is used for every mode.

## 2. Corpus and configuration

| Item | Value |
|------|-------|
| Corpus | This repository's own `backend/app` package (real code, not a toy fixture) |
| Files indexed | 66 Python files |
| Chunks | 514 AST-aware chunks |
| Query set | 24 questions covering auth, DB, RAG, git, analysis and lifecycle code |
| Embeddings | `hashing` backend, 384 dimensions (free-tier profile) |
| Vector store | `numpy` (in-memory cosine) |
| Candidate depth | dense `15`, sparse `15` |
| Fusion | RRF, `k=60` |
| Final context | `8` chunks, `14 000` characters |
| Reranking | disabled (`RERANK_ENABLED=false`) |
| Index build time | 735.6 ms (66 files → 514 chunks) |
| Mean retrieval latency | 8.84 ms per query (all four modes plus context assembly) |

Environment: Windows, Python 3.12, CPU only, no network, no LLM calls. Hashing embeddings are
deterministic, so these numbers are reproducible on the same corpus and query set.

## 3. Results

| Mode | hit@1 | hit@5 | hit@8 | MRR | Misses |
|------|------:|------:|------:|----:|-------:|
| Dense only (hashing vectors) | 0.500 | 0.792 | 0.875 | 0.730 | 3 |
| Sparse only (BM25) | **0.750** | 0.958 | **1.000** | **0.846** | **0** |
| Hybrid RRF (dense + sparse) | 0.625 | 0.875 | 0.958 | 0.760 | 1 |
| Hybrid + lexical fallback rerank | 0.708 | 0.875 | **1.000** | 0.797 | **0** |

Hybrid citation accuracy: **0.958** (23/24 answers cited an expected file in the assembled context).

## 4. Interpretation

- **Sparse retrieval is strong on this corpus.** Code questions contain distinctive identifiers
  (`BM25`, `JWT`, `Radon`, `reciprocal`, session lifecycle), which BM25 matches precisely. It reached
  full hit@8 with zero misses.
- **Hashing embeddings are a low-cost fallback, not a semantic model.** The dense mode missed the
  target file entirely for 3/24 queries (`core/security.py`, `db/models.py`,
  `services/llm/base.py`). Feature hashing preserves some lexical signal but cannot represent
  synonyms or intent.
- **Equal-weight RRF inherits dense noise.** Because dense and sparse receive equal weight, weak
  dense candidates can outrank correct sparse ones. Hybrid hit@1 (0.625) is therefore lower than
  sparse-only (0.750), although hybrid still surfaces the right file by rank 8 for 23/24 queries.
- **The lexical fallback reranker recovers most of the gap.** Re-scoring fused candidates by token
  overlap raised hit@1 from 0.625 to 0.708, MRR from 0.760 to 0.797 and removed the remaining miss.
  This fallback is only used when `RERANK_ENABLED=true`; the default profile keeps it off to avoid
  extra work per query.
- **Citation accuracy tracks context quality, not answer quality.** Server-built citations are
  derived from the chunks actually placed in the context, so the 0.958 figure is independent of the
  LLM and cannot be inflated by the model.

### Queries missed by hybrid

| Query | Expected | What hybrid returned first |
|-------|----------|-----------------------------|
| "What database tables store users, repository sessions and jobs?" | `db/models.py` | API route and session-service modules |

The query's wording ("tables") does not appear in the model module, and hashing dense vectors pull
towards route modules that mention "sessions". BM25 alone does not fail this query; equal-weight RRF
lets dense noise dominate.

## 5. Why hybrid is still the default

- With `sentence-transformers` installed the dense branch is a real semantic model
  (`all-MiniLM-L6-v2`, 384-d), and the dense limitations above disappear. The default
  `EMBEDDING_BACKEND=auto` selects it when available.
- BM25 alone cannot answer paraphrase or intent questions ("where do we stop users from opening too
  many sessions?") and has no notion of code similarity.
- RRF is deterministic, requires no training and degrades gracefully: if one branch returns nothing,
  the other still drives the result.

The honest summary for the free-tier profile is: **sparse is the strongest single retriever on this
corpus today; dense is the weakest; hybrid is more robust than dense alone and usually recovers by
rank 8.** This is recorded rather than hidden so that the upgrade path is explicit.

## 6. Improvement path (not yet implemented)

1. **Install the real embedding model** (`backend/requirements-ml.txt`) and rerun this benchmark.
   Expect a large dense/MRR improvement; this is the single highest-impact change.
2. **Weighted RRF** — give sparse a higher weight under the hashing profile, or normalise each
   branch's scores before fusion.
3. **Enable reranking** with the cross-encoder on a host with enough RAM; keep the lexical fallback
   for constrained hosts.
4. **Expand the query set** with paraphrase-style questions and multi-file answers, and add a second
   corpus (JavaScript) to avoid tuning to one codebase.
5. **Answer-level evaluation** (groundedness, citation precision) once a hosted LLM key is
   consistently available; it requires judging generated text and is intentionally out of scope for
   the offline, no-network benchmark.

## 7. Reproduction

```powershell
cd backend
$env:PYTHONPATH="."
$env:EMBEDDING_BACKEND="hashing"
$env:VECTOR_STORE="numpy"
$env:LLM_PROVIDER="extractive"
..\.venv\Scripts\python.exe evaluation\run_eval.py --output ..\docs\rag_eval_results.json
```

`backend/tests/test_evaluation.py` runs the same benchmark in CI and fails if baseline quality drops
(`sparse hit@5 >= 0.90`, `hybrid hit@8 >= 0.90`, `citation accuracy >= 0.90`).

## 8. Limitations

- 24 queries on one Python corpus is a directional signal, not a statistically strong benchmark.
- File-level matching is coarse: a correct answer may cite a different but related file.
- The benchmark measures retrieval only; it does not grade LLM prose quality or hallucination rate.
- Latency numbers are single-run wall-clock measurements on a development machine.
- The hashing profile is intentionally the lowest-quality configuration; do not read these numbers as
  the quality of the sentence-transformers profile.
