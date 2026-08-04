from pathlib import Path

from langchain_text_splitters import Language, RecursiveCharacterTextSplitter

# all-MiniLM-L6-v2 truncates at 256 tokens; ~800 chars keeps chunks safely
# under that for code (which tokenizes denser than prose), with overlap so
# a boundary doesn't cut off context a retrieved chunk would need.
CHUNK_SIZE = 800
CHUNK_OVERLAP = 100

EXTENSION_LANGUAGE = {
    ".py": Language.PYTHON,
    ".java": Language.JAVA,
    ".js": Language.JS,
    ".jsx": Language.JS,
    ".ts": Language.TS,
    ".tsx": Language.TS,
    ".c": Language.CPP,
    ".cpp": Language.CPP,
    ".h": Language.CPP,
    ".hpp": Language.CPP,
    ".cs": Language.CSHARP,
    ".go": Language.GO,
    ".rs": Language.RUST,
    ".php": Language.PHP,
    ".rb": Language.RUBY,
    ".kt": Language.KOTLIN,
    ".md": Language.MARKDOWN,
}

_generic_splitter = RecursiveCharacterTextSplitter(
    chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP
)


def _splitter_for(extension: str) -> RecursiveCharacterTextSplitter:
    language = EXTENSION_LANGUAGE.get(extension)
    if language is None:
        return _generic_splitter
    return RecursiveCharacterTextSplitter.from_language(
        language=language, chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP
    )


def chunk_file(path: Path, repo_root: Path) -> list[dict]:
    """Read a file and split it into embeddable chunks with source metadata."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    if not text.strip():
        return []

    splitter = _splitter_for(path.suffix)
    pieces = splitter.split_text(text)
    rel_path = str(path.relative_to(repo_root))

    return [
        {"content": piece, "file_path": rel_path, "chunk_index": i}
        for i, piece in enumerate(pieces)
    ]
