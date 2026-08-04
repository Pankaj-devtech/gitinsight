from fastapi import FastAPI

app = FastAPI(title="GitInsight API")


@app.get("/health")
def health():
    return {"status": "ok"}
