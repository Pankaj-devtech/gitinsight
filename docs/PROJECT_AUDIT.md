# GitInsight — Project Audit (pre-upgrade baseline)

**Audit date:** 2026-11-30
**Repository:** `Pankaj-devtech/gitinsight` (branch `master`, commit `81e890e`)
**Audited by:** inspecting every tracked file in the repository (31 files, listed below).

This document describes the project **as it actually was** before the v2 upgrade. It does not describe
the target state. Anything not inspected is not claimed here.

---

## 1. Original file inventory

```
.gitignore
README.md
docs/ARCHITECTURE.md
backend/requirements.txt
backend/app/main.py
backend/app/__init__.py
backend/app/api/__init__.py
backend/app/api/routes/__init__.py
backend/app/api/routes/ingest.py
backend/app/api/routes/query.py
backend/app/core/__init__.py
backend/app/core/job_store.py
backend/app/models/__init__.py
backend/app/models/schemas.py
backend/app/services/__init__.py
backend/app/services/chunking_service.py
backend/app/services/embedding_service.py
backend/app/services/rag_service.py
backend/app/services/repo_service.py
backend/app/services/vectorstore_service.py
backend/app/utils/__init__.py
backend/app/utils/file_filters.py
backend/data/chroma_db/.gitkeep
backend/data/repos/.gitkeep
backend/tests/__init__.py          (empty — no tests existed)
frontend/.streamlit/config.toml
frontend/components/.gitkeep
frontend/requirements.txt
frontend/streamlit_app.py
frontend/utils/api_client.py
frontend/utils/.gitkeep
```

There were no Dockerfiles, no CI workflows, no `.env.example`, no database, no migrations,
no authentication, and no test files.

---

## 2. Original architecture

Two independently run processes:

- **FastAPI backend** (`backend/app`) exposing ingestion, status, query and delete endpoints.
- **Streamlit frontend** (`frontend/streamlit_app.py`, 214 lines) as a thin HTTP client.

No persistence layer, no users, no sessions, no ownership. Global module state only.

### 2.1 Repository ingestion (actual flow)

1. `POST /repos/ingest` receives `{"repo_url": str}` (`IngestRequest`, unvalidated free-form string).
2. `repo_id_for(url)` = first 12 hex chars of `sha256(url)`. The ID is derived only from the URL.
3. Clone target `backend/data/repos/<repo_id>` — **inside the repository working tree**, permanent.
4. `Repo.clone_from(url, dest, depth=1)` — no timeout, no branch, no size pre-check, arbitrary
   Git transport accepted (`file://`, `ssh://`, local paths, non-GitHub hosts).
5. `iter_source_files` walks the clone with `rglob("*")`, filters by extension allowlist, a small
   directory ignore list, and a 1 MiB per-file cap.
6. `chunk_file` reads each file and splits it with LangChain
   `RecursiveCharacterTextSplitter` (800 chars, 100 overlap), language-aware by extension.
7. `embed_texts` runs `sentence-transformers` `all-MiniLM-L6-v2` on **all chunks in one batch**.
8. `upsert_chunks` writes to a **single persistent ChromaDB collection** at
   `backend/data/chroma_db`, with metadata `repo_id`, `file_path`, `chunk_index`.
9. Status stored in an in-memory dict (`job_store`), set from a FastAPI `BackgroundTasks` job.

File cap: `MAX_FILES = 400`, applied **after** enumerating/cloning the entire repository.

### 2.2 Query flow

1. `POST /query` with `{repo_id, question}`.
2. Status checked in the in-memory store; must be `ready`.
3. Question embedded with the same model, Chroma queried with `where={"repo_id": ...}`, `top_k=5`.
4. Prompt built with LangChain `ChatPromptTemplate` (system: answer only from context).
5. Generation via **locally running Ollama** (`llama3.2:1b`), no timeout/retry/rate-limit handling.
6. Sources = deduplicated `file_path` strings. No symbols, no line numbers, no ranking scores.

### 2.3 Frontend (actual)

A single centered Streamlit page. Session state holds one `repo_id`, status, and a chat message list.
It polls status only when the user presses a button. No authentication, no navigation, no pages,
no graph/health/impact/PR features. `BASE_URL` is hardcoded to `http://127.0.0.1:8010`.
`requests` calls use long fixed timeouts (180 s for a question).

### 2.4 Dependencies (actual)

Backend: FastAPI, uvicorn, GitPython, `langchain-text-splitters`, `sentence-transformers`,
`chromadb`, `langchain-ollama`.
Frontend: Streamlit, requests.

No database driver, no JWT/Argon2 library, no test framework, no linting/analysis tools,
no plotting library, no tree-sitter, no NetworkX.

---

## 3. Findings by category

### 3.1 Security (critical)

| # | Finding | Impact |
|---|---------|--------|
| S1 | No authentication or authorization anywhere | Anyone who can reach the API can ingest, query and delete any repository ID |
| S2 | `repo_id` is deterministic from the URL | Any user can guess/derive another user's repo ID and read/delete it |
| S3 | Arbitrary Git URL accepted (no scheme/host allowlist) | SSRF / local path disclosure (`file:///C:/...`), access to internal Git hosts, credential prompts |
| S4 | Repository clones and vector indexes persist indefinitely under the repo checkout | Violates privacy requirements; source code stored permanently; `backend/data/*` only gitignored, still on disk |
| S5 | No CORS configuration, no rate limiting, no request-size limits | Abuse and cross-origin use |
| S6 | No input validation beyond Pydantic `str` | Malicious/oversized/malformed input |
| S7 | Error messages can surface clone stderr semantics | Minor information leakage |
| S8 | No ownership checks on delete/status/query | Cross-user data access and destruction |
| S9 | Symlinks are followed during traversal | A crafted repo can make indexing read files outside the clone |
| S10 | Repo code is not executed today, but there is no documented guarantee/allowlist of analysis tools | Future regression risk |

No secrets were found in tracked files. `.env` was already gitignored.

### 3.2 Correctness / reliability

- `job_store` is a process-local dict: lost on restart, not shared across workers, no progress,
  no error taxonomy, no cancellation, no timeouts.
- Background task runs in the FastAPI threadpool with no job cap; concurrent heavy ingestions can
  exhaust CPU/RAM.
- Embedding runs one huge batch; no batching, no normalization, no model preload, no timeout.
- Model is downloaded lazily at first request (slow cold start, can fail at runtime).
- Chunking is character-based, so symbols and line numbers are lost; retrieval cannot cite code
  precisely.
- Dense-only retrieval; no sparse/lexical path for symbol names, imports or config keys.
- Chroma client/collection initialization is unsynchronized global state.
- Delete uses `shutil.rmtree(..., onexc=...)` (Python 3.12-only API) and Windows-specific chmod logic.
- `docs/ARCHITECTURE.md` lists `GET /repos` which does not exist.
- README claims a local LLM and says implementation is "in progress", contradicting the working
  ingest/query flow.

### 3.3 Privacy

- Repositories are cloned into the project tree and never deleted unless a user explicitly calls
  `DELETE /repos/{id}`.
- Embeddings and source chunks persist in ChromaDB indefinitely.
- Chat history is Streamlit session-state only (good), but nothing else is ephemeral.
- No inactivity expiry, no maximum lifetime, no restart cleanup, no orphan cleanup.

### 3.4 Performance / resource use

- No repository size cap (only a file count cap applied after cloning).
- No clone timeout, no indexing timeout, no embedding batch limit.
- No LLM timeout/retry, no provider abstraction, no fallback.
- Sentence Transformers + Chroma are heavy for 512 MB free PaaS instances; there was no lightweight
  deployment profile.

### 3.5 Testing / CI / deployment

- **Zero tests** (`backend/tests/__init__.py` only).
- No linting, formatting, type checking, or CI.
- No Docker, Compose, Render/Streamlit Cloud config, no migrations.
- No `.env.example`; configuration is hardcoded.
- No structured logging, request logging, metrics, or health readiness check.

---

## 4. What can be preserved

| Component | Decision |
|-----------|----------|
| FastAPI + Streamlit split | **Keep**; the frontend stays a thin API client |
| GitPython `depth=1` clone | **Keep** idea; add allowlisted URL, branch, timeouts and size limits |
| Extension allowlist / ignore dirs / file size cap | **Keep and harden** into a shared safe file scanner |
| Language-aware chunking idea | **Replace** with AST/tree-sitter symbol-aware chunking; keep a text fallback |
| `all-MiniLM-L6-v2` embedding choice | **Keep** as default dense model, behind a provider abstraction and lazy/batched loader |
| ChromaDB with `repo_id` metadata filtering | **Replace persistence model**: ephemeral per-session collections (or in-memory fallback), never on permanent storage |
| Prompt "answer only from context" | **Keep and strengthen** with citations, context budget and grounding checks |
| Friendly clone error mapping | **Keep and extend** in a typed error layer |
| Streamlit theme (`frontend/.streamlit/config.toml`) | **Keep**; expand into a professional dark UI |
| Repo status polling UX | **Keep**; move to persistent session status with progress |

## 5. What must be replaced

- Global, permanent repository storage → isolated, expiring temporary workspaces.
- URL-hash repo IDs → user-owned session IDs (UUID) with ownership checks.
- In-memory job dict → database-backed job/session state plus a single-process worker pool.
- Ollama-only generation → configurable Groq/Gemini/extractive providers with timeouts/retries.
- Dense-only retrieval → hybrid dense + BM25 with RRF and optional cross-encoder reranking.
- Char chunking → symbol-aware chunks with file/symbol/line metadata.
- No auth → JWT + Argon2 + per-user isolation.
- Ad-hoc single-page UI → multi-page Streamlit application.
- No tests/CI/deployment → full test suite, GitHub Actions, Docker, deployment docs.

## 6. Baseline limitations to disclose in v2

- The baseline had no way to evaluate retrieval quality; v2 adds a reproducible benchmark.
- Local model inference on free 512 MB hosts is not realistic; v2 supports a low-memory
  deterministic embedding profile and documents the trade-off honestly.
- Static analysis coverage depends on optional external tools; unavailable tools are reported as
  unavailable, never as zero findings.
- Call-graph edges are best-effort name resolution, not a sound program analysis.
