"""Shared presentation helpers and the application theme."""

from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st

ACCENT = "#22c58b"
ACCENT_DIM = "#128a63"

GLOBAL_CSS = f"""
<style>
#MainMenu, footer {{ visibility: hidden; }}
.block-container {{ padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1180px; }}
[data-testid="stSidebar"] {{
    background: linear-gradient(180deg, #0c1414 0%, #0a0f0f 100%);
    border-right: 1px solid rgba(34, 197, 139, 0.14);
}}
.gi-brand {{
    font-size: 1.55rem; font-weight: 800; letter-spacing: -0.02em;
    background: linear-gradient(90deg, {ACCENT} 0%, #7ef7c8 60%, #e6e9e9 100%);
    -webkit-background-clip: text; background-clip: text; color: transparent;
}}
.gi-sub {{ color: #8aa0a0; font-size: 0.82rem; margin-top: -0.35rem; }}
.gi-hero {{
    border: 1px solid rgba(34, 197, 139, 0.16);
    background: radial-gradient(120% 120% at 0% 0%, rgba(34, 197, 139, 0.13) 0%, rgba(10, 15, 15, 0) 55%),
                linear-gradient(180deg, #101818 0%, #0b1212 100%);
    border-radius: 18px; padding: 1.8rem 2rem; margin-bottom: 1.4rem;
}}
.gi-hero h1 {{ font-size: 2rem; margin: 0 0 0.4rem 0; letter-spacing: -0.02em; }}
.gi-hero p {{ color: #9fb3b3; margin: 0; max-width: 820px; }}
.gi-badge {{
    display: inline-block; padding: 0.16rem 0.6rem; border-radius: 999px;
    font-size: 0.72rem; font-weight: 600; letter-spacing: 0.02em;
    background: rgba(34, 197, 139, 0.12); color: {ACCENT};
    border: 1px solid rgba(34, 197, 139, 0.28); margin-right: 0.35rem;
}}
.gi-badge.warn {{ background: rgba(245, 178, 66, 0.12); color: #f5b242; border-color: rgba(245,178,66,0.3); }}
.gi-badge.err {{ background: rgba(239, 91, 91, 0.13); color: #ef5b5b; border-color: rgba(239,91,91,0.32); }}
.gi-badge.muted {{ background: rgba(138, 160, 160, 0.1); color: #9fb3b3; border-color: rgba(138,160,160,0.24); }}
.gi-card {{
    border: 1px solid rgba(255,255,255,0.06); border-radius: 14px;
    background: linear-gradient(180deg, #101818 0%, #0c1313 100%);
    padding: 1rem 1.1rem; height: 100%;
}}
.gi-card .label {{ color: #8aa0a0; font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.06em; }}
.gi-card .value {{ font-size: 1.5rem; font-weight: 700; margin-top: 0.15rem; }}
.gi-muted {{ color: #8aa0a0; font-size: 0.84rem; }}
.gi-citation {{ border-left: 3px solid rgba(34,197,139,0.45); padding-left: 0.7rem; margin-bottom: 0.55rem; }}
.gi-citation code {{ color: {ACCENT}; }}
div[data-testid="stMetricValue"] {{ font-size: 1.5rem; }}
.stButton > button {{ border-radius: 10px; }}
.stTabs [data-baseweb="tab-list"] {{ gap: 0.4rem; }}
</style>
"""


def inject_theme() -> None:
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)


def error_box(exc: Exception) -> None:
    message = getattr(exc, "message", None) or str(exc)
    st.error(message, icon=":material/error:")


def badge(text: str, tone: str = "") -> str:
    css = "gi-badge" + (f" {tone}" if tone else "")
    return f'<span class="{css}">{text}</span>'


def status_badge(status: str) -> str:
    tone = {
        "ready": "",
        "failed": "err",
        "expired": "muted",
        "pending": "warn",
        "cloning": "warn",
        "indexing": "warn",
    }.get(status, "muted")
    return badge(status.replace("_", " ").title(), tone)


def metric_card(label: str, value: str, hint: str = "") -> str:
    hint_html = f'<div class="gi-muted">{hint}</div>' if hint else ""
    return (
        f'<div class="gi-card"><div class="label">{label}</div>'
        f'<div class="value">{value}</div>{hint_html}</div>'
    )


def muted(text: str) -> None:
    st.markdown(f'<div class="gi-muted">{text}</div>', unsafe_allow_html=True)


def human_bytes(value: int | float | None) -> str:
    if value is None:
        return "—"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def relative_time(iso_timestamp: str | None) -> str:
    if not iso_timestamp:
        return "—"
    try:
        parsed = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
    except ValueError:
        return iso_timestamp
    now = datetime.now(timezone.utc)
    delta = int((parsed - now).total_seconds())
    if delta <= 0:
        return "expired"
    minutes, seconds = divmod(delta, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def format_seconds(seconds: int | None) -> str:
    if not seconds or seconds < 0:
        return "—"
    minutes, sec = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {sec}s"
    return f"{sec}s"


def provider_note(provider: str) -> str:
    if provider == "extractive":
        return (
            "No LLM key is configured. Answers are deterministic extractive summaries of "
            "retrieved code — not generated prose."
        )
    return f"Generated by {provider} from retrieved repository context."
