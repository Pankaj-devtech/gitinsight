from threading import Lock

# In-memory only: fine for a single local process, but doesn't survive a
# restart or scale across multiple workers. A real deployment would back
# this with Redis or a DB. FastAPI runs sync background tasks in a thread
# pool, so concurrent access to this dict needs a lock.
_lock = Lock()
_statuses: dict[str, dict] = {}


def set_status(
    repo_id: str, status: str, error: str | None = None, note: str | None = None
) -> None:
    with _lock:
        _statuses[repo_id] = {"status": status, "error": error, "note": note}


def get_status(repo_id: str) -> dict | None:
    with _lock:
        return _statuses.get(repo_id)


def clear_status(repo_id: str) -> None:
    with _lock:
        _statuses.pop(repo_id, None)
