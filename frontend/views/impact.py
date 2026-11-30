"""Commit impact analysis: blast radius, risk factors and related tests."""

from __future__ import annotations

import streamlit as st

from utils import state, ui
from utils.api_client import ApiError


def _client_or_stop():
    session_id = state.active_session_id()
    if not session_id:
        st.info("Open an analysis session first.", icon=":material/travel_explore:")
        st.stop()
    session = st.session_state.get("session_cache") or {}
    if session.get("status") != "ready":
        st.info("This session is still being prepared.")
        st.stop()
    return state.client(), session_id, session


def _handle(exc: ApiError) -> None:
    if state.handle_auth_error(exc):
        st.rerun()
    if exc.is_expired:
        state.set_active_session(None)
        st.warning(exc.message, icon=":material/hourglass_disabled:")
        st.stop()
    ui.error_box(exc)
    st.stop()


def _risk_tone(level: str) -> str:
    return {"low": "", "moderate": "warn", "high": "err", "critical": "err"}.get(level, "muted")


def _render_result(result: dict) -> None:
    risk = result.get("risk") or {}
    summary = result.get("summary") or {}
    level = str(risk.get("level", "unknown"))
    score = risk.get("score", "—")

    columns = st.columns(4)
    columns[0].markdown(
        ui.metric_card("Risk score", f"{score}/100", f"level: {level}"),
        unsafe_allow_html=True,
    )
    columns[1].metric("Changed files", summary.get("changed_files", 0))
    columns[2].metric("Affected files", summary.get("affected_files", 0))
    columns[3].metric("Dependents", summary.get("direct_dependents", 0) + summary.get("indirect_dependents", 0))
    st.markdown(ui.badge(f"Risk: {level}", _risk_tone(level)), unsafe_allow_html=True)

    st.markdown("#### Why this score")
    st.dataframe(
        [
            {
                "Factor": factor.get("factor"),
                "Raw": factor.get("raw"),
                "Contribution": factor.get("contribution"),
                "Explanation": factor.get("explanation"),
            }
            for factor in risk.get("factors") or []
        ],
        use_container_width=True,
        hide_index=True,
    )
    if risk.get("limitations"):
        st.caption(risk["limitations"])

    left, right = st.columns(2, gap="large")
    with left:
        st.markdown("#### Changed files")
        changed = result.get("changed_files") or []
        if changed:
            st.dataframe(
                [
                    {
                        "Path": item["path"],
                        "Change": item["change_type"],
                        "+": item.get("added", 0),
                        "−": item.get("removed", 0),
                        "Indexed": "yes" if item.get("indexed") else "no",
                    }
                    for item in changed
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            ui.muted("No changed files were reported for this commit.")

        st.markdown("#### Changed symbols")
        symbols = result.get("changed_symbols") or []
        if symbols:
            st.dataframe(
                [
                    {
                        "Symbol": item.get("qualname"),
                        "Type": item.get("symbol_type"),
                        "File": item.get("file_path"),
                        "Confidence": item.get("confidence"),
                    }
                    for item in symbols
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            ui.muted("No symbols could be mapped to the changed lines.")

    with right:
        st.markdown("#### Direct dependents")
        direct = result.get("direct_dependents") or []
        if direct:
            st.dataframe(
                [
                    {
                        "Node": item.get("label"),
                        "Type": item.get("type"),
                        "File": item.get("file_path"),
                        "Via": item.get("via"),
                    }
                    for item in direct
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            ui.muted("No direct dependents were found in the name-resolved graph.")

        st.markdown("#### Affected files")
        affected = result.get("affected_files") or []
        if affected:
            for path in affected[:60]:
                st.markdown(f"- `{path}`")
        else:
            ui.muted("No additional affected files.")

        st.markdown("#### Related tests")
        tests = result.get("related_tests") or []
        if tests:
            for test in tests:
                reasons = "; ".join(test.get("reasons") or [])
                st.markdown(f"- `{test.get('path')}` — {reasons}")
        else:
            st.warning(
                "No related tests were detected by path or symbol-name heuristics.",
                icon=":material/science:",
            )

    excerpt = ((result.get("commit") or {}).get("diff_excerpt") or "").strip()
    if excerpt:
        with st.expander("Diff excerpt"):
            st.code(excerpt, language="diff")

    for warning in result.get("warnings") or []:
        st.caption(f":material/info: {warning}")


def render() -> None:
    ui.inject_theme()
    client, session_id, session = _client_or_stop()
    repository = session.get("repository") or {}
    st.markdown(f"### Commit impact · {repository.get('slug', 'repository')}")
    ui.muted(
        "Estimate the review surface of a commit: changed symbols, reverse dependents and "
        "related tests. The score is a transparent heuristic, not a defect probability."
    )

    try:
        commits = client.commits(session_id, limit=25)
    except ApiError as exc:
        _handle(exc)
        return
    if not commits:
        st.warning("This repository has no commits to analyse.", icon=":material/history_toggle_off:")
        return

    labels = {
        f"{commit['short_sha']} · {commit['summary'][:80]}": commit["sha"]
        for commit in commits
    }
    left, right = st.columns([3, 1])
    selection = left.selectbox("Commit", list(labels), key="impact_commit")
    right.markdown("")
    run = right.button(
        "Analyse impact",
        type="primary",
        icon=":material/difference:",
        use_container_width=True,
    )
    manual = st.text_input(
        "Or enter a commit SHA",
        placeholder="full or short SHA",
        help="Any commit reachable from the cloned branch.",
        key="impact_manual_sha",
    )

    cache_key = f"impact::{session_id}"
    sha = manual.strip() if manual.strip() else labels[selection]
    if run:
        try:
            with st.spinner("Mapping changed symbols and dependents…"):
                st.session_state[cache_key] = (
                    sha,
                    client.impact(session_id, sha),
                )
        except ApiError as exc:
            _handle(exc)
            return

    cached = st.session_state.get(cache_key)
    if cached:
        st.caption(f"Showing impact for commit `{cached[0]}`")
        st.divider()
        _render_result(cached[1])
