# Environment variables

All backend settings are read from environment variables (or a local `.env` file in `backend/` or
the repository root). Secrets are never committed; `.env` is git-ignored. The authoritative list is
`backend/app/config.py`.

## Application

| Variable | Default | Description |
|----------|---------|-------------|
| `APP_NAME` | `GitInsight API` | OpenAPI title |
| `ENVIRONMENT` | `development` | `development`, `test` or `production` |
| `DEBUG` | `false` | Verbose debug logging |
| `LOG_LEVEL` | `INFO` | Python logging level |
| `LOG_JSON` | `false` | Emit JSON log lines (recommended in production) |
| `API_HOST` | `127.0.0.1` | Local bind host |
| `API_PORT` | `8010` | Local bind port |

## Database

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | SQLite in `backend/data/gitinsight.db` | Use Neon/PostgreSQL in production, e.g. `postgresql+psycopg2://...?...sslmode=require`. Plain `postgresql://`/`postgres://` URLs are normalised to the installed psycopg2 driver. |
| `AUTO_CREATE_TABLES` | `true` | Create tables on startup; set `false` in production and use Alembic |
| `DB_POOL_SIZE` | `5` | SQLAlchemy pool size (PostgreSQL) |
| `DB_POOL_RECYCLE_SECONDS` | `280` | Recycle connections before Neon's idle timeout |

## Authentication

| Variable | Default | Description |
|----------|---------|-------------|
| `JWT_SECRET_KEY` | none | Required in production. 48+ random characters |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Access token lifetime |
| `PASSWORD_MIN_LENGTH` | `10` | Minimum password length |

Generate a secret:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## HTTP / CORS

| Variable | Default | Description |
|----------|---------|-------------|
| `CORS_ORIGINS` | `http://localhost:8501,http://127.0.0.1:8501` | Comma-separated allowed browser origins |
| `ALLOWED_HOSTS` | `*` | Comma-separated `TrustedHost` values. In production use `.onrender.com,localhost,127.0.0.1`. `/health` and `/api/v1/system/health` are exempted from host checks so Render's internal health checker can reach them. |
| `MAX_REQUEST_BYTES` | `1048576` | Request body limit |
| `DOCS_ENABLED` | `true` | Serve `/docs` and `/redoc` |

## Rate limits (per process)

| Variable | Default |
|----------|---------|
| `RATE_LIMIT_AUTH_PER_MINUTE` | `20` |
| `RATE_LIMIT_SESSION_CREATE_PER_MINUTE` | `6` |
| `RATE_LIMIT_CHAT_PER_MINUTE` | `40` |
| `RATE_LIMIT_ANALYSIS_PER_MINUTE` | `10` |

The limiter is an in-process sliding window. It is correct for the supported single-instance
deployment; a multi-instance deployment needs a shared store such as Redis.

## Session lifecycle

| Variable | Default | Description |
|----------|---------|-------------|
| `SESSIONS_ROOT` | `<system temp>/gitinsight/sessions` | Root for temporary clones; never inside the repository |
| `SESSION_INACTIVITY_MINUTES` | `30` | Expire after this much inactivity |
| `SESSION_MAX_LIFETIME_MINUTES` | `120` | Hard maximum lifetime regardless of activity |
| `MAX_ACTIVE_SESSIONS_PER_USER` | `2` | Concurrent sessions per user |
| `CLEANUP_INTERVAL_SECONDS` | `60` | Background cleanup cadence |
| `CLEANUP_ON_STARTUP` | `true` | Purge stale sessions and orphans on boot |
| `CLEANUP_ON_SHUTDOWN` | `true` | Purge live workspaces on graceful shutdown |

## Repository limits

| Variable | Default | Description |
|----------|---------|-------------|
| `MAX_REPO_SIZE_MB` | `30` | Post-clone size preflight limit |
| `MAX_INDEXABLE_FILES` | `400` | Scan cap |
| `MAX_FILE_SIZE_KB` | `512` | Per-file cap |
| `MAX_TOTAL_INDEX_BYTES` | `6291456` | Total indexed bytes cap |
| `CLONE_TIMEOUT_SECONDS` | `150` | Hard clone timeout |
| `CLONE_DEPTH` | `20` | Shallow clone depth; enough history for commit impact and PR review |
| `INDEX_TIMEOUT_SECONDS` | `900` | Index job budget |
| `MAX_DIFF_BYTES` | `400000` | Cap for stored diff text |

## Jobs and parsing

| Variable | Default | Description |
|----------|---------|-------------|
| `JOB_WORKERS` | `2` | Background indexing worker threads |
| `PARSER_BACKEND` | `auto` | `auto`, `ast` or `tree_sitter` |

## Embeddings

| Variable | Default | Description |
|----------|---------|-------------|
| `EMBEDDING_BACKEND` | `auto` | `auto`, `sentence_transformers` or `hashing` |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Model name for the ST backend |
| `EMBEDDING_DIM` | `384` | Hashing backend dimension (must match model dim for ST) |
| `EMBEDDING_BATCH_SIZE` | `32` | Embedding batch size |
| `EMBEDDING_MAX_CHARS` | `1600` | Per-chunk embedding text cap |

`auto` uses sentence-transformers when installed, otherwise the deterministic hashing fallback. On a
512 MB host use `hashing` explicitly.

## Vector store

| Variable | Default | Description |
|----------|---------|-------------|
| `VECTOR_STORE` | `auto` | `auto`, `chroma` or `numpy` |

`chroma` uses an ephemeral client per session (no disk persistence). `auto` falls back to numpy when
ChromaDB is not installed. Use `numpy` on the free tier.

## Retrieval

| Variable | Default | Description |
|----------|---------|-------------|
| `DENSE_TOP_K` | `15` | Dense candidates |
| `SPARSE_TOP_K` | `15` | BM25 candidates |
| `FINAL_TOP_K` | `8` | Chunks in the final context |
| `RRF_K` | `60` | Reciprocal rank fusion constant |
| `RERANK_ENABLED` | `false` | Enable reranking (cross-encoder when available, lexical fallback otherwise) |
| `RERANK_MODEL` | `cross-encoder/ms-marco-MiniLM-L-6-v2` | Cross-encoder model |
| `MAX_CONTEXT_CHARS` | `14000` | Context budget |
| `MIN_RETRIEVAL_SCORE` | `0.0` | Optional minimum score |

## LLM

| Variable | Default | Description |
|----------|---------|-------------|
| `LLM_PROVIDER` | `auto` | `auto`, `groq`, `gemini` or `extractive` |
| `GROQ_API_KEY` | none | Groq API key (free tier) |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Groq model |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` | OpenAI-compatible endpoint |
| `GEMINI_API_KEY` | none | Gemini API key (free tier) |
| `GEMINI_MODEL` | `gemini-2.0-flash` | Gemini model |
| `GEMINI_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta` | Gemini REST endpoint |
| `LLM_TIMEOUT_SECONDS` | `45` | Per-request timeout |
| `LLM_MAX_RETRIES` | `2` | Retries on 429/5xx/timeouts |
| `LLM_MAX_OUTPUT_TOKENS` | `1400` | Output token cap |

`auto` selects Groq, then Gemini, then the deterministic extractive provider. With no key the app
is fully functional: answers are extractive summaries with verified citations, explicitly labelled
as non-LLM output.

## GitHub

| Variable | Default | Description |
|----------|---------|-------------|
| `GITHUB_API_URL` | `https://api.github.com` | GitHub REST base URL |
| `GITHUB_TOKEN` | none | Optional token; raises the API rate limit and enables PR review/comment posting |
| `GITHUB_API_TIMEOUT_SECONDS` | `12` | GitHub request timeout |
| `ALLOW_PR_COMMENT_POSTING` | `true` | Set `false` to disable writing comments even when a token exists |

## Static analysis

| Variable | Default | Description |
|----------|---------|-------------|
| `ANALYSIS_TOOL_TIMEOUT_SECONDS` | `90` | Timeout per Ruff/Bandit/Radon invocation |

## Frontend

| Variable | Default | Description |
|----------|---------|-------------|
| `GITINSIGHT_API_URL` | `http://127.0.0.1:8010` | Backend base URL used by the Streamlit app |

## Recommended production set

```dotenv
ENVIRONMENT=production
JWT_SECRET_KEY=<48+ random chars>
DATABASE_URL=postgresql+psycopg2://...?...sslmode=require
AUTO_CREATE_TABLES=false
CORS_ORIGINS=https://<app>.streamlit.app
ALLOWED_HOSTS=<service>.onrender.com
DOCS_ENABLED=false
EMBEDDING_BACKEND=hashing
VECTOR_STORE=numpy
RERANK_ENABLED=false
LLM_PROVIDER=auto
GROQ_API_KEY=<optional>
GITHUB_TOKEN=<optional>
ALLOW_PR_COMMENT_POSTING=false
```
