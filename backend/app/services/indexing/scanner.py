"""Safe repository file discovery and filtering.

Design rules:
- never follow symlinks
- never index secrets, credentials or environment files
- never index binaries
- deterministic ordering and hard caps on files/bytes
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from app.logging_config import logger

IGNORED_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "bower_components", "vendor", "third_party",
    "venv", ".venv", "env", ".env", "virtualenv", "__pycache__", "site-packages",
    "dist", "build", "out", "target", "bin", "obj", "coverage", ".coverage",
    ".idea", ".vscode", ".vs", ".gradle", ".mvn", ".next", ".nuxt", ".svelte-kit",
    ".tox", ".nox", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".cache", ".parcel-cache",
    "egg-info", ".eggs", "logs", "tmp", "temp", "Pods", "DerivedData", ".terraform",
    ".serverless", ".aws-sam", "htmlcov", ".angular", ".expo", ".dart_tool",
}

IGNORED_FILENAMES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Pipfile.lock",
    "Cargo.lock", "go.sum", "composer.lock", "Gemfile.lock", "bun.lockb",
    ".ds_store", "thumbs.db", ".gitignore", ".gitattributes", ".dockerignore",
}

SENSITIVE_NAME_FRAGMENTS = {
    ".env", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".pem", ".key", ".p12",
    ".pfx", ".jks", ".keystore", "credentials", "secret", ".npmrc", ".pypirc",
    ".netrc", "git-credentials", ".kdbx", "service-account", "service_account",
}

EXTENSION_LANGUAGE = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".go": "go",
    ".rs": "rust",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
    ".rb": "ruby",
    ".php": "php",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".swift": "swift",
    ".scala": "scala",
    ".sh": "shell",
    ".bash": "shell",
    ".sql": "sql",
    ".md": "markdown",
    ".mdx": "markdown",
    ".rst": "text",
    ".txt": "text",
    ".toml": "toml",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".ini": "ini",
    ".cfg": "ini",
}

SPECIAL_FILENAMES = {
    "Dockerfile": "dockerfile",
    "Makefile": "makefile",
    "Procfile": "text",
    "requirements.txt": "requirements",
    "pyproject.toml": "toml",
    "setup.py": "python",
    "setup.cfg": "ini",
    "package.json": "json",
    "tsconfig.json": "json",
    "go.mod": "go",
    "docker-compose.yml": "yaml",
    "docker-compose.yaml": "yaml",
}

TEXT_SAMPLE_BYTES = 8192


@dataclass
class ScannedFile:
    path: Path
    rel_path: str
    language: str
    size: int


@dataclass
class ScanResult:
    files: list[ScannedFile] = field(default_factory=list)
    total_bytes: int = 0
    files_seen: int = 0
    skipped_sensitive: int = 0
    skipped_binary: int = 0
    skipped_large: int = 0
    skipped_unsupported: int = 0
    skipped_symlink: int = 0
    truncated: bool = False

    @property
    def languages(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for file in self.files:
            counts[file.language] = counts.get(file.language, 0) + 1
        return dict(sorted(counts.items(), key=lambda item: item[1], reverse=True))


def _is_sensitive(rel_path: str) -> bool:
    lower = rel_path.lower()
    name = lower.rsplit("/", 1)[-1]
    if name in IGNORED_FILENAMES:
        return True
    if name.endswith((".min.js", ".min.css", ".map")):
        return True
    return any(fragment in name for fragment in SENSITIVE_NAME_FRAGMENTS)


def _language_for(name: str) -> str | None:
    if name in SPECIAL_FILENAMES:
        return SPECIAL_FILENAMES[name]
    suffix = Path(name).suffix.lower()
    return EXTENSION_LANGUAGE.get(suffix)


def is_binary(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            sample = handle.read(TEXT_SAMPLE_BYTES)
    except OSError:
        return True
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    try:
        sample.decode("utf-8")
        return False
    except UnicodeDecodeError:
        # Allow legacy encodings only when the sample is overwhelmingly printable.
        printable = sum(1 for byte in sample if 9 <= byte <= 13 or 32 <= byte <= 126)
        return printable / len(sample) < 0.85


def read_text_file(path: Path, *, max_bytes: int) -> str | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > max_bytes:
            return None
        with path.open("r", encoding="utf-8", errors="strict") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def scan_repository(
    root: Path,
    *,
    max_files: int,
    max_file_size_bytes: int,
    max_total_bytes: int,
) -> ScanResult:
    root = root.resolve()
    result = ScanResult()
    if not root.is_dir():
        return result

    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            with os.scandir(directory) as entries:
                items = sorted(entries, key=lambda entry: entry.name.lower())
        except OSError:
            continue

        subdirs: list[os.DirEntry] = []
        for entry in items:
            try:
                if entry.is_symlink():
                    result.skipped_symlink += 1
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.lower() in IGNORED_DIRS or entry.name.startswith("."):
                        continue
                    subdirs.append(entry)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
            except OSError:
                continue

            result.files_seen += 1
            rel_path = Path(entry.path).relative_to(root).as_posix()
            if _is_sensitive(rel_path):
                result.skipped_sensitive += 1
                continue
            language = _language_for(entry.name)
            if language is None:
                result.skipped_unsupported += 1
                continue
            path = Path(entry.path)
            try:
                size = entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue
            if size > max_file_size_bytes:
                result.skipped_large += 1
                continue
            if is_binary(path):
                result.skipped_binary += 1
                continue
            if len(result.files) >= max_files:
                result.truncated = True
                continue
            if result.total_bytes + size > max_total_bytes:
                result.truncated = True
                continue
            result.files.append(ScannedFile(path=path, rel_path=rel_path, language=language, size=size))
            result.total_bytes += size

        # Depth-first, deterministic: push in reverse so smallest names are visited first.
        for entry in reversed(subdirs):
            stack.append(Path(entry.path))

    result.files.sort(key=lambda file: file.rel_path)
    logger.info(
        "scan complete: %s files, %s bytes, truncated=%s",
        len(result.files),
        result.total_bytes,
        result.truncated,
    )
    return result
