"""Streamlit page smoke and interaction tests (no backend, no network)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from streamlit.string_util import validate_material_icon

FRONTEND_ROOT = Path(__file__).resolve().parents[1]
PAGES = ["Dashboard", "Chat", "Explorer", "Commit impact", "Code health", "PR review"]


def _text(at) -> str:
    parts = [str(item.value) for item in at.markdown]
    parts += [str(item.value) for item in at.caption]
    parts += [str(item.value) for item in at.warning]
    parts += [str(item.value) for item in at.info]
    return "\n".join(parts)


def test_unauthenticated_app_shows_auth(app_test):
    at = app_test("Dashboard", authenticated=False)
    assert not at.exception
    assert any("Sign in" in (tab.label or "") for tab in at.tabs)


@pytest.mark.parametrize("page", PAGES)
def test_authenticated_pages_render(app_test, page):
    at = app_test(page)
    assert not at.exception, [e.value for e in at.exception]
    assert "octo/demo" in _text(at)


def test_chat_renders_grounded_answer_and_citations(app_test, fake_client):
    at = app_test("Chat")
    at.chat_input[0].set_value("How does authentication work?")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    text = _text(at)
    assert "app/auth.py:10" in text
    assert fake_client.calls.count("chat") == 1


def test_impact_button_renders_report(app_test):
    at = app_test("Commit impact")
    buttons = [b for b in at.button if "Analyse impact" in (b.label or "")]
    assert buttons
    buttons[0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    text = _text(at)
    assert "Risk score" in text
    assert "moderate" in text


def test_health_button_renders_report(app_test):
    at = app_test("Code health")
    buttons = [b for b in at.button if "Run analysis" in (b.label or "")]
    assert buttons
    buttons[0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    text = _text(at)
    assert "Analysis tools" in text
    assert "Static findings" in text


def test_pr_review_button_renders_findings(app_test):
    at = app_test("PR review")
    buttons = [b for b in at.button if "Review pull request" in (b.label or "")]
    assert buttons
    buttons[0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    text = _text(at)
    assert "#7" in text
    assert "Findings" in text
    assert any("disabled because no GitHub token" in str(info.value) for info in at.info)


def test_all_material_icons_are_valid():
    pattern = re.compile(r":material/([a-zA-Z0-9_]+):")
    invalid: dict[str, set[str]] = {}
    for path in FRONTEND_ROOT.rglob("*.py"):
        for name in set(pattern.findall(path.read_text(encoding="utf-8"))):
            try:
                validate_material_icon(f":material/{name}:")
            except Exception:  # noqa: BLE001 - any validation failure is a test failure
                invalid.setdefault(name, set()).add(str(path.relative_to(FRONTEND_ROOT)))
    assert not invalid, f"Invalid Material icon shortcodes: {invalid}"
