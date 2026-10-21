# syntax=docker/dockerfile:1
# One image runs the whole product: the API, the model (CPU only) and the built web app, from one origin.
# Build:  docker build -t dental-screening .
# Run:    see docker-compose.yml and docs/deploy.md. It refuses to start in production mode with weak settings.

# ---- stage 1: build the web app --------------------------------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- stage 2: the runtime ------------------------------------------------------------------------------------------
FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# CPU-only PyTorch, far smaller than the default wheels. These versions must match backend/requirements.txt (a test checks).
RUN pip install torch==2.14.0 torchvision==0.29.0 --index-url https://download.pytorch.org/whl/cpu
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY backend backend
COPY ml ml
COPY --from=web /web/dist frontend/dist

# Never run as root. /data holds the database, kept photos (local storage only) and the model registry: mount a volume there.
RUN useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin app && mkdir -p /data && chown app:app /data
USER app
VOLUME ["/data"]

ENV ENVIRONMENT=production \
    SERVE_FRONTEND=true \
    DATA_DIR=/data \
    MODEL_REGISTRY_DIR=/data/registry \
    LOG_FORMAT=json
# Production mode refuses to start until ALLOWED_ORIGINS and ALLOWED_HOSTS name your real site (see .env.example).

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 CMD ["python", "-m", "backend.healthcheck"]

# One worker: the model is loaded once, and the rate limiter and caches live in this process. --no-access-log keeps URLs out of logs.
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
