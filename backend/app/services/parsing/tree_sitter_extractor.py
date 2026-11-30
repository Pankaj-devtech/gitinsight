"""Optional tree-sitter based Python structure extraction.

Selected by PARSER_BACKEND=tree_sitter or auto (when the grammar is importable). The AST backend
remains the default for reliability; both produce the same data model.
"""

from __future__ import annotations

import ast
import inspect
import re

from app.services.parsing.ast_extractor import module_name_for
from app.services.parsing.models import ImportInfo, ParsedFile, Symbol

try:  # optional dependency
    import tree_sitter_python as tsp
    from tree_sitter import Language, Node, Parser

    _PY_LANGUAGE = Language(tsp.language())
    _PARSER = Parser(_PY_LANGUAGE)
    TREE_SITTER_AVAILABLE = True
except Exception:  # pragma: no cover - exercised only when the grammar is absent
    TREE_SITTER_AVAILABLE = False
    Node = object  # type: ignore[assignment,misc]

_BRANCH_TYPES = {
    "if_statement",
    "for_statement",
    "while_statement",
    "try_statement",
    "with_statement",
    "match_statement",
    "conditional_expression",
    "boolean_operator",
}
_FUNCTION_TYPES = {"function_definition"}
_CLASS_TYPES = {"class_definition"}


def _text(node: Node) -> str:  # type: ignore[valid-type]
    return node.text.decode("utf-8", "replace") if node.text else ""


def _line(node: Node) -> int:  # type: ignore[valid-type]
    return node.start_point[0] + 1


def _end_line(node: Node) -> int:  # type: ignore[valid-type]
    return node.end_point[0] + 1


def _child(node: Node, field: str):  # type: ignore[valid-type]
    return node.child_by_field_name(field)


def _docstring(node: Node) -> str:  # type: ignore[valid-type]
    if node.type == "module":
        candidates = list(node.children)
    else:
        body = _child(node, "body")
        candidates = list(body.children) if body is not None else []
    first = None
    for child in candidates:
        if child.type == "comment":
            continue
        first = child
        break
    if first is None or first.type != "expression_statement" or not first.children:
        return ""
    expression = first.children[0]
    if expression.type != "string":
        return ""
    raw = _text(expression)
    try:
        value = ast.literal_eval(raw)
        if isinstance(value, str):
            return inspect.cleandoc(value)
    except Exception:
        pass
    return re.sub(r"^[rRbBuUfF]{0,2}('''|\"\"\"|'|\")|('''|\"\"\"|'|\")$", "", raw).strip()


def _decorators(node: Node) -> list[str]:  # type: ignore[valid-type]
    parent = node.parent
    if parent is None or parent.type != "decorated_definition":
        return []
    return [
        _text(child).lstrip("@").strip()
        for child in parent.children
        if child.type == "decorator"
    ]


def _calls(node: Node) -> list[str]:  # type: ignore[valid-type]
    calls: list[str] = []

    def visit(current: Node) -> None:  # type: ignore[valid-type]
        if len(calls) >= 200:
            return
        if current.type == "call":
            target = _child(current, "function")
            if target is not None:
                name = _text(target).strip()
                if name and len(name) <= 160:
                    calls.append(name)
        for child in current.children:
            if child.type in _FUNCTION_TYPES or child.type in _CLASS_TYPES:
                if child is not node:
                    continue
            visit(child)

    body = _child(node, "body")
    if body is not None:
        for child in body.children:
            visit(child)
    return list(dict.fromkeys(calls))


def _branches(node: Node) -> int:  # type: ignore[valid-type]
    count = 0

    def visit(current: Node) -> None:  # type: ignore[valid-type]
        nonlocal count
        if current.type in _BRANCH_TYPES:
            count += 1
        for child in current.children:
            visit(child)

    body = _child(node, "body")
    if body is not None:
        visit(body)
    return count


def _signature(node: Node) -> str:  # type: ignore[valid-type]
    name = _text(_child(node, "name")) if _child(node, "name") is not None else "?"
    params = _child(node, "parameters")
    params_text = _text(params).strip() if params is not None else "(...)"
    returns = _child(node, "return_type")
    prefix = "async def" if _text(node).lstrip().startswith("async def") else "def"
    suffix = f" -> {_text(returns).strip()}" if returns is not None else ""
    return f"{prefix} {name}{params_text}{suffix}"


def _imports_from(node: Node) -> list[ImportInfo]:  # type: ignore[valid-type]
    result: list[ImportInfo] = []
    if node.type == "import_statement":
        body = _text(node).strip()[len("import") :].strip()
        for part in body.split(","):
            module = part.strip().split(" as ")[0].strip()
            if module:
                result.append(ImportInfo(module=module, names=[], line=_line(node), is_from=False))
    elif node.type == "import_from_statement":
        body = _text(node).strip()
        match = re.match(r"from\s+([.\w]+)\s+import\s+(.+)", body, re.DOTALL)
        if match:
            module = match.group(1)
            raw_names = match.group(2).replace("(", " ").replace(")", " ")
            names = []
            for part in raw_names.split(","):
                name = part.strip().split(" as ")[0].strip()
                if name and name != "*":
                    names.append(name)
            result.append(ImportInfo(module=module, names=names, line=_line(node), is_from=True))
    return result


def _walk(
    node: Node,  # type: ignore[valid-type]
    *,
    rel_path: str,
    prefix: str,
    parent_class: str | None,
    parent_qual: str | None,
    symbols: list[Symbol],
    imports: list[ImportInfo],
) -> None:
    for child in node.children:
        if child.type in _FUNCTION_TYPES:
            name = _text(_child(child, "name")) if _child(child, "name") else "?"
            qual = f"{prefix}.{name}" if prefix else name
            symbol_type = "method" if parent_class is not None and parent_qual == parent_class else "function"
            symbols.append(
                Symbol(
                    name=name,
                    qualname=qual,
                    symbol_type=symbol_type,
                    file_path=rel_path,
                    language="python",
                    start_line=_line(child),
                    end_line=_end_line(child),
                    signature=_signature(child),
                    docstring=_docstring(child),
                    parent=parent_qual,
                    decorators=_decorators(child),
                    calls=_calls(child),
                    is_async=_text(child).lstrip().startswith("async def"),
                    branch_count=_branches(child),
                )
            )
            _walk(
                child,
                rel_path=rel_path,
                prefix=qual,
                parent_class=parent_class,
                parent_qual=qual,
                symbols=symbols,
                imports=imports,
            )
        elif child.type in _CLASS_TYPES:
            name = _text(_child(child, "name")) if _child(child, "name") else "?"
            qual = f"{prefix}.{name}" if prefix else name
            symbols.append(
                Symbol(
                    name=name,
                    qualname=qual,
                    symbol_type="class",
                    file_path=rel_path,
                    language="python",
                    start_line=_line(child),
                    end_line=_end_line(child),
                    signature=f"class {name}",
                    docstring=_docstring(child),
                    parent=parent_qual,
                    decorators=_decorators(child),
                )
            )
            _walk(
                child,
                rel_path=rel_path,
                prefix=qual,
                parent_class=qual,
                parent_qual=qual,
                symbols=symbols,
                imports=imports,
            )
        elif child.type in ("import_statement", "import_from_statement"):
            imports.extend(_imports_from(child))
        elif child.type == "decorated_definition":
            _walk(
                child,
                rel_path=rel_path,
                prefix=prefix,
                parent_class=parent_class,
                parent_qual=parent_qual,
                symbols=symbols,
                imports=imports,
            )
        else:
            _walk(
                child,
                rel_path=rel_path,
                prefix=prefix,
                parent_class=parent_class,
                parent_qual=parent_qual,
                symbols=symbols,
                imports=imports,
            )


def extract_python_tree_sitter(rel_path: str, source: str) -> ParsedFile:
    parsed = ParsedFile(
        path=rel_path,
        language="python",
        module_name=module_name_for(rel_path),
        source=source,
        line_count=source.count("\n") + 1,
        parser="tree_sitter",
    )
    if not TREE_SITTER_AVAILABLE:  # pragma: no cover
        parsed.parse_error = "tree-sitter Python grammar is not installed"
        return parsed
    tree = _PARSER.parse(source.encode("utf-8", "replace"))
    root = tree.root_node
    if root.has_error:
        parsed.parse_error = "tree-sitter reported syntax errors; extraction may be partial"
    imports: list[ImportInfo] = []
    symbols: list[Symbol] = []
    _walk(
        root,
        rel_path=rel_path,
        prefix="",
        parent_class=None,
        parent_qual=None,
        symbols=symbols,
        imports=imports,
    )
    parsed.imports = imports
    parsed.symbols = sorted(symbols, key=lambda symbol: (symbol.start_line, symbol.qualname))
    parsed.module_docstring = _docstring(root)
    return parsed
