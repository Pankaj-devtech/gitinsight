"""Symbol-aware chunking with rich, citation-ready metadata."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from app.services.parsing.models import ParsedFile, ParsedRepository, Symbol


@dataclass
class Chunk:
    id: str
    content: str
    embed_text: str
    file_path: str
    language: str
    symbol: str
    symbol_type: str
    qualname: str
    start_line: int
    end_line: int
    part: int = 1
    parts: int = 1
    imports: list[str] = field(default_factory=list)
    char_count: int = 0

    def metadata(self) -> dict[str, str | int]:
        return {
            "file_path": self.file_path,
            "language": self.language,
            "symbol": self.symbol,
            "symbol_type": self.symbol_type,
            "qualname": self.qualname,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "part": self.part,
            "parts": self.parts,
        }


def _chunk_id(session_id: str, path: str, qualname: str, start: int, part: int) -> str:
    raw = f"{session_id}|{path}|{qualname}|{start}|{part}".encode()
    return hashlib.sha1(raw, usedforsecurity=False).hexdigest()[:20]


def _header(file: ParsedFile, symbol: Symbol | None) -> str:
    if symbol is None:
        return f"{file.path} ({file.language} module)"
    return f"{file.path} :: {symbol.qualname} [{symbol.symbol_type}]"


def _split_lines(
    lines: list[str],
    *,
    start_line: int,
    max_chars: int,
    overlap_lines: int = 8,
) -> list[tuple[str, int, int]]:
    """Split a line range into chunks at line boundaries, with a small overlap."""
    pieces: list[tuple[str, int, int]] = []
    current: list[str] = []
    current_start = start_line
    current_chars = 0

    def flush(end_line: int) -> None:
        nonlocal current, current_chars
        if current:
            text = "\n".join(current).strip("\n")
            if text.strip():
                pieces.append((text, current_start, end_line))
        current = []
        current_chars = 0

    for offset, line in enumerate(lines):
        line_number = start_line + offset
        if current_chars + len(line) + 1 > max_chars and current:
            tail = current[-overlap_lines:] if overlap_lines > 0 else []
            flush(line_number - 1)
            if tail:
                current = list(tail)
                current_chars = sum(len(item) + 1 for item in tail)
                current_start = line_number - len(tail)
            else:
                current_start = line_number
        current.append(line)
        current_chars += len(line) + 1
    flush(start_line + len(lines) - 1 if lines else start_line)
    return pieces


def _symbol_chunks(
    session_id: str,
    file: ParsedFile,
    symbol: Symbol,
    *,
    max_chars: int,
) -> list[Chunk]:
    lines = file.source.splitlines()
    start = max(1, symbol.start_line)
    end = min(len(lines), max(start, symbol.end_line))
    body_lines = lines[start - 1 : end]
    if not body_lines:
        return []

    # Class chunks stop before the first method to avoid duplicating method bodies.
    if symbol.symbol_type == "class":
        method_starts = [
            child.start_line
            for child in file.symbols
            if child.parent == symbol.qualname and child.start_line > symbol.start_line
        ]
        if method_starts:
            end = min(end, min(method_starts) - 1)
            body_lines = lines[start - 1 : end]

    header = _header(file, symbol)
    import_names = [imp.module for imp in file.imports][:15]
    pieces = _split_lines(body_lines, start_line=start, max_chars=max_chars)
    chunks: list[Chunk] = []
    for index, (text, piece_start, piece_end) in enumerate(pieces, start=1):
        embed_text = f"{header}\n{text}"
        chunks.append(
            Chunk(
                id=_chunk_id(session_id, file.path, symbol.qualname, piece_start, index),
                content=text,
                embed_text=embed_text[: max_chars * 2],
                file_path=file.path,
                language=file.language,
                symbol=symbol.name,
                symbol_type=symbol.symbol_type,
                qualname=symbol.qualname,
                start_line=piece_start,
                end_line=piece_end,
                part=index,
                parts=len(pieces),
                imports=import_names,
                char_count=len(text),
            )
        )
    return chunks


def _text_chunks(
    session_id: str,
    file: ParsedFile,
    *,
    max_chars: int,
    max_chunks: int,
) -> list[Chunk]:
    lines = file.source.splitlines()
    pieces = _split_lines(lines, start_line=1, max_chars=max_chars)
    chunks: list[Chunk] = []
    for index, (text, start, end) in enumerate(pieces[:max_chunks], start=1):
        header = f"{file.path} ({file.language})"
        chunks.append(
            Chunk(
                id=_chunk_id(session_id, file.path, "", start, index),
                content=text,
                embed_text=f"{header}\n{text}",
                file_path=file.path,
                language=file.language,
                symbol=file.path.rsplit("/", 1)[-1],
                symbol_type="text",
                qualname="",
                start_line=start,
                end_line=end,
                part=index,
                parts=len(pieces),
                imports=[imp.module for imp in file.imports][:15],
                char_count=len(text),
            )
        )
    return chunks


def chunk_repository(
    session_id: str,
    parsed: ParsedRepository,
    *,
    max_chars: int,
    max_chunks: int = 8000,
) -> tuple[list[Chunk], bool]:
    """Return chunks and a flag indicating whether the chunk cap was hit."""
    chunks: list[Chunk] = []
    truncated = False

    for file in parsed.files:
        file_chunks: list[Chunk] = []
        if file.symbols and file.parser in ("ast", "tree_sitter"):
            # Module header chunk (imports, module docstring, top-of-file context).
            first_symbol_line = min(symbol.start_line for symbol in file.symbols)
            header_end = max(1, min(first_symbol_line - 1, 80))
            header_text = "\n".join(file.source.splitlines()[:header_end]).strip()
            if header_text:
                file_chunks.append(
                    Chunk(
                        id=_chunk_id(session_id, file.path, "<module>", 1, 1),
                        content=header_text[:max_chars],
                        embed_text=f"{file.path} (module header)\n{header_text[:max_chars]}",
                        file_path=file.path,
                        language=file.language,
                        symbol=file.module_name.rsplit(".", 1)[-1] or file.path,
                        symbol_type="module",
                        qualname=file.module_name,
                        start_line=1,
                        end_line=header_end,
                        imports=[imp.module for imp in file.imports][:20],
                        char_count=min(len(header_text), max_chars),
                    )
                )
            for symbol in file.symbols:
                file_chunks.extend(
                    _symbol_chunks(session_id, file, symbol, max_chars=max_chars)
                )
        else:
            file_chunks.extend(
                _text_chunks(session_id, file, max_chars=max_chars, max_chunks=200)
            )

        if len(chunks) + len(file_chunks) > max_chunks:
            remaining = max_chunks - len(chunks)
            chunks.extend(file_chunks[: max(0, remaining)])
            truncated = True
            break
        chunks.extend(file_chunks)

    return chunks, truncated
