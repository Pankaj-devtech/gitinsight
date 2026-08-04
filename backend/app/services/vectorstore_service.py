from pathlib import Path

import chromadb

CHROMA_DIR = Path(__file__).resolve().parents[2] / "data" / "chroma_db"
COLLECTION_NAME = "gitinsight_chunks"

_client: chromadb.ClientAPI | None = None


def _get_collection():
    global _client
    if _client is None:
        CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        _client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return _client.get_or_create_collection(COLLECTION_NAME)


def upsert_chunks(repo_id: str, chunks: list[dict], embeddings: list[list[float]]) -> None:
    if not chunks:
        return

    collection = _get_collection()
    ids = [f"{repo_id}:{c['file_path']}:{c['chunk_index']}" for c in chunks]
    documents = [c["content"] for c in chunks]
    metadatas = [
        {"repo_id": repo_id, "file_path": c["file_path"], "chunk_index": c["chunk_index"]}
        for c in chunks
    ]
    collection.upsert(ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas)


def delete_repo(repo_id: str) -> None:
    collection = _get_collection()
    collection.delete(where={"repo_id": repo_id})


def has_chunks(repo_id: str) -> bool:
    collection = _get_collection()
    result = collection.get(where={"repo_id": repo_id}, limit=1)
    return len(result["ids"]) > 0


def query(repo_id: str, query_embedding: list[float], top_k: int = 5) -> dict:
    collection = _get_collection()
    return collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where={"repo_id": repo_id},
    )
