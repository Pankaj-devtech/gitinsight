# Security

GitInsight indexes untrusted public code. The security model assumes repository content, commit
messages, diffs and pull request text are attacker-controlled data. Repository code is **never
executed** on the server.

## 1. Reporting

This is a portfolio/reference deployment, not a commercial service. If you find a vulnerability,
open a private security advisory on the repository or contact the maintainer directly. Do not include
live secrets, tokens or private repository content in a public issue.

## 2. Threat model and controls

| Threat | Control |
|--------|---------|
| Account takeover | Argon2id password hashes, constant-time verification, hashed password length limits, JWT with `exp`/`iat`/`ver` |
| Token replay after logout | `token_version` stored per user and checked on every request; logout increments it |
| Cross-user data access | Session routes resolve `(session_id, user_id)`; a foreign session returns 404, not 403 |
| SSRF via repository URL | Only `https://github.com/<owner>/<repo>` is accepted; redirects, credentials, IP hosts, other schemes/hosts rejected before any network call |
| Path traversal | Session IDs are UUIDs; all workspace paths are resolved and verified to be direct children of `SESSIONS_ROOT` |
| Symlink attack | Repository scan never follows symlinks and rejects non-regular files |
| Arbitrary code execution | No `eval`, no import of repository code, no test execution, no shell interpolation; git and static tools run as argv subprocesses |
| Command injection | GitPython/Git and Ruff/Bandit/Radon receive fixed argument lists with `shell=False` |
| Clone resource exhaustion | URL preflight, repository size preflight, shallow clone (`CLONE_DEPTH`), hard timeout, file/byte caps, per-user session cap |
| Zip-bomb / oversized files | Per-file size cap, total bytes cap, binary and NUL detection, deterministic scan caps |
| Secret leakage into indexes | Sensitive filenames (`.env`, keys, credentials, keystores) are skipped before parsing |
| Prompt injection from code comments | Retrieved content is delimited as untrusted data; the system prompt forbids following embedded instructions; the model has no tools and cannot execute code |
| Fabricated citations | Citations are constructed server-side from retrieved chunk metadata; the model only references context markers |
| LLM data exfiltration | Only the minimal retrieved context plus the question is sent; repository is public; the user chose the repository |
| Abuse / cost | Per-IP/user rate limits on auth, session creation, chat and analysis; output token caps; no arbitrary model selection by users |
| XSS | Streamlit escapes user text; limited `unsafe_allow_html` is used only with server-controlled markup |
| Error leakage | Central exception handlers return typed, safe messages; internal details are logged, not returned |
| Log leakage | Authorization headers and API keys are redacted; request bodies for auth routes are not logged |
| CORS | Explicit origin allowlist (`CORS_ORIGINS`), not `*` by default in production |
| Host header attacks | `TrustedHost` middleware driven by `ALLOWED_HOSTS` |
| Oversized requests | Request body limit middleware (`MAX_REQUEST_BYTES`) |

## 3. Authentication design

- Passwords: Argon2id (`argon2-cffi`), 10+ characters by default, maximum accepted length bounded to
  avoid hashing DoS.
- Tokens: HS256 JWT with `sub`, `exp`, `iat`, `ver`. The secret comes from `JWT_SECRET_KEY`.
  Production startup fails if it is missing.
- Registration/login endpoints are rate limited and return generic errors that do not reveal whether
  an email exists.
- The frontend stores the token only in Streamlit session state; it is not written to disk or cookies
  by the application.

## 4. Session isolation and privacy

- Each repository session is a UUID directory under `SESSIONS_ROOT`, outside the repository tree.
- Only metadata is persisted (users, session status, repository slug, stats).
- Source code, chunks, embeddings, BM25 indexes, vectors and chat history live in memory or in the
  temporary workspace only.
- Sessions are purged on inactivity expiry, maximum lifetime, manual termination, backend restart and
  graceful shutdown. Startup also deletes orphan directories.
- The API never returns server filesystem paths.

See `docs/SESSION_LIFECYCLE.md` for the exact state machine and cleanup guarantees.

## 5. LLM and GitHub boundaries

- Groq/Gemini keys are optional and server-side. The frontend never sees them.
- `GITHUB_TOKEN` is optional. It raises API rate limits and enables pull request review and comment
  posting. `ALLOW_PR_COMMENT_POSTING=false` disables writes while keeping read access.
- Posting a PR comment is an explicit, confirmed action and requires a token. Without it the API
  returns `409 posting_disabled` and the UI shows the review text as copyable output.
- The AI never approves, merges, closes or pushes anything.

## 6. Static analysis findings

`bandit` is part of CI with these documented skips (`backend/pyproject.toml`):

- `B101` — asserts are used in tests and internal invariants, never for authorization.
- `B110`/`B112` — cleanup paths must not mask the original failure.
- `B404`/`B603` — Ruff, Bandit and Radon are intentionally executed as read-only subprocesses with
  fixed argv and `shell=False`; repository code is not executed.

SHA-1 is used only as a non-security content fingerprint (`usedforsecurity=False`) for deduplicating
identical chunks.

## 7. Known limitations

- The rate limiter and in-memory session registry assume a single backend instance. Horizontal
  scaling needs a shared store (Redis) and a shared vector/index service.
- The extractive fallback is deterministic, not an LLM; it does not add security risk but is less
  capable.
- Hashing embeddings are a low-memory fallback, not a security control.
- Free hosting may share CPU; hard per-request timeouts bound the impact of expensive operations.
- Dependency and container scanning (Dependabot, image scanning) are recommended for a real
  production deployment but are outside this free-tier reference implementation.

## 8. Safe operating checklist

1. Set a unique `JWT_SECRET_KEY`; never commit it.
2. Use `ENVIRONMENT=production`, `ALLOWED_HOSTS` and a strict `CORS_ORIGINS` list.
3. Use `DOCS_ENABLED=false` if you do not want the public schema.
4. Keep `ALLOW_PR_COMMENT_POSTING=false` unless you intend the service to write to GitHub.
5. Rotate `GROQ_API_KEY`, `GEMINI_API_KEY` and `GITHUB_TOKEN` if they may have been exposed.
6. Keep dependencies updated and review CI reports.
7. Do not place `SESSIONS_ROOT` inside the repository or a synced folder.
