from fastapi import APIRouter, BackgroundTasks, HTTPException

from app.core import job_store
from app.models.schemas import IngestRequest, IngestResponse, StatusResponse
from app.services.chunking_service import chunk_file
from app.services.embedding_service import embed_texts
from app.services.repo_service import DATA_DIR, clone_repository, repo_id_for
from app.services.vectorstore_service import upsert_chunks
from app.utils.file_filters import iter_source_files

router = APIRouter(prefix="/repos", tags=["repos"])


def _run_ingestion(repo_id: str, url: str) -> None:
    try:
        job_store.set_status(repo_id, "indexing")
        _, dest = clone_repository(url)

        chunks = []
        for path in iter_source_files(dest):
            chunks.extend(chunk_file(path, dest))

        if chunks:
            embeddings = embed_texts([c["content"] for c in chunks])
            upsert_chunks(repo_id, chunks, embeddings)

        job_store.set_status(repo_id, "ready")
    except Exception as exc:
        job_store.set_status(repo_id, "failed", error=str(exc))


@router.post("/ingest", response_model=IngestResponse)
def ingest_repo(payload: IngestRequest, background_tasks: BackgroundTasks) -> IngestResponse:
    repo_id = repo_id_for(payload.repo_url)
    dest = DATA_DIR / repo_id

    if dest.exists():
        # Already cloned in a previous run; trust it's indexed rather than
        # re-embedding. A manifest/checksum would make this more robust.
        job_store.set_status(repo_id, "ready")
        return IngestResponse(repo_id=repo_id, status="ready")

    job_store.set_status(repo_id, "pending")
    background_tasks.add_task(_run_ingestion, repo_id, payload.repo_url)
    return IngestResponse(repo_id=repo_id, status="pending")


@router.get("/{repo_id}/status", response_model=StatusResponse)
def get_ingest_status(repo_id: str) -> StatusResponse:
    record = job_store.get_status(repo_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown repo_id")
    return StatusResponse(repo_id=repo_id, **record)
