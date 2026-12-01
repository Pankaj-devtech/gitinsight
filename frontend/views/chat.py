"""Grounded chat over the active repository session."""

from __future__ import annotations

import streamlit as st

from utils import state, ui
from utils.api_client import ApiError

EXAMPLES = [
    ("How does authentication work in this repository?", ":material/lock:"),
    ("Where is the main entry point and what does it call?", ":material/login:"),
    ("Explain the data model and its relationships.", ":material/schema:"),
    ("What are the riskiest parts of the codebase?", ":material/warning:"),
]


def _submit(session_id: str, question: str) -> None:
    client = state.client()
    messages = state.chat_history(session_id)
    history = [
        {"role": message["role"], "content": message["content"]}
        for message in messages
        if message["role"] in {"user", "assistant"}
    ][-10:]
    try:
        response = client.chat(session_id, question, history)
    except ApiError as exc:
        if state.handle_auth_error(exc):
            st.rerun()
        if exc.is_expired:
            state.set_active_session(None)
            st.warning(exc.message, icon=":material/hourglass_disabled:")
            st.stop()
        ui.error_box(exc)
        return
    messages.append({"role": "user", "content": question})
    messages.append(
        {
            "role": "assistant",
            "content": response.get("answer") or "No answer was produced.",
            "response": response,
        }
    )


def _render_citations(response: dict) -> None:
    citations = response.get("citations") or []
    if not citations:
        return
    with st.expander(f"Sources ({len(citations)})", expanded=False):
        for citation in citations:
            marker = citation.get("marker", "")
            location = f"{citation.get('file_path')}:{citation.get('start_line')}"
            st.markdown(
                f'<div class="gi-citation"><code>{marker}</code> '
                f"<b>{location}</b> · {citation.get('symbol_type', '')} "
                f"<code>{citation.get('qualname', '')}</code> "
                f'<span class="gi-muted">score {citation.get("score", 0):.3f}</span></div>',
                unsafe_allow_html=True,
            )
            preview = (citation.get("preview") or "").strip()
            if preview:
                st.code(preview, language=None)


def _render_message(message: dict) -> None:
    role = message["role"]
    with st.chat_message(role, avatar=None):
        st.markdown(message["content"])
        if role != "assistant":
            return
        response = message.get("response") or {}
        retrieval = response.get("retrieval") or {}
        provider = response.get("provider", "unknown")
        st.caption(
            f"{response.get('retrieval_mode', 'hybrid')} retrieval · "
            f"{retrieval.get('dense_hits', 0)} dense / {retrieval.get('sparse_hits', 0)} sparse hits · "
            f"{response.get('latency_ms', 0)} ms · {provider}"
        )
        if not response.get("grounded", False):
            st.warning(
                "This answer is not grounded in retrieved repository code.",
                icon=":material/report:",
            )
        _render_citations(response)
        for warning in response.get("warnings") or []:
            st.caption(f":material/info: {warning}")


def render() -> None:
    ui.inject_theme()
    session_id = state.active_session_id()
    session = st.session_state.get("session_cache") or {}

    if not session_id:
        st.info(
            "Open an analysis session from the dashboard before asking questions.",
            icon=":material/travel_explore:",
        )
        return
    if session.get("status") != "ready":
        st.info("This session is still being prepared. Return to the dashboard to check progress.")
        return

    pending = st.session_state.pop("pending_question", None)
    if pending:
        _submit(session_id, pending)
        st.rerun()

    repository = session.get("repository") or {}
    header_left, header_right = st.columns([4, 1])
    with header_left:
        st.markdown(f"### Chat · {repository.get('slug', 'repository')}")
        ui.muted(
            "Answers are generated only from retrieved repository chunks. Citations are built "
            "server-side; verify important details in the source."
        )
    with header_right:
        if st.button(
            "Clear chat",
            icon=":material/delete_sweep:",
            use_container_width=True,
        ):
            state.clear_chat(session_id)
            st.rerun()

    capabilities = st.session_state.get("capabilities") or {}
    llm = capabilities.get("llm") or {}
    st.caption(ui.provider_note(llm.get("active", "extractive")))

    messages = state.chat_history(session_id)
    if not messages:
        st.markdown("#### Try asking")
        for column, (question, icon) in zip(st.columns(2), EXAMPLES, strict=False):
            with column:
                if st.button(
                    question,
                    icon=icon,
                    use_container_width=True,
                    key=f"example_{question[:24]}",
                ):
                    st.session_state["pending_question"] = question
                    st.rerun()

    for message in messages:
        _render_message(message)

    prompt = st.chat_input("Ask about this repository…")
    if prompt:
        _submit(session_id, prompt.strip())
        st.rerun()
