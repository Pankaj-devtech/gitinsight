import os
import shutil
import stat

from fastapi import APIRouter, BackgroundTasks, HTTPException
from git.exc import GitCommandError

from app.core import job_store
from app.models.schemas import IngestRequest, IngestResponse, StatusResponse
from app.services.chunking_service import chunk_file
from app.services.embedding_service import embed_texts
from app.services.repo_service import DATA_DIR, clone_repository, repo_id_for
from app.services.vectorstore_service import delete_repo, has_chunks, upsert_chunks
from app.utils.file_filters import iter_source_files

router = APIRouter(prefix="/repos", tags=["repos"])

# Bounds worst-case indexing time on CPU-only hardware: ~120 files took 184s
# to embed in testing, so 400 files caps a single ingestion around ~10 minutes
# instead of running unbounded on an unexpectedly huge repo.
MAX_FILES = 400


def _friendly_error(exc: Exception) -> str:
    if isinstance(exc, GitCommandError):
        stderr = (exc.stderr or "").lower()
        if "not found" in stderr:
            return (
                "Repository not found. It may not exist, or it may be private -- "
                "GitInsight only supports public GitHub repositories."
            )
        if "could not resolve host" in stderr or "unable to access" in stderr:
            return "Network error while cloning. Check the URL and try again."
        if "terminal prompts disabled" in stderr or "authentication" in stderr:
            return "Could not access this repository -- it may require authentication."
        return "Failed to clone the repository. Double-check the URL and try again."
    return "Something went wrong while indexing this repository."


def _run_ingestion(repo_id: str, url: str) -> None:
    try:
        job_store.set_status(repo_id, "indexing")
        _, dest = clone_repository(url)

        all_files = list(iter_source_files(dest))
        truncated = len(all_files) > MAX_FILES
        files_to_process = all_files[:MAX_FILES]

        chunks = []
        for path in files_to_process:
            chunks.extend(chunk_file(path, dest))

        if not chunks:
            job_store.set_status(
                repo_id, "empty", note="No indexable source files were found in this repository."
            )
            return

        embeddings = embed_texts([c["content"] for c in chunks])
        upsert_chunks(repo_id, chunks, embeddings)

        note = None
        if truncated:
            note = (
                f"Indexed {len(files_to_process)} of {len(all_files)} files "
                f"(capped at {MAX_FILES} to keep indexing time reasonable)."
            )
        job_store.set_status(repo_id, "ready", note=note)
    except Exception as exc:
        job_store.set_status(repo_id, "failed", error=_friendly_error(exc))


@router.post("/ingest", response_model=IngestResponse)
def ingest_repo(payload: IngestRequest, background_tasks: BackgroundTasks) -> IngestResponse:
    repo_id = repo_id_for(payload.repo_url)
    dest = DATA_DIR / repo_id

    if dest.exists():
        # Already cloned in a previous run -- check whether it actually has
        # indexed vectors rather than assuming "cloned" means "ready", since
        # a prior run could have found zero indexable files.
        if has_chunks(repo_id):
            job_store.set_status(repo_id, "ready")
            return IngestResponse(repo_id=repo_id, status="ready")
        job_store.set_status(
            repo_id, "empty", note="No indexable source files were found in this repository."
        )
        return IngestResponse(repo_id=repo_id, status="empty")

    job_store.set_status(repo_id, "pending")
    background_tasks.add_task(_run_ingestion, repo_id, payload.repo_url)
    return IngestResponse(repo_id=repo_id, status="pending")


@router.get("/{repo_id}/status", response_model=StatusResponse)
def get_ingest_status(repo_id: str) -> StatusResponse:
    record = job_store.get_status(repo_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown repo_id")
    return StatusResponse(repo_id=repo_id, **record)


def _force_remove(func, path, exc) -> None:
    # Git marks packed object files read-only; shutil.rmtree can't delete
    # those on Windows without clearing the attribute first.
    os.chmod(path, stat.S_IWRITE)
    func(path)


@router.delete("/{repo_id}", response_model=IngestResponse)
def delete_repo_endpoint(repo_id: str) -> IngestResponse:
    dest = DATA_DIR / repo_id
    if dest.exists():
        shutil.rmtree(dest, onexc=_force_remove)
    delete_repo(repo_id)
    job_store.clear_status(repo_id)
    return IngestResponse(repo_id=repo_id, status="deleted")
