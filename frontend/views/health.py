"""Code health: lint, security, complexity and maintainability signals."""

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


def _render_tools(tools: dict) -> None:
    st.markdown("#### Analysis tools")
    rows = []
    for name, info in tools.items():
        rows.append(
            {
                "Tool": name,
                "Available": "yes" if info.get("available") else "no",
                "Findings": info.get("count", 0),
                "Duration (ms)": info.get("duration_ms"),
                "Error": info.get("error") or "",
            }
        )
    st.dataframe(rows, use_container_width=True, hide_index=True)


def _render_report(report: dict) -> None:
    summary = report.get("summary") or {}
    severity = report.get("severity_counts") or {}
    complexity = report.get("complexity") or {}
    risk = report.get("risk_indicators") or []

    columns = st.columns(4)
    cards = [
        ("Static findings", summary.get("static_findings", 0), "Ruff"),
        ("Security findings", summary.get("security_findings", 0), "Bandit"),
        ("Complex functions", summary.get("complex_functions", 0), "CC ≥ 11"),
        ("Average complexity", complexity.get("average", "—"), "Radon CC"),
    ]
    for column, (label, value, hint) in zip(columns, cards, strict=False):
        column.markdown(ui.metric_card(label, value, hint), unsafe_allow_html=True)

    st.markdown("")
    left, right = st.columns([1, 2], gap="large")
    with left:
        st.markdown("#### Severity mix")
        if severity:
            st.dataframe(
                [{"Severity": key, "Count": value} for key, value in severity.items()],
                use_container_width=True,
                hide_index=True,
            )
        st.markdown("#### Test presence")
        st.metric(
            "Test files",
            summary.get("test_files", 0),
            delta=f"ratio {summary.get('test_presence_ratio', 0)}",
            delta_color="off",
        )
        st.caption(
            "This is test-file presence, not executed coverage. Repository code is never run."
        )
        if report.get("graph", {}).get("cycles"):
            st.warning(
                f"{len(report['graph']['cycles'])} dependency cycle(s).",
                icon=":material/sync_problem:",
            )

    with right:
        st.markdown("#### Risk indicators")
        if risk:
            for indicator in risk:
                severity = str(indicator.get("severity", "info"))
                tone = "err" if severity == "high" else "warn"
                st.markdown(
                    f"- {ui.badge(severity.upper(), tone)} "
                    f"**{indicator.get('indicator', 'Indicator')}** — "
                    f"{indicator.get('detail') or ''}"
                )
        else:
            ui.muted("No threshold-based risk indicators were triggered.")

        st.markdown("#### Most complex functions")
        top = complexity.get("top") or []
        if top:
            st.dataframe(
                [
                    {
                        "Function": item.get("qualname") or item.get("name"),
                        "File": item.get("file_path"),
                        "Line": item.get("line"),
                        "Complexity": item.get("complexity"),
                        "Rank": item.get("rank"),
                    }
                    for item in top
                ],
                use_container_width=True,
                hide_index=True,
                height=240,
            )
        else:
            ui.muted("No complexity data available (Radon may be unavailable).")

    st.markdown("#### Findings")
    findings = report.get("findings") or []
    if findings:
        st.dataframe(
            [
                {
                    "Severity": item.get("severity"),
                    "Tool": item.get("tool"),
                    "Rule": item.get("rule"),
                    "File": item.get("file_path"),
                    "Line": item.get("line"),
                    "Message": (item.get("message") or "")[:160],
                }
                for item in findings
            ],
            use_container_width=True,
            hide_index=True,
            height=320,
        )
    else:
        ui.muted("No static findings were reported.")

    _render_tools(report.get("tools") or {})

    if report.get("duplicates"):
        with st.expander(f"Duplicate symbol groups ({len(report['duplicates'])})"):
            for group in report["duplicates"][:25]:
                occurrences = group.get("occurrences") or []
                summary = ", ".join(
                    f"{item.get('file_path')}:{item.get('start_line')}"
                    for item in occurrences[:6]
                )
                st.markdown(
                    f"- **{group.get('line_count', 0)} lines** · fingerprint "
                    f"`{group.get('fingerprint')}` · {summary}"
                )

    if report.get("notes"):
        with st.expander("Method notes and limitations"):
            for note in report["notes"]:
                st.write(f"- {note}")
    for warning in report.get("warnings") or []:
        st.caption(f":material/info: {warning}")


def render() -> None:
    ui.inject_theme()
    client, session_id, session = _client_or_stop()
    repository = session.get("repository") or {}
    st.markdown(f"### Code health · {repository.get('slug', 'repository')}")
    ui.muted(
        "Runs Ruff, Bandit and Radon against the temporary checkout. Nothing is executed and "
        "results are cached for five minutes."
    )

    controls = st.columns([1, 1, 3])
    run = controls[0].button(
        "Run analysis",
        type="primary",
        icon=":material/monitor_heart:",
        use_container_width=True,
    )
    refresh = controls[1].button(
        "Force refresh",
        icon=":material/refresh:",
        use_container_width=True,
    )

    cache_key = f"health::{session_id}"
    if run or refresh:
        try:
            with st.spinner("Running static analysis…"):
                st.session_state[cache_key] = client.health(session_id, refresh=refresh)
        except ApiError as exc:
            _handle(exc)
            return

    report = st.session_state.get(cache_key)
    if not report:
        if controls[2].button(
            "Load cached report",
            icon=":material/folder_open:",
            use_container_width=True,
        ):
            try:
                st.session_state[cache_key] = client.health(session_id, refresh=False)
            except ApiError as exc:
                _handle(exc)
                return
            report = st.session_state[cache_key]
        else:
            ui.muted("Run an analysis to generate a health report for this session.")
            return

    st.caption(f"Generated {report.get('generated_at', '')}")
    st.divider()
    _render_report(report)
