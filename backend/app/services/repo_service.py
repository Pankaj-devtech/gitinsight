import hashlib
from pathlib import Path

from git import Repo

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "repos"


def repo_id_for(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:12]


def clone_repository(url: str) -> tuple[str, Path]:
    """Clone `url` into data/repos/<repo_id>, reusing an existing clone if present."""
    repo_id = repo_id_for(url)
    dest = DATA_DIR / repo_id

    if dest.exists():
        return repo_id, dest

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    Repo.clone_from(url, dest, depth=1)
    return repo_id, dest
