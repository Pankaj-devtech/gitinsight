"""Filesystem safety helpers.

Every path used for repository data must be resolved and verified to be inside an
allowed root. Session directories are direct children of SESSIONS_ROOT and named by UUID.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
from pathlib import Path

from app.logging_config import logger

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class UnsafePathError(ValueError):
    pass


def is_uuid_name(name: str) -> bool:
    return bool(_UUID_RE.match(name))


def is_within(root: Path, candidate: Path) -> bool:
    try:
        root_resolved = root.resolve()
        candidate_resolved = candidate.resolve()
    except (OSError, RuntimeError):
        return False
    return candidate_resolved == root_resolved or root_resolved in candidate_resolved.parents


def safe_resolve_relative(root: Path, relative_path: str) -> Path:
    """Resolve a user-supplied repository-relative path without escaping `root`."""
    if not relative_path or "\x00" in relative_path:
        raise UnsafePathError("Invalid file path.")
    if len(relative_path) > 512:
        raise UnsafePathError("File path is too long.")
    cleaned = relative_path.replace("\\", "/").strip()
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise UnsafePathError("Absolute paths are not allowed.")
    parts = [part for part in cleaned.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise UnsafePathError("Path traversal is not allowed.")
    candidate = (root / Path(*parts)).resolve()
    if not is_within(root, candidate):
        raise UnsafePathError("Path escapes the repository root.")
    return candidate


def _force_remove(func, path, _exc) -> None:  # noqa: ANN001
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except Exception as exc:  # pragma: no cover - platform dependent
        logger.warning("cleanup: unable to remove %s (%s)", path, type(exc).__name__)


def safe_delete_tree(path: Path, allowed_root: Path, *, require_direct_child: bool = True) -> bool:
    """Delete a directory tree only when it is provably inside `allowed_root`.

    Idempotent: returns True when the path no longer exists, False if removal failed.
    """
    try:
        resolved = path.resolve()
        root = allowed_root.resolve()
    except (OSError, RuntimeError) as exc:
        logger.warning("cleanup: cannot resolve %s (%s)", path, exc)
        return False

    if resolved == root:
        logger.error("cleanup: refusing to delete the sessions root itself")
        return False
    if root not in resolved.parents:
        logger.error("cleanup: refusing to delete path outside sessions root: %s", resolved)
        return False
    if require_direct_child and resolved.parent != root:
        logger.error("cleanup: refusing to delete nested path: %s", resolved)
        return False
    if resolved.is_symlink():
        logger.warning("cleanup: refusing to follow symlink %s", resolved)
        return False

    if not resolved.exists():
        return True

    try:
        if resolved.is_dir():
            shutil.rmtree(resolved, onerror=_force_remove)
        else:
            _force_remove(os.unlink, str(resolved), None)
        return not resolved.exists()
    except Exception as exc:
        logger.warning("cleanup: failed to delete %s (%s)", resolved, type(exc).__name__)
        return False


def directory_size_bytes(root: Path, *, max_files: int = 50_000) -> tuple[int, int]:
    """Return (total_bytes, file_count) without following symlinks."""
    total = 0
    count = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if not Path(dirpath, d).is_symlink()]
        for name in filenames:
            path = Path(dirpath, name)
            try:
                if path.is_symlink():
                    continue
                total += path.stat().st_size
                count += 1
            except OSError:
                continue
            if count >= max_files:
                return total, count
    return total, count
