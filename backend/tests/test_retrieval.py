"""Tokenization, BM25, reciprocal rank fusion and context assembly."""

from __future__ import annotations

from app.services.indexing.chunker import Chunk
from app.services.retrieval.bm25 import BM25Index
from app.services.retrieval.fusion import (
    LexicalReranker,
    NoopReranker,
    reciprocal_rank_fusion,
)
from app.services.retrieval.pipeline import assemble_context
from app.services.tokenization import stem, tokenize_code


def _chunk(
    index: int,
    content: str,
    *,
    file_path: str = "pkg/a.py",
    qualname: str | None = None,
    start_line: int = 1,
) -> Chunk:
    name = qualname or f"symbol_{index}"
    return Chunk(
        id=f"chunk-{index}",
        content=content,
        embed_text=content,
        file_path=file_path,
        language="python",
        symbol=name.split(".")[-1],
        symbol_type="function",
        qualname=name,
        start_line=start_line,
        end_line=start_line + content.count("\n"),
        imports=["hashlib"],
        char_count=len(content),
    )


def test_tokenizer_splits_identifiers_and_stems() -> None:
    tokens = tokenize_code("hash_password verifyPassword os.path Channel")
    assert "hash_password" in tokens
    assert "hash" in tokens
    assert "password" in tokens
    assert "verify" in tokens
    assert "channel" in tokens
    # Stopwords and one-character tokens are dropped.
    assert "the" not in tokenize_code("the a b c")
    assert stem("passwords") == "password"
    assert stem("hashed") == "hash"
    assert stem("hashing") == "hash"
    assert stem("categories") == "category"


def test_bm25_ranks_relevant_chunk_first() -> None:
    index = BM25Index(
        [
            "def hash_password(password): return sha256(password)",
            "def build_graph(nodes): return networkx_graph(nodes)",
            "documentation about the deployment pipeline",
        ]
    )
    results = index.search("how are passwords hashed", k=3)
    assert results
    assert results[0][0] == 0
    assert index.search("", k=3) == []
    assert index.search("zzzznomatch", k=3) == []


def test_rrf_prefers_documents_found_by_both_retrievers() -> None:
    dense = [(3, 0.9), (1, 0.5)]
    sparse = [(1, 12.0), (2, 4.0)]
    fused = reciprocal_rank_fusion([dense, sparse], k=60, limit=3)
    assert fused[0][0] == 1
    assert {item[0] for item in fused} == {1, 2, 3}
    scores = [score for _, score in fused]
    assert scores == sorted(scores, reverse=True)
    # Deterministic tie-break: identical lists keep the lowest document index first.
    assert reciprocal_rank_fusion([[(5, 1.0)], [(5, 1.0)]], k=60)[0] == (5, 2 / 61)


def test_assemble_context_dedupes_and_caps_per_file() -> None:
    chunks = [
        _chunk(0, "same body", file_path="pkg/a.py"),
        _chunk(1, "same body", file_path="pkg/b.py"),
        _chunk(2, "unique a", file_path="pkg/a.py"),
        _chunk(3, "unique b", file_path="pkg/a.py"),
        _chunk(4, "unique c", file_path="pkg/a.py"),
        _chunk(5, "unique d", file_path="pkg/a.py"),
    ]
    ranked = [(index, float(len(chunks) - index)) for index in range(len(chunks))]
    bundle = assemble_context(chunks, ranked, max_chars=5000, max_chunks=6, max_per_file=4)
    used = bundle.used_chunks
    # Duplicate content is skipped and pkg/a.py is capped at 4 chunks.
    assert 1 not in used
    assert sum(1 for index in used if chunks[index].file_path == "pkg/a.py") == 4
    assert [citation.marker for citation in bundle.citations] == [
        f"C{index + 1}" for index in range(len(bundle.citations))
    ]
    assert bundle.char_count == len(bundle.text)
    assert not bundle.truncated


def test_assemble_context_truncates_long_content() -> None:
    chunks = [_chunk(0, "x" * 900), _chunk(1, "y" * 900)]
    bundle = assemble_context(chunks, [(0, 1.0), (1, 1.0)], max_chars=950, max_chunks=2)
    assert bundle.truncated is True
    assert "truncated" in bundle.text
    assert len(bundle.text) <= 1100


def test_rerankers_are_well_behaved() -> None:
    candidates = [(1, 1.0), (0, 0.5)]
    chunks = [_chunk(0, "graph traversal"), _chunk(1, "password hashing")]
    assert NoopReranker().rerank("password", chunks, candidates, 2) == candidates
    reranked = LexicalReranker().rerank("password hashing", chunks, candidates, 2)
    assert reranked[0][0] == 1
    assert LexicalReranker().rerank("", chunks, candidates, 1) == [(1, 1.0)]
    assert LexicalReranker().rerank("password", chunks, [], 2) == []
