"""Code change impact analysis for commits in an active session."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import networkx as nx

from app.services.analysis.diff import FilePatch, build_file_patches
from app.services.git_ops.repository import changed_files_for_commit
from app.services.parsing.models import ParsedRepository

TRAVERSAL_EDGE_TYPES = {"calls", "imports", "depends_on"}
MAX_TRAVERSAL_NODES = 800
TEST_PATH_MARKERS = ("test_", "_test.", "/tests/", "/test/", "/spec/", ".spec.", ".test.")


@dataclass
class ChangedSymbol:
    file_path: str
    name: str
    qualname: str
    symbol_type: str
    start_line: int
    end_line: int
    changed_lines: list[int]
    confidence: str

    def as_dict(self) -> dict:
        return {
            "file_path": self.file_path,
            "name": self.name,
            "qualname": self.qualname,
            "symbol_type": self.symbol_type,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "changed_lines": self.changed_lines[:50],
            "confidence": self.confidence,
        }


def map_changed_symbols(
    parsed: ParsedRepository,
    patches: list[FilePatch],
) -> list[ChangedSymbol]:
    file_map = parsed.file_map
    changed: list[ChangedSymbol] = []
    for patch in patches:
        file = file_map.get(patch.path)
        if file is None:
            # File is not indexed (unsupported/binary/skipped): report at file level later.
            continue
        if patch.change_type == "deleted":
            for symbol in file.symbols:
                changed.append(
                    ChangedSymbol(
                        file_path=file.path,
                        name=symbol.name,
                        qualname=symbol.qualname,
                        symbol_type=symbol.symbol_type,
                        start_line=symbol.start_line,
                        end_line=symbol.end_line,
                        changed_lines=[],
                        confidence="file_deleted",
                    )
                )
            continue
        if not patch.added_lines:
            # Renames, mode changes, or patches omitted by the provider.
            for symbol in file.symbols:
                changed.append(
                    ChangedSymbol(
                        file_path=file.path,
                        name=symbol.name,
                        qualname=symbol.qualname,
                        symbol_type=symbol.symbol_type,
                        start_line=symbol.start_line,
                        end_line=symbol.end_line,
                        changed_lines=[],
                        confidence="file_level",
                    )
                )
            continue

        per_symbol: dict[str, list[int]] = {}
        for diff_line in patch.added_lines:
            enclosing = [
                symbol
                for symbol in file.symbols
                if symbol.start_line <= diff_line.line_number <= symbol.end_line
            ]
            if enclosing:
                # Deepest (smallest) enclosing symbol is the most precise owner.
                symbol = min(enclosing, key=lambda item: item.end_line - item.start_line)
                per_symbol.setdefault(symbol.qualname, []).append(diff_line.line_number)
        for symbol in file.symbols:
            lines = per_symbol.get(symbol.qualname)
            if not lines:
                continue
            changed.append(
                ChangedSymbol(
                    file_path=file.path,
                    name=symbol.name,
                    qualname=symbol.qualname,
                    symbol_type=symbol.symbol_type,
                    start_line=symbol.start_line,
                    end_line=symbol.end_line,
                    changed_lines=sorted(set(lines)),
                    confidence="line_mapping",
                )
            )
    # Deduplicate by (file, qualname, confidence).
    seen = set()
    unique: list[ChangedSymbol] = []
    for item in changed:
        key = (item.file_path, item.qualname, item.confidence)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique[:300]


def reverse_dependents(
    graph: nx.DiGraph,
    start_nodes: list[str],
    *,
    max_depth: int = 3,
) -> dict:
    """BFS over reverse dependency edges (who depends on the changed code)."""
    distance: dict[str, int] = {node: 0 for node in start_nodes if graph.has_node(node)}
    parent: dict[str, str] = {}
    via: dict[str, str] = {}
    queue = deque(start_nodes)
    truncated = False
    while queue:
        node = queue.popleft()
        current_depth = distance.get(node, 0)
        if current_depth >= max_depth:
            continue
        for predecessor in graph.predecessors(node):
            edge = graph.get_edge_data(predecessor, node) or {}
            edge_type = edge.get("edge_type")
            if edge_type not in TRAVERSAL_EDGE_TYPES:
                continue
            if predecessor in distance:
                continue
            if len(distance) >= MAX_TRAVERSAL_NODES:
                truncated = True
                break
            distance[predecessor] = current_depth + 1
            parent[predecessor] = node
            via[predecessor] = edge_type
            queue.append(predecessor)
        if truncated:
            break

    results = []
    for node, dist in distance.items():
        if dist == 0:
            continue
        data = graph.nodes[node]
        path = [node]
        cursor = node
        while cursor in parent:
            cursor = parent[cursor]
            path.append(cursor)
        path.reverse()
        results.append(
            {
                "node_id": node,
                "label": data.get("label", node),
                "type": data.get("node_type", "unknown"),
                "file_path": data.get("file_path"),
                "qualname": data.get("qualname"),
                "distance": dist,
                "via": via.get(node, "unknown"),
                "path": [graph.nodes[item].get("label", item) for item in path][:12],
                "path_node_ids": path[:12],
            }
        )
    results.sort(key=lambda item: (item["distance"], item["label"]))
    return {"dependents": results, "truncated": truncated}


def find_related_tests(
    parsed: ParsedRepository,
    changed_files: set[str],
    changed_symbol_names: set[str],
) -> list[dict]:
    tests: list[dict] = []
    stems = {
        path.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
        for path in changed_files
        if "/" in path or "." in path
    }
    stems = {stem for stem in stems if len(stem) >= 3}
    for file in parsed.files:
        lower = file.path.lower()
        if not any(marker in lower for marker in TEST_PATH_MARKERS):
            continue
        reasons: list[str] = []
        stem = lower.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        for changed_stem in stems:
            if changed_stem and changed_stem in stem:
                reasons.append(f"test filename references '{changed_stem}'")
        referenced = [
            name for name in changed_symbol_names if name and name in file.source
        ]
        if referenced:
            reasons.append("mentions changed symbol(s): " + ", ".join(sorted(referenced)[:5]))
        if reasons:
            tests.append({"path": file.path, "reasons": reasons})
    tests.sort(key=lambda item: item["path"])
    return tests[:25]


def _diff_stats(patches: list[FilePatch]) -> tuple[int, int]:
    return (
        sum(patch.added_count for patch in patches),
        sum(patch.removed_count for patch in patches),
    )


def heuristic_risk(
    *,
    patches: list[FilePatch],
    changed_symbols: list[ChangedSymbol],
    direct_count: int,
    indirect_count: int,
    affected_files: int,
    hubs_changed: int,
    related_tests: list[dict],
) -> dict:
    added, removed = _diff_stats(patches)
    factors = [
        {
            "factor": "changed_files",
            "raw": len(patches),
            "weight": 2,
            "contribution": min(20, len(patches) * 2),
            "explanation": "Each changed file adds review surface (capped at 20).",
        },
        {
            "factor": "changed_symbols",
            "raw": len(changed_symbols),
            "weight": 1,
            "contribution": min(15, len(changed_symbols)),
            "explanation": "More changed symbols means more behaviour can shift (capped at 15).",
        },
        {
            "factor": "direct_dependents",
            "raw": direct_count,
            "weight": 3,
            "contribution": min(20, direct_count * 3),
            "explanation": "Callers/importers directly affected (capped at 20).",
        },
        {
            "factor": "indirect_dependents",
            "raw": indirect_count,
            "weight": 1,
            "contribution": min(15, indirect_count),
            "explanation": "Transitive dependents within the traversal depth (capped at 15).",
        },
        {
            "factor": "blast_radius_files",
            "raw": affected_files,
            "weight": 2,
            "contribution": min(15, affected_files * 2),
            "explanation": "Distinct affected files (capped at 15).",
        },
        {
            "factor": "changed_high_centrality_modules",
            "raw": hubs_changed,
            "weight": 5,
            "contribution": min(10, hubs_changed * 5),
            "explanation": "Changed modules that are high-degree hubs (capped at 10).",
        },
        {
            "factor": "diff_size",
            "raw": added + removed,
            "weight": 1,
            "contribution": min(10, (added + removed) // 50),
            "explanation": "Added+removed lines, 1 point per 50 lines (capped at 10).",
        },
        {
            "factor": "missing_related_tests",
            "raw": len(related_tests),
            "weight": 10,
            "contribution": 0 if related_tests else 10,
            "explanation": "No related test files were detected by path/name heuristics.",
        },
    ]
    score = min(100, sum(factor["contribution"] for factor in factors))
    if score < 30:
        level = "low"
    elif score < 60:
        level = "moderate"
    elif score < 80:
        level = "high"
    else:
        level = "critical"
    return {
        "score": score,
        "level": level,
        "factors": factors,
        "limitations": (
            "This is a transparent heuristic, not a measured probability of defects. "
            "Centrality and dependency counts come from a best-effort name-resolved graph; "
            "call edges may be missing or ambiguous. Test detection uses path/name heuristics, "
            "not executed coverage."
        ),
    }


def analyze_commit(root, parsed: ParsedRepository, graph: nx.DiGraph, sha: str, *, max_depth: int = 3) -> dict:
    changed, diff_text = changed_files_for_commit(root, sha)
    patches = build_file_patches(changed)
    changed_symbols = map_changed_symbols(parsed, patches)
    changed_files = {patch.path for patch in patches}

    start_nodes: list[str] = []
    for symbol in changed_symbols:
        node_id = f"{symbol.symbol_type}:{symbol.file_path}::{symbol.qualname}"
        if graph.has_node(node_id):
            start_nodes.append(node_id)
    if not start_nodes:
        start_nodes = [f"file:{path}" for path in changed_files if graph.has_node(f"file:{path}")]

    traversal = reverse_dependents(graph, start_nodes, max_depth=max_depth)
    dependents = traversal["dependents"]
    direct = [item for item in dependents if item["distance"] == 1]
    indirect = [item for item in dependents if item["distance"] > 1]
    affected_files = sorted(
        {
            item["file_path"]
            for item in dependents
            if item.get("file_path") and item["file_path"] not in changed_files
        }
    )

    files_by_degree = sorted(
        (
            (graph.degree(f"file:{path}"), path)
            for path in {patch.path for patch in patches}
            if graph.has_node(f"file:{path}")
        ),
        reverse=True,
    )
    hubs_changed = sum(1 for degree, _ in files_by_degree if degree >= 5)
    related_tests = find_related_tests(
        parsed, changed_files, {symbol.name for symbol in changed_symbols}
    )
    risk = heuristic_risk(
        patches=patches,
        changed_symbols=changed_symbols,
        direct_count=len(direct),
        indirect_count=len(indirect),
        affected_files=len(affected_files),
        hubs_changed=hubs_changed,
        related_tests=related_tests,
    )

    warnings = []
    if any(not patch.has_patch for patch in patches):
        warnings.append(
            "Some changed files had no textual patch (binary or omitted); they were treated "
            "as file-level changes."
        )
    if traversal["truncated"]:
        warnings.append("Dependency traversal was truncated at the safety limit.")

    return {
        "commit": {
            "sha": sha,
            "diff_excerpt": diff_text[:4000],
            "diff_truncated": len(diff_text) >= 4000,
        },
        "changed_files": [
            {
                "path": patch.path,
                "change_type": patch.change_type,
                "added": patch.added_count,
                "removed": patch.removed_count,
                "has_patch": patch.has_patch,
                "indexed": patch.path in parsed.file_map,
            }
            for patch in patches
        ],
        "changed_symbols": [symbol.as_dict() for symbol in changed_symbols],
        "direct_dependents": direct[:100],
        "indirect_dependents": indirect[:200],
        "affected_files": affected_files[:200],
        "related_tests": related_tests,
        "risk": risk,
        "summary": {
            "changed_files": len(changed_files),
            "changed_symbols": len(changed_symbols),
            "direct_dependents": len(direct),
            "indirect_dependents": len(indirect),
            "affected_files": len(affected_files),
            "related_tests": len(related_tests),
        },
        "warnings": warnings,
    }
