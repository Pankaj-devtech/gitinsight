# GitInsight

AI-powered GitHub Repository Assistant. Paste a public GitHub repo URL and ask natural-language questions about the codebase — GitInsight clones the repo, indexes source code and docs with RAG, and answers using a locally-run LLM, citing the source files it used.

## Tech Stack

- **Language:** Python
- **Repo handling:** GitPython
- **RAG:** LangChain, Sentence Transformers (`all-MiniLM-L6-v2`), ChromaDB
- **LLM:** Llama 3.2 via Ollama (local)
- **Backend:** FastAPI
- **Frontend:** Streamlit

## Status

Architecture and folder structure scaffolded. Implementation in progress — see `docs/architecture.md`.

## Project Structure

```
backend/    FastAPI service: ingestion + RAG pipeline
frontend/   Streamlit UI
docs/       Architecture notes
```
