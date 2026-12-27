# frisco: the slim image for the API, the scorer and migrations. No Whisper.
# Build:  docker build -t frisco .
# Keep the python and uv pins in step with Dockerfile.transcriber.
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.12-slim
# A new named volume copies the mount point's owner, so /data/audio must belong to frisco.
RUN useradd --system --uid 10001 frisco \
    && mkdir -p /data/audio && chown 10001 /data/audio
COPY --from=build /app /app
# adapters/db.py looks for /app/migrations, next to /app/src.
COPY config /app/config
COPY migrations /app/migrations
ENV PATH="/app/.venv/bin:$PATH" \
    FRISCO_CONFIG_DIR=/app/config \
    FRISCO_STORAGE_ROOT=/data/audio
USER frisco
CMD ["frisco", "api"]
