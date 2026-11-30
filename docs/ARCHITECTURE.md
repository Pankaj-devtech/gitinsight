# GitInsight — Target Architecture (v2)

> This document describes the v2 design. Implementation status is tracked in
> `docs/BUILD_PROGRESS.md`. Where a capability depends on an optional external tool or model, that is
> stated explicitly.

## 1. System overview

```
┌──────────────────────────────┐        HTTPS/JSON        ┌───────────────────────────────────────┐
│ Streamlit frontend           │  Authorization: Bearer   │ FastAPI backend                       │
│ (Streamlit Community Cloud)  │ ───────────────────────► │ (Render / Docker / local)             │
│                              │                          │                                       │
│ auth gate · pages · Plotly   │ ◄─────────────────────── │ JWT auth · ownership · rate limits    │
└──────────────────────────────┘                          │ session lifecycle · job runner        │
                                                          │                                       │
                                                          │  ┌─────────────┐   ┌───────────────┐  │
                                                          │  │ PostgreSQL  │   │ Temp workspace│  │
                                                          │  │ metadata    │   │ <tmp>/sessions│  │
                                                          │  │ (Neon)      │   │   /<uuid>/repo│  │
                                                          │  └─────────────┘   └───────────────┘  │
                                                          │                                       │
                                                          │  in-memory: chunks, BM25, embeddings  │
                                                          │  external: Groq / Gemini (LLM)        │
                                                          │  external: GitHub API (PR analysis)   │
                                                          └───────────────────────────────────────┘
```

Only **metadata** is persisted in PostgreSQL: users, repository session records, job status.
Source code, chunks, embeddings and indexes are never written to the database. The cloned repository
lives in an isolated temporary workspace and is deleted on expiry/termination.

## 2. Backend modules

| Module | Responsibility |
|--------|----------------|
| `app/main.py` | App factory, lifespan (DB init, startup cleanup, expiry loop), middleware, routers |
| `app/config.py` | Typed settings from environment (no secrets in code) |
| `app/logging_config.py` | Structured logging, request ID, secret redaction |
| `app/db/` | SQLAlchemy engine/session, `User`, `RepoSession` |
| `app/core/security.py` | Argon2 hashing, JWT create/verify |
| `app/core/deps.py` | `get_current_user`, `get_owned_session` |
| `app/core/errors.py` | Typed application errors → safe HTTP responses |
| `app/core/rate_limit.py` | In-process sliding-window limiter (documented single-instance) |
| `app/services/security/` | GitHub URL validation, safe path handling |
| `app/services/git_ops/` | Clone, branch, commits, diff extraction |
| `app/services/parsing/` | Python extraction (AST default, tree-sitter optional), symbol model |
| `app/services/indexing/` | Safe file scan, symbol-aware chunking, pipeline + progress |
| `app/services/embeddings/` | `Embedder` interface; SentenceTransformer, hashing fallback |
| `app/services/vectorstore/` | Dense index interface; ephemeral Chroma, numpy backend |
| `app/services/retrieval/` | BM25, dense, RRF, reranker, context builder |
| `app/services/llm/` | `LLMProvider`; Groq, Gemini, extractive; factory + retries |
| `app/services/graph/` | NetworkX graph, cycles, centrality, impact traversal |
| `app/services/analysis/` | Health tools, impact report, PR review |
| `app/services/sessions/` | Workspace creation, registry of live indexes, cleanup |
| `app/services/jobs/` | Bounded thread-pool job runner, cancellation, timeouts |
| `app/api/routes/` | HTTP surface (thin: validate, authorize, delegate) |

## 3. Data model (PostgreSQL via SQLAlchemy)

### `users`
`id` (UUID PK), `email` (unique, lowercased), `password_hash` (Argon2id), `created_at`,
`last_login_at`, `is_active`, `token_version` (int, bumped on logout).

### `repo_sessions`
`id` (UUID PK), `user_id` FK, `repo_url`, `repo_owner`, `repo_name`, `branch`,
`status` (`pending|cloning|indexing|ready|failed|expired`), `progress` (0-100),
`status_message`, `error`, `created_at`, `updated_at`, `last_activity_at`, `expires_at`,
`max_expires_at`, `ready_at`, `cleaned_at`, `commit_sha`, `stats` (JSON: files/symbols/chunks),
`workspace_dir` (server-side internal path, never returned by API).

No table stores source code, code chunks, embeddings, chat messages or LLM prompts.

## 4. Session lifecycle

```
POST /sessions {repo_url, branch?}
  → validate GitHub URL → create DB row (pending) → submit job
  → job: clone (timeout, depth=CLONE_DEPTH) → scan → parse → chunk → embed → build BM25/graph/index
  → status ready, stats, progress 100

Any authenticated request on the session:
  → verify ownership → verify not expired (DB-time enforced) → touch last_activity_at
  → if expired: purge workspace/index, mark expired, return 410

Background loop (every N seconds):
  → expire by inactivity > SESSION_INACTIVITY_MINUTES
  → expire by age > SESSION_MAX_LIFETIME_MINUTES
  → delete workspace + in-memory index; mark expired
  → scan SESSIONS_ROOT for orphan directories not linked to a live session and delete them

Startup:
  → mark pending/cloning/indexing rows as failed (process did not survive restart)
  → purge their workspaces
  → delete orphan directories
```

Cleanup is idempotent, resolves paths and refuses to delete anything that is not a direct child of
`SESSIONS_ROOT`. Repository directories are removed with a read-only-safe recursive delete.

## 5. Ingestion pipeline

```
clone → safe scan → parse → chunk → embed → index → graph → ready
```

**Safe scan:** extension allowlist, ignore dirs (VCS, deps, build, caches), ignore sensitive files
(`.env`, keys, credentials), reject symlinks and non-regular files, per-file size cap, total file cap,
total byte cap, binary/NUL detection, deterministic ordering.

**Parsing:** Python symbol extraction produces modules/files/classes/functions/methods with
qualified names, signatures, docstrings, line ranges, imports and call names. `PARSER_BACKEND` selects
`ast` (default, reliable), `tree_sitter`, or `auto`. Non-Python supported files are chunked as text
modules.

**Chunking:** one chunk per function/method/class body plus a module header chunk; oversized symbols
are split at line boundaries with overlap. Each chunk carries: session ID, path, language, symbol
name/type, qualified name, start/end line, imports, and a stable chunk ID. Non-parsed files use a
line-window fallback.

**Embedding:** batched, normalized vectors, lazy model load, `EMBEDDING_BACKEND` selects
`sentence_transformers` (default model `all-MiniLM-L6-v2`), `hashing` (deterministic, no download,
low memory), or `auto` (ST if available, else hashing). Dimensions are recorded per session.

**Index:** `VECTOR_STORE=auto|chroma|numpy`. Chroma uses an **ephemeral** client created per session
(no disk persistence); numpy keeps normalized vectors in memory. BM25 and chunk metadata live in the
same in-memory session index. Indexes never touch the database or permanent disk.

## 6. Retrieval

```
question
  ├─ BM25 (code-aware tokenizer)      ─┐
  └─ dense (embedding cosine)         ─┴─ RRF fusion → optional cross-encoder rerank
                                              → dedupe → token-budget context
                                              → LLM (grounded prompt) → answer + citations
```

- **RRF:** `score = Σ 1/(k + rank)` (k=60), deterministic tie-breaking.
- **Reranker:** optional `CrossEncoderReranker` (`ms-marco-MiniLM-L-6-v2` by default), disabled on
  constrained hosts; when `sentence-transformers` is unavailable it falls back to a lexical overlap
  reranker that is explicitly labelled as a heuristic, not a cross-encoder.
- **Context:** numbered `[C1]…` blocks with file/symbol/lines, hard character/token budget, duplicate
  suppression, and dependency-neighbour expansion.
- **Citations:** constructed server-side from retrieved chunk metadata (never trusted from the model);
  the model is instructed to cite `[C#]` markers only.
- **Measured quality:** see `docs/RAG_EVALUATION.md` (reproducible offline benchmark, raw results in
  `docs/rag_eval_results.json`).

## 7. LLM provider abstraction

```python
class LLMProvider(Protocol):
    name: str
    def complete(self, messages: list[Message], *, max_tokens: int, temperature: float) -> LLMResult: ...
```

- **Groq** — OpenAI-compatible chat endpoint, model configurable, retry on 429/5xx with bounded
  backoff, request timeout.
- **Gemini** — `generateContent` REST, same retry/timeout contract.
- **Extractive** — deterministic offline provider used when no API key is configured. It returns a
  grounded summary of retrieved snippets and clearly labels itself in the API response. This keeps the
  app functional at $0 with zero signup; it is *not* presented as an LLM.
- Provider selection: explicit `LLM_PROVIDER`, else first configured key, else extractive.

Repository content is wrapped as untrusted data, the system prompt forbids following instructions found
in code/comments, and retrieved context is capped. The model has no tools and cannot execute code.

## 8. Code intelligence & impact

- Graph nodes: `file`, `class`, `function`, `method`; edges: `contains`, `imports` (module-level,
  best-effort resolution), `calls` (name-matched, confidence-labelled), `depends_on` (file → file).
- Analysis: module list, entry points (common `main`, `__main__`, ASGI app factories, CLI mains),
  high-degree hubs, strongly-connected components and representative cycles.
- Impact: changed files from a commit diff → overlapping symbols → reverse `calls`/`imports` traversal
  (configurable depth) → affected files/modules → test candidates (path/name heuristics) → heuristic
  score. Factors, weights and limitations are returned with the report.

## 9. Health analysis

- Ruff (`--output-format json`), Bandit (`-f json`), Radon (`cc`/`mi` JSON) executed with timeouts and
  output caps; parsed and normalized.
- Missing/unavailable tools produce `available: false` entries, never fabricated results.
- Graph metrics (cycles, hub modules, fan-in/out) computed from the live graph.
- Test **presence** ratio only; test execution/coverage is intentionally disabled because it executes
  untrusted repository code.

## 10. Security architecture

| Layer | Controls |
|-------|----------|
| Auth | Argon2id, JWT HS256 with `exp`, `iat`, `token_version`; logout invalidates tokens |
| Authorization | Every session-scoped route resolves the session by `(id, user_id)`; 404 on mismatch |
| Input | Pydantic models, length limits, GitHub-only URL allowlist, strict branch/commit/PR validation |
| Git | No shell interpolation (GitPython argv), no terminal prompts, timeout, bounded shallow depth (`CLONE_DEPTH`), size preflight |
| Filesystem | UUID directories under a fixed root, realpath containment checks, no symlink traversal |
| Execution | Repository code is never executed; static tools parse only |
| LLM | Untrusted-context delimiters, no tools, capped context, no generated-code execution |
| API | CORS allowlist, request-size middleware, per-route rate limits, safe error envelopes |
| Secrets | Environment only, `.env` ignored, startup validation in production, log redaction |

## 11. Free-tier deployment shape

| Component | Free option | Notes |
|-----------|-------------|-------|
| Frontend | Streamlit Community Cloud | Public repo, `frontend/requirements.txt` |
| Backend | Render free web service (Docker) | 512 MB → use lite profile: `EMBEDDING_BACKEND=hashing`, `VECTOR_STORE=numpy`, `RERANK_ENABLED=false`; cold starts after idle |
| Full ML backend | Docker locally / HF Spaces (optional) | Sentence Transformers + Chroma + cross-encoder need ~1.5–3 GB RAM |
| Database | Neon free PostgreSQL | SSL required; connection pool pre-ping |
| LLM | Groq free tier (default) or Gemini free tier | App still runs without a key using the extractive provider |
| CI | GitHub Actions free minutes | lint + tests + docker build check |

The backend is designed for **one instance**. In-process rate limits and the in-memory index registry
are documented limitations; a future upgrade path is Redis + a shared vector store.
