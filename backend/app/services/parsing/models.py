"""Language-neutral parsed-code data model."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ImportInfo:
    module: str
    names: list[str] = field(default_factory=list)
    line: int = 0
    is_from: bool = False

    @property
    def display(self) -> str:
        if self.is_from:
            names = ", ".join(self.names) if self.names else "*"
            return f"from {self.module} import {names}"
        return f"import {self.module}"


@dataclass
class Symbol:
    name: str
    qualname: str
    symbol_type: str  # function | method | class
    file_path: str
    language: str
    start_line: int
    end_line: int
    signature: str = ""
    docstring: str = ""
    parent: str | None = None
    decorators: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    is_async: bool = False
    branch_count: int = 0

    @property
    def node_id(self) -> str:
        return f"{self.symbol_type}:{self.file_path}::{self.qualname}"

    @property
    def line_count(self) -> int:
        return max(0, self.end_line - self.start_line + 1)


@dataclass
class ParsedFile:
    path: str
    language: str
    module_name: str
    source: str
    line_count: int
    imports: list[ImportInfo] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    module_docstring: str = ""
    parse_error: str | None = None
    parser: str = "ast"

    def symbol_by_name(self, name: str) -> Symbol | None:
        lowered = name.lower()
        for symbol in self.symbols:
            if symbol.name.lower() == lowered or symbol.qualname.lower() == lowered:
                return symbol
        return None


@dataclass
class ParsedRepository:
    files: list[ParsedFile] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    parser: str = "ast"

    @property
    def symbols(self) -> list[Symbol]:
        return [symbol for file in self.files for symbol in file.symbols]

    @property
    def file_map(self) -> dict[str, ParsedFile]:
        return {file.path: file for file in self.files}

    def statistics(self) -> dict:
        symbols = self.symbols
        by_type: dict[str, int] = {}
        for symbol in symbols:
            by_type[symbol.symbol_type] = by_type.get(symbol.symbol_type, 0) + 1
        by_language: dict[str, int] = {}
        for file in self.files:
            by_language[file.language] = by_language.get(file.language, 0) + 1
        return {
            "files": len(self.files),
            "symbols": len(symbols),
            "by_symbol_type": dict(sorted(by_type.items())),
            "by_language": dict(sorted(by_language.items(), key=lambda item: item[1], reverse=True)),
            "parse_errors": len(self.errors),
            "parser": self.parser,
        }
