FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# System deps (cryptography wheels usually suffice; libffi for safety)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY src ./src
COPY README.md ./README.md

RUN pip install .

# Non-root user + persistent data volume
RUN useradd -r -u 10001 -g root bridge \
    && mkdir -p /data \
    && chown -R bridge:root /data /app
VOLUME ["/data"]
ENV DATABASE_PATH=/data/bridge.db

USER bridge
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["instagram-bridge"]
