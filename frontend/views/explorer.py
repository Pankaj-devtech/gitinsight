"""Repository explorer: overview, files, symbols, graph and commits."""

from __future__ import annotations

import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from utils import state, ui
from utils.api_client import ApiError

_NODE_COLORS = {
    "module": "#22c58b",
    "file": "#4aa8ff",
    "class": "#f5b242",
    "function": "#c084fc",
    "method": "#f472b6",
    "unknown": "#8aa0a0",
}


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


def _overview(client, session_id: str) -> None:
    try:
        payload = client.overview(session_id)
    except ApiError as exc:
        _handle(exc)
        return

    stats = payload.get("stats") or {}
    graph = payload.get("graph") or {}
    languages = payload.get("languages") or {}

    columns = st.columns(4)
    cards = [
        ("Files", stats.get("file_count", "—"), ui.human_bytes(stats.get("total_bytes"))),
        ("Symbols", stats.get("symbol_count", "—"), stats.get("parser") or "AST parser"),
        ("Chunks", stats.get("chunks", "—"), "Indexed code units"),
        ("Graph", f"{graph.get('nodes', 0)} / {graph.get('edges', 0)}", "nodes / edges"),
    ]
    for column, (label, value, hint) in zip(columns, cards, strict=False):
        column.markdown(ui.metric_card(label, value, hint), unsafe_allow_html=True)

    st.markdown("")
    left, right = st.columns([1, 1], gap="large")
    with left:
        st.markdown("#### Languages")
        if languages:
            frame = (
                pd.DataFrame(
                    {"Language": list(languages), "Files": list(languages.values())}
                )
                .sort_values("Files", ascending=False)
                .set_index("Language")
            )
            st.bar_chart(frame, height=260, color="#22c58b")
        else:
            ui.muted("No language statistics available.")

    with right:
        st.markdown("#### Dependency graph")
        node_types = graph.get("node_types") or {}
        edge_types = graph.get("edge_types") or {}
        if node_types:
            st.dataframe(
                [
                    {"Node type": key, "Count": value}
                    for key, value in sorted(node_types.items(), key=lambda item: -item[1])
                ],
                use_container_width=True,
                hide_index=True,
            )
        if edge_types:
            st.caption(
                "Edges: "
                + ", ".join(f"{key} ({value})" for key, value in sorted(edge_types.items()))
            )
        if graph.get("cycles"):
            st.warning(
                f"{len(graph['cycles'])} dependency cycle(s) detected.",
                icon=":material/sync_problem:",
            )

    st.markdown("#### Entry points")
    entry_points = graph.get("entry_points") or []
    if entry_points:
        for item in entry_points:
            label = item.get("label") if isinstance(item, dict) else str(item)
            path = item.get("file_path") if isinstance(item, dict) else None
            st.markdown(f"- `{label}`" + (f" — {path}" if path else ""))
    else:
        ui.muted("No entry points were inferred.")

    if graph.get("hubs"):
        st.markdown("#### Most connected nodes")
        st.dataframe(
            [
                {
                    "Node": hub.get("label", hub.get("node_id")),
                    "Type": hub.get("type", hub.get("node_type")),
                    "File": hub.get("file_path"),
                    "Degree": hub.get("degree"),
                }
                for hub in graph["hubs"]
                if isinstance(hub, dict)
            ],
            use_container_width=True,
            hide_index=True,
        )

    if graph.get("call_graph_note"):
        st.caption(graph["call_graph_note"])
    if payload.get("warnings"):
        with st.expander(f"Indexing warnings ({len(payload['warnings'])})"):
            for warning in payload["warnings"]:
                st.write(f"- {warning}")


def _files(client, session_id: str) -> None:
    filters = st.columns([2.2, 1, 1])
    query = filters[0].text_input(
        "Filter by path", placeholder="services/auth", key="files_query"
    )
    limit = filters[1].selectbox("Limit", [100, 200, 300], index=1, key="files_limit")
    filters[2].markdown("")
    try:
        payload = client.files(session_id, query=query or None, limit=limit)
    except ApiError as exc:
        _handle(exc)
        return

    files = payload.get("files") or []
    st.caption(f"{payload.get('total', 0)} matching file(s)")
    if not files:
        ui.muted("No files matched that filter.")
        return

    st.dataframe(
        [
            {
                "Path": entry["path"],
                "Language": entry["language"],
                "Lines": entry["line_count"],
                "Symbols": entry["symbol_count"],
                "Test": "yes" if entry.get("is_test") else "",
            }
            for entry in files
        ],
        use_container_width=True,
        hide_index=True,
        height=320,
    )

    choice = st.selectbox(
        "Open file",
        [entry["path"] for entry in files],
        key="file_viewer_path",
    )
    if choice:
        try:
            content = client.file_content(session_id, choice)
        except ApiError as exc:
            _handle(exc)
            return
        st.caption(
            f"{content['path']} · {content['language']} · {content['line_count']} lines"
            + (" · truncated" if content.get("truncated") else "")
        )
        st.code(content["content"], language=content["language"] or None)


def _symbols(client, session_id: str) -> None:
    left, right = st.columns([2.4, 1])
    query = left.text_input(
        "Symbol name or qualified name",
        placeholder="authenticate",
        key="symbol_query",
    )
    right.markdown("")
    if not query.strip():
        ui.muted("Type at least part of a symbol name to search the AST index.")
        return
    try:
        payload = client.symbols(session_id, query.strip())
    except ApiError as exc:
        _handle(exc)
        return

    symbols = payload.get("symbols") or []
    st.caption(f"{payload.get('total', 0)} matching symbol(s)")
    if not symbols:
        return
    st.dataframe(
        [
            {
                "Name": symbol["name"],
                "Type": symbol["symbol_type"],
                "Qualified name": symbol["qualname"],
                "File": symbol["file_path"],
                "Lines": f"{symbol['start_line']}–{symbol['end_line']}",
                "Branches": symbol.get("branch_count", 0),
                "Async": "yes" if symbol.get("is_async") else "",
            }
            for symbol in symbols
        ],
        use_container_width=True,
        hide_index=True,
    )
    for symbol in symbols[:5]:
        with st.expander(f"{symbol['qualname']} — {symbol['file_path']}"):
            st.code(symbol.get("signature") or symbol["qualname"], language=None)
            if symbol.get("docstring"):
                st.markdown(symbol["docstring"])


def _ring_layout(nodes: list[dict]) -> dict[str, tuple[float, float]]:
    groups: dict[str, list[dict]] = {}
    for node in nodes:
        groups.setdefault(node.get("type", "unknown"), []).append(node)
    positions: dict[str, tuple[float, float]] = {}
    for ring, node_type in enumerate(sorted(groups)):
        group = groups[node_type]
        radius = 1.6 + ring * 1.25
        for index, node in enumerate(group):
            angle = 2 * math.pi * index / max(1, len(group))
            positions[node["id"]] = (radius * math.cos(angle), radius * math.sin(angle))
    return positions


def _graph(client, session_id: str) -> None:
    controls = st.columns([1, 2])
    max_nodes = controls[0].slider(
        "Maximum nodes", min_value=25, max_value=500, value=150, step=25
    )
    node_types = controls[1].multiselect(
        "Node types",
        ["module", "file", "class", "function", "method"],
        default=["module", "file", "class"],
    )
    try:
        payload = client.graph(session_id, max_nodes=max_nodes)
    except ApiError as exc:
        _handle(exc)
        return

    nodes = payload.get("nodes") or []
    edges = payload.get("edges") or []
    if node_types:
        allowed = set(node_types)
        nodes = [node for node in nodes if node.get("type") in allowed]
    kept = {node["id"] for node in nodes}
    edges = [edge for edge in edges if edge["source"] in kept and edge["target"] in kept]

    if not nodes:
        ui.muted("No graph nodes matched those filters.")
        return

    positions = _ring_layout(nodes)
    edge_x: list[float | None] = []
    edge_y: list[float | None] = []
    for edge in edges:
        source = positions.get(edge["source"])
        target = positions.get(edge["target"])
        if not source or not target:
            continue
        edge_x.extend([source[0], target[0], None])
        edge_y.extend([source[1], target[1], None])

    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=edge_x,
            y=edge_y,
            mode="lines",
            line={"width": 0.6, "color": "rgba(138,160,160,0.35)"},
            hoverinfo="skip",
            showlegend=False,
        )
    )
    for node_type in sorted({node.get("type", "unknown") for node in nodes}):
        group = [node for node in nodes if node.get("type", "unknown") == node_type]
        figure.add_trace(
            go.Scatter(
                x=[positions[node["id"]][0] for node in group],
                y=[positions[node["id"]][1] for node in group],
                mode="markers+text",
                name=node_type,
                text=[node.get("label", "") for node in group],
                textposition="top center",
                textfont={"size": 9, "color": "#c9d6d6"},
                hovertext=[
                    f"{node.get('label')}<br>{node.get('file_path') or ''}<br>"
                    f"degree {node.get('degree', 0)}"
                    for node in group
                ],
                hoverinfo="text",
                marker={
                    "size": [8 + min(16, node.get("degree", 0)) for node in group],
                    "color": _NODE_COLORS.get(node_type, _NODE_COLORS["unknown"]),
                    "line": {"width": 1, "color": "#0a0f0f"},
                },
            )
        )
    figure.update_layout(
        template="plotly_dark",
        height=560,
        margin={"l": 10, "r": 10, "t": 20, "b": 10},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis={"visible": False},
        yaxis={"visible": False},
        legend={"orientation": "h", "y": 1.05},
    )
    st.plotly_chart(figure, use_container_width=True, config={"displayModeBar": False})
    st.caption(
        payload.get("note")
        or "Best-effort graph; some edges are resolved by name matching."
    )

    st.markdown("#### Inspect a node")
    labels = {f"{node.get('label')} · {node.get('type')}": node for node in nodes}
    selection = st.selectbox("Node", list(labels), key="graph_node")
    node = labels[selection]
    neighbours = [
        edge for edge in edges if node["id"] in {edge["source"], edge["target"]}
    ]
    st.caption(f"Degree {len(neighbours)} · {node.get('file_path') or 'no file'}")
    if neighbours:
        st.dataframe(
            [
                {
                    "Direction": "incoming" if edge["target"] == node["id"] else "outgoing",
                    "Other": edge["source"] if edge["target"] == node["id"] else edge["target"],
                    "Edge": edge["type"],
                }
                for edge in neighbours
            ],
            use_container_width=True,
            hide_index=True,
        )


def _commits(client, session_id: str) -> None:
    try:
        commits = client.commits(session_id, limit=25)
    except ApiError as exc:
        _handle(exc)
        return
    if not commits:
        ui.muted("No commits were found in this repository.")
        return
    st.dataframe(
        [
            {
                "SHA": commit["short_sha"],
                "Summary": commit["summary"],
                "Author": commit["author"],
                "Authored": (commit.get("authored_at") or "")[:19].replace("T", " "),
            }
            for commit in commits
        ],
        use_container_width=True,
        hide_index=True,
    )


def render() -> None:
    ui.inject_theme()
    client, session_id, session = _client_or_stop()
    repository = session.get("repository") or {}
    st.markdown(f"### Explorer · {repository.get('slug', 'repository')}")
    ui.muted(
        "Structural view built from the AST index and the name-resolved dependency graph."
    )

    overview_tab, files_tab, symbols_tab, graph_tab, commits_tab = st.tabs(
        ["Overview", "Files", "Symbols", "Graph", "Commits"]
    )
    with overview_tab:
        _overview(client, session_id)
    with files_tab:
        _files(client, session_id)
    with symbols_tab:
        _symbols(client, session_id)
    with graph_tab:
        _graph(client, session_id)
    with commits_tab:
        _commits(client, session_id)
