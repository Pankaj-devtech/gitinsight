# Session lifecycle

GitInsight never stores repository code permanently. Every analysis runs in a **temporary session**
with a hard expiry, and the backend is the only authority on whether a session is alive.

## 1. Session states

| Status | Meaning |
|--------|---------|
| `pending` | Row created; indexing job queued |
| `cloning` | Repository is being cloned into the temporary workspace |
| `indexing` | Scanning, parsing, chunking, embedding, index/graph build |
| `ready` | Index is live in memory and the session can serve requests |
| `failed` | Indexing failed; workspace and index were purged; error is user-safe |
| `expired` | Session ended; workspace and index were purged; cleanup reason recorded |

`ready`, `failed` and `expired` are terminal. A new analysis always creates a new session.

## 2. Creation

```
POST /api/v1/sessions {repo_url, branch?}
  validate URL (public GitHub only)
  enforce per-user active session cap
  create UUID workspace  <SESSIONS_ROOT>/<uuid>/repo
  insert metadata row (pending)
  submit background job (bounded thread pool)
  → 202 Accepted with session payload
```

Only metadata is written to the database: repository slug, branch, commit SHA, status, progress,
timestamps, stats and an internal workspace path. The path is never returned by the API.

## 3. Indexing

```
clone → safe scan → parse → chunk → embed → build vector index → build BM25 → build graph → ready
```

Each stage updates `progress` and `status_message` so the UI can poll. Cancellation is checked
between stages. Any failure:

- purges the workspace and in-memory index,
- marks the row `failed` with a safe error message,
- never leaves repository artifacts on disk.

## 4. Activity and expiry

Two limits are enforced by the backend on every request and by a background loop:

| Limit | Setting | Default |
|-------|---------|---------|
| Inactivity | `SESSION_INACTIVITY_MINUTES` | 30 minutes |
| Maximum lifetime | `SESSION_MAX_LIFETIME_MINUTES` | 120 minutes |

`remaining_seconds` in API responses is the minimum of the two.

Every authenticated session-scoped request:

1. resolves the row by `(id, user_id)` — foreign sessions return 404;
2. checks terminal/expired state and `expires_at` / `max_expires_at`;
3. refreshes `last_activity_at` and `expires_at` (capped by `max_expires_at`);
4. returns `410 Gone` with `session_expired` if the session has ended.

The background cleanup loop runs every `CLEANUP_INTERVAL_SECONDS` (default 60 s):

- expires sessions past inactivity or maximum lifetime,
- retries workspace deletion for rows that still reference a directory,
- removes orphan directories under `SESSIONS_ROOT` that are not referenced by a live row.

## 5. Manual termination

```
DELETE /api/v1/sessions/{id}
  verify ownership
  cancel any running job
  purge workspace + in-memory index
  mark expired (reason: user_terminated)
  → 200
```

Termination is idempotent: repeating it on an expired session does not fail.

## 6. Restart and shutdown

- **Startup** (`CLEANUP_ON_STARTUP=true`): every session row that was in flight or ready is marked
  expired with reason `backend_restart`, its workspace is purged, the in-memory registry is cleared,
  and orphan directories are removed. This is why a Render free instance sleeping and waking up
  invalidates sessions — by design. This maintenance runs in a background task after the ASGI
  lifespan yields, so a slow or temporarily unavailable database never delays uvicorn binding to
  Render's `$PORT`.
- **Shutdown** (`CLEANUP_ON_SHUTDOWN=true`): live sessions are expired with reason
  `backend_shutdown` and workspaces are purged before the process exits (also off the event loop).

Because the in-memory index cannot survive a restart, marking sessions expired is the honest
behaviour: it prevents the UI from believing a dead session is usable.

## 7. Filesystem safety

- Session IDs must be valid UUIDs before any path is built.
- `safe_delete_tree` resolves the target, requires it to be a direct child of `SESSIONS_ROOT`, and
  refuses symlinks or paths outside the root.
- Orphan cleanup only touches UUID-named directories under `SESSIONS_ROOT`; anything else is left
  untouched.
- The scan never follows symlinks and never indexes sensitive filenames.

## 8. What is *not* stored

Not persisted to the database or permanent disk:

- source files, file contents or diffs (diffs are computed on demand and bounded),
- chunks, tokenized text, embeddings or vectors,
- BM25 structures, graph objects, chat messages, LLM prompts or responses.

The database keeps accounts and session *metadata* only.

## 9. Failure behaviour

| Situation | Result |
|-----------|--------|
| Clone fails | `failed`, safe message ("not found", "network error", "too large"), workspace purged |
| Scan finds no supported code | `failed`, `repo_empty`, workspace purged |
| Index job exceeds `INDEX_TIMEOUT_SECONDS` | `failed`, workspace purged |
| Backend restarts mid-index | Row invalidated on next startup, workspace purged |
| Workspace deletion fails | Row stays expired with `workspace_dir` set; retried every cleanup cycle |
| User requests an expired session | `410 session_expired`; frontend clears the active session |
| User requests a foreign session | `404 not_found` (no existence disclosure) |
