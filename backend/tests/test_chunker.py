"""Symbol-aware chunking tests."""

from __future__ import annotations

from app.services.indexing.chunker import chunk_repository
from app.services.parsing.ast_extractor import extract_python
from app.services.parsing.models import ParsedRepository

SOURCE = '''"""Module doc."""
import os


class Service:
    """Service class."""

    def first(self):
        return 1

    def second(self):
        return 2


def hash_password(password):
    """Hash a password."""
    import hashlib

    return hashlib.sha256(password.encode()).hexdigest()
'''


def _repository() -> ParsedRepository:
    return ParsedRepository(files=[extract_python("pkg/service.py", SOURCE)], parser="ast")


def test_symbol_chunks_and_module_header() -> None:
    chunks, truncated = chunk_repository("session-1", _repository(), max_chars=1000)
    assert truncated is False
    by_qualname = {}
    for chunk in chunks:
        by_qualname.setdefault(chunk.qualname, []).append(chunk)

    assert "pkg.service" in by_qualname  # module header chunk
    assert "Service" in by_qualname
    assert "Service.first" in by_qualname
    assert "Service.second" in by_qualname
    assert "hash_password" in by_qualname

    # Class chunk must not duplicate method bodies.
    class_chunk = by_qualname["Service"][0]
    first_method = by_qualname["Service.first"][0]
    assert class_chunk.end_line < first_method.start_line

    ids = [chunk.id for chunk in chunks]
    assert len(ids) == len(set(ids))
    metadata = chunks[0].metadata()
    for key in (
        "file_path",
        "language",
        "symbol",
        "symbol_type",
        "qualname",
        "start_line",
        "end_line",
        "part",
        "parts",
    ):
        assert key in metadata


def test_long_function_is_split_with_line_ranges() -> None:
    lines = ["def big():"] + [f"    x{index} = {index}" for index in range(300)]
    source = "\n".join(lines) + "\n"
    parsed = ParsedRepository(files=[extract_python("big.py", source)], parser="ast")
    chunks, _ = chunk_repository("session-2", parsed, max_chars=400)
    big_chunks = [
        chunk
        for chunk in chunks
        if chunk.qualname == "big" and chunk.symbol_type == "function"
    ]
    assert len(big_chunks) > 1
    assert big_chunks[0].part == 1
    assert big_chunks[0].parts == len(big_chunks)
    assert all(chunk.char_count <= 400 for chunk in big_chunks)
    starts = [chunk.start_line for chunk in big_chunks]
    assert starts == sorted(starts)


def test_chunk_cap_sets_truncation() -> None:
    parsed = _repository()
    chunks, truncated = chunk_repository("session-3", parsed, max_chars=50, max_chunks=2)
    assert len(chunks) == 2
    assert truncated is True
