"""BM25 sparse retrieval with a code-aware tokenizer."""

from __future__ import annotations

import math
from collections import Counter

from app.services.tokenization import STOPWORDS, tokenize_code  # noqa: F401 (re-export)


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
