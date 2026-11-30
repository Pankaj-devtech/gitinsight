"""BM25 sparse retrieval with a code-aware tokenizer."""

from __future__ import annotations

import math
import re
from collections import Counter

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?")
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_SPLIT_RE = re.compile(r"[_./\\\-:]+")

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "is", "are", "was", "were", "for", "on",
    "with", "as", "at", "by", "from", "this", "that", "these", "those", "it", "its", "be",
    "been", "being", "do", "does", "did", "how", "what", "where", "when", "which", "who",
    "why", "can", "could", "should", "would", "will", "there", "their", "has", "have", "had",
}


def tokenize_code(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        lowered = raw.lower()
        tokens.append(lowered)
        for part in _CAMEL_RE.split(raw):
            part = part.lower()
            if part and part != lowered:
                tokens.append(part)
        for part in _SPLIT_RE.split(lowered):
            if part and part != lowered:
                tokens.append(part)
    return [token for token in tokens if len(token) >= 2 and token not in STOPWORDS]


class BM25Index:
    def __init__(self, documents: list[str], *, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.doc_tokens = [tokenize_code(document) for document in documents]
        self.doc_len = [len(tokens) for tokens in self.doc_tokens]
        self.avgdl = (sum(self.doc_len) / len(self.doc_len)) if self.doc_len else 0.0
        self.term_freqs: list[Counter[str]] = [Counter(tokens) for tokens in self.doc_tokens]
        document_frequency: Counter[str] = Counter()
        for tokens in self.doc_tokens:
            document_frequency.update(set(tokens))
        total = len(self.doc_tokens)
        self.idf = {
            term: math.log(1.0 + (total - freq + 0.5) / (freq + 0.5))
            for term, freq in document_frequency.items()
        }

    def search(self, query: str, k: int = 15) -> list[tuple[int, float]]:
        query_tokens = tokenize_code(query)
        if not query_tokens or not self.doc_tokens:
            return []
        scores: list[float] = [0.0] * len(self.doc_tokens)
        for term in set(query_tokens):
            idf = self.idf.get(term, 0.0)
            if idf <= 0:
                continue
            for index, freqs in enumerate(self.term_freqs):
                frequency = freqs.get(term, 0)
                if not frequency:
                    continue
                length = self.doc_len[index] or 1
                denominator = frequency + self.k1 * (
                    1.0 - self.b + self.b * length / (self.avgdl or 1.0)
                )
                scores[index] += idf * (frequency * (self.k1 + 1.0)) / (denominator or 1.0)
        ranked = [(index, score) for index, score in enumerate(scores) if score > 0]
        ranked.sort(key=lambda item: (-item[1], item[0]))
        return ranked[:k]


def build_documents(chunks) -> list[str]:
    """Documents include path/symbol metadata so symbol-oriented queries work."""
    return [
        f"{chunk.file_path} {chunk.qualname} {chunk.symbol} {chunk.content}"
        for chunk in chunks
    ]
