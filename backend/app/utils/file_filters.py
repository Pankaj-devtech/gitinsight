from collections.abc import Iterator
from pathlib import Path

ALLOWED_EXTENSIONS = {
    ".py", ".java", ".js", ".ts", ".tsx", ".jsx",
    ".c", ".cpp", ".h", ".hpp", ".cs",
    ".go", ".rs", ".php", ".rb", ".kt",
    ".md",
}

ALLOWED_FILENAMES = {
    "README.md", "requirements.txt", "package.json", "pom.xml",
    "build.gradle", "Dockerfile", "docker-compose.yml", ".env.example",
}

IGNORE_DIRS = {
    "node_modules", ".git", "venv", "__pycache__", "dist", "build",
    "coverage", ".idea", ".vscode", "target",
}

MAX_FILE_SIZE_BYTES = 1 * 1024 * 1024  # 1 MB


def iter_source_files(root: Path) -> Iterator[Path]:
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in IGNORE_DIRS for part in path.parts):
            continue
        if path.name not in ALLOWED_FILENAMES and path.suffix not in ALLOWED_EXTENSIONS:
            continue
        if path.stat().st_size > MAX_FILE_SIZE_BYTES:
            continue
        yield path
