# GitInsight v2 — Implementation Plan

This plan is derived from `docs/PROJECT_AUDIT.md`. Work proceeds phase by phase; status is tracked in
`docs/BUILD_PROGRESS.md`. Nothing is marked complete until it is implemented and tested.

## Guiding constraints

- ₹0 / $0: no paid services, no paid APIs, no local LLM serving.
- Streamlit + Python only for the UI.
- Repository source code is **never** persisted beyond a temporary session.
- Every feature must be testable without API keys or network access (mocks/fallbacks for externals).
- Prefer small, single-responsibility modules; no giant files.
- Heuristic scores are labelled as heuristics; unavailable tools are reported as unavailable.

## Target layout

```
backend/
  app/
    main.py                 FastAPI app factory + lifespan
    config.py               pydantic-settings configuration
    logging_config.py       structured logging + request IDs
    db/                     engine, session, declarative models
    core/                   security, deps, errors, rate limiting
    api/routes/             auth, sessions, chat, explorer, analysis, system
    models/                 Pydantic request/response models
    services/
      security/             URL validation, safe filesystem
      git_ops/              clone/branch/commit/diff + GitHub API
      parsing/              Python AST + tree-sitter extractors, language registry
      indexing/             file scanning, symbol-aware chunking, pipeline
      embeddings/           provider interface, sentence-transformers, hashing
      vectorstore/          provider interface, ephemeral Chroma, numpy fallback
      retrieval/            BM25, dense, RRF fusion, reranker, context assembly
      llm/                  provider interface, Groq, Gemini, extractive
      graph/                code graph construction and queries
      analysis/             health, impact, PR review
      sessions/             workspace lifecycle, registry, cleanup
      jobs/                 bounded background runner
  alembic/                  migrations
  evaluation/               offline retrieval benchmark + query set
  tests/                    unit + integration + API tests
frontend/
  streamlit_app.py          app shell, auth gate, navigation
  utils/                    typed API client, state, theme/components
  views/                    dashboard, explorer, chat, impact, health, PR review
  tests/                    AppTest UI tests
docs/
.github/workflows/
render.yaml
```


## Phases

### Phase 0 — Audit and plan (done)
- Enumerate files, trace flows, record security/correctness findings.
- Output: `PROJECT_AUDIT.md`, this plan, target `ARCHITECTURE.md`.

### Phase 1 — Architecture refactor
- Split backend into config/db/core/api/schemas/services.
- Add typed settings, structured logging, error hierarchy, app factory, CORS.
- Keep/port existing file filtering, error mapping and prompt intent.
- Add `.env.example`, `.gitignore` hardening.

### Phase 2 — JWT authentication
- SQLAlchemy `User` model; Argon2 hashing; JWT access tokens with expiry and `token_version`.
- `/auth/register`, `/auth/login`, `/auth/me`, `/auth/logout`.
- Auth dependency on all session/data routes; per-user ownership checks.
- Rate-limit auth endpoints (in-process).
- Alembic initial migration.
- Tests: registration, duplicate email, login, bad password, expired/malformed token, logout invalidation, isolation.

### Phase 3 — Temporary repository sessions
- GitHub-only URL validation (https, exact host, owner/repo syntax, no credentials).
- Per-session workspace `<tmp>/gitinsight/sessions/<uuid>/repo`; UUID session IDs generated server-side.
- Clone with timeout, shallow depth (`CLONE_DEPTH`, default 20), branch, no terminal prompts;
  preflight size check via GitHub API; post-clone size/file caps; symlink-safe scanning.
- DB-backed session records with status/progress/timestamps/expiry.
- Inactivity timeout (30 min default) + absolute lifetime (2 h default), enforced in backend.
- Manual termination, startup orphan cleanup, periodic expiry task, idempotent safe deletion.
- In-memory retrieval indexes cleared on expiry; no source persisted in DB.
- Tests: URL validation, cleanup safety/idempotency, expiry logic, restart cleanup, ownership.

### Phase 4 — Codebase intelligence
- Python extractor (stdlib AST primary; tree-sitter backend) for files, modules, classes, methods,
  functions, imports, signatures, docstrings, line ranges, calls.
- Symbol-aware chunking with metadata; text fallback for non-Python supported files.
- NetworkX graph: file/module/class/function nodes; `contains`, `imports`, `calls`, `depends_on` edges.
- Module overview, entry points, hot modules (degree/centrality), cycles (SCC + simple cycle detection).
- Explorer API + Plotly graph in Streamlit.
- Tests: extraction, graph, cycles, traversal.

### Phase 5 — Hybrid retrieval
- BM25 (custom implementation, code-aware tokenizer).
- Dense retrieval via embedding provider (sentence-transformers; hashing fallback).
- Reciprocal Rank Fusion; optional cross-encoder reranker; dedupe; token-budget context assembly.
- Citations from chunk metadata only (file, symbol, lines).
- Tests: chunking, BM25 ranking, RRF determinism, dedupe, budget, citations.

### Phase 6 — Codebase Q&A
- Provider abstraction: Groq, Gemini, extractive fallback. Timeouts, retries, 429 handling.
- Grounded prompt with numbered context, injection warnings, citation requirement, refusal rule.
- Response includes answer, citations, provider, `grounded` flag, retrieval mode.
- Chat history lives in Streamlit session state only.
- Tests: provider selection, retry, failure mapping, no-context refusal, citation integrity.

### Phase 7 — Change impact analyzer
- Commit listing, diff extraction, changed files/line ranges, changed symbols.
- Reverse dependency traversal (direct/indirect), path reporting, test detection.
- Transparent heuristic score with published factor weights + limitations.
- Tests: changed symbol mapping, traversal, test matching, report/score bounds.

### Phase 8 — Code health
- Run Ruff, Bandit, Radon as subprocesses with timeouts; parse JSON; never execute repo code.
- Graph metrics: cycles, centrality, fan-in/out.
- Test *presence* indicator (not coverage) — explicitly documented; coverage execution is disabled
  for security because it runs untrusted code.
- Health API + dashboard; missing tools reported as `available: false`.
- Tests: parsers with mocked tool output, aggregation, no-execution guarantee.

### Phase 9 — AI PR reviewer
- GitHub API: PR metadata, files, patches (public repos; optional token for quota).
- Map changed hunks → symbols via existing index; retrieve related context.
- Static checks on added lines (Bandit-style patterns in-process, dependency review).
- LLM structured JSON findings with severity/confidence/evidence/suggestion; dedupe and validate
  file/line against diff.
- Optional comment posting requires `confirm=true` + server `GITHUB_TOKEN`.
- Tests: patch parsing, line validation, dedupe, confirmation required, mocked LLM/API.

### Phase 10 — Streamlit frontend
- Auth gate, navigation (Dashboard, Analysis, Explorer, Chat, Impact, Health, PR Review, Sessions).
- Professional dark theme, metric cards, Plotly dependency graph, tables, empty/error/loading states.
- API client with JWT, 401 handling, timeouts, friendly errors.
- No direct backend logic in the UI.

### Phase 11 — Job processing
- Bounded thread pool (default 2 workers), DB-backed status/progress, timeouts, retry policy,
  cancellation events, cleanup on failure.
- Single-instance assumption documented; restart marks in-flight jobs failed and purges workspaces.

### Phase 12 — Security hardening
- Auth/authorization, rate limits, CORS allowlist, request-size cap, secure errors.
- URL/SSRF guards, size/profile limits, binary/secret filtering, symlink escapes, no code execution.
- Prompt-injection mitigation, context caps, no LLM tools, no generated-code execution.
- Secret handling and redaction in logs.
- `docs/SECURITY.md` with threat model.

### Phase 13 — Tests
- Unit: auth, URL validation, scanning, parse, graph, retrieval, context, impact, health parsers,
  PR diff mapping, cleanup, config.
- Integration: API flows with SQLite test DB + mocked clone/LLM.
- Cross-user isolation tests.
- Target: meaningful coverage of core logic, not vanity numbers.

### Phase 14 — RAG evaluation
- Reproducible offline benchmark over this repository's real `backend/app` corpus with 24
  ground-truth questions (`backend/evaluation/queries.json`).
- Compare dense (hashing), BM25, hybrid RRF and hybrid+lexical rerank; report hit@1/5/8, MRR,
  misses, citation accuracy, index time and retrieval latency.
- Run with no network and no LLM; save the raw JSON under `docs/rag_eval_results.json` and document
  methodology plus limitations. A larger multi-corpus set remains future work.

### Phase 15 — Performance
- Size/file/time limits, batched embeddings, lazy model loading, per-session index registry with caps,
  context token budget, LLM timeouts, cleanup of expired indexes.
- Document memory profiles for free hosts.

### Phase 16 — Deployment
- Backend Dockerfile (multi-stage, non-root), `.dockerignore`, `render.yaml`.
- Streamlit Community Cloud instructions; Neon Postgres instructions.
- `docs/DEPLOYMENT.md`, `docs/ENVIRONMENT_VARIABLES.md`.
- Make clear what the user must create (accounts/keys) and what has been verified.

### Phase 17 — CI/CD
- GitHub Actions: backend lint (ruff), Bandit, pytest (including the RAG baseline), frontend lint and
  AppTest suite, plus a backend Docker image build check.
- No secrets required.

### Phase 18 — Documentation
- README rewrite, architecture, security, session lifecycle, RAG evaluation, API docs,
  deployment, env vars, build progress.

### Phase 19 — GitHub
- Create `gitinsight-v2` branch, commit in milestones, push without force and without touching
  `master` history.

## Explicit non-goals

- Sound whole-program call-graph analysis (we label resolution confidence).
- Running untrusted repository test suites or scripts on the server.
- Private repository support with long-lived credentials.
- Multi-instance horizontal scaling (documented single-instance design).
- Paid vector DBs / managed queues.
