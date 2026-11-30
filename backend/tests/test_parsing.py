"""Python parsing: AST backend, tree-sitter backend and parity."""

from __future__ import annotations

from app.services.parsing.ast_extractor import extract_python, module_name_for
from app.services.parsing.tree_sitter_extractor import (
    TREE_SITTER_AVAILABLE,
    extract_python_tree_sitter,
)

SOURCE = '''"""Module docstring."""
import os
from typing import Any

from .models import User


class Service:
    """A service."""

    def __init__(self, name: str) -> None:
        self.name = name

    async def run(self, value: int) -> str:
        def helper() -> str:
            return str(value)

        if value > 0 and self.name:
            return helper()
        return ""


@staticmethod
def decorated(x):
    return x
'''


def test_ast_extraction_symbols_and_imports() -> None:
    parsed = extract_python("pkg/service.py", SOURCE)
    assert parsed.parse_error is None
    assert parsed.module_name == "pkg.service"
    assert parsed.module_docstring == "Module docstring."
    assert parsed.line_count == SOURCE.count("\n") + 1

    symbols = {symbol.qualname: symbol for symbol in parsed.symbols}
    assert symbols["Service"].symbol_type == "class"
    assert symbols["Service.__init__"].symbol_type == "method"
    assert symbols["Service.run"].symbol_type == "method"
    assert symbols["Service.run"].is_async is True
    assert symbols["Service.run.helper"].symbol_type == "function"
    assert "helper" in symbols["Service.run"].calls
    # Calls inside nested definitions belong to those definitions, not the parent.
    assert "str" in symbols["Service.run.helper"].calls
    assert symbols["decorated"].decorators == ["staticmethod"]
    assert symbols["Service.run"].branch_count >= 1

    assert {(imp.module, imp.is_from) for imp in parsed.imports} == {
        ("os", False),
        ("typing", True),
        (".models", True),
    }
    assert parsed.symbol_by_name("run") is not None


def test_parse_error_is_reported_not_raised() -> None:
    parsed = extract_python("bad.py", "def broken(:\n    pass\n")
    assert parsed.parse_error is not None
    assert parsed.symbols == []


def test_module_name_for() -> None:
    assert module_name_for("pkg/__init__.py") == "pkg"
    assert module_name_for("pkg/mod.py") == "pkg.mod"
    assert module_name_for("single.py") == "single"


def test_tree_sitter_parity_with_ast() -> None:
    if not TREE_SITTER_AVAILABLE:  # pragma: no cover
        import pytest

        pytest.skip("tree-sitter Python grammar is not installed")
    ast_parsed = extract_python("pkg/service.py", SOURCE)
    ts_parsed = extract_python_tree_sitter("pkg/service.py", SOURCE)
    assert ts_parsed.parse_error is None

    def signatures(parsed):  # noqa: ANN001
        return sorted(
            (symbol.qualname, symbol.symbol_type, symbol.start_line, symbol.end_line)
            for symbol in parsed.symbols
        )

    assert signatures(ts_parsed) == signatures(ast_parsed)
    assert ts_parsed.module_docstring == ast_parsed.module_docstring
    assert sorted((imp.module, tuple(imp.names)) for imp in ts_parsed.imports) == sorted(
        (imp.module, tuple(imp.names)) for imp in ast_parsed.imports
    )
    by_name = {symbol.qualname: symbol for symbol in ts_parsed.symbols}
    assert by_name["Service.run"].is_async is True
    assert "helper" in by_name["Service.run"].calls
    assert by_name["decorated"].decorators == ["staticmethod"]
