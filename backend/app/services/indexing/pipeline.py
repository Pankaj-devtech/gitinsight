"""Repository ingestion pipeline.

Runs inside a background job. The pipeline clones a public repository into a temporary
workspace, scans/parses/chunks it, builds embeddings, a hybrid retrieval index and a code graph,
then registers the in-memory index for the session. Nothing is written to permanent storage.

Every stage checks for cancellation so a user-terminated session stops promptly.
"""

from __future__ import annotations

import logging
import time

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.errors import RepositoryError
from app.db.base import iso, utcnow
from app.db.models import RepoSession, SessionStatus
from app.db.session import get_session_factory
from app.services.embeddings.base import build_embedding_service
from app.services.git_ops.repository import clone_repository
from app.services.graph.builder import build_code_graph, summarize_graph
from app.services.indexing.chunker import chunk_repository
from app.services.indexing.scanner import scan_repository
from app.services.jobs.runner import job_runner
from app.services.parsing.registry import parse_repository
from app.services.retrieval.bm25 import BM25Index, build_documents
from app.services.security.urls import RepoRef
from app.services.sessions import manager, registry
from app.services.sessions.registry import SessionIndex
from app.services.vectorstore.base import build_vector_index

logger = logging.getLogger("gitinsight.pipeline")


class IndexCancelled(Exception):
    pass


def _update(db: Session, row: RepoSession, *, status: str, progress: int, message: str) -> None:
    row.status = status
    row.progress = max(0, min(100, progress))
    row.status_message = message
    row.updated_at = utcnow()
    db.commit()


def _check_cancelled(session_id: str) -> None:
    if job_runner.is_cancelled(session_id):
        raise IndexCancelled()


def _fail(db: Session, session_id: str, message: str) -> None:
    """Mark a session failed and remove all repository artifacts."""
    try:
        db.rollback()
    except Exception:  # pragma: no cover - defensive
        pass
    row = db.get(RepoSession, session_id)
    if row is None or row.status in SessionStatus.TERMINAL:
        return
    manager.purge_workspace(session_id)
    row.status = SessionStatus.FAILED
    row.progress = 100
    row.status_message = "Indexing failed"
    row.error = message
    row.workspace_dir = None
    row.cleaned_at = utcnow()
    row.updated_at = utcnow()
    try:
        db.commit()
    except Exception:  # pragma: no cover - defensive
        db.rollback()
    logger.warning("indexing failed session=%s: %s", session_id, message)


def _safe_stats(scan, parsed, chunks, truncated, embedder, vector_store, graph, warnings) -> dict:
    statistics = parsed.statistics()
    edge_types: dict[str, int] = {}
    for _, _, data in graph.edges(data=True):
        edge_type = data.get("edge_type", "unknown")
        edge_types[edge_type] = edge_types.get(edge_type, 0) + 1
    return {
        "file_count": len(scan.files),
        "total_bytes": scan.total_bytes,
        "languages": scan.languages,
        "skipped": {
            "sensitive": scan.skipped_sensitive,
            "binary": scan.skipped_binary,
            "large": scan.skipped_large,
            "unsupported": scan.skipped_unsupported,
            "symlink": scan.skipped_symlink,
        },
        "scan_truncated": scan.truncated,
        "parser": statistics.get("parser"),
        "symbol_count": statistics.get("symbols"),
        "symbol_types": statistics.get("by_symbol_type"),
        "chunks": len(chunks),
        "chunk_truncated": truncated,
        "embedding": {"backend": embedder.name, "dim": embedder.dim},
        "vector_store": vector_store.backend,
        "graph": {
            "nodes": graph.number_of_nodes(),
            "edges": graph.number_of_edges(),
            "edge_types": dict(sorted(edge_types.items())),
        },
        "indexed_at": iso(utcnow()),
        "warnings": warnings,
    }


def index_session(session_id: str) -> None:
    """Background entry point. Owns its own database session."""
    settings = get_settings()
    db = get_session_factory()()
    started = time.perf_counter()
    row: RepoSession | None = None
    try:
        row = db.get(RepoSession, session_id)
        if row is None:
            logger.warning("index job for missing session %s", session_id)
            return
        if row.status in SessionStatus.TERMINAL or row.status == SessionStatus.READY:
            return

        _check_cancelled(session_id)
        _update(db, row, status=SessionStatus.CLONING, progress=5, message="Cloning repository")

        ref = RepoRef(
            owner=row.repo_owner, name=row.repo_name, canonical_url=row.repo_url
        )
        workspace = manager.session_directory(session_id) / "repo"
        if workspace.exists():
            import shutil

            shutil.rmtree(workspace, ignore_errors=True)
        clone = clone_repository(ref, workspace, branch=row.branch)
        _check_cancelled(session_id)

        row.commit_sha = clone.commit_sha
        row.branch = row.branch or clone.default_branch
        row.workspace_dir = str(clone.repo_root)
        _update(db, row, status=SessionStatus.INDEXING, progress=30, message="Scanning files")

        scan = scan_repository(
            clone.repo_root,
            max_files=settings.max_indexable_files,
            max_file_size_bytes=settings.max_file_size_kb * 1024,
            max_total_bytes=settings.max_total_index_bytes,
        )
        if not scan.files:
            raise RepositoryError(
                "No supported source files were found in this repository.",
                code="repo_empty",
            )
        _check_cancelled(session_id)
        _update(db, row, status=SessionStatus.INDEXING, progress=45, message="Parsing code")

        parsed = parse_repository(scan.files, max_file_bytes=settings.max_file_size_kb * 1024)
        _check_cancelled(session_id)
        _update(db, row, status=SessionStatus.INDEXING, progress=60, message="Chunking code")

        chunks, truncated = chunk_repository(
            session_id, parsed, max_chars=settings.embedding_max_chars
        )
        if not chunks:
            raise RepositoryError(
                "The repository did not contain indexable code.", code="repo_empty"
            )
        _check_cancelled(session_id)
        _update(db, row, status=SessionStatus.INDEXING, progress=72, message="Embedding code")

        embedder_service = build_embedding_service()
        embedder = embedder_service.embedder
        texts = [chunk.embed_text[: settings.embedding_max_chars] for chunk in chunks]
        vectors = embedder_service.embed(texts)
        if vectors.shape[0] != len(chunks):
            raise RepositoryError(
                "Embedding generation returned an unexpected shape.",
                code="embedding_failed",
            )
        _check_cancelled(session_id)
        _update(
            db, row, status=SessionStatus.INDEXING, progress=84, message="Building retrieval index"
        )

        vector_store, vector_warnings = build_vector_index(session_id, chunks, vectors)
        bm25 = BM25Index(build_documents(chunks))
        _check_cancelled(session_id)
        _update(db, row, status=SessionStatus.INDEXING, progress=92, message="Building code graph")

        graph = build_code_graph(parsed)
        graph_summary = summarize_graph(graph, parsed)

        warnings: list[str] = []
        warnings.extend(embedder_service.warnings)
        warnings.extend(vector_warnings)
        if truncated:
            warnings.append(
                f"The repository exceeded the chunk limit; {len(chunks)} chunks were indexed."
            )
        if scan.truncated:
            warnings.append(
                "The repository exceeded file/size limits; some files were not indexed."
            )

        index = SessionIndex(
            session_id=session_id,
            repo_slug=ref.slug,
            repo_owner=ref.owner,
            repo_name=ref.name,
            repo_url=ref.canonical_url,
            repo_root=clone.repo_root,
            parsed=parsed,
            chunks=chunks,
            vectors=vectors,
            vector_store=vector_store,
            bm25=bm25,
            graph=graph,
            graph_summary=graph_summary,
            file_map=parsed.file_map,
            stats={},
            embedder=embedder,
            embedder_name=embedder.name,
            embedding_dim=embedder.dim,
            warnings=warnings,
        )
        index.stats = _safe_stats(
            scan, parsed, chunks, truncated, embedder, vector_store, graph, warnings
        )
        registry.register(index)

        row.status = SessionStatus.READY
        row.progress = 100
        row.status_message = "Ready"
        row.error = None
        row.stats = index.stats
        row.ready_at = utcnow()
        row.updated_at = utcnow()
        db.commit()
        logger.info(
            "session %s ready in %.1fs (%s files, %s chunks, %s embeddings)",
            session_id,
            time.perf_counter() - started,
            len(scan.files),
            len(chunks),
            embedder.name,
        )
    except IndexCancelled:
        logger.info("index job cancelled session=%s", session_id)
        try:
            db.rollback()
        except Exception:
            pass
    except RepositoryError as exc:
        _fail(db, session_id, exc.message)
    except Exception as exc:  # noqa: BLE001 - convert to safe user-facing message
        from app.core.errors import safe_message

        logger.exception("indexing crashed session=%s", session_id)
        _fail(db, session_id, safe_message(exc, "Indexing failed unexpectedly."))
    finally:
        db.close()


def summarize_session_row(row: RepoSession) -> dict:
    """Small helper for logging/tests."""
    return {
        "id": row.id,
        "status": row.status,
        "progress": row.progress,
        "stats": row.stats,
    }
