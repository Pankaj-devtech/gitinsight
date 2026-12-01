"""Sign-in, registration and first-run experience."""

from __future__ import annotations

import streamlit as st

from utils import state
from utils.api_client import ApiError
from utils.ui import badge, error_box, inject_theme, muted


def _capability_panel() -> None:
    try:
        caps = state.client().capabilities()
    except ApiError as exc:
        error_box(exc)
        return

    llm = caps.get("llm", {})
    retrieval = caps.get("retrieval", {})
    provider = llm.get("active", "extractive")
    chips = []
    if llm.get("ai_enabled"):
        chips.append(badge(f"LLM: {provider}"))
    else:
        chips.append(badge("Offline extractive mode", "warn"))
    chips.append(badge(f"Embeddings: {retrieval.get('embedding_backend', 'hashing')}"))
    chips.append(badge("Hybrid retrieval", "muted"))
    st.markdown(" ".join(chips), unsafe_allow_html=True)

    st.markdown("")
    st.markdown("**What you get**")
    st.markdown(
        "- Grounded answers with file and line citations\n"
        "- AST-aware code map and dependency graph\n"
        "- Commit impact and code-health reports\n"
        "- AI-assisted pull request review\n"
    )
    if not llm.get("ai_enabled"):
        st.info(
            "This deployment has no LLM key configured. Chat answers are deterministic "
            "extractive summaries built from retrieved code; no prose is generated.",
            icon=":material/info:",
        )
    st.caption(
        "Repository code, chunks and embeddings are kept in temporary, isolated sessions and "
        "deleted automatically. Nothing is permanently stored."
    )


def render() -> None:
    inject_theme()
    st.markdown(
        '<div class="gi-hero"><h1>GitInsight</h1>'
        "<p>AI codebase intelligence for public GitHub repositories. Sign in to open a "
        "temporary analysis session, explore the code graph, and ask grounded questions.</p></div>",
        unsafe_allow_html=True,
    )

    left, right = st.columns([1.05, 1], gap="large")
    with left:
        with st.container(border=True):
            st.markdown("#### Welcome back")
            login_tab, register_tab = st.tabs(["Sign in", "Create account"])

            with login_tab:
                with st.form("login_form"):
                    email = st.text_input(
                        "Email", placeholder="you@example.com", key="login_email"
                    )
                    password = st.text_input(
                        "Password", type="password", key="login_password"
                    )
                    submitted = st.form_submit_button(
                        "Sign in",
                        type="primary",
                        icon=":material/login:",
                        use_container_width=True,
                    )
                if submitted:
                    if not email or not password:
                        st.warning("Enter your email and password.")
                    else:
                        try:
                            payload = state.client().login(email.strip(), password)
                        except ApiError as exc:
                            error_box(exc)
                        else:
                            state.set_auth(payload)
                            st.rerun()

            with register_tab:
                with st.form("register_form"):
                    new_email = st.text_input(
                        "Email", placeholder="you@example.com", key="register_email"
                    )
                    new_password = st.text_input(
                        "Password",
                        type="password",
                        key="register_password",
                        help="At least 10 characters with more than one character class.",
                    )
                    confirm = st.text_input(
                        "Confirm password", type="password", key="register_confirm"
                    )
                    submitted = st.form_submit_button(
                        "Create account",
                        type="primary",
                        icon=":material/person_add:",
                        use_container_width=True,
                    )
                if submitted:
                    if not new_email:
                        st.warning("Enter an email address.")
                    elif new_password != confirm:
                        st.warning("Passwords do not match.")
                    else:
                        try:
                            payload = state.client().register(new_email.strip(), new_password)
                        except ApiError as exc:
                            error_box(exc)
                        else:
                            state.set_auth(payload)
                            st.rerun()

            if st.session_state.get("auth_error"):
                st.error(st.session_state.auth_error, icon=":material/lock:")

            muted(
                "Passwords are hashed with Argon2id. Tokens are signed JWTs and can be revoked."
            )

    with right:
        with st.container(border=True):
            st.markdown("#### Deployment capabilities")
            _capability_panel()

    st.markdown("")
    cols = st.columns(4)
    items = [
        ("Isolated sessions", "Per-user, UUID-scoped temporary workspaces."),
        ("No persistence", "Code and embeddings never touch the database."),
        ("Grounded answers", "Citations are built server-side from retrieved chunks."),
        ("Free-tier friendly", "Runs on Streamlit Cloud + Render + Neon."),
    ]
    for column, (title, body) in zip(cols, items, strict=False):
        with column:
            st.markdown(f"**{title}**")
            muted(body)
