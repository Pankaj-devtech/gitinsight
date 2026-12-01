"""LLM provider abstraction.

Providers are HTTP clients to free-tier hosted APIs (Groq, Gemini). No local inference.
The extractive provider keeps the product usable with zero API keys and is clearly labelled;
it is not an LLM.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.config import get_settings
from app.core.errors import UpstreamError

logger = logging.getLogger("gitinsight.llm")


@dataclass
class Message:
    role: str  # system | user | assistant
    content: str


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    latency_ms: int
    warnings: list[str] = field(default_factory=list)


class LLMProvider(Protocol):
    name: str
    model: str

    def complete(self, messages: list[Message], *, max_tokens: int, temperature: float) -> LLMResult: ...


def _sleep_for_retry(attempt: int, retry_after: str | None) -> None:
    if retry_after:
        try:
            delay = min(float(retry_after), 10.0)
        except ValueError:
            delay = min(2.0**attempt, 8.0)
    else:
        delay = min(2.0**attempt, 8.0)
    time.sleep(max(0.2, delay))


class _HttpProvider:
    name = "http"
    model = ""

    def __init__(self) -> None:
        self.settings = get_settings()

    def _post(self, url: str, *, headers: dict[str, str], payload: dict) -> dict:
        attempts = self.settings.llm_max_retries + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                with httpx.Client(timeout=self.settings.llm_timeout_seconds) as client:
                    response = client.post(url, headers=headers, json=payload)
                if response.status_code == 429 or response.status_code >= 500:
                    last_error = UpstreamError(
                        "The language model provider is rate-limiting or unavailable. "
                        "Try again shortly."
                    )
                    if attempt < attempts - 1:
                        _sleep_for_retry(attempt, response.headers.get("retry-after"))
                        continue
                if response.status_code == 401 or response.status_code == 403:
                    raise UpstreamError(
                        "The configured LLM API key was rejected by the provider.",
                        code="llm_auth_failed",
                    )
                if response.status_code >= 400:
                    logger.warning(
                        "%s returned HTTP %s", self.name, response.status_code
                    )
                    raise UpstreamError(
                        "The language model provider returned an error. Try again later.",
                        code="llm_error",
                    )
                return response.json()
            except httpx.TimeoutException as exc:
                last_error = exc
                if attempt < attempts - 1:
                    _sleep_for_retry(attempt, None)
                    continue
                raise UpstreamError(
                    "The language model request timed out. Try a shorter question.",
                    code="llm_timeout",
                ) from exc
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < attempts - 1:
                    _sleep_for_retry(attempt, None)
                    continue
                raise UpstreamError(
                    "Could not reach the language model provider.",
                    code="llm_unreachable",
                ) from exc
        if isinstance(last_error, UpstreamError):
            raise last_error
        raise UpstreamError("The language model provider failed.", code="llm_error")


class GroqProvider(_HttpProvider):
    name = "groq"

    def __init__(self) -> None:
        super().__init__()
        if not self.settings.groq_api_key:
            raise UpstreamError("GROQ_API_KEY is not configured.", code="llm_not_configured")
        self.model = self.settings.groq_model

    def complete(self, messages: list[Message], *, max_tokens: int, temperature: float) -> LLMResult:
        started = time.perf_counter()
        payload = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.settings.groq_api_key}",
            "Content-Type": "application/json",
            "User-Agent": "GitInsight/2.0",
        }
        data = self._post(
            f"{self.settings.groq_base_url.rstrip('/')}/chat/completions",
            headers=headers,
            payload=payload,
        )
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise UpstreamError("Unexpected response from Groq.", code="llm_bad_response") from exc
        return LLMResult(
            text=text.strip(),
            provider=self.name,
            model=self.model,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


class GeminiProvider(_HttpProvider):
    name = "gemini"

    def __init__(self) -> None:
        super().__init__()
        if not self.settings.gemini_api_key:
            raise UpstreamError("GEMINI_API_KEY is not configured.", code="llm_not_configured")
        self.model = self.settings.gemini_model

    def complete(self, messages: list[Message], *, max_tokens: int, temperature: float) -> LLMResult:
        started = time.perf_counter()
        system_parts = [m.content for m in messages if m.role == "system"]
        contents = [
            {
                "role": "model" if m.role == "assistant" else "user",
                "parts": [{"text": m.content}],
            }
            for m in messages
            if m.role != "system"
        ]
        payload: dict = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
        url = (
            f"{self.settings.gemini_base_url.rstrip('/')}/models/"
            f"{self.model}:generateContent"
        )
        headers = {
            "x-goog-api-key": self.settings.gemini_api_key or "",
            "Content-Type": "application/json",
            "User-Agent": "GitInsight/2.0",
        }
        data = self._post(url, headers=headers, payload=payload)
        try:
            candidates = data["candidates"]
            parts = candidates[0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts)
        except (KeyError, IndexError, TypeError) as exc:
            raise UpstreamError("Unexpected response from Gemini.", code="llm_bad_response") from exc
        warnings = []
        finish = data.get("promptFeedback", {}).get("blockReason")
        if finish:
            warnings.append(f"Gemini blocked the request ({finish}).")
        return LLMResult(
            text=text.strip(),
            provider=self.name,
            model=self.model,
            latency_ms=int((time.perf_counter() - started) * 1000),
            warnings=warnings,
        )


class ExtractiveProvider:
    """Deterministic, offline provider. Produces a grounded summary of retrieved snippets."""

    name = "extractive"
    model = "none"

    def complete(self, messages: list[Message], *, max_tokens: int, temperature: float) -> LLMResult:
        started = time.perf_counter()
        user_text = "\n".join(m.content for m in messages if m.role == "user")
        context = user_text
        if "<code_context>" in user_text:
            context = user_text.split("<code_context>", 1)[1].split("</code_context>", 1)[0]
        blocks = [block.strip() for block in context.split("\n\n") if block.strip().startswith("[C")]
        lines = [
            "No LLM API key is configured, so this is an extractive summary of the retrieved",
            "code (not a generated answer). Configure GROQ_API_KEY or GEMINI_API_KEY for",
            "natural-language explanations.",
            "",
        ]
        if not blocks:
            lines.append("No sufficiently relevant code context was retrieved for this question.")
        for block in blocks[:6]:
            header, _, body = block.partition("\n")
            body_lines = [
                line.strip()
                for line in body.splitlines()
                if line.strip() and not line.strip().startswith(("#", "//", "/*", "*"))
            ][:3]
            lines.append(f"- {header}")
            for body_line in body_lines:
                lines.append(f"  {body_line[:180]}")
        return LLMResult(
            text="\n".join(lines),
            provider=self.name,
            model=self.model,
            latency_ms=int((time.perf_counter() - started) * 1000),
            warnings=["No LLM provider configured; using deterministic extractive output."],
        )


def get_llm_provider() -> tuple[LLMProvider, list[str]]:
    settings = get_settings()
    requested = settings.resolved_llm_provider()
    warnings: list[str] = []
    try:
        if requested == "groq":
            return GroqProvider(), warnings
        if requested == "gemini":
            return GeminiProvider(), warnings
    except UpstreamError as exc:
        warnings.append(f"{exc.message} Falling back to the extractive provider.")
        return ExtractiveProvider(), warnings
    return ExtractiveProvider(), warnings
