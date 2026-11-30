"""Code health analysis using established tools (Ruff, Bandit, Radon).

Repository code is never executed. Tools are run as subprocesses in the session workspace with
timeouts. Missing tools are reported as unavailable, never as "zero findings".
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.config import get_settings
from app.db.base import utcnow

logger = logging.getLogger("gitinsight.health")

_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONNOUSERSITE": "1", "NO_COLOR": "1"})
    return env


def _run(root: Path, args: list[str]) -> tuple[bool, str, str]:
    timeout = get_settings().analysis_tool_timeout_seconds
    try:
        completed = subprocess.run(
            args,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_env(),
            shell=False,
        )
    except FileNotFoundError:
        return False, "", "tool not installed"
    except subprocess.TimeoutExpired:
        return False, "", f"analysis timed out after {timeout}s"
    except OSError as exc:
        return False, "", f"could not run tool ({type(exc).__name__})"
    return True, completed.stdout or "", completed.stderr or ""


def _rel(root: Path, filename: str) -> str | None:
    if not filename:
        return None
    try:
        path = Path(filename)
        if not path.is_absolute():
            path = (root / path).resolve()
        resolved = path.resolve()
        if root.resolve() not in resolved.parents and resolved != root.resolve():
            return None
        return resolved.relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return None


def _ruff_severity(code: str) -> str:
    if code.startswith(("F821", "F822", "F823", "E9")):
        return "high"
    if code.startswith(("F", "E", "B")):
        return "medium"
    return "low"


def _tool_ruff(root: Path) -> dict:
    started = time.perf_counter()
    ok, stdout, stderr = _run(
        root,
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--output-format",
            "json",
            "--no-cache",
            "--isolated",
            "--select",
            "E,F,W,B",
            "--ignore",
            "E501",
            ".",
        ],
    )
    elapsed = int((time.perf_counter() - started) * 1000)
    if not ok:
        return {"available": False, "error": stderr.strip()[:400], "findings": [], "count": 0}
    try:
        payload = json.loads(stdout or "[]")
    except ValueError:
        return {
            "available": True,
            "error": "could not parse Ruff JSON output",
            "findings": [],
            "count": 0,
            "duration_ms": elapsed,
        }
    findings = []
    for item in payload if isinstance(payload, list) else []:
        path = _rel(root, item.get("filename", ""))
        if path is None:
            continue
        code = item.get("code") or "RUFF"
        location = item.get("location") or {}
        findings.append(
            {
                "tool": "ruff",
                "rule": code,
                "severity": _ruff_severity(code),
                "message": (item.get("message") or "")[:500],
                "file_path": path,
                "line": location.get("row"),
                "column": location.get("column"),
                "url": item.get("url"),
            }
        )
    findings.sort(key=lambda item: (_SEVERITY_ORDER.get(item["severity"], 9), item["file_path"], item["line"] or 0))
    return {
        "available": True,
        "error": None,
        "findings": findings[:400],
        "count": len(findings),
        "duration_ms": elapsed,
        "truncated": len(findings) > 400,
    }


def _tool_bandit(root: Path) -> dict:
    started = time.perf_counter()
    ok, stdout, stderr = _run(
        root,
        [
            sys.executable,
            "-m",
            "bandit",
            "-r",
            "-f",
            "json",
            "-q",
            "--exclude",
            ".git,node_modules,venv,.venv,dist,build,target",
            ".",
        ],
    )
    elapsed = int((time.perf_counter() - started) * 1000)
    if not ok:
        return {"available": False, "error": stderr.strip()[:400], "findings": [], "count": 0}
    try:
        payload = json.loads(stdout or "{}")
    except ValueError:
        return {
            "available": True,
            "error": "could not parse Bandit JSON output",
            "findings": [],
            "count": 0,
            "duration_ms": elapsed,
        }
    findings = []
    for item in payload.get("results", []):
        path = _rel(root, item.get("filename", ""))
        if path is None:
            continue
        severity = (item.get("issue_severity") or "LOW").lower()
        confidence = (item.get("issue_confidence") or "LOW").lower()
        findings.append(
            {
                "tool": "bandit",
                "rule": item.get("test_id") or "BANDIT",
                "title": item.get("test_name") or "",
                "severity": severity if severity in _SEVERITY_ORDER else "low",
                "confidence": confidence,
                "message": (item.get("issue_text") or "")[:500],
                "file_path": path,
                "line": item.get("line_number"),
                "code": (item.get("code") or "")[:400],
            }
        )
    findings.sort(key=lambda item: (_SEVERITY_ORDER.get(item["severity"], 9), item["file_path"], item["line"] or 0))
    return {
        "available": True,
        "error": None,
        "findings": findings[:300],
        "count": len(findings),
        "duration_ms": elapsed,
        "truncated": len(findings) > 300,
    }


def _tool_radon_cc(root: Path) -> dict:
    started = time.perf_counter()
    ok, stdout, stderr = _run(
        root, [sys.executable, "-m", "radon", "cc", "-j", "-s", "."]
    )
    elapsed = int((time.perf_counter() - started) * 1000)
    if not ok:
        return {"available": False, "error": stderr.strip()[:400], "blocks": [], "count": 0}
    try:
        payload = json.loads(stdout or "{}")
    except ValueError:
        return {
            "available": True,
            "error": "could not parse Radon JSON output",
            "blocks": [],
            "count": 0,
            "duration_ms": elapsed,
        }
    blocks = []
    seen = set()
    for filename, entries in payload.items():
        path = _rel(root, filename)
        if path is None:
            continue
        for entry in entries if isinstance(entries, list) else []:
            if entry.get("type") not in ("function", "method"):
                continue
            key = (path, entry.get("lineno"), entry.get("name"), entry.get("classname"))
            if key in seen:
                continue
            seen.add(key)
            name = entry.get("name") or "?"
            classname = entry.get("classname")
            blocks.append(
                {
                    "file_path": path,
                    "name": name,
                    "qualname": f"{classname}.{name}" if classname else name,
                    "type": entry.get("type"),
                    "complexity": entry.get("complexity", 0),
                    "rank": entry.get("rank", "A"),
                    "line": entry.get("lineno"),
                    "end_line": entry.get("endline"),
                }
            )
    blocks.sort(key=lambda item: (-item["complexity"], item["file_path"], item["line"] or 0))
    return {
        "available": True,
        "error": None,
        "blocks": blocks[:1000],
        "count": len(blocks),
        "duration_ms": elapsed,
        "truncated": len(blocks) > 1000,
    }


def _tool_radon_mi(root: Path) -> dict:
    started = time.perf_counter()
    ok, stdout, stderr = _run(root, [sys.executable, "-m", "radon", "mi", "-j", "."])
    elapsed = int((time.perf_counter() - started) * 1000)
    if not ok:
        return {"available": False, "error": stderr.strip()[:400], "files": [], "count": 0}
    try:
        payload = json.loads(stdout or "{}")
    except ValueError:
        return {
            "available": True,
            "error": "could not parse Radon MI output",
            "files": [],
            "count": 0,
            "duration_ms": elapsed,
        }
    files = []
    for filename, entry in payload.items():
        path = _rel(root, filename)
        if path is None or not isinstance(entry, dict):
            continue
        files.append({"file_path": path, "mi": entry.get("mi"), "rank": entry.get("rank")})
    files.sort(key=lambda item: item["mi"] if item["mi"] is not None else 100)
    return {
        "available": True,
        "error": None,
        "files": files[:300],
        "count": len(files),
        "duration_ms": elapsed,
    }


def detect_duplicate_symbols(parsed, *, min_lines: int = 8) -> list[dict]:
    """Heuristic duplication detector over parsed symbol bodies (normalised text)."""
    groups: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for file in parsed.files:
        lines = file.source.splitlines()
        for symbol in file.symbols:
            if symbol.symbol_type == "class":
                continue
            body = lines[symbol.start_line - 1 : symbol.end_line]
            if len(body) < min_lines:
                continue
            normalised = [
                line.strip()
                for line in body
                if line.strip() and not line.strip().startswith(("#", "//", "*", "/*"))
            ]
            if len(normalised) < min_lines:
                continue
            digest = "\n".join(normalised)
            if len(digest) < 200:
                continue
            groups[(digest, len(normalised))].append(
                {
                    "file_path": file.path,
                    "qualname": symbol.qualname,
                    "start_line": symbol.start_line,
                    "end_line": symbol.end_line,
                }
            )
    duplicates = []
    for (digest, line_count), occurrences in groups.items():
        if len(occurrences) < 2:
            continue
        duplicates.append(
            {
                "fingerprint": __import__("hashlib").sha1(digest.encode()).hexdigest()[:12],
                "line_count": line_count,
                "occurrences": occurrences[:10],
            }
        )
    duplicates.sort(key=lambda item: (-item["line_count"], len(item["occurrences"])))
    return duplicates[:20]


def _risk_indicators(summary: dict, blocks: list[dict], findings: list[dict], cycles: list) -> list[dict]:
    indicators = []
    high_complexity = [block for block in blocks if block["complexity"] >= 11]
    if high_complexity:
        indicators.append(
            {
                "indicator": "High cyclomatic complexity",
                "severity": "high" if any(b["complexity"] >= 20 for b in high_complexity) else "medium",
                "detail": f"{len(high_complexity)} function(s) have complexity >= 11 "
                          f"(threshold from Radon ranks).",
            }
        )
    high_security = [
        finding for finding in findings if finding["tool"] == "bandit" and finding["severity"] == "high"
    ]
    if high_security:
        indicators.append(
            {
                "indicator": "High-severity security findings",
                "severity": "high",
                "detail": f"{len(high_security)} high-severity Bandit finding(s) detected.",
            }
        )
    if cycles:
        indicators.append(
            {
                "indicator": "Circular dependencies",
                "severity": "medium",
                "detail": f"{len(cycles)} dependency cycle(s) detected in the best-effort code graph.",
            }
        )
    if summary["test_presence_ratio"] < 0.1 and summary["source_files"] >= 5:
        indicators.append(
            {
                "indicator": "Low test presence",
                "severity": "medium",
                "detail": "Fewer than 10% of source files have matching test-file names. "
                          "Presence only; tests are not executed.",
            }
        )
    if summary["duplicate_groups"]:
        indicators.append(
            {
                "indicator": "Potential duplication",
                "severity": "low",
                "detail": f"{summary['duplicate_groups']} group(s) of near-identical symbol bodies "
                          "detected by normalised-text hashing (heuristic).",
            }
        )
    return indicators


def run_health_analysis(session_index, *, force: bool = False) -> dict:
    settings = get_settings()
    now = time.time()
    if (
        not force
        and session_index.health_cache is not None
        and now - session_index.health_cached_at < 300
    ):
        return session_index.health_cache

    root: Path = session_index.repo_root
    parsed = session_index.parsed
    warnings: list[str] = []

    with ThreadPoolExecutor(max_workers=3) as executor:
        ruff_future = executor.submit(_tool_ruff, root)
        bandit_future = executor.submit(_tool_bandit, root)
        radon_future = executor.submit(_tool_radon_cc, root)
        mi_future = executor.submit(_tool_radon_mi, root)
        ruff = ruff_future.result()
        bandit = bandit_future.result()
        radon = radon_future.result()
        maintainability = mi_future.result()

    for name, result in (
        ("Ruff", ruff),
        ("Bandit", bandit),
        ("Radon CC", radon),
        ("Radon MI", maintainability),
    ):
        if not result.get("available"):
            warnings.append(f"{name} unavailable: {result.get('error')}")
        elif result.get("error"):
            warnings.append(f"{name}: {result['error']}")

    findings = list(ruff.get("findings", [])) + list(bandit.get("findings", []))
    severity_counts = {"high": 0, "medium": 0, "low": 0, "info": 0}
    for finding in findings:
        severity_counts[finding.get("severity", "info")] = (
            severity_counts.get(finding.get("severity", "info"), 0) + 1
        )

    blocks = radon.get("blocks", [])
    complexities = [block["complexity"] for block in blocks]
    average = round(sum(complexities) / len(complexities), 2) if complexities else None

    test_files = [
        file.path
        for file in parsed.files
        if any(
            marker in file.path.lower()
            for marker in ("test_", "_test.", "/tests/", "/test/", "/spec/", ".spec.", ".test.")
        )
    ]
    source_files = [file.path for file in parsed.files if file.language == "python"]
    duplicates = detect_duplicate_symbols(parsed)
    graph_summary = session_index.graph_summary or {}

    summary = {
        "static_findings": len(findings),
        "security_findings": len(bandit.get("findings", [])),
        "high_severity_findings": severity_counts.get("high", 0),
        "complex_functions": len([block for block in blocks if block["complexity"] >= 11]),
        "duplicate_groups": len(duplicates),
        "cycles": len(graph_summary.get("cycles", [])),
        "test_files": len(test_files),
        "source_files": len(source_files),
        "test_presence_ratio": round(len(test_files) / len(source_files), 3) if source_files else 0.0,
        "average_complexity": average,
    }
    risk_indicators = _risk_indicators(summary, blocks, findings, graph_summary.get("cycles", []))

    result = {
        "generated_at": utcnow().isoformat() + "Z",
        "tools": {
            "ruff": {
                "available": ruff.get("available", False),
                "error": ruff.get("error"),
                "count": ruff.get("count", 0),
                "duration_ms": ruff.get("duration_ms"),
            },
            "bandit": {
                "available": bandit.get("available", False),
                "error": bandit.get("error"),
                "count": bandit.get("count", 0),
                "duration_ms": bandit.get("duration_ms"),
            },
            "radon_cc": {
                "available": radon.get("available", False),
                "error": radon.get("error"),
                "count": radon.get("count", 0),
                "duration_ms": radon.get("duration_ms"),
            },
            "radon_mi": {
                "available": maintainability.get("available", False),
                "error": maintainability.get("error"),
                "count": maintainability.get("count", 0),
                "duration_ms": maintainability.get("duration_ms"),
            },
        },
        "summary": summary,
        "severity_counts": severity_counts,
        "findings": findings[:500],
        "complexity": {
            "top": blocks[:40],
            "over_10": len([value for value in complexities if value > 10]),
            "over_20": len([value for value in complexities if value > 20]),
            "average": average,
        },
        "maintainability": {
            "lowest": [
                item for item in maintainability.get("files", []) if item.get("rank") in ("B", "C")
            ][:20]
        },
        "duplicates": duplicates,
        "graph": {
            "cycles": graph_summary.get("cycles", [])[:10],
            "hubs": graph_summary.get("hubs", [])[:10],
        },
        "risk_indicators": risk_indicators,
        "warnings": warnings,
        "notes": [
            "Tests are not executed on the server because repository code is untrusted. "
            "The test indicator measures test-file presence, not coverage.",
            "Complexity, lint and security results depend on Ruff, Bandit and Radon being "
            "installed in the backend environment.",
            "Risk indicators are thresholds over reported metrics, not a predicted probability.",
        ],
        "limits": {
            "max_findings_returned": 500,
            "analysis_timeout_seconds": settings.analysis_tool_timeout_seconds,
        },
    }
    session_index.health_cache = result
    session_index.health_cached_at = now
    return result
