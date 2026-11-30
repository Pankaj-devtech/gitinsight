"""Workspace dashboard: open a temporary analysis session and manage live sessions."""

from __future__ import annotations

import streamlit as st

from utils import state, ui
from utils.api_client import ApiError

IN_FLIGHT = {"pending", "cloning", "indexing"}
TERMINAL = {"ready", "failed", "expired"}


def _load_capabilities() -> dict:
    if "capabilities" not in st.session_state:
        try:
            st.session_state.capabilities = state.client().capabilities()
        except ApiError as exc:
            st.session_state.capabilities = {}
            st.session_state.capabilities_error = exc.message
    return st.session_state.capabilities


def _status_panel(session_id: str) -> None:
    client = state.client()
    try:
        session = client.get_session(session_id)
    except ApiError as exc:
        if state.handle_auth_error(exc):
            st.rerun()
        if exc.is_expired:
            state.set_active_session(None)
            st.warning(exc.message, icon=":material/hourglass_disabled:")
        else:
            ui.error_box(exc)
        return

    st.session_state.session_cache = session
    status = session["status"]
    repository = session["repository"]
    st.markdown(
        f"**{repository['slug']}** {ui.status_badge(status)}", unsafe_allow_html=True
    )
    st.caption(
        f"Branch {repository.get('branch') or 'default'} · commit "
        f"{(repository.get('commit_sha') or '—')[:10]}"
    )

    if status in IN_FLIGHT:
        st.progress(
            min(100, int(session.get("progress") or 0)) / 100,
            text=session.get("status_message") or "Working…",
        )
    elif status == "ready":
        stats = session.get("stats") or {}
        cols = st.columns(3)
        cols[0].metric("Files", stats.get("file_count", "—"))
        cols[1].metric("Symbols", stats.get("symbol_count", "—"))
        cols[2].metric("Chunks", stats.get("chunks", "—"))
        embedding = (stats.get("embedding") or {}).get("backend", "—")
        vector = stats.get("vector_store", "—")
        ui.muted(
            f"Embeddings: {embedding} · Vector index: {vector} · "
            f"Expires in {ui.format_seconds(session.get('remaining_seconds'))}"
        )
        warnings = session.get("warnings") or []
        if warnings:
            with st.expander(f"Indexing warnings ({len(warnings)})"):
                for warning in warnings:
                    st.write(f"- {warning}")
    elif status == "failed":
        st.error(session.get("error") or "Indexing failed.", icon=":material/error:")
    elif status == "expired":
        st.warning(
            session.get("cleanup_reason") or "This session has expired.",
            icon=":material/hourglass_disabled:",
        )

    return session


@st.fragment(run_every=2.0)
def _poll_status(session_id: str) -> None:
    session = _status_panel(session_id)
    if session and session["status"] in TERMINAL:
        st.rerun(scope="app")


def _open(page: str) -> None:
    st.session_state.page = page
    st.rerun()


def _terminate(session_id: str) -> None:
    try:
        state.client().delete_session(session_id)
    except ApiError as exc:
        if not exc.is_expired:
            ui.error_box(exc)
            return
    state.set_active_session(None)
    st.session_state.pop("capabilities", None)
    st.rerun()


def _session_actions(session: dict) -> None:
    ready = session["status"] == "ready"
    cols = st.columns(5)
    if cols[0].button(
        "Chat",
        icon=":material/forum:",
        use_container_width=True,
        disabled=not ready,
        key=f"chat_{session['id']}",
    ):
        _open("Chat")
    if cols[1].button(
        "Explore",
        icon=":material/account_tree:",
        use_container_width=True,
        disabled=not ready,
        key=f"explore_{session['id']}",
    ):
        _open("Explorer")
    if cols[2].button(
        "Impact",
        icon=":material/difference:",
        use_container_width=True,
        disabled=not ready,
        key=f"impact_{session['id']}",
    ):
        _open("Commit impact")
    if cols[3].button(
        "Health",
        icon=":material/monitor_heart:",
        use_container_width=True,
        disabled=not ready,
        key=f"health_{session['id']}",
    ):
        _open("Code health")
    if cols[4].button(
        "Terminate",
        icon=":material/stop_circle:",
        use_container_width=True,
        key=f"stop_{session['id']}",
    ):
        _terminate(session["id"])


def render() -> None:
    ui.inject_theme()
    client = state.client()

    try:
        capabilities = _load_capabilities()
        listing = client.list_sessions()
        metrics = client.metrics()
    except ApiError as exc:
        if state.handle_auth_error(exc):
            st.rerun()
        ui.error_box(exc)
        return

    user = st.session_state.get("user") or {}
    llm = capabilities.get("llm", {})
    limits = capabilities.get("limits", {})
    st.markdown(
        '<div class="gi-hero"><h1>Analysis workspace</h1>'
        f"<p>Signed in as <b>{user.get('email', '')}</b>. Open a temporary session for a public "
        "GitHub repository, then explore, question and audit it.</p></div>",
        unsafe_allow_html=True,
    )

    active = listing.get("active_count", 0)
    max_active = limits.get("max_active_sessions_per_user", "—")
    process = metrics.get("process", {})
    cols = st.columns(4)
    cards = [
        (
            "Active sessions",
            f"{active} / {max_active}",
            "Temporary indexing sessions",
        ),
        (
            "AI mode",
            "Hosted LLM" if llm.get("ai_enabled") else "Extractive",
            llm.get("active", "—"),
        ),
        (
            "In-memory indexes",
            process.get("in_memory_indexes", 0),
            ui.human_bytes(process.get("approximate_index_bytes", 0)),
        ),
        (
            "Session TTL",
            f"{limits.get('session_inactivity_minutes', '—')} min",
            f"max {limits.get('session_max_lifetime_minutes', '—')} min",
        ),
    ]
    for column, (label, value, hint) in zip(cols, cards, strict=False):
        column.markdown(ui.metric_card(label, value, hint), unsafe_allow_html=True)

    if not llm.get("ai_enabled"):
        st.info(
            "No LLM API key is configured on the backend. Chat runs in deterministic extractive "
            "mode; all other analysis features work normally.",
            icon=":material/info:",
        )

    st.markdown("")
    left, right = st.columns([1.05, 1], gap="large")

    with left:
        with st.container(border=True):
            st.markdown("#### Start a new analysis")
            with st.form("create_session_form"):
                repo_url = st.text_input(
                    "Public GitHub repository URL",
                    value=st.session_state.get("last_repo_url", ""),
                    placeholder="https://github.com/owner/repository",
                    help="Only public https://github.com/owner/repo URLs are accepted.",
                )
                branch = st.text_input(
                    "Branch (optional)", placeholder="main", help="Leave empty for the default branch."
                )
                submitted = st.form_submit_button(
                    "Index repository",
                    type="primary",
                    icon=":material/rocket_launch:",
                    use_container_width=True,
                )
            if submitted:
                if not repo_url.strip():
                    st.warning("Enter a GitHub repository URL.")
                else:
                    try:
                        session = client.create_session(repo_url.strip(), branch.strip() or None)
                    except ApiError as exc:
                        ui.error_box(exc)
                    else:
                        state.set_active_session(session)
                        st.session_state.last_repo_url = repo_url.strip()
                        st.rerun()
            ui.muted(
                "The repository is cloned into an isolated temporary workspace and deleted when "
                "the session expires, is terminated, or the backend restarts."
            )

        st.markdown("#### Recent sessions")
        sessions = listing.get("sessions", [])
        if not sessions:
            ui.muted("No sessions yet. Start your first analysis above.")
        else:
            ready_sessions = {
                f"{item['repository']['slug']} · {item['id'][:8]}": item
                for item in sessions
                if item["status"] == "ready"
            }
            if ready_sessions:
                choice = st.selectbox(
                    "Open a ready session", list(ready_sessions), key="session_picker"
                )
                col_a, col_b = st.columns(2)
                if col_a.button(
                    "Activate session",
                    icon=":material/open_in_new:",
                    use_container_width=True,
                ):
                    selected = ready_sessions[choice]
                    state.set_active_session(selected)
                    st.rerun()
                if col_b.button(
                    "Terminate selected",
                    icon=":material/stop_circle:",
                    use_container_width=True,
                ):
                    _terminate(ready_sessions[choice]["id"])

            rows = []
            for item in sessions:
                rows.append(
                    {
                        "Repository": item["repository"]["slug"],
                        "Status": item["status"],
                        "Branch": item["repository"].get("branch") or "default",
                        "Created": (item.get("created_at") or "")[:19].replace("T", " "),
                        "Remaining": ui.format_seconds(item.get("remaining_seconds")),
                    }
                )
            st.dataframe(rows, use_container_width=True, hide_index=True)

    with right:
        with st.container(border=True):
            st.markdown("#### Active session")
            session_id = state.active_session_id()
            if not session_id:
                ui.muted(
                    "No active session. Index a repository or activate a ready session to begin."
                )
            else:
                session = st.session_state.get("session_cache")
                if not session or session.get("id") != session_id:
                    try:
                        session = client.get_session(session_id)
                        st.session_state.session_cache = session
                    except ApiError as exc:
                        if exc.is_expired:
                            state.set_active_session(None)
                            st.warning(exc.message, icon=":material/hourglass_disabled:")
                        else:
                            ui.error_box(exc)
                        session = None
                if session:
                    if session["status"] in IN_FLIGHT:
                        _poll_status(session_id)
                    else:
                        _status_panel(session_id)
                    st.divider()
                    _session_actions(session)

        with st.container(border=True):
            st.markdown("#### Privacy by design")
            privacy = capabilities.get("privacy", {})
            st.markdown(
                f"{ui.badge('No code persisted')} {ui.badge('Isolated per user', 'muted')} "
                f"{ui.badge('Auto-expiring', 'muted')}",
                unsafe_allow_html=True,
            )
            st.caption(
                privacy.get("note")
                or "Repository code, chunks, embeddings and indexes are never permanently stored."
            )
            st.markdown(
                "Sessions expire after "
                f"**{limits.get('session_inactivity_minutes', 30)} minutes of inactivity** or "
                f"**{limits.get('session_max_lifetime_minutes', 120)} minutes total**, "
                "whichever comes first. You can terminate a session at any time."
            )
