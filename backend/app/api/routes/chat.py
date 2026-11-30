"""Grounded repository Q&A."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import get_owned_session, require_ready
from app.core.rate_limit import user_rate_limit
from app.db.models import RepoSession, User
from app.db.session import get_db
from app.models.schemas import ChatRequest, ChatResponse
from app.services.llm.qa import answer_question
from app.services.sessions.access import load_index

router = APIRouter(prefix="/sessions", tags=["chat"])

_chat_limit = user_rate_limit("rate_limit_chat_per_minute")


@router.post("/{session_id}/chat", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    repo_session: RepoSession = Depends(get_owned_session),
    _user: User = Depends(_chat_limit),
    db: Session = Depends(get_db),
) -> dict:
    require_ready(repo_session)
    index = load_index(db, repo_session)
    history = [turn.model_dump() for turn in payload.history]
    return answer_question(
        index,
        payload.question.strip(),
        history=history,
    )
