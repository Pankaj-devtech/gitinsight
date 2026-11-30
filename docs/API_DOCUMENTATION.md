# API documentation

Base URL: `http://127.0.0.1:8010` locally, or the Render service URL. All endpoints are versioned
under `/api/v1`. Interactive schema: `/docs` (disable with `DOCS_ENABLED=false` in production).

Authentication: `Authorization: Bearer <access_token>` on every endpoint except register, login,
system health and capabilities.

## 1. Errors

Every failure uses one envelope:

```json
{
  "error": {
    "code": "session_expired",
    "message": "This repository session has expired. Start a new analysis.",
    "details": []
  }
}
```

| Status | Typical codes |
|-------:|---------------|
| 400 | `repository_error`, `clone_failed`, `clone_timeout`, `commit_not_found` |
| 401 | `unauthorized`, `invalid_token`, `account_unavailable` |
| 404 | `not_found`, `pr_not_found` |
| 409 | `conflict`, `session_not_ready`, `session_failed`, `session_limit`, `posting_disabled` |
| 410 | `session_expired` |
| 413 | `payload_too_large` |
| 422 | `validation_error` |
| 429 | `rate_limited` |
| 502 | `upstream_error` (LLM/GitHub failure with a safe message) |

## 2. Authentication

### `POST /api/v1/auth/register`

```json
{ "email": "you@example.com", "password": "at-least-10-chars" }
```

Returns `201` with `{ "access_token", "token_type": "bearer", "expires_in", "user": {...} }`.
Email must be unique; passwords are hashed with Argon2id. Rate limited.

### `POST /api/v1/auth/login`

Same body. Returns the same token payload. Rate limited; generic error on bad credentials.

### `GET /api/v1/auth/me`

Returns the current user: `{ "id", "email", "created_at", "last_login_at", "is_active" }`.

### `POST /api/v1/auth/logout`

Increments the user's `token_version`, invalidating all issued tokens. Returns a message.

## 3. System

### `GET /api/v1/system/health`

Public. Liveness plus database check: `{ "status": "ok", "database": "ok", "version": "..." }`.

### `GET /api/v1/system/capabilities`

Public. Describes the running deployment without revealing secrets:

```json
{
  "llm": { "active": "extractive", "ai_enabled": false },
  "retrieval": { "embedding_backend": "hashing", "vector_store": "numpy", "rerank": false },
  "github": { "pr_review": true, "pr_comment_posting": false },
  "limits": {
    "max_active_sessions_per_user": 2,
    "session_inactivity_minutes": 30,
    "session_max_lifetime_minutes": 120
  },
  "privacy": { "note": "Repository code, chunks and embeddings are never permanently stored." }
}
```

### `GET /api/v1/system/metrics`

Authenticated. Process-level counters: active sessions, live in-memory indexes, approximate index
bytes, uptime.

## 4. Sessions

### `POST /api/v1/sessions`

```json
{ "repo_url": "https://github.com/owner/repository", "branch": "main" }
```

`branch` is optional. Returns `202` with the session payload (status `pending`). Only public
`https://github.com/<owner>/<repo>` URLs are accepted. Enforces the per-user active session limit.

### `GET /api/v1/sessions`

Returns `{ "sessions": [...], "active_count": N, "limit": N }`, newest first.

### `GET /api/v1/sessions/{id}`

Returns the session payload:

```json
{
  "id": "uuid",
  "repository": {
    "owner": "owner", "name": "repository", "slug": "owner/repository",
    "url": "https://github.com/owner/repository", "branch": "main", "commit_sha": "..."
  },
  "status": "ready",
  "progress": 100,
  "status_message": "Ready",
  "error": null,
  "cleanup_reason": null,
  "created_at": "2026-01-01T00:00:00Z",
  "updated_at": "2026-01-01T00:00:00Z",
  "last_activity_at": "2026-01-01T00:00:00Z",
  "ready_at": "2026-01-01T00:00:00Z",
  "expires_at": "2026-01-01T00:30:00Z",
  "max_expires_at": "2026-01-01T02:00:00Z",
  "remaining_seconds": 1799,
  "stats": {},
  "warnings": []
}
```

Terminal states: `ready`, `failed`, `expired`. Accessing a failed session is allowed (to read
`error`); analysis routes require `ready` and return `409 session_not_ready` otherwise.

### `DELETE /api/v1/sessions/{id}`

Terminates the session, purges the workspace and in-memory index, returns the expired payload.
Idempotent.

All `/sessions/{id}/...` routes below require ownership and a `ready` session. A foreign session
returns 404; an expired session returns 410.

## 5. Chat

### `POST /api/v1/sessions/{id}/chat`

```json
{
  "question": "How does authentication work?",
  "history": [{ "role": "user", "content": "..." }]
}
```

`history` is optional (last 10 turns are used) and must contain `user`/`assistant` roles.

Response:

```json
{
  "answer": "Authentication is handled in app/core/security.py [C1]...",
  "grounded": true,
  "provider": "extractive",
  "model": "deterministic-extractive",
  "retrieval_mode": "hybrid",
  "retrieval": { "dense_hits": 15, "sparse_hits": 15 },
  "latency_ms": 124,
  "citations": [
    {
      "marker": "C1",
      "file_path": "app/core/security.py",
      "symbol": "create_access_token",
      "symbol_type": "function",
      "qualname": "create_access_token",
      "start_line": 42,
      "end_line": 58,
      "score": 0.83,
      "preview": "def create_access_token(...): ..."
    }
  ],
  "warnings": []
}
```

Citations are built server-side from retrieved chunks; the model cannot invent them. Rate limited.
LLM failures degrade to a safe `502`, never a fabricated answer.

## 6. Explorer

| Endpoint | Query parameters | Returns |
|----------|------------------|---------|
| `GET /sessions/{id}/overview` | — | repository, stats, languages, graph summary, modules, warnings |
| `GET /sessions/{id}/files` | `q`, `language`, `limit` (1-300), `offset` | `{ total, files: [{path, language, line_count, symbol_count, size_bytes, is_test}] }` |
| `GET /sessions/{id}/files/content` | `path` (required) | `{ path, language, line_count, content, truncated }` |
| `GET /sessions/{id}/symbols` | `q` (required, max 200) | `{ query, total, symbols: [...] }` |
| `GET /sessions/{id}/graph` | `max_nodes` (25-500) | `{ nodes: [...], edges: [...], note }` |
| `GET /sessions/{id}/commits` | `limit` (1-100) | list of `{ sha, short_sha, summary, author, authored_at, parents }` |

File content is bounded and served from the temporary checkout; it is never persisted.

## 7. Analysis

### `POST /api/v1/sessions/{id}/impact`

```json
{ "commit_sha": "full-or-short-sha" }
```

Returns changed files/symbols, reverse dependents, affected files, related-test candidates, a
transparent risk score with factor contributions, and a bounded diff excerpt. The commit must be
reachable in the shallow clone (`CLONE_DEPTH`, default 20 commits).

### `POST /api/v1/sessions/{id}/health`

```json
{ "refresh": false }
```

Runs Ruff, Bandit and Radon against the temporary checkout (cached for five minutes unless
`refresh` is true). Returns `summary`, `severity_counts`, `findings`, `complexity`, `duplicates`,
`risk_indicators`, per-tool `available/error/count/duration_ms`, notes and warnings. Unavailable tools
are reported honestly, never simulated.

### `POST /api/v1/sessions/{id}/pull-requests/{number}/review`

No body. Fetches a public pull request from the GitHub API, runs static diff checks and a
retrieval-grounded review, verifies cited evidence against the diff, and returns findings with
severity, category, confidence and suggestions. Requires the PR to belong to the session repository.

### `POST /api/v1/sessions/{id}/pull-requests/{number}/comment`

```json
{ "comment": "Review text", "confirm": true }
```

Posts a comment to GitHub as the configured `GITHUB_TOKEN` account. Requires
`ALLOW_PR_COMMENT_POSTING=true` and a token; otherwise returns `409 posting_disabled`. Never
approves or merges.

## 8. Rate limits

| Bucket | Default |
|--------|---------|
| Auth endpoints | 20 / minute / IP |
| Session creation | 6 / minute / user |
| Chat | 40 / minute / user |
| Analysis (impact/health/PR) | 10 / minute / user |

Exceeding a bucket returns `429 rate_limited` with a `Retry-After` hint. Limits are per process.

## 9. Conventions

- All timestamps are UTC ISO-8601 with `Z`.
- IDs are UUIDv4 strings; server filesystem paths are never returned.
- Unknown fields are rejected or ignored per Pydantic schema; invalid input returns `422`.
- Requests are capped at `MAX_REQUEST_BYTES` (1 MiB default).
