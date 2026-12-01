# Build progress

Status of the v2 implementation against `docs/IMPLEMENTATION_PLAN.md`. Updated after the final
verification run. Nothing is marked done unless it is implemented **and** exercised by tests, the
offline benchmark or a live smoke run.

## Verification snapshot

| Check | Result |
|-------|--------|
| Backend tests (`pytest`) | **97 passed** |
| Backend lint (`ruff check app tests evaluation`) | clean |
| Backend security (`bandit -c pyproject.toml -r app`) | clean (documented skips) |
| Frontend tests (`pytest`, AppTest with mocked API) | **12 passed** |
| Frontend lint (`ruff check .`) | clean |
| Alembic `upgrade head` on SQLite + offline Postgres SQL generation | verified |
| FastAPI startup with slow/failing restart cleanup | lifespan yields immediately; port can bind |
| Live backend smoke (SQLite, hashing, numpy, extractive) | register/login, session create, overview, files, symbols, graph, commits, chat, impact, health, PR review all returned real data |
| Live UI smoke (authenticated AppTest against the running backend) | all six pages render; chat, impact, health and PR review interactions produce results |

Live smoke used `https://github.com/Pankaj-devtech/gitinsight` (25 files, 58 chunks, 40 symbols,
graph 57 nodes/92 edges) and `psf/requests` for a real public PR review.

## Phases

| Phase | Status | Notes |
|-------|--------|-------|
| 0 - Audit and plan | done | `docs/PROJECT_AUDIT.md`, `docs/IMPLEMENTATION_PLAN.md` |
| 1 - Architecture refactor | done | App factory, typed settings, routers, error envelopes, structured logging |
| 2 - JWT authentication | done | Argon2id, HS256 JWT with `ver`, logout invalidation, rate limits |
| 3 - Temporary sessions | done | UUID workspaces, inactivity/max lifetime, manual termination, startup/shutdown cleanup, orphan sweep |
| 4 - Codebase intelligence | done | Python AST + tree-sitter, symbol-aware chunking, NetworkX graph, impact analysis |
| 5 - Hybrid retrieval | done | BM25, dense vectors, RRF, optional reranker with lexical fallback, citations |
| 6 - Codebase Q&A | done | Grounded prompt, Groq/Gemini/extractive providers, safe degradation |
| 7 - Change impact analyzer | done | Changed symbols, reverse dependents, affected files, test candidates, transparent risk factors |
| 8 - Code health | done | Ruff/Bandit/Radon with timeouts, honest tool availability, duplicates, risk indicators |
| 9 - AI PR reviewer | done | GitHub PR fetch, static + grounded review, evidence verification, optional comment posting |
| 10 - Streamlit frontend | done | Six pages, API client, polling UX, privacy disclosure, Plotly graph |
| 11 - Job processing | done | Bounded thread pool, cancellation, per-session failure purge |
| 12 - Security hardening | done | URL allowlist, path containment, no code execution, request limits, CORS/TrustedHost |
| 13 - Tests | done | 97 backend tests with SQLite + mocks, 12 frontend AppTest tests, no network in CI |
| 14 - RAG evaluation | done | Reproducible offline benchmark, measured results in `docs/RAG_EVALUATION.md` |
| 15 - Performance | done (free-tier scope) | Bounded candidate counts, in-memory indexes, measurable latencies documented; no claim of large-scale throughput |
| 16 - Deployment | done (config) | `render.yaml`, Dockerfile, Streamlit Cloud instructions, env reference |
| 17 - CI/CD | done | GitHub Actions runs backend/frontend tests, lint, Bandit and the RAG baseline |
| 18 - Documentation | done | README plus audit, plan, architecture, deployment, env, security, lifecycle, API, RAG, progress |
| 19 - GitHub | done | `gitinsight-v2` branch pushed without force; `master` left untouched at `origin/master` |

## Implemented surface

### Backend

```
backend/
  app/
    api/routes/     auth, sessions, chat, explorer, analysis, system
    core/           security, deps, errors, rate_limit
    db/             models, session, base
    models/         Pydantic schemas
    services/
      analysis/     impact, health, pr_review, diff
      embeddings/   sentence-transformers, hashing, auto
      git_ops/      clone, commits, diff, GitHub API
      graph/        NetworkX builder and summaries
      indexing/     scanner, chunker, pipeline
      jobs/         bounded threaded runner
      llm/          Groq, Gemini, extractive, grounded QA
      parsing/      AST and tree-sitter extraction
      retrieval/    BM25, RRF, reranker, context/citations
      security/     URL validation, safe paths
      sessions/     manager, registry, access, serializers
      vectorstore/  numpy, ephemeral Chroma
    config.py, main.py, logging_config.py
  alembic/          migration 0001_initial
  evaluation/       offline RAG benchmark + query set
  tests/            API, security, retrieval, analysis, lifecycle, evaluation
```

### Frontend

```
frontend/
  streamlit_app.py  app shell, sidebar, auth gate, navigation
  utils/            api_client, state, ui/theme
  views/            auth, dashboard, chat, explorer, impact, health, pr_review
  tests/            AppTest page and interaction tests with a fake API client
```

## Known limitations (documented, not hidden)

- The in-memory index registry and rate limiter assume a single backend instance.
- Render free restarts invalidate sessions by design; cold starts add latency.
- Hashing embeddings are a low-memory fallback. The measured benchmark shows sparse retrieval
  outperforming the hashing dense branch; see `docs/RAG_EVALUATION.md`.
- Cross-encoder reranking is optional and not enabled on the free profile; the lexical fallback is
  available via `RERANK_ENABLED=true`.
- Python is the first-class parser. Other supported languages use line-window chunking and weaker
  graph edges.
- PR review and comment posting depend on the GitHub API and an optional token.
- No distributed task queue, no multi-tenant vector database, no executed test coverage (repository
  code is never run).

## Next improvements

1. Run the benchmark with `sentence-transformers` installed and publish the comparison.
2. Add weighted RRF or score normalisation to reduce dense noise under the hashing profile.
3. Expand the evaluation set (paraphrases, multi-file answers, a JavaScript corpus).
4. Add Redis-backed rate limiting and a shared index service for multi-instance deployment.
