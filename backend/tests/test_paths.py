"""Filesystem safety tests: no deletion or read outside the sessions root."""

from __future__ import annotations

import pytest

from app.services.security.paths import (
    UnsafePathError,
    is_uuid_name,
    safe_delete_tree,
    safe_resolve_relative,
)

UUID = "123e4567-e89b-12d3-a456-426614174000"


def test_uuid_name_detection() -> None:
    assert is_uuid_name(UUID)
    assert not is_uuid_name("..")
    assert not is_uuid_name("123e4567")
    assert not is_uuid_name(UUID + "/x")


def test_safe_delete_tree_only_direct_children(tmp_path) -> None:
    root = tmp_path / "sessions"
    child = root / UUID
    (child / "repo" / "pkg").mkdir(parents=True)
    (child / "repo" / "pkg" / "a.py").write_text("x = 1\n", encoding="utf-8")

    assert safe_delete_tree(child, root, require_direct_child=True) is True
    assert not child.exists()
    # Idempotent.
    assert safe_delete_tree(child, root, require_direct_child=True) is True


def test_refuses_root_and_outside_and_nested(tmp_path) -> None:
    root = tmp_path / "sessions"
    child = root / UUID
    nested = child / "repo"
    nested.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()

    assert safe_delete_tree(root, root) is False
    assert safe_delete_tree(outside, root) is False
    assert safe_delete_tree(nested, root, require_direct_child=True) is False
    assert nested.exists()
    assert outside.exists()


def test_safe_resolve_relative(tmp_path) -> None:
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "a.py").write_text("x = 1\n", encoding="utf-8")

    assert safe_resolve_relative(root, "pkg/a.py") == (root / "pkg" / "a.py").resolve()
    assert safe_resolve_relative(root, "pkg\\a.py") == (root / "pkg" / "a.py").resolve()

    for bad in ["../escape", "/etc/passwd", "C:\\Windows\\system.ini", "a/../../b", ""]:
        with pytest.raises(UnsafePathError):
            safe_resolve_relative(root, bad)
