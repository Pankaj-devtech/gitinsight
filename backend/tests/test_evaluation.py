"""Retrieval quality regression guard.

Runs the offline benchmark over this repository's own backend package and asserts baseline
retrieval quality. The test forces the hashing embedding backend and the numpy vector store so the
numbers are deterministic regardless of which optional ML extras are installed.
"""

from __future__ import annotations

from pathlib import Path

from app.config import get_settings
from evaluation.run_eval import build_report

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_rag_evaluation_baseline(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BACKEND", "hashing")
    monkeypatch.setenv("VECTOR_STORE", "numpy")
    get_settings.cache_clear()
    try:
        report = build_report(BACKEND_ROOT / "app", BACKEND_ROOT / "evaluation" / "queries.json")
    finally:
        get_settings.cache_clear()

    summary = report["summary"]

    assert report["queries"] == 24
    assert report["corpus"]["files"] > 30
    assert summary["sparse"]["hit@5"] >= 0.9
    assert summary["hybrid"]["hit@8"] >= 0.9
    assert summary["hybrid_citation_accuracy"] >= 0.9
