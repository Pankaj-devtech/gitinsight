"""Parse a scanned repository into structured files and symbols."""

from __future__ import annotations

from app.config import get_settings
from app.logging_config import logger
from app.services.indexing.scanner import ScannedFile, read_text_file
from app.services.parsing.ast_extractor import extract_python
from app.services.parsing.models import ParsedFile, ParsedRepository
from app.services.parsing.tree_sitter_extractor import (
    TREE_SITTER_AVAILABLE,
    extract_python_tree_sitter,
)


def selected_parser() -> str:
    configured = get_settings().parser_backend
    if configured == "auto":
        return "tree_sitter" if TREE_SITTER_AVAILABLE else "ast"
    if configured == "tree_sitter" and not TREE_SITTER_AVAILABLE:
        logger.warning("tree_sitter requested but unavailable; falling back to ast")
        return "ast"
    return configured


def parse_repository(files: list[ScannedFile], *, max_file_bytes: int) -> ParsedRepository:
    backend = selected_parser()
    result = ParsedRepository(parser=backend)
    for scanned in files:
        source = read_text_file(scanned.path, max_bytes=max_file_bytes)
        if source is None:
            result.errors.append({"path": scanned.rel_path, "error": "unreadable or binary"})
            continue
        if not source.strip():
            continue
        if scanned.language == "python":
            parsed = (
                extract_python_tree_sitter(scanned.rel_path, source)
                if backend == "tree_sitter"
                else extract_python(scanned.rel_path, source)
            )
        else:
            parsed = ParsedFile(
                path=scanned.rel_path,
                language=scanned.language,
                module_name=scanned.rel_path,
                source=source,
                line_count=source.count("\n") + 1,
                parser="text",
            )
        if parsed.parse_error:
            result.errors.append({"path": scanned.rel_path, "error": parsed.parse_error})
        result.files.append(parsed)
    logger.info("parsed %s files with %s", len(result.files), result.parser)
    return result
