# Deployment

GitInsight v2 runs entirely on free tiers: Streamlit Community Cloud (frontend), Render
free web service (backend), Neon free PostgreSQL (metadata) and an optional free LLM API key
(Groq or Gemini). No paid service is required; the backend also runs without any LLM key using the
deterministic extractive provider.

> Session data is ephemeral by design. A Render free instance sleeps after idle time; on restart the
> backend invalidates all live sessions and purges their temporary workspaces. Users simply start a
> new session. This is expected behaviour, not data loss.

## 1. Components

| Component | Free service | Source |
|-----------|--------------|--------|
| Frontend | Streamlit Community Cloud | `frontend/` (`streamlit_app.py`, `requirements.txt`) |
| Backend | Render free web service | `backend/` (`app.main:app`, `requirements.txt`) |
| Database | Neon free PostgreSQL | migrations in `backend/alembic/` |
| LLM (optional) | Groq free tier or Gemini free tier | `GROQ_API_KEY` / `GEMINI_API_KEY` |
| CI | GitHub Actions | `.github/workflows/ci.yml` |

Backend memory profile: Render's free plan has 512 MB RAM. Use the **lite profile**:

```
EMBEDDING_BACKEND=hashing
VECTOR_STORE=numpy
RERANK_ENABLED=false
LLM_PROVIDER=groq   # or gemini, or extractive when no key
```

`sentence-transformers`, ChromaDB and cross-encoder reranking are optional extras
(`backend/requirements-ml.txt`) and need roughly 1.5-3 GB RAM. Run them locally or on a larger
Docker host, not on the Render free plan.

## 2. Create the Neon database

1. Create a free Neon project and database.
2. Copy the pooled connection string. It must include `sslmode=require`, for example:
   `postgresql+psycopg2://USER:PASSWORD@HOST/DBNAME?sslmode=require`
3. Set it as `DATABASE_URL` on the backend. Neon's plain `postgresql://` form is accepted too:
   the application normalises it to `postgresql+psycopg2://`, which is the driver installed by
   `backend/requirements.txt`.
4. The Blueprint start command runs `alembic upgrade head` on every boot, so migrations are applied
   automatically. To run them manually from your own machine instead:

```powershell
cd backend
$env:DATABASE_URL="postgresql+psycopg2://...:...@.../...?sslmode=require"
.\.venv\Scripts\python.exe -m alembic upgrade head
```

`AUTO_CREATE_TABLES=false` is recommended in production; Alembic is the supported schema path.
For local SQLite development `AUTO_CREATE_TABLES=true` is convenient.

## 3. Deploy the backend on Render

The repository contains `render.yaml` describing the service. Either use the Blueprint flow or
create a web service manually:

- **Root directory:** `backend`
- **Build command:** `pip install -r requirements.txt`
- **Start command:** `alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Health check path:** `/api/v1/system/health`

Required environment variables:

| Variable | Example | Notes |
|----------|---------|-------|
| `ENVIRONMENT` | `production` | Enables production validation and hides docs by default |
| `JWT_SECRET_KEY` | 48+ random chars | Generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DATABASE_URL` | `postgresql+psycopg2://...?...sslmode=require` | Neon pooled URL (plain `postgresql://` is normalised) |
| `AUTO_CREATE_TABLES` | `false` | Use Alembic |
| `CORS_ORIGINS` | `https://<app>.streamlit.app` | Frontend origin(s), comma separated |
| `ALLOWED_HOSTS` | `.onrender.com,localhost,127.0.0.1` | Trusted public hosts; local hosts allow local probes. Health endpoints are exempt from host validation so Render's internal checker can reach them. |
| `DOCS_ENABLED` | `false` | Optional; disables `/docs` |
| `SESSIONS_ROOT` | `/tmp/gitinsight/sessions` | Optional; default is the system temp directory |

Then set the lite profile above. If you configure `GROQ_API_KEY` or `GEMINI_API_KEY`, the chat page
switches from extractive mode to the hosted LLM automatically (`LLM_PROVIDER=auto`).

Notes:

- Free Render instances sleep after inactivity; the first request after sleep takes ~30-60 s.
- The in-memory index registry and rate limiter assume a **single backend instance**. Do not scale
  the free service horizontally.
- Set `ALLOW_PR_COMMENT_POSTING=false` unless you intentionally configured `GITHUB_TOKEN`, because
  posting a review comment writes to GitHub with that token.

## 4. Deploy the frontend on Streamlit Community Cloud

1. Push this repository to GitHub (public).
2. In Streamlit Community Cloud choose **New app** and select the repo.
3. **Main file path:** `frontend/streamlit_app.py`
4. Streamlit installs `frontend/requirements.txt` automatically.
5. Add secrets/environment in the app settings:

```toml
GITINSIGHT_API_URL = "https://<your-backend>.onrender.com"
```

`GITINSIGHT_API_URL` is a normal environment variable read by the frontend. The frontend holds only
the user's JWT in Streamlit session state; it never sees repository code on disk.

Add the Streamlit app URL to the backend `CORS_ORIGINS` list. Streamlit Community Cloud apps are
public; access control is enforced by the backend login.

## 5. Local development

```powershell
# Backend
cd backend
python -m venv ..\.venv
..\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
$env:JWT_SECRET_KEY="dev-secret"
$env:EMBEDDING_BACKEND="hashing"
$env:VECTOR_STORE="numpy"
$env:LLM_PROVIDER="extractive"
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8010

# Frontend (second terminal)
cd frontend
..\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:GITINSIGHT_API_URL="http://127.0.0.1:8010"
..\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

Open `http://localhost:8501`, register an account and index a small public repository.

## 6. Docker (optional, full ML profile)

```powershell
docker build -t gitinsight-backend -f backend/Dockerfile backend
docker run --rm -p 8010:8010 `
  -e ENVIRONMENT=production `
  -e JWT_SECRET_KEY="change-me" `
  -e DATABASE_URL="sqlite:////data/gitinsight.db" `
  -e EMBEDDING_BACKEND=sentence_transformers `
  -e VECTOR_STORE=chroma `
  gitinsight-backend
```

The container runs as a non-root user, stores temporary sessions under `/tmp/gitinsight`, and needs
roughly 2 GB RAM for the full ML profile.

## 7. Verification checklist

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

Then check `GET /api/v1/system/health`, register a user, index
`https://github.com/octocat/Hello-World`, ask a question and confirm the answer contains file/line
citations.

## 8. Known free-tier limitations

- Backend restarts invalidate all sessions (no warm state persists by design).
- Cold starts on Render free add latency to the first request.
- The in-process rate limiter is per instance, not distributed.
- Hashing embeddings trade semantic quality for zero download and low memory; see
  `docs/RAG_EVALUATION.md` for measured results and the upgrade path.
- GitHub's unauthenticated API limit is 60 requests/hour. Set `GITHUB_TOKEN` for PR review features
  at higher volume; keep `ALLOW_PR_COMMENT_POSTING=false` unless posting is intended.
