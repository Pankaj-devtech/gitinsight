"""Repository explorer: overview, files, symbols, graph and commits."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.deps import get_owned_session, require_ready
from app.core.errors import NotFoundError
from app.db.models import RepoSession
from app.db.session import get_db
from app.models.schemas import (
    CommitOut,
    FileContentResponse,
    FileEntryOut,
    FileListResponse,
    SymbolOut,
    SymbolSearchResponse,
)
from app.services.git_ops.repository import list_commits
from app.services.graph.builder import graph_payload
from app.services.sessions.access import load_index
from app.services.sessions.serializers import repository_payload

router = APIRouter(prefix="/sessions", tags=["explorer"])

_TEST_MARKERS = ("test_", "_test.", "/tests/", "/test/", "/spec/", ".spec.", ".test.")


def _is_test_path(path: str) -> bool:
    lower = path.lower()
    return any(marker in lower for marker in _TEST_MARKERS)


@router.get("/{session_id}/overview")
def overview(
    repo_session: RepoSession = Depends(get_owned_session),
    db: Session = Depends(get_db),
) -> dict:
    require_ready(repo_session)
    index = load_index(db, repo_session)
    summary = index.graph_summary or {}
    stats = index.stats or {}
    return {
        "repository": repository_payload(repo_session),
        "stats": stats,
        "languages": stats.get("languages", {}),
        "graph": {
            "nodes": summary.get("nodes", 0),
            "edges": summary.get("edges", 0),
            "node_types": summary.get("node_types", {}),
            "edge_types": summary.get("edge_types", {}),
            "hubs": summary.get("hubs", [])[:10],
            "entry_points": summary.get("entry_points", [])[:20],
            "cycles": summary.get("cycles", [])[:10],
            "call_graph_note": summary.get("call_graph_note"),
        },
        "modules": summary.get("modules", [])[:50],
        "warnings": index.warnings,
    }


@router.get("/{session_id}/files", response_model=FileListResponse)
def files(
    repo_session: RepoSession = Depends(get_owned_session),
    db: Session = Depends(get_db),
    q: str | None = Query(default=None, max_length=200),
    language: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=100, ge=1, le=300),
    offset: int = Query(default=0, ge=0),
) -> dict:
    require_ready(repo_session)
    index = load_index(db, repo_session)
    needle = (q or "").strip().lower()
    entries = []
    for file in index.parsed.files:
        if language and file.language != language:
            continue
        if needle and needle not in file.path.lower():
            continue
        entries.append(
            FileEntryOut(
                path=file.path,
                language=file.language,
                line_count=file.line_count,
                symbol_count=len(file.symbols),
                size_bytes=len(file.source.encode("utf-8", "ignore")),
                is_test=_is_test_path(file.path),
            )
        )
    entries.sort(key=lambda entry: entry.path)
    total = len(entries)
    return {
        "total": total,
        "files": entries[offset : offset + limit],
        "languages": (index.stats or {}).get("languages", {}),
    }


@router.get("/{session_id}/files/content", response_model=FileContentResponse)
def file_content(
    path: str = Query(min_length=1, max_length=512),
    repo_session: RepoSession = Depends(get_owned_session),
    db: Session = Depends(get_db),
) -> dict:
    require_ready(repo_session)
    index = load_index(db, repo_session)
    normalised = path.replace("\\", "/").lstrip("/")
    file = index.file_map.get(normalised)
    if file is None:
        raise NotFoundError(
            "That file is not part of the indexed repository.", code="file_not_indexed"
        )
    max_chars = 200_000
    content = file.source
    truncated = len(content) > max_chars
    if truncated:
        content = content[:max_chars]
    return {
        "path": file.path,
        "language": file.language,
        "content": content,
        "line_count": file.line_count,
        "truncated": truncated,
    }


@router.get("/{session_id}/symbols", response_model=SymbolSearchResponse)
def symbols(
    repo_session: RepoSession = Depends(get_owned_session),
    db: Session = Depends(get_db),
    q: str = Query(min_length=1, max_length=120),
    limit: int = Query(default=100, ge=1, le=300),
) -> dict:
    require_ready(repo_session)
    index = load_index(db, repo_session)
    needle = q.strip().lower()
    matches = []
    for symbol in index.parsed.symbols:
        name = symbol.name.lower()
        qualname = symbol.qualname.lower()
        if needle in name or needle in qualname:
            rank = 0 if name == needle else (1 if name.startswith(needle) else 2)
            matches.append((rank, symbol))
    matches.sort(key=lambda item: (item[0], item[1].name.lower(), item[1].file_path))
    return {
        "query": q,
        "total": len(matches),
        "symbols": [
            SymbolOut(
                name=symbol.name,
                qualname=symbol.qualname,
                symbol_type=symbol.symbol_type,
                file_path=symbol.file_path,
                language=symbol.language,
                start_line=symbol.start_line,
                end_line=symbol.end_line,
                signature=symbol.signature,
                docstring=symbol.docstring[:400],
                is_async=symbol.is_async,
                branch_count=symbol.branch_count,
            )
            for _, symbol in matches[:limit]
        ],
    }


@router.get("/{session_id}/graph")
def graph(
    repo_session: RepoSession = Depends(get_owned_session),
    db: Session = Depends(get_db),
    max_nodes: int = Query(default=200, ge=10, le=1000),
    types: str | None = Query(default=None, max_length=200),
) -> dict:
    require_ready(repo_session)
    index = load_index(db, repo_session)
    allowed = {"module", "file", "class", "function", "method"}
    requested = None
    if types:
        requested = {item.strip() for item in types.split(",") if item.strip()}
        requested &= allowed
        if not requested:
            raise HTTPException(status_code=422, detail="No valid node types requested.")
    payload = graph_payload(index.graph, max_nodes=max_nodes, node_types=requested)
    payload["summary"] = {
        "nodes": index.graph.number_of_nodes(),
        "edges": index.graph.number_of_edges(),
    }
    payload["note"] = (
        "Best-effort graph. Contained/call edges use name matching and may be incomplete."
    )
    return payload


@router.get("/{session_id}/commits", response_model=list[CommitOut])
def commits(
    repo_session: RepoSession = Depends(get_owned_session),
    db: Session = Depends(get_db),
    limit: int = Query(default=25, ge=1, le=100),
) -> list[dict]:
    require_ready(repo_session)
    index = load_index(db, repo_session)
    return list_commits(index.repo_root, limit=limit)
