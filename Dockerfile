# syntax=docker/dockerfile:1
FROM --platform=$BUILDPLATFORM node:24-alpine AS console
WORKDIR /console
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY dashboard/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS packages
COPY --from=ghcr.io/astral-sh/uv:0.12.23 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.title="Reeve" \
      org.opencontainers.image.description="Let AI agents work in your store and keep the final say" \
      org.opencontainers.image.source="https://github.com/satwiksps/harbor" \
      org.opencontainers.image.licenses="Apache-2.0"
RUN groupadd --gid 10001 reeve \
    && useradd --uid 10001 --gid reeve --no-create-home reeve \
    && install -d -o reeve -g reeve -m 0700 /data
WORKDIR /app
COPY --from=packages /app/.venv ./.venv
COPY --chmod=a+rX reeve ./reeve
COPY --chmod=a+rX upstreams ./upstreams
COPY --chmod=a+rX LICENSE ./
COPY --from=console --chmod=a+rX /console/dist ./reeve/console_dist
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 REEVE_DATA_DIR=/data
USER 10001:10001
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=4s --start-period=90s --start-interval=2s \
  CMD ["python", "-c", "import os,urllib.request as r; r.urlopen('http://127.0.0.1:'+(os.getenv('REEVE_PORT') or os.getenv('PORT') or '8080')+'/health/ready', timeout=3)"]
CMD ["python", "-m", "reeve"]
