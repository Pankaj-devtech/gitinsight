# GitInsight v2

AI codebase intelligence for public GitHub repositories. Paste a repository URL, get a
temporary analysis session, then explore the code graph, ask grounded questions with file/line
citations, estimate commit impact, run a code-health report and review pull requests.

Built to run at **$0**: Streamlit Community Cloud + Render free + Neon free PostgreSQL, with an
optional free Groq/Gemini key. No paid API, host or database is required.

![status](https://img.shields.io/badge/backend%20tests-90%20passed-22c58b)
![status](https://img.shields.io/badge/frontend%20tests-12%20passed-22c58b)

## Highlights

- **Temporary by design.** Repository code, chunks, embeddings and indexes are never persisted.
  Each session is a UUID workspace under the system temp directory, deleted on expiry (30 min
  inactivity / 2 h max), manual termination, backend restart or shutdown.
- **Grounded answers.** Hybrid BM25 + dense retrieval, RRF fusion, optional reranking, and
  server-built citations. A deterministic extractive provider keeps the app fully usable with no
  LLM key; it is labelled as such and never presented as an LLM.
- **Code intelligence.** AST/tree-sitter parsing, symbol-aware chunks, a NetworkX dependency graph,
  entry points, hubs and cycles.
- **Analysis.** Commit impact with reverse dependency traversal and a transparent risk score; code
  health from Ruff/Bandit/Radon with honest tool availability; AI-assisted PR review with evidence
  verification.
- **Production-shaped backend.** FastAPI app factory, typed settings, SQLAlchemy 2 + Alembic,
  Argon2id + JWT auth, strict per-user isolation, rate limits, request limits, typed error envelopes,
  structured logging and a bounded job runner.
- **Polished Streamlit UI.** Six pages, persistent session state, status polling, Plotly graph,
  privacy disclosure, no React/TypeScript.

## Architecture at a glance

```
Streamlit UI  ──HTTPS/JSON──►  FastAPI backend  ──►  Neon PostgreSQL (metadata only)
                                    │
                                    ├── temporary checkout  <tmp>/gitinsight/sessions/<uuid>/repo
                                    ├── in-memory chunks + BM25 + vectors + graph
                                    ├── Groq / Gemini (optional)
                                    └── GitHub API (PR review)
```

See `docs/ARCHITECTURE.md` for module-level detail and `docs/SESSION_LIFECYCLE.md` for the state
machine.

## Quick start

Requirements: Python 3.12, Git on `PATH`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt -r backend\requirements-dev.txt

# Terminal 1 - backend
cd backend
$env:JWT_SECRET_KEY="dev-secret-change-me"
$env:EMBEDDING_BACKEND="hashing"
$env:VECTOR_STORE="numpy"
$env:LLM_PROVIDER="extractive"
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8010

# Terminal 2 - frontend
cd frontend
..\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:GITINSIGHT_API_URL="http://127.0.0.1:8010"
..\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

Open `http://localhost:8501`, create an account, and index a small public repository.

Optional free AI mode:

```powershell
$env:GROQ_API_KEY="gsk_..."      # or GEMINI_API_KEY
$env:LLM_PROVIDER="auto"
```

Without a key the app stays online in extractive mode.

## Quality gates

```powershell
# Backend
cd backend
$env:PYTHONPATH="."
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -m ruff check app tests evaluation
..\.venv\Scripts\python.exe -m bandit -c pyproject.toml -r app

# Frontend
cd ..\frontend
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -m ruff check .
```

Backend tests use SQLite and deterministic in-memory components; network, cloning and GitHub API
calls are mocked. Frontend tests drive the real Streamlit pages with `AppTest` against a fake API
client. CI runs the same commands plus the RAG baseline in `.github/workflows/ci.yml`.

## Measured retrieval quality

The offline benchmark in `backend/evaluation/` scores 24 known-answer questions over this
repository's own backend package (66 files, 514 chunks, hashing embeddings, numpy store, no network):

| Mode | hit@1 | hit@5 | hit@8 | MRR |
|------|------:|------:|------:|----:|
| Dense only | 0.500 | 0.792 | 0.875 | 0.730 |
| Sparse only (BM25) | 0.750 | 0.958 | 1.000 | 0.846 |
| Hybrid RRF | 0.625 | 0.875 | 0.958 | 0.760 |
| Hybrid + lexical rerank | 0.708 | 0.875 | 1.000 | 0.797 |

Hybrid citation accuracy: **0.958**. Full methodology, limitations and upgrade path:
`docs/RAG_EVALUATION.md`. Raw data: `docs/rag_eval_results.json`.

## Free-tier deployment

| Component | Service | Entry point |
|-----------|---------|-------------|
| Frontend | Streamlit Community Cloud | `frontend/streamlit_app.py` |
| Backend | Render free web service | `render.yaml`, `backend/Dockerfile` |
| Database | Neon PostgreSQL | `backend/alembic` |
| LLM | Groq or Gemini free tier | optional |
| CI | GitHub Actions | `.github/workflows/ci.yml` |

Step-by-step instructions, environment variables and the lite/full profiles:
`docs/DEPLOYMENT.md` and `docs/ENVIRONMENT_VARIABLES.md`.

## Project layout

```
backend/
  app/          FastAPI application (auth, sessions, RAG, analysis)
  alembic/      database migrations
  evaluation/   offline retrieval benchmark
  tests/        backend test suite
frontend/
  streamlit_app.py
  utils/        typed API client, state, theme
  views/        dashboard, chat, explorer, impact, health, PR review
  tests/        AppTest UI tests
docs/           audit, plan, architecture, deployment, security, lifecycle, API, RAG, progress
```

## Security and privacy

Repository code is never executed. Only public GitHub URLs are accepted; paths are contained and
symlinks rejected; tokens and keys are environment-only. Only account and session **metadata** is
stored in PostgreSQL. Details and the threat model: `docs/SECURITY.md`.

## Documentation

- `docs/PROJECT_AUDIT.md` - what the v1 codebase did well and what had to change
- `docs/IMPLEMENTATION_PLAN.md` - phased plan
- `docs/ARCHITECTURE.md` - system and module design
- `docs/DEPLOYMENT.md` - free-tier deployment
- `docs/ENVIRONMENT_VARIABLES.md` - complete configuration reference
- `docs/SECURITY.md` - threat model and controls
- `docs/SESSION_LIFECYCLE.md` - session states and cleanup guarantees
- `docs/API_DOCUMENTATION.md` - HTTP API
- `docs/RAG_EVALUATION.md` - measured retrieval quality
- `docs/BUILD_PROGRESS.md` - implementation status and known limitations

## Known limitations

Single-instance in-memory index and rate limiter; Render free cold starts invalidate sessions by
design; hashing embeddings are a low-memory fallback and underperform BM25 on the measured corpus;
cross-encoder reranking is optional and off by default; Python is the first-class parser. See
`docs/BUILD_PROGRESS.md` for the full list.

## License

No license file is included yet. Add one before distributing or accepting contributions.
