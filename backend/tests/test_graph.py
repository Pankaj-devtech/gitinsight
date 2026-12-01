"""Code graph construction and queries."""

from __future__ import annotations

from app.services.graph.builder import (
    build_code_graph,
    graph_payload,
    resolve_relative_module,
    summarize_graph,
)
from app.services.parsing.ast_extractor import extract_python
from app.services.parsing.models import ParsedRepository

X_SOURCE = '''from y import helper


def main():
    return entry()


def entry():
    return helper()


def helper():
    return 1


if __name__ == "__main__":
    main()
'''

Y_SOURCE = '''from x import entry


def helper():
    return entry()
'''


def _repository() -> ParsedRepository:
    return ParsedRepository(
        files=[
            extract_python("x.py", X_SOURCE),
            extract_python("y.py", Y_SOURCE),
        ],
        parser="ast",
    )


def test_import_and_call_edges() -> None:
    graph = build_code_graph(_repository())
    assert graph.has_edge("file:x.py", "file:y.py")
    assert graph.has_edge("file:y.py", "file:x.py")
    assert graph.get_edge_data("file:x.py", "file:y.py")["edge_type"] == "imports"
    assert graph.has_edge("function:x.py::entry", "function:x.py::helper")
    call_data = graph.get_edge_data("function:x.py::entry", "function:x.py::helper")
    assert call_data["edge_type"] == "calls"


def test_summary_cycles_entry_points_and_payload() -> None:
    repository = _repository()
    graph = build_code_graph(repository)
    summary = summarize_graph(graph, repository)
    assert summary["nodes"] == graph.number_of_nodes()
    assert summary["edges"] == graph.number_of_edges()
    assert summary["cycles"]
    entry = {(point["path"], point["symbol"]) for point in summary["entry_points"]}
    assert ("x.py", "main") in entry
    assert any(item["path"] == "x.py" for item in summary["modules"])

    payload = graph_payload(graph, max_nodes=4)
    assert payload["total_nodes"] == graph.number_of_nodes()
    assert len(payload["nodes"]) == 4
    assert payload["truncated"] is True
    selected = {node["id"] for node in payload["nodes"]}
    assert all(
        edge["source"] in selected and edge["target"] in selected
        for edge in payload["edges"]
    )


def test_relative_module_resolution() -> None:
    from app.services.parsing.ast_extractor import extract_python

    parsed = extract_python("pkg/sub/mod.py", "from ..other import x\n")
    assert resolve_relative_module(parsed, "..other") == "pkg.other"
    parsed_pkg = extract_python("pkg/sub/__init__.py", "from .sibling import y\n")
    assert resolve_relative_module(parsed_pkg, ".sibling") == "pkg.sub.sibling"
