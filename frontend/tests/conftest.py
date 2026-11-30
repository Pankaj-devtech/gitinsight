"""Shared fixtures for frontend tests.

The Streamlit app is exercised with Streamlit's own ``AppTest`` harness. API calls are replaced by
``FakeClient`` so page rendering and interactions are deterministic and require no backend, network
or repository clone.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

FRONTEND_ROOT = Path(__file__).resolve().parents[1]
if str(FRONTEND_ROOT) not in sys.path:
    sys.path.insert(0, str(FRONTEND_ROOT))

SESSION_ID = "11111111-2222-3333-4444-555555555555"

CAPABILITIES = {
    "llm": {"active": "extractive", "ai_enabled": False},
    "github": {"pr_comment_posting": False},
    "limits": {
        "max_active_sessions_per_user": 2,
        "session_inactivity_minutes": 30,
        "session_max_lifetime_minutes": 120,
    },
    "privacy": {"note": "No repository code is persisted."},
}

SESSION = {
    "id": SESSION_ID,
    "status": "ready",
    "progress": 100,
    "status_message": "Ready",
    "repository": {
        "slug": "octo/demo",
        "owner": "octo",
        "name": "demo",
        "url": "https://github.com/octo/demo",
        "branch": "main",
        "commit_sha": "abcdef1234567890",
    },
    "remaining_seconds": 1200,
    "stats": {
        "file_count": 12,
        "symbol_count": 30,
        "chunks": 44,
        "embedding": {"backend": "hashing"},
        "vector_store": "numpy",
    },
    "warnings": [],
    "error": None,
}

OVERVIEW = {
    "repository": SESSION["repository"],
    "stats": SESSION["stats"],
    "languages": {"python": 10, "markdown": 2},
    "warnings": [],
    "graph": {
        "nodes": 30,
        "edges": 40,
        "node_types": {"function": 20, "class": 10},
        "edge_types": {"calls": 25, "contains": 15},
        "entry_points": [{"label": "main", "file_path": "app/main.py"}],
        "hubs": [
            {"label": "main", "type": "function", "file_path": "app/main.py", "degree": 6}
        ],
        "cycles": [],
        "call_graph_note": "Name-resolved call graph.",
    },
}

FILES = {
    "total": 1,
    "files": [
        {
            "path": "app/main.py",
            "language": "python",
            "line_count": 20,
            "symbol_count": 2,
            "is_test": False,
            "size_bytes": 400,
        }
    ],
}

SYMBOLS = {
    "total": 1,
    "symbols": [
        {
            "name": "main",
            "qualname": "main",
            "symbol_type": "function",
            "file_path": "app/main.py",
            "language": "python",
            "start_line": 1,
            "end_line": 20,
            "signature": "def main() -> None",
            "docstring": "Entry point.",
            "is_async": False,
            "branch_count": 1,
        }
    ],
}

GRAPH = {
    "nodes": [
        {
            "id": "app/main.py::main",
            "label": "main",
            "type": "function",
            "file_path": "app/main.py",
            "degree": 1,
        },
        {
            "id": "app/main.py",
            "label": "app/main.py",
            "type": "file",
            "file_path": "app/main.py",
            "degree": 1,
        },
    ],
    "edges": [
        {
            "source": "app/main.py",
            "target": "app/main.py::main",
            "type": "contains",
        }
    ],
    "note": "Best-effort graph.",
}

COMMITS = [
    {
        "sha": "abcdef1234567890",
        "short_sha": "abcdef12",
        "summary": "Initial commit",
        "author": "Octo",
        "authored_at": "2026-01-01T00:00:00+00:00",
        "parents": [],
    }
]

CHAT_RESPONSE = {
    "answer": "Authentication is handled in app/auth.py [1].",
    "grounded": True,
    "provider": "extractive",
    "model": "deterministic-extractive",
    "retrieval_mode": "hybrid",
    "retrieval": {"dense_hits": 5, "sparse_hits": 4},
    "latency_ms": 12,
    "warnings": [],
    "citations": [
        {
            "marker": "[1]",
            "file_path": "app/auth.py",
            "start_line": 10,
            "symbol_type": "function",
            "qualname": "authenticate",
            "score": 0.91,
            "preview": "def authenticate(token: str) -> bool:",
        }
    ],
}

IMPACT = {
    "commit": {"sha": "abcdef1234567890", "diff_excerpt": "+ added line"},
    "risk": {
        "level": "moderate",
        "score": 38,
        "factors": [
            {
                "factor": "changed_files",
                "raw": 3,
                "contribution": 20,
                "explanation": "Three files changed.",
            }
        ],
        "limitations": "Heuristic score, not a defect probability.",
    },
    "summary": {
        "changed_files": 3,
        "changed_symbols": 2,
        "direct_dependents": 1,
        "indirect_dependents": 0,
        "affected_files": 1,
        "related_tests": 0,
    },
    "changed_files": [
        {
            "path": "app/auth.py",
            "change_type": "modified",
            "added": 10,
            "removed": 2,
            "indexed": True,
        }
    ],
    "changed_symbols": [
        {
            "qualname": "authenticate",
            "symbol_type": "function",
            "file_path": "app/auth.py",
            "confidence": "high",
        }
    ],
    "direct_dependents": [
        {
            "label": "login",
            "type": "function",
            "file_path": "app/login.py",
            "via": "calls",
        }
    ],
    "affected_files": ["app/login.py"],
    "related_tests": [],
    "warnings": [],
}

HEALTH = {
    "generated_at": "2026-01-01T00:00:00+00:00",
    "summary": {
        "static_findings": 1,
        "security_findings": 0,
        "complex_functions": 1,
        "test_files": 1,
        "test_presence_ratio": 0.1,
    },
    "severity_counts": {"medium": 1},
    "complexity": {
        "average": 3.2,
        "top": [
            {
                "qualname": "main",
                "file_path": "app/main.py",
                "line": 1,
                "complexity": 12,
                "rank": "C",
            }
        ],
    },
    "risk_indicators": [
        {"severity": "medium", "indicator": "complex_function", "detail": "main is complex."}
    ],
    "findings": [
        {
            "severity": "medium",
            "tool": "ruff",
            "rule": "F401",
            "file_path": "app/main.py",
            "line": 3,
            "message": "Unused import.",
        }
    ],
    "tools": {
        "ruff": {"available": True, "error": None, "count": 1, "duration_ms": 10},
    },
    "duplicates": [],
    "notes": ["Static analysis only."],
    "warnings": [],
    "graph": {"cycles": []},
}

PR_REVIEW = {
    "pull_request": {
        "number": 7,
        "title": "Improve auth",
        "author": "octo",
        "base_branch": "main",
        "head_branch": "auth",
        "additions": 10,
        "deletions": 2,
        "changed_files": 1,
        "html_url": "https://github.com/octo/demo/pull/7",
    },
    "counts": {"high": 0, "medium": 1, "low": 0, "info": 0},
    "findings": [
        {
            "severity": "medium",
            "category": "security",
            "source": "static",
            "rule": "tls_verify",
            "file_path": "app/auth.py",
            "line": 10,
            "confidence": "medium",
            "description": "TLS verification disabled.",
            "evidence": "verify=False",
            "evidence_verified": True,
            "suggestion": "Enable TLS verification.",
        }
    ],
    "files_analyzed": [
        {
            "path": "app/auth.py",
            "change_type": "modified",
            "added": 10,
            "removed": 2,
            "has_patch": True,
        }
    ],
    "ai_summary": "One security finding.",
    "provider": "extractive",
    "model": "deterministic-extractive",
    "retrieval": {"retrieval_mode": "hybrid"},
    "warnings": [],
}


class FakeClient:
    """Minimal stand-in for ``GitInsightClient`` used by the UI tests."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def _record(self, name: str, value):
        self.calls.append(name)
        return value

    def capabilities(self):
        return self._record("capabilities", CAPABILITIES)

    def metrics(self):
        return self._record(
            "metrics",
            {
                "process": {"in_memory_indexes": 1, "approximate_index_bytes": 2048},
            },
        )

    def list_sessions(self):
        return self._record("list_sessions", {"sessions": [SESSION], "active_count": 1})

    def create_session(self, repo_url: str, branch: str | None = None):
        return self._record("create_session", SESSION)

    def get_session(self, session_id: str):
        return self._record("get_session", SESSION)

    def delete_session(self, session_id: str):
        return self._record("delete_session", {})

    def chat(self, session_id: str, question: str, history: list[dict]):
        return self._record("chat", CHAT_RESPONSE)

    def overview(self, session_id: str):
        return self._record("overview", OVERVIEW)

    def files(self, session_id: str, **kwargs):
        return self._record("files", FILES)

    def file_content(self, session_id: str, path: str):
        return self._record(
            "file_content",
            {
                "path": path,
                "language": "python",
                "line_count": 2,
                "content": "def main() -> None:\n    pass\n",
                "truncated": False,
            },
        )

    def symbols(self, session_id: str, query: str):
        return self._record("symbols", SYMBOLS)

    def graph(self, session_id: str, max_nodes: int = 150):
        return self._record("graph", GRAPH)

    def commits(self, session_id: str, limit: int = 25):
        return self._record("commits", COMMITS)

    def impact(self, session_id: str, commit_sha: str):
        return self._record("impact", IMPACT)

    def health(self, session_id: str, *, refresh: bool = False):
        return self._record("health", HEALTH)

    def review_pull_request(self, session_id: str, number: int):
        return self._record("pr_review", PR_REVIEW)

    def comment_on_pull_request(self, session_id: str, number: int, comment: str):
        return self._record("pr_comment", {"html_url": "https://github.com/octo/demo/pull/7"})


@pytest.fixture
def fake_client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def app_test(monkeypatch, fake_client):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr("utils.state.client", lambda: fake_client)

    def _run(page: str, *, authenticated: bool = True) -> AppTest:
        at = AppTest.from_file(str(FRONTEND_ROOT / "streamlit_app.py"), default_timeout=120)
        if authenticated:
            at.session_state["token"] = "test-token"
            at.session_state["user"] = {"email": "user@example.com"}
            at.session_state["session_id"] = SESSION_ID
            at.session_state["session_cache"] = SESSION
            at.session_state["page"] = page
        else:
            at.session_state["page"] = "Dashboard"
        at.run()
        return at

    return _run
