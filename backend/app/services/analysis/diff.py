"""Unified-diff parsing shared by commit impact and PR analysis."""

from __future__ import annotations

import re
from dataclasses import dataclass

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass
class DiffLine:
    line_number: int
    text: str


@dataclass
class FilePatch:
    path: str
    change_type: str
    added_lines: list[DiffLine]
    removed_count: int
    added_count: int
    has_patch: bool

    @property
    def changed_line_numbers(self) -> set[int]:
        return {line.line_number for line in self.added_lines}


def parse_patch(patch: str | None, *, max_added: int = 5000) -> tuple[list[DiffLine], int, int]:
    """Parse a unified diff patch into added line numbers/text.

    Returns (added_lines, added_count, removed_count).
    """
    if not patch:
        return [], 0, 0
    added: list[DiffLine] = []
    added_count = 0
    removed_count = 0
    current_line: int | None = None
    for raw in patch.splitlines():
        if raw.startswith("@@"):
            match = _HUNK_RE.match(raw)
            current_line = int(match.group(1)) if match else None
            continue
        if current_line is None:
            continue
        if raw.startswith("+++") or raw.startswith("---"):
            continue
        if raw.startswith("+"):
            added_count += 1
            if len(added) < max_added:
                added.append(DiffLine(line_number=current_line, text=raw[1:]))
            current_line += 1
        elif raw.startswith("-"):
            removed_count += 1
        elif raw.startswith(" "):
            current_line += 1
        elif raw.startswith("\\"):
            continue
        else:
            # Some APIs return patches without the leading space on context lines.
            current_line += 1
    return added, added_count, removed_count


def build_file_patches(files: list[dict]) -> list[FilePatch]:
    """Build FilePatch objects from GitHub PR file objects or commit diffs."""
    patches: list[FilePatch] = []
    for item in files:
        path = item.get("path") or item.get("filename") or ""
        if not path:
            continue
        patch = item.get("patch")
        if patch is None:
            patch = item.get("diff")
        added, added_count, removed_count = parse_patch(patch)
        change_type = item.get("change_type") or item.get("status") or "modified"
        patches.append(
            FilePatch(
                path=path.replace("\\", "/"),
                change_type=str(change_type),
                added_lines=added,
                removed_count=removed_count,
                added_count=added_count,
                has_patch=bool(patch),
            )
        )
    return patches
