"""AI-assisted pull request review."""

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


def _severity_tone(severity: str) -> str:
    return "err" if severity == "high" else ("warn" if severity == "medium" else "muted")


def _default_comment(result: dict) -> str:
    pull_request = result.get("pull_request") or {}
    counts = result.get("counts") or {}
    summary = (result.get("ai_summary") or "").strip()
    lines = [
        f"## GitInsight review — PR #{pull_request.get('number')}",
        "",
        (
            f"Findings: {counts.get('high', 0)} high · {counts.get('medium', 0)} medium · "
            f"{counts.get('low', 0)} low · {counts.get('info', 0)} info."
        ),
        "",
    ]
    if summary:
        lines.extend([summary, ""])
    for finding in (result.get("findings") or [])[:8]:
        location = finding.get("file_path") or ""
        if finding.get("line"):
            location += f":{finding['line']}"
        lines.append(
            f"- **{finding.get('severity', 'info')}** `{location}` — "
            f"{finding.get('description', '')}"
        )
    lines.append("")
    lines.append("_AI-assisted analysis. Review before acting; not an approval._")
    return "\n".join(lines)


def _render_review(result: dict) -> None:
    pull_request = result.get("pull_request") or {}
    counts = result.get("counts") or {}
    findings = result.get("findings") or []

    st.markdown(f"#### #{pull_request.get('number')} · {pull_request.get('title') or ''}")
    st.caption(
        f"{pull_request.get('author') or 'unknown'} · "
        f"{pull_request.get('base_branch')} ← {pull_request.get('head_branch')} · "
        f"+{pull_request.get('additions', 0)} / −{pull_request.get('deletions', 0)} · "
        f"{pull_request.get('changed_files', 0)} file(s)"
    )
    if pull_request.get("html_url"):
        st.markdown(f"[Open on GitHub]({pull_request['html_url']})")

    columns = st.columns(4)
    for column, severity in zip(columns, ("high", "medium", "low", "info"), strict=False):
        column.markdown(
            ui.metric_card(
                severity.title(), counts.get(severity, 0), "findings"
            ),
            unsafe_allow_html=True,
        )

    if result.get("ai_summary"):
        st.markdown("#### Reviewer summary")
        st.info(result["ai_summary"], icon=":material/summarize:")

    st.markdown("#### Findings")
    if findings:
        st.dataframe(
            [
                {
                    "Severity": finding.get("severity"),
                    "Category": finding.get("category"),
                    "Source": finding.get("source"),
                    "Rule": finding.get("rule") or "",
                    "File": finding.get("file_path"),
                    "Line": finding.get("line"),
                    "Confidence": finding.get("confidence"),
                    "Description": (finding.get("description") or "")[:180],
                }
                for finding in findings
            ],
            use_container_width=True,
            hide_index=True,
            height=320,
        )

        severity_filter = st.multiselect(
            "Filter by severity",
            ["high", "medium", "low", "info"],
            default=["high", "medium"],
            key="pr_severity_filter",
        )
        for finding in findings:
            if severity_filter and finding.get("severity") not in severity_filter:
                continue
            location = finding.get("file_path") or "unknown file"
            if finding.get("line"):
                location += f":{finding['line']}"
            tone = _severity_tone(str(finding.get("severity")))
            with st.expander(f"{location} — {finding.get('description', '')[:90]}"):
                st.markdown(
                    f"{ui.badge(str(finding.get('severity', 'info')).upper(), tone)} "
                    f"{ui.badge(str(finding.get('category', 'general')), 'muted')} "
                    f"{ui.badge(str(finding.get('source', 'static')), 'muted')}",
                    unsafe_allow_html=True,
                )
                if finding.get("rule"):
                    st.caption(f"Rule: {finding['rule']}")
                if finding.get("evidence"):
                    st.code(finding["evidence"], language=None)
                    st.caption(
                        "Evidence verified against the diff/context."
                        if finding.get("evidence_verified")
                        else "Evidence could not be verified against the diff; confidence lowered."
                    )
                if finding.get("suggestion"):
                    st.markdown(f"**Suggestion:** {finding['suggestion']}")
    else:
        ui.muted("No findings were reported for this pull request.")

    files = result.get("files_analyzed") or []
    if files:
        with st.expander(f"Changed files analysed ({len(files)})"):
            st.dataframe(
                [
                    {
                        "Path": item.get("path"),
                        "Change": item.get("change_type"),
                        "+": item.get("added", 0),
                        "−": item.get("removed", 0),
                        "Patch": "yes" if item.get("has_patch") else "no",
                    }
                    for item in files
                ],
                use_container_width=True,
                hide_index=True,
            )

    st.caption(
        f"Provider: {result.get('provider', 'unknown')} · "
        f"model: {result.get('model', 'unknown')} · "
        f"retrieval: {(result.get('retrieval') or {}).get('retrieval_mode', 'hybrid')}"
    )
    for warning in result.get("warnings") or []:
        st.caption(f":material/info: {warning}")


def _render_comment_box(client, session_id: str, result: dict, capabilities: dict) -> None:
    github = capabilities.get("github") or {}
    st.markdown("#### Post a review comment")
    if not github.get("pr_comment_posting"):
        st.info(
            "Comment posting is disabled because no GitHub token is configured with posting "
            "enabled on the backend. You can still copy the review text manually.",
            icon=":material/lock:",
        )
        st.text_area(
            "Review text",
            value=_default_comment(result),
            height=220,
            key="pr_comment_readonly",
            disabled=True,
        )
        return

    comment = st.text_area(
        "Comment body",
        value=st.session_state.get("pr_comment_body") or _default_comment(result),
        height=220,
        key="pr_comment_body",
    )
    confirm = st.checkbox(
        "I understand this posts publicly to GitHub as the configured account.",
        key="pr_comment_confirm",
    )
    if st.button(
        "Post comment to GitHub",
        type="primary",
        icon=":material/send:",
        disabled=not confirm,
    ):
        try:
            response = client.comment_on_pull_request(
                session_id, int(result["pull_request"]["number"]), comment
            )
        except ApiError as exc:
            _handle(exc)
            return
        st.success("Comment posted.", icon=":material/check_circle:")
        if response.get("html_url"):
            st.markdown(f"[View comment]({response['html_url']})")


def render() -> None:
    ui.inject_theme()
    client, session_id, session = _client_or_stop()
    repository = session.get("repository") or {}
    st.markdown(f"### Pull request review · {repository.get('slug', 'repository')}")
    ui.muted(
        "Fetches a public pull request, combines static diff checks with retrieval-grounded AI "
        "review, and verifies every cited line against the diff."
    )

    number = st.number_input(
        "Pull request number",
        min_value=1,
        max_value=1_000_000,
        value=1,
        step=1,
        key="pr_number",
    )
    if st.button(
        "Review pull request",
        type="primary",
        icon=":material/rate_review:",
        use_container_width=False,
    ):
        try:
            with st.spinner("Fetching the pull request and reviewing the diff…"):
                st.session_state[f"pr_review::{session_id}"] = client.review_pull_request(
                    session_id, int(number)
                )
        except ApiError as exc:
            _handle(exc)
            return

    result = st.session_state.get(f"pr_review::{session_id}")
    if not result:
        ui.muted("Enter a pull request number to start a review.")
        return

    st.divider()
    _render_review(result)
    st.divider()
    capabilities = st.session_state.get("capabilities") or {}
    _render_comment_box(client, session_id, result, capabilities)
