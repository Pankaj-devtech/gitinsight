"""Repository scanner: sensitive-file, binary and ignore filtering."""

from __future__ import annotations

from app.services.indexing.scanner import scan_repository


def _write(path, content) -> None:  # noqa: ANN001
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")


def test_scanner_filters_sensitive_binary_and_ignored(tmp_path) -> None:
    root = tmp_path / "repo"
    _write(root / "app" / "main.py", "print('hello')\n")
    _write(root / "README.md", "# hi\n")
    _write(root / ".env", "SECRET=abc\n")
    _write(root / "config" / "service-account.json", '{"key": "x"}')
    _write(root / "certs" / "server.pem", "-----BEGIN-----\n")
    _write(root / "binary.bin", b"\x00\x01\x02")
    _write(root / "nul.py", b"x = 1\x00\n")
    _write(root / "node_modules" / "pkg" / "index.js", "module.exports = 1\n")
    _write(root / "image.png", b"\x89PNG\r\n")
    _write(root / "package-lock.json", "{}")

    result = scan_repository(
        root, max_files=100, max_file_size_bytes=1024 * 1024, max_total_bytes=10 * 1024 * 1024
    )
    paths = {file.rel_path for file in result.files}
    assert paths == {"app/main.py", "README.md"}
    assert result.skipped_sensitive >= 3
    assert result.skipped_binary >= 1
    assert result.skipped_unsupported >= 2
    assert result.languages == {"markdown": 1, "python": 1}


def test_scanner_respects_caps_and_ordering(tmp_path) -> None:
    root = tmp_path / "repo"
    for index in range(5):
        _write(root / f"f{index}.py", "x = 1\n")
    result = scan_repository(
        root, max_files=3, max_file_size_bytes=1024, max_total_bytes=10 * 1024
    )
    assert len(result.files) == 3
    assert result.truncated is True
    assert [file.rel_path for file in result.files] == ["f0.py", "f1.py", "f2.py"]


def test_scanner_skips_oversized_files(tmp_path) -> None:
    root = tmp_path / "repo"
    _write(root / "small.py", "x = 1\n")
    _write(root / "large.py", "x = 1\n" * 1000)
    result = scan_repository(
        root, max_files=10, max_file_size_bytes=100, max_total_bytes=1024 * 1024
    )
    assert [file.rel_path for file in result.files] == ["small.py"]
    assert result.skipped_large == 1
