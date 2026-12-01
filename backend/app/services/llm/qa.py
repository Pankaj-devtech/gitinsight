"""Grounded codebase question answering."""

from __future__ import annotations

import re

from app.config import get_settings
from app.logging_config import logger
from app.services.llm.base import LLMProvider, Message, get_llm_provider
from app.services.llm.prompts import NO_CONTEXT_ANSWER, build_qa_messages
from app.services.retrieval.pipeline import retrieve

_MARKER_RE = re.compile(r"\[(C\d+)\]")


def _citation_payload(citation, cited_markers: set[str]) -> dict:
    return {
        "marker": citation.marker,
        "file_path": citation.file_path,
        "symbol": citation.symbol,
        "symbol_type": citation.symbol_type,
        "qualname": citation.qualname,
        "start_line": citation.start_line,
        "end_line": citation.end_line,
        "score": citation.score,
        "preview": citation.preview,
        "cited_in_answer": citation.marker in cited_markers,
    }


def answer_question(
    session_index,
    question: str,
    *,
    history: list[dict] | None = None,
    provider: LLMProvider | None = None,
) -> dict:
    settings = get_settings()
    outcome = retrieve(session_index, question, session_index.embedder)
    warnings = list(outcome.warnings)

    if not outcome.context.citations:
        return {
            "answer": NO_CONTEXT_ANSWER,
            "citations": [],
            "provider": "none",
            "model": "none",
            "grounded": False,
            "retrieval_mode": outcome.mode,
            "retrieval": {
                "dense_hits": outcome.dense_hits,
                "sparse_hits": outcome.sparse_hits,
                "context_chars": 0,
            },
            "warnings": warnings,
            "latency_ms": 0,
        }

    llm, provider_warnings = (provider, []) if provider else get_llm_provider()
    warnings.extend(provider_warnings)
    messages: list[Message] = build_qa_messages(
        repo_slug=session_index.repo_slug,
        context_text=outcome.context.text,
        question=question,
        history=history,
    )
    result = llm.complete(
        messages,
        max_tokens=settings.llm_max_output_tokens,
        temperature=0.1,
    )
    warnings.extend(result.warnings)
    cited_markers = set(_MARKER_RE.findall(result.text))
    if not cited_markers:
        warnings.append("The model did not include citation markers in its answer.")
    logger.info(
        "qa session=%s provider=%s retrieval=%s context_chars=%s",
        session_index.session_id,
        result.provider,
        outcome.mode,
        outcome.context.char_count,
    )
    return {
        "answer": result.text or NO_CONTEXT_ANSWER,
        "citations": [
            _citation_payload(citation, cited_markers)
            for citation in outcome.context.citations
        ],
        "provider": result.provider,
        "model": result.model,
        "grounded": bool(outcome.context.citations),
        "retrieval_mode": outcome.mode,
        "retrieval": {
            "dense_hits": outcome.dense_hits,
            "sparse_hits": outcome.sparse_hits,
            "context_chars": outcome.context.char_count,
        },
        "warnings": warnings,
        "latency_ms": result.latency_ms,
    }
