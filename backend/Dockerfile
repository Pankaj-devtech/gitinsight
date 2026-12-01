# GitInsight backend container (core / free-tier profile).
#
# Build:  docker build -t gitinsight-backend -f backend/Dockerfile backend
# Run:    docker run --rm -p 8010:8010 -e JWT_SECRET_KEY=... -e DATABASE_URL=... gitinsight-backend
#
# For the full ML profile add sentence-transformers/Chroma to the image (see requirements-ml.txt)
# and allow ~2 GB RAM. Repository code is never executed inside this container.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ENVIRONMENT=production \
    SESSIONS_ROOT=/tmp/gitinsight/sessions

# git is required for shallow clones; no other OS build tooling is needed at runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/gitinsight

COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

RUN useradd --create-home --uid 10001 gitinsight \
    && mkdir -p /tmp/gitinsight/sessions \
    && chown -R gitinsight:gitinsight /srv/gitinsight /tmp/gitinsight

USER gitinsight

EXPOSE 8010

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/api/v1/system/health', timeout=4)"

# Apply migrations before starting (idempotent); DATABASE_URL must be set.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8010"]
