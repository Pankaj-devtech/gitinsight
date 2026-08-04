# GitInsight — Learning Tracker

Concepts to understand deeply enough to explain in an interview, organized by milestone. Checked off once explained + built, not just installed.

## M0 — Environment & Tooling
- [x] Python virtual environments — dependency isolation, reproducibility
- [ ] pip / requirements.txt — dependency management
- [x] FastAPI basics — ASGI, routing, automatic OpenAPI docs
- [x] Uvicorn — ASGI server, how it runs FastAPI
- [x] Streamlit basics — script-rerun execution model, session state
- [x] Ollama — local LLM runtime, model pulling/serving
- [x] GitPython — programmatic git operations

## M1 — Repository Ingestion
- [x] Cloning repos programmatically vs shelling out to git
- [x] File tree walking & filtering strategies
- [x] Handling large/binary files safely (extension allowlist + 1MB cap)

## M2 — Chunking
- [x] Why chunking is necessary for RAG (embedding model's 256-token limit)
- [x] Fixed-size vs language-aware / AST-based chunking
- [x] Chunk overlap and why it matters

## M3 — Embeddings + ChromaDB
- [x] What embeddings are — vector space intuition
- [x] Sentence-Transformers / all-MiniLM-L6-v2 — architecture basics
- [x] Vector databases vs traditional databases
- [x] ChromaDB collections, metadata filtering, similarity search

## M4 — RAG Core
- [x] Retrieval-Augmented Generation — why RAG over fine-tuning
- [x] LangChain prompt templates & LCEL chains (`prompt | llm`)
- [x] Prompt engineering for grounded answers (anti-hallucination system prompt)
- [x] Local LLM inference via Ollama — model size trade-offs (1B vs 3B)

## M5 — FastAPI Backend Wiring
- [x] Pydantic schemas & validation
- [x] Background tasks / async patterns in FastAPI (thread pool, shared-state locking)
- [x] REST API design principles (status codes, idempotent endpoints, polling)

## M6 — Streamlit Frontend
- [x] Building chat-style UIs in Streamlit (st.chat_message, st.chat_input)
- [x] Calling a backend API from a frontend client (requests-based api_client)
- [x] Streamlit theming via config.toml (dark mode, accent color, no custom CSS needed)
- [x] Material Symbols icons in widgets (`:material/name:` syntax)
- [x] st.session_state for multi-turn chat + ingestion status across reruns

## M7 — Hardening
- [x] Error handling patterns (friendly errors, distinct empty/failed/ready states, bounding worst-case work)
- [~] Logging & observability basics -- explained, deliberately out of scope for this project
- [~] Testing strategy (unit vs integration) -- explained, deliberately out of scope for this project
- [ ] Verify chunking on non-Python languages -- deferred to future scope (see below)

## M8 — Interview Prep
- [ ] Explaining trade-offs made (chunking strategy, collection design, model size)
- [ ] System-design framing of the whole project
