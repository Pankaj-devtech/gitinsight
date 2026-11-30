"""NetworkX code graph construction and architecture queries.

Edges are best-effort: imports resolve through the repository's own module map, and call edges use
name matching with an explicit `confidence` attribute. This is not a sound whole-program call graph.
"""

from __future__ import annotations

import networkx as nx

from app.services.parsing.models import ParsedFile, ParsedRepository, Symbol

MAX_CALL_EDGES = 20_000


def _file_node(path: str, file: ParsedFile) -> str:
    return f"file:{path}"


def _symbol_node(symbol: Symbol) -> str:
    return symbol.node_id


def resolve_relative_module(file: ParsedFile, module: str) -> str:
    """Resolve leading-dot imports using the importing file's package."""
    if not module.startswith("."):
        return module
    level = len(module) - len(module.lstrip("."))
    remainder = module[level:]
    parts = file.module_name.split(".") if file.module_name else []
    is_package = file.path.endswith("__init__.py")
    package_parts = parts if is_package else parts[:-1]
    up = max(0, level - 1)
    base = package_parts[: len(package_parts) - up] if up else package_parts
    if remainder:
        base = base + [part for part in remainder.split(".") if part]
    return ".".join(base)


def build_code_graph(parsed: ParsedRepository) -> nx.DiGraph:
    graph = nx.DiGraph()
    module_to_file: dict[str, str] = {}
    symbols_by_name: dict[str, list[str]] = {}
    symbols_by_file: dict[str, list[str]] = {}

    for file in parsed.files:
        node = _file_node(file.path, file)
        graph.add_node(
            node,
            node_type="module" if file.language == "python" else "file",
            label=file.path,
            file_path=file.path,
            module=file.module_name,
            language=file.language,
            line_count=file.line_count,
            docstring=(file.module_docstring or "")[:400],
        )
        if file.language == "python":
            module_to_file.setdefault(file.module_name, file.path)

        for symbol in file.symbols:
            node_id = _symbol_node(symbol)
            graph.add_node(
                node_id,
                node_type=symbol.symbol_type,
                label=symbol.qualname,
                file_path=file.path,
                module=file.module_name,
                symbol=symbol.name,
                qualname=symbol.qualname,
                start_line=symbol.start_line,
                end_line=symbol.end_line,
                signature=symbol.signature,
                docstring=(symbol.docstring or "")[:400],
                language=symbol.language,
            )
            graph.add_edge(_file_node(file.path, file), node_id, edge_type="contains", confidence="exact")
            if symbol.parent:
                parent_candidates = [
                    candidate
                    for candidate in file.symbols
                    if candidate.qualname == symbol.parent
                ]
                if parent_candidates:
                    graph.add_edge(
                        _symbol_node(parent_candidates[0]), node_id, edge_type="contains", confidence="exact"
                    )
            symbols_by_name.setdefault(symbol.name.lower(), []).append(node_id)
            symbols_by_name.setdefault(symbol.qualname.lower(), []).append(node_id)
            symbols_by_file.setdefault(file.path, []).append(node_id)

    # Imports / file dependencies.
    for file in parsed.files:
        source = _file_node(file.path, file)
        resolved_targets: set[str] = set()
        for imp in file.imports:
            module = resolve_relative_module(file, imp.module)
            candidates = [module]
            if imp.is_from:
                candidates.extend(f"{module}.{name}" for name in imp.names)
            for candidate in candidates:
                target_file = module_to_file.get(candidate)
                if target_file and target_file != file.path:
                    target = _file_node(target_file, file)
                    graph.add_edge(
                        source,
                        target,
                        edge_type="imports",
                        confidence="resolved_module",
                        module=candidate,
                    )
                    resolved_targets.add(target)
                    break

    # Call edges: name matching, same-file first, deterministic.
    call_edges = 0
    for file in parsed.files:
        for symbol in file.symbols:
            if not symbol.calls:
                continue
            source = _symbol_node(symbol)
            for call in symbol.calls:
                if call_edges >= MAX_CALL_EDGES:
                    break
                target_name = call.split(".")[-1].split("(")[0].strip().lower()
                if not target_name:
                    continue
                candidates = symbols_by_name.get(call.lower()) or symbols_by_name.get(target_name, [])
                candidates = [candidate for candidate in candidates if candidate != source]
                if not candidates:
                    continue
                same_file = [
                    candidate for candidate in candidates if f":{file.path}::" in candidate
                ]
                target = (same_file or candidates)[0]
                if graph.has_edge(source, target):
                    continue
                graph.add_edge(source, target, edge_type="calls", confidence="name_match", call=call)
                call_edges += 1
                if call_edges >= MAX_CALL_EDGES:
                    break

    # Derived file-level dependencies from cross-file calls.
    for source, target, data in list(graph.edges(data=True)):
        if data.get("edge_type") != "calls":
            continue
        source_file = graph.nodes[source].get("file_path")
        target_file = graph.nodes[target].get("file_path")
        if source_file and target_file and source_file != target_file:
            file_node = f"file:{source_file}"
            target_node = f"file:{target_file}"
            if graph.has_node(file_node) and graph.has_node(target_node):
                if not graph.has_edge(file_node, target_node):
                    graph.add_edge(
                        file_node,
                        target_node,
                        edge_type="depends_on",
                        confidence="inferred_from_calls",
                    )

    return graph


def _edge_counts(graph: nx.DiGraph) -> dict[str, int]:
    counts: dict[str, int] = {}
    for _, _, data in graph.edges(data=True):
        edge_type = data.get("edge_type", "unknown")
        counts[edge_type] = counts.get(edge_type, 0) + 1
    return dict(sorted(counts.items()))


def _node_counts(graph: nx.DiGraph) -> dict[str, int]:
    counts: dict[str, int] = {}
    for _, data in graph.nodes(data=True):
        node_type = data.get("node_type", "unknown")
        counts[node_type] = counts.get(node_type, 0) + 1
    return dict(sorted(counts.items()))


def find_cycles(graph: nx.DiGraph) -> list[list[str]]:
    """Return representative cycles from strongly connected components (bounded)."""
    cycles: list[list[str]] = []
    for component in nx.strongly_connected_components(graph):
        subgraph = graph.subgraph(component)
        if len(component) < 2:
            if any(subgraph.has_edge(node, node) for node in component):
                cycles.append([next(iter(component))])
            continue
        try:
            cycle = nx.find_cycle(subgraph, orientation="original")
            cycles.append([edge[0] for edge in cycle][:20])
        except nx.NetworkXNoCycle:
            continue
        if len(cycles) >= 25:
            break
    return cycles


def entry_points(parsed: ParsedRepository) -> list[dict]:
    points: list[dict] = []
    for file in parsed.files:
        if file.language != "python":
            continue
        if "__name__" in file.source and "__main__" in file.source:
            points.append({"path": file.path, "symbol": None, "reason": "__main__ guard"})
        for symbol in file.symbols:
            if symbol.name.lower() in {"main", "cli", "run", "create_app"}:
                points.append(
                    {
                        "path": file.path,
                        "symbol": symbol.qualname,
                        "reason": f"conventional entry name '{symbol.name}'",
                    }
                )
        name = file.path.rsplit("/", 1)[-1].lower()
        if name in {"main.py", "app.py", "manage.py", "cli.py", "__main__.py", "wsgi.py", "asgi.py"}:
            points.append({"path": file.path, "symbol": None, "reason": f"entry filename '{name}'"})
    # Deduplicate deterministically.
    seen = set()
    unique = []
    for point in points:
        key = (point["path"], point["symbol"], point["reason"])
        if key not in seen:
            seen.add(key)
            unique.append(point)
    return unique[:50]


def summarize_graph(graph: nx.DiGraph, parsed: ParsedRepository) -> dict:
    degrees = sorted(graph.degree, key=lambda item: item[1], reverse=True)
    hubs = []
    for node_id, degree in degrees[:15]:
        data = graph.nodes[node_id]
        if data.get("node_type") in {"module", "file", "class"}:
            hubs.append(
                {
                    "id": node_id,
                    "label": data.get("label", node_id),
                    "type": data.get("node_type"),
                    "degree": degree,
                    "file_path": data.get("file_path"),
                }
            )
    modules = []
    for file in parsed.files:
        if file.language != "python":
            continue
        node_id = f"file:{file.path}"
        modules.append(
            {
                "path": file.path,
                "module": file.module_name,
                "symbols": len(file.symbols),
                "imports": len(file.imports),
                "line_count": file.line_count,
                "docstring": (file.module_docstring or "")[:300],
                "in_degree": graph.in_degree(node_id) if graph.has_node(node_id) else 0,
                "out_degree": graph.out_degree(node_id) if graph.has_node(node_id) else 0,
            }
        )
    modules.sort(key=lambda item: (item["symbols"], item["in_degree"]), reverse=True)
    return {
        "nodes": graph.number_of_nodes(),
        "edges": graph.number_of_edges(),
        "node_types": _node_counts(graph),
        "edge_types": _edge_counts(graph),
        "hubs": hubs,
        "cycles": find_cycles(graph),
        "entry_points": entry_points(parsed),
        "modules": modules[:200],
        "call_graph_note": (
            "Call and dependency edges are best-effort name resolution, not a sound call graph."
        ),
    }


def graph_payload(graph: nx.DiGraph, *, max_nodes: int = 300, node_types: set[str] | None = None) -> dict:
    candidates = []
    for node_id, data in graph.nodes(data=True):
        if node_types and data.get("node_type") not in node_types:
            continue
        candidates.append((graph.degree(node_id), node_id, data))
    # Keep high-degree nodes, but always include at least the files.
    candidates.sort(key=lambda item: (-item[0], item[1]))
    selected = candidates[:max_nodes]
    selected_ids = {node_id for _, node_id, _ in selected}
    nodes = [
        {
            "id": node_id,
            "label": data.get("label", node_id),
            "type": data.get("node_type", "unknown"),
            "file_path": data.get("file_path"),
            "symbol": data.get("symbol"),
            "qualname": data.get("qualname"),
            "start_line": data.get("start_line"),
            "end_line": data.get("end_line"),
            "module": data.get("module"),
            "degree": graph.degree(node_id),
        }
        for _, node_id, data in selected
    ]
    edges = [
        {
            "source": source,
            "target": target,
            "type": data.get("edge_type", "unknown"),
            "confidence": data.get("confidence", "unknown"),
        }
        for source, target, data in graph.edges(data=True)
        if source in selected_ids and target in selected_ids
    ]
    return {
        "nodes": nodes,
        "edges": edges,
        "truncated": len(candidates) > len(selected),
        "total_nodes": graph.number_of_nodes(),
        "total_edges": graph.number_of_edges(),
    }
