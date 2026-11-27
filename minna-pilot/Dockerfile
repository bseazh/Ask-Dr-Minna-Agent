FROM node:24-alpine AS frontend-build

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/opt/fastembed-cache \
    RAG_EMBEDDING_CACHE_DIR=/opt/fastembed-cache

WORKDIR /app
COPY backend/pyproject.toml /app/backend/pyproject.toml
RUN python -c "import subprocess, tomllib; data=tomllib.load(open('/app/backend/pyproject.toml', 'rb')); subprocess.check_call(['pip', 'install', '--no-cache-dir', *data['project']['dependencies']])"

# Bake the small English retrieval model into the image so production startup
# never depends on a first-request model download.
RUN mkdir -p "$FASTEMBED_CACHE_PATH" \
    && python -c "from fastembed import TextEmbedding; list(TextEmbedding(model_name='BAAI/bge-small-en-v1.5', cache_dir='$FASTEMBED_CACHE_PATH').passage_embed(['warmup']))"

COPY backend/app/ /app/backend/app/
RUN pip install --no-cache-dir --no-deps /app/backend
COPY scripts/ /app/scripts/
COPY --from=frontend-build /build/frontend/dist/ /app/frontend/dist/

RUN mkdir -p /data /logs \
    && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app /data /logs "$FASTEMBED_CACHE_PATH"

USER appuser
WORKDIR /app/backend

EXPOSE 8000
HEALTHCHECK --interval=20s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
