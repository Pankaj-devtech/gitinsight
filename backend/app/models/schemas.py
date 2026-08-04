from pydantic import BaseModel, Field


class IngestRequest(BaseModel):
    repo_url: str = Field(..., description="Public GitHub repository URL")


class IngestResponse(BaseModel):
    repo_id: str
    status: str


class StatusResponse(BaseModel):
    repo_id: str
    status: str
    error: str | None = None
    note: str | None = None


class QueryRequest(BaseModel):
    repo_id: str
    question: str


class QueryResponse(BaseModel):
    answer: str
    sources: list[str]
