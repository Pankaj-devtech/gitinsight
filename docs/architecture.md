# GitInsight — Architecture

## Overview

Two independent runtimes communicating over HTTP: a Streamlit frontend and a FastAPI backend. The backend owns all business logic (cloning, chunking, embedding, retrieval, generation); the frontend is a thin client.

## Data Flow

**Ingestion** (`POST /repos/ingest`, runs once per repo, as a background task):

```
repo_url
  -> GitPython clone -> backend/data/repos/<repo_id>/
  -> walk files, apply extension allowlist + ignore list + 1MB size cap
  -> read file contents
  -> chunk each file (language-aware splitting)
  -> embed each chunk (sentence-transformers, all-MiniLM-L6-v2)
  -> upsert into ChromaDB (single collection, metadata: repo_id, file_path, language)
```

**Query** (`POST /query`, runs per question):

```
question
  -> embed question (same embedding model)
  -> similarity search in ChromaDB, filtered by repo_id, top-k chunks
  -> build prompt (system instructions + retrieved chunks + question)
  -> LangChain -> Ollama (Llama 3.2) generates answer
  -> dedupe retrieved chunks by file_path -> return as sources
```

## Key Design Decisions

- **Async ingestion over sync**: cloning + embedding can take minutes on real repos; ingestion runs as a background task, with `/repos/{id}/status` for polling, rather than blocking the HTTP request.
- **Single Chroma collection with `repo_id` metadata filtering**, rather than one collection per repo: scopes retrieval per-repo via `where={"repo_id": ...}` without unbounded collection growth; deletion is `collection.delete(where={"repo_id": ...})`.
- **Language-aware chunking** via LangChain's `RecursiveCharacterTextSplitter` with the `Language` enum (splits on function/class boundaries per language) rather than naive fixed-size windows.

## API Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | /repos/ingest | Clone + index a repo, returns `repo_id` |
| GET | /repos/{repo_id}/status | Poll ingestion status |
| POST | /query | Ask a question about an indexed repo |
| GET | /repos | List indexed repos |
| DELETE | /repos/{repo_id} | Remove a repo's clone + vector data |

## Milestones

See project README / mentoring conversation for the full M0–M8 roadmap.
