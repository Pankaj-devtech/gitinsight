from fastapi import FastAPI

from app.api.routes import ingest, query

app = FastAPI(title="GitInsight API")
app.include_router(ingest.router)
app.include_router(query.router)


@app.get("/health")
def health():
    return {"status": "ok"}
