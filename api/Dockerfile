# Way Out API (with the Cartesia phone agent at /voice when VOICE_MOUNT=true).
# Build from the repo root; Render does the same (render.yaml: dockerContext ".").
#   docker build -f api/Dockerfile --build-arg GIT_SHA=$(git rev-parse --short HEAD) -t wayout-api .
#   docker run --rm -e PORT=10000 -p 10000:10000 wayout-api
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1

WORKDIR /app/api
COPY api/pyproject.toml api/uv.lock api/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY api/ ./
# Scenario + personas for /sim/seed.
COPY data/ /app/data/
# The phone agent, mounted at /voice by api/voice_mount.py.
COPY voice/main.py voice/client.py /app/voice/

# Version for /health: GIT_SHA if passed at build time, else RENDER_GIT_COMMIT (set by Render at runtime).
ARG GIT_SHA=""
ENV GIT_SHA=${GIT_SHA} PATH="/app/api/.venv/bin:${PATH}" PORT=8000

# The package is `api`, so run from its parent. Render sets $PORT.
WORKDIR /app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health')"
CMD ["sh", "-c", "exec uvicorn api.main:app --host 0.0.0.0 --port \"$PORT\" --proxy-headers --forwarded-allow-ips '*'"]
