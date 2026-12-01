"""GitInsight — AI codebase intelligence for public GitHub repositories.

Streamlit frontend. All authentication, cloning, parsing, retrieval, analysis and LLM calls are
performed by the FastAPI backend; this app only holds an API token and transient UI state.
"""

from __future__ import annotations

import streamlit as st

st.set_page_config(
    page_title="GitInsight",
    page_icon=":material/travel_explore:",
    layout="wide",
    initial_sidebar_state="expanded",
)

from utils import state, ui  # noqa: E402
from utils.api_client import ApiError  # noqa: E402
from views import auth, chat, dashboard, explorer, health, impact, pr_review  # noqa: E402

PAGES = {
    "Dashboard": dashboard.render,
    "Chat": chat.render,
    "Explorer": explorer.render,
    "Commit impact": impact.render,
    "Code health": health.render,
    "PR review": pr_review.render,
}


def _load_capabilities() -> dict:
    if "capabilities" not in st.session_state:
        try:
            st.session_state.capabilities = state.client().capabilities()
        except ApiError as exc:
            st.session_state.capabilities = {}
            st.session_state.capabilities_error = exc.message
    return st.session_state.capabilities


def _refresh_active_session() -> None:
    session_id = state.active_session_id()
    if not session_id:
        return
    cached = st.session_state.get("session_cache")
    if cached and cached.get("id") == session_id:
        return
    try:
        st.session_state.session_cache = state.client().get_session(session_id)
    except ApiError as exc:
        if state.handle_auth_error(exc):
            st.rerun()
        if exc.is_expired:
            state.set_active_session(None)
        else:
            st.session_state.session_cache = cached


def _sidebar() -> str:
    user = st.session_state.get("user") or {}
    with st.sidebar:
        st.markdown('<div class="gi-brand">GitInsight</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="gi-sub">AI codebase intelligence</div>', unsafe_allow_html=True
        )
        st.markdown("")
        page = st.radio(
            "Navigate",
            list(PAGES),
            key="page",
            label_visibility="collapsed",
        )
        st.divider()

        session = st.session_state.get("session_cache") or {}
        if session:
            repository = session.get("repository") or {}
            st.caption("ACTIVE SESSION")
            st.markdown(
                f"**{repository.get('slug', 'repository')}**  \n"
                f"{ui.status_badge(session.get('status', 'unknown'))}",
                unsafe_allow_html=True,
            )
            st.caption(
                f"Expires in {ui.format_seconds(session.get('remaining_seconds'))}"
            )
            if st.button(
                "Terminate session",
                icon=":material/stop_circle:",
                use_container_width=True,
            ):
                try:
                    state.client().delete_session(session["id"])
                except ApiError as exc:
                    if not exc.is_expired:
                        ui.error_box(exc)
                state.set_active_session(None)
                st.session_state.pop("capabilities", None)
                st.rerun()
        else:
            st.caption("No active session. Open one from the dashboard.")

        st.divider()
        st.caption(f"Signed in as {user.get('email', 'user')}")
        if st.button("Sign out", icon=":material/logout:", use_container_width=True):
            try:
                state.client().logout()
            except ApiError:
                pass
            state.clear_auth()
            st.session_state.pop("capabilities", None)
            st.rerun()

        st.markdown("")
        st.caption(
            "Repository code and embeddings live only in temporary sessions and are deleted "
            "on expiry, termination or backend restart."
        )
        st.caption("v2.0.0 · free-tier deployment")
    return page


def main() -> None:
    state.init_state()
    if not state.is_authenticated():
        auth.render()
        return

    try:
        _load_capabilities()
        _refresh_active_session()
    except ApiError as exc:
        if state.handle_auth_error(exc):
            st.rerun()
        ui.error_box(exc)

    page = _sidebar()
    render = PAGES.get(page, dashboard.render)
    render()


main()
