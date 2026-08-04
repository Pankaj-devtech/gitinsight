from langchain_core.prompts import ChatPromptTemplate
from langchain_ollama import ChatOllama

from app.services.embedding_service import embed_texts
from app.services.vectorstore_service import query as vector_query

MODEL_NAME = "llama3.2:1b"

_llm: ChatOllama | None = None


def _get_llm() -> ChatOllama:
    global _llm
    if _llm is None:
        _llm = ChatOllama(model=MODEL_NAME, temperature=0.1)
    return _llm


PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are GitInsight, an assistant that explains a codebase using ONLY "
            "the provided context snippets. If the context does not contain enough "
            "information to answer, say so plainly instead of guessing. Do not "
            "invent file names, functions, or behavior that isn't in the context.",
        ),
        ("human", "Context:\n{context}\n\nQuestion: {question}\n\nAnswer:"),
    ]
)


def answer_question(repo_id: str, question: str, top_k: int = 5) -> dict:
    query_embedding = embed_texts([question])[0]
    results = vector_query(repo_id, query_embedding, top_k=top_k)

    documents = results["documents"][0]
    metadatas = results["metadatas"][0]

    context = "\n\n---\n\n".join(
        f"[{meta['file_path']}]\n{doc}" for doc, meta in zip(documents, metadatas)
    )

    chain = PROMPT | _get_llm()
    response = chain.invoke({"context": context, "question": question})

    sources = sorted({meta["file_path"] for meta in metadatas})
    return {"answer": response.content, "sources": sources}
