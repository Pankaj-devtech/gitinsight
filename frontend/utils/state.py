"""Streamlit session-state helpers.

Only an API token and transient UI state live here. Repository code, prompts and chat content are
not written to disk by the frontend.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from utils.api_client import ApiError, GitInsightClient

_DEFAULTS: dict[str, Any] = {
    "token": None,
    "user": None,
    "session_id": None,
    "session_cache": None,
    "messages": {},
    "page": "Dashboard",
    "auth_error": None,
    "last_repo_url": "",
}


def init_state() -> None:
    for key, value in _DEFAULTS.items():
        st.session_state.setdefault(key, value)


def set_auth(payload: dict) -> None:
    st.session_state.token = payload["access_token"]
    st.session_state.user = payload.get("user")
    st.session_state.auth_error = None


def clear_auth() -> None:
    st.session_state.token = None
    st.session_state.user = None
    st.session_state.session_id = None
    st.session_state.session_cache = None
    st.session_state.messages = {}
    st.session_state.auth_error = None
    st.session_state.page = "Dashboard"


def is_authenticated() -> bool:
    return bool(st.session_state.get("token"))


def client() -> GitInsightClient:
    return GitInsightClient(token=st.session_state.get("token"))


def handle_auth_error(exc: ApiError) -> bool:
    """Clear local auth if the backend rejected the token. Returns True if handled."""
    if exc.is_auth_error:
        clear_auth()
        st.session_state.auth_error = "Your session has expired. Please sign in again."
        return True
    return False


def active_session_id() -> str | None:
    return st.session_state.get("session_id")


def set_active_session(session: dict | None) -> None:
    if session is None:
        st.session_state.session_id = None
        st.session_state.session_cache = None
        return
    st.session_state.session_id = session["id"]
    st.session_state.session_cache = session


def chat_history(session_id: str) -> list[dict]:
    return st.session_state.messages.setdefault(session_id, [])


def clear_chat(session_id: str) -> None:
    st.session_state.messages.pop(session_id, None)
