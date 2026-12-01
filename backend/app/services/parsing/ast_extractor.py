"""Python structure extraction using the standard library AST (reliable default)."""

from __future__ import annotations

import ast
from pathlib import Path

from app.services.parsing.models import ImportInfo, ParsedFile, Symbol

_BRANCH_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncWith,
    ast.BoolOp,
    ast.IfExp,
    ast.comprehension,
    ast.Match,
)


class _CallCollector(ast.NodeVisitor):
    """Collect call targets inside one symbol without descending into nested definitions."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
        try:
            target = ast.unparse(node.func)
        except Exception:
            target = getattr(node.func, "id", "")
        target = target.strip()
        if target and len(target) <= 160:
            self.calls.append(target)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
        return

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # noqa: N802
        return

    def visit_ClassDef(self, node: ast.ClassDef) -> None:  # noqa: N802
        return


class _BranchCounter(ast.NodeVisitor):
    def __init__(self) -> None:
        self.count = 0

    def generic_visit(self, node: ast.AST) -> None:
        if isinstance(node, _BRANCH_NODES):
            self.count += 1
        # Count boolean operators' values rather than the BoolOp node alone.
        if isinstance(node, ast.BoolOp):
            self.count += max(0, len(node.values) - 1)
        super().generic_visit(node)


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    try:
        args = ast.unparse(node.args)
    except Exception:
        args = "(...)"
    returns = ""
    if node.returns is not None:
        try:
            returns = f" -> {ast.unparse(node.returns)}"
        except Exception:
            returns = ""
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    return f"{prefix} {node.name}{args}{returns}"


def _decorators(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> list[str]:
    result = []
    for decorator in node.decorator_list:
        try:
            result.append(ast.unparse(decorator))
        except Exception:
            continue
    return result


def _calls_in(node: ast.AST) -> list[str]:
    collector = _CallCollector()
    for child in ast.iter_child_nodes(node):
        collector.visit(child)
    # De-duplicate while keeping deterministic first-seen order.
    return list(dict.fromkeys(collector.calls))[:200]


def _branches_in(node: ast.AST) -> int:
    counter = _BranchCounter()
    for child in ast.iter_child_nodes(node):
        counter.visit(child)
    return counter.count


def _class_symbol(node: ast.ClassDef, rel_path: str, qualname: str, parent: str | None) -> Symbol:
    return Symbol(
        name=node.name,
        qualname=qualname,
        symbol_type="class",
        file_path=rel_path,
        language="python",
        start_line=node.lineno,
        end_line=getattr(node, "end_lineno", node.lineno) or node.lineno,
        signature=f"class {node.name}",
        docstring=ast.get_docstring(node, clean=True) or "",
        parent=parent,
        decorators=_decorators(node),
        calls=[],
        is_async=False,
        branch_count=0,
    )


def _function_symbol(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    rel_path: str,
    qualname: str,
    parent: str | None,
    symbol_type: str,
) -> Symbol:
    return Symbol(
        name=node.name,
        qualname=qualname,
        symbol_type=symbol_type,
        file_path=rel_path,
        language="python",
        start_line=node.lineno,
        end_line=getattr(node, "end_lineno", node.lineno) or node.lineno,
        signature=_signature(node),
        docstring=ast.get_docstring(node, clean=True) or "",
        parent=parent,
        decorators=_decorators(node),
        calls=_calls_in(node),
        is_async=isinstance(node, ast.AsyncFunctionDef),
        branch_count=_branches_in(node),
    )


def _walk_scope(
    body: list[ast.stmt],
    *,
    rel_path: str,
    qualname_prefix: str,
    parent_class: str | None,
    parent_qualname: str | None,
    symbols: list[Symbol],
    imports: list[ImportInfo],
) -> None:
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbol_type = "method" if parent_class is not None and parent_qualname == parent_class else "function"
            qualname = f"{qualname_prefix}.{node.name}" if qualname_prefix else node.name
            symbols.append(
                _function_symbol(node, rel_path, qualname, parent_qualname, symbol_type)
            )
            _walk_scope(
                node.body,
                rel_path=rel_path,
                qualname_prefix=qualname,
                parent_class=parent_class,
                parent_qualname=qualname,
                symbols=symbols,
                imports=imports,
            )
        elif isinstance(node, ast.ClassDef):
            qualname = f"{qualname_prefix}.{node.name}" if qualname_prefix else node.name
            symbols.append(_class_symbol(node, rel_path, qualname, parent_qualname))
            _walk_scope(
                node.body,
                rel_path=rel_path,
                qualname_prefix=qualname,
                parent_class=qualname,
                parent_qualname=qualname,
                symbols=symbols,
                imports=imports,
            )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(
                    ImportInfo(module=alias.name, names=[], line=node.lineno, is_from=False)
                )
        elif isinstance(node, ast.ImportFrom):
            module = "." * node.level + (node.module or "")
            imports.append(
                ImportInfo(
                    module=module,
                    names=[alias.name for alias in node.names],
                    line=node.lineno,
                    is_from=True,
                )
            )


def module_name_for(rel_path: str) -> str:
    path = Path(rel_path)
    parts = list(path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else path.stem


def extract_python(rel_path: str, source: str) -> ParsedFile:
    parsed = ParsedFile(
        path=rel_path,
        language="python",
        module_name=module_name_for(rel_path),
        source=source,
        line_count=source.count("\n") + 1,
        parser="ast",
    )
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        parsed.parse_error = f"{type(exc).__name__}: {exc}"
        return parsed

    parsed.module_docstring = ast.get_docstring(tree, clean=True) or ""
    imports: list[ImportInfo] = []
    symbols: list[Symbol] = []
    _walk_scope(
        tree.body,
        rel_path=rel_path,
        qualname_prefix="",
        parent_class=None,
        parent_qualname=None,
        symbols=symbols,
        imports=imports,
    )
    parsed.imports = imports
    parsed.symbols = symbols
    return parsed
