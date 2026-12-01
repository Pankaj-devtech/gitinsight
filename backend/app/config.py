"""Application configuration.

All settings come from environment variables (or a local .env file). Secrets are never
committed and never logged. See docs/ENVIRONMENT_VARIABLES.md for the full reference.
"""

from __future__ import annotations

import secrets
import tempfile
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
APP_DIR = BACKEND_DIR / "app"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application -------------------------------------------------------
    app_name: str = "GitInsight API"
    environment: str = Field(default="development", pattern="^(development|test|production)$")
    debug: bool = False
    log_level: str = "INFO"
    log_json: bool = False
    api_host: str = "127.0.0.1"
    api_port: int = 8010

    # --- Database ----------------------------------------------------------
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'gitinsight.db').as_posix()}"
    auto_create_tables: bool = True
    db_pool_size: int = 5
    db_pool_recycle_seconds: int = 280

    # --- Auth --------------------------------------------------------------
    jwt_secret_key: str | None = None
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=60, ge=5, le=1440)
    password_min_length: int = Field(default=10, ge=8, le=128)

    # --- CORS / HTTP -------------------------------------------------------
    cors_origins: str = "http://localhost:8501,http://127.0.0.1:8501"
    allowed_hosts: str = "*"
    max_request_bytes: int = Field(default=1_048_576, ge=1024)
    docs_enabled: bool = True

    # --- Rate limits (per process) ----------------------------------------
    rate_limit_auth_per_minute: int = 20
    rate_limit_session_create_per_minute: int = 6
    rate_limit_chat_per_minute: int = 40
    rate_limit_analysis_per_minute: int = 10

    # --- Session lifecycle -------------------------------------------------
    sessions_root: str | None = None
    session_inactivity_minutes: int = Field(default=30, ge=1, le=1440)
    session_max_lifetime_minutes: int = Field(default=120, ge=5, le=2880)
    max_active_sessions_per_user: int = Field(default=2, ge=1, le=10)
    cleanup_interval_seconds: int = Field(default=60, ge=10, le=3600)
    cleanup_on_startup: bool = True
    cleanup_on_shutdown: bool = True

    # --- Repository limits -------------------------------------------------
    max_repo_size_mb: int = Field(default=30, ge=1, le=500)
    max_indexable_files: int = Field(default=400, ge=10, le=5000)
    max_file_size_kb: int = Field(default=512, ge=16, le=4096)
    max_total_index_bytes: int = Field(default=6 * 1024 * 1024, ge=1024)
    clone_timeout_seconds: int = Field(default=150, ge=10, le=1800)
    clone_depth: int = Field(default=20, ge=1, le=100)
    index_timeout_seconds: int = Field(default=900, ge=30, le=3600)
    max_diff_bytes: int = Field(default=400_000, ge=10_000)

    # --- Jobs --------------------------------------------------------------
    job_workers: int = Field(default=2, ge=1, le=8)

    # --- Parsing -----------------------------------------------------------
    parser_backend: str = Field(default="auto", pattern="^(auto|ast|tree_sitter)$")

    # --- Embeddings --------------------------------------------------------
    embedding_backend: str = Field(
        default="auto", pattern="^(auto|sentence_transformers|hashing)$"
    )
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = Field(default=384, ge=64, le=4096)
    embedding_batch_size: int = Field(default=32, ge=1, le=512)
    embedding_max_chars: int = Field(default=1600, ge=200, le=8000)

    # --- Vector store ------------------------------------------------------
    vector_store: str = Field(default="auto", pattern="^(auto|chroma|numpy)$")

    # --- Retrieval ---------------------------------------------------------
    dense_top_k: int = Field(default=15, ge=1, le=100)
    sparse_top_k: int = Field(default=15, ge=1, le=100)
    final_top_k: int = Field(default=8, ge=1, le=30)
    rrf_k: int = Field(default=60, ge=1, le=1000)
    rerank_enabled: bool = False
    rerank_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    max_context_chars: int = Field(default=14_000, ge=2000, le=60_000)
    min_retrieval_score: float = Field(default=0.0, ge=0.0)

    # --- LLM ---------------------------------------------------------------
    llm_provider: str = Field(default="auto", pattern="^(auto|groq|gemini|extractive)$")
    groq_api_key: str | None = None
    groq_model: str = "llama-3.3-70b-versatile"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.0-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    llm_timeout_seconds: int = Field(default=45, ge=5, le=180)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_max_output_tokens: int = Field(default=1400, ge=128, le=8192)

    # --- GitHub ------------------------------------------------------------
    github_api_url: str = "https://api.github.com"
    github_token: str | None = None
    github_api_timeout_seconds: int = Field(default=12, ge=3, le=60)
    allow_pr_comment_posting: bool = True

    # --- Static analysis ---------------------------------------------------
    analysis_tool_timeout_seconds: int = Field(default=90, ge=5, le=600)

    @field_validator("sessions_root")
    @classmethod
    def _strip_sessions_root(cls, value: str | None) -> str | None:
        return value.strip() if value else None

    @field_validator("database_url")
    @classmethod
    def _normalize_postgres_driver(cls, value: str) -> str:
        """Pin PostgreSQL URLs to the installed psycopg2 driver.

        Neon (and many hosts) hand out ``postgresql://`` URLs. SQLAlchemy maps that scheme to
        psycopg2 by default, but an explicit driver makes the dependency contract unambiguous for
        both the application engine and Alembic. Older ``postgres://`` and ``+psycopg`` URLs are
        normalised too, so a pasted connection string cannot select a driver we did not install.
        """
        for prefix in ("postgres://", "postgresql://", "postgresql+psycopg://"):
            if value.startswith(prefix):
                return "postgresql+psycopg2://" + value[len(prefix) :]
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def allowed_host_list(self) -> list[str]:
        """Parse allowed hosts and normalise common wildcard forms.

        Starlette's TrustedHostMiddleware expects ``*.example.com``; operators often configure
        ``.example.com``. We accept both forms and keep non-wildcard hosts unchanged.
        """
        hosts: list[str] = []
        for raw in self.allowed_hosts.split(","):
            host = raw.strip()
            if not host:
                continue
            if host.startswith("."):
                host = "*" + host
            hosts.append(host)
        return hosts

    @property
    def resolved_sessions_root(self) -> Path:
        if self.sessions_root:
            return Path(self.sessions_root).expanduser().resolve()
        return (Path(tempfile.gettempdir()) / "gitinsight" / "sessions").resolve()

    @property
    def effective_jwt_secret(self) -> str:
        if self.jwt_secret_key:
            return self.jwt_secret_key
        if self.environment == "production":
            raise RuntimeError(
                "JWT_SECRET_KEY must be set in production. Generate one with: "
                "python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            )
        # Development/test convenience: ephemeral secret, invalidated on restart.
        return _DEV_SECRET

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def resolved_llm_provider(self) -> str:
        if self.llm_provider != "auto":
            return self.llm_provider
        if self.groq_api_key:
            return "groq"
        if self.gemini_api_key:
            return "gemini"
        return "extractive"

    def github_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "GitInsight/2.0",
        }
        if self.github_token:
            headers["Authorization"] = f"Bearer {self.github_token}"
        return headers


_DEV_SECRET = secrets.token_urlsafe(48)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    if settings.environment == "production" and not settings.jwt_secret_key:
        raise RuntimeError("JWT_SECRET_KEY must be configured in production")
    if settings.environment == "production" and settings.auto_create_tables:
        # Not fatal, but migrations are the supported path.
        pass
    return settings


def reset_settings_cache() -> None:
    """Test helper: clear the cached settings so env changes apply."""
    get_settings.cache_clear()
