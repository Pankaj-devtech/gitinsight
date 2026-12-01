"""Shared tokenization for BM25 and hashing embeddings.

Code-aware: splits snake_case, camelCase, dotted and dashed identifiers. A deliberately small
stemmer adds common English suffix variants (passwords -> password, hashed -> hash) without
replacing the original token, so exact identifier matches still rank highest.
"""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?")
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_SPLIT_RE = re.compile(r"[_./\\\-:]+")

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "is", "are", "was", "were", "for", "on",
    "with", "as", "at", "by", "from", "this", "that", "these", "those", "it", "its", "be",
    "been", "being", "do", "does", "did", "how", "what", "where", "when", "which", "who",
    "why", "can", "could", "should", "would", "will", "there", "their", "has", "have", "had",
}


def stem(token: str) -> str:
    """Return a conservative stem; the caller keeps the original token as well."""
    if len(token) < 4:
        return token
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("ied") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("ing") and len(token) > 6:
        return token[:-3]
    if token.endswith("ed") and len(token) > 4:
        return token[:-2]
    if token.endswith("es") and len(token) > 4:
        return token[:-2]
    if token.endswith("s") and not token.endswith("ss") and len(token) > 4:
        return token[:-1]
    return token


def _variants(raw: str) -> list[str]:
    lowered = raw.lower()
    variants = [lowered]
    for part in _CAMEL_RE.split(raw):
        part = part.lower()
        if part and part != lowered:
            variants.append(part)
    for part in _SPLIT_RE.split(lowered):
        if part and part != lowered:
            variants.append(part)
    stems = [stem(token) for token in variants]
    variants.extend(item for item in stems if item != variants[0])
    return variants


def tokenize_code(text: str) -> list[str]:
    """Tokens for BM25. Stopwords and one-character tokens are removed."""
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        for token in _variants(raw):
            if len(token) >= 2 and token not in STOPWORDS:
                tokens.append(token)
    return tokens


def tokenize_for_embedding(text: str) -> list[str]:
    """Tokens for feature hashing. Keeps short tokens that identifiers often use."""
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        for token in _variants(raw):
            if token:
                tokens.append(token)
    return tokens
