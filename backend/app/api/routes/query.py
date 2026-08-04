from fastapi import APIRouter, HTTPException

from app.core import job_store
from app.models.schemas import QueryRequest, QueryResponse
from app.services.rag_service import answer_question

router = APIRouter(tags=["query"])


@router.post("/query", response_model=QueryResponse)
def query_repo(payload: QueryRequest) -> QueryResponse:
    record = job_store.get_status(payload.repo_id)
    if record is None or record["status"] != "ready":
        raise HTTPException(status_code=400, detail="Repo is not indexed and ready yet")

    try:
        result = answer_question(payload.repo_id, payload.question)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Couldn't reach the language model. Make sure Ollama is running.",
        ) from exc

    return QueryResponse(**result)
