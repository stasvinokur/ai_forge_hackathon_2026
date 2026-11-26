FROM ghcr.io/astral-sh/uv:python3.15-trixie-slim@sha256:3ee10471b12b57f6f86d03f68c44fbd4bb8d5540efa25ab3b89159e1216b1a70

WORKDIR /app/backend
ENV UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/backend/.venv/bin:${PATH}"

COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project --no-build

COPY backend/src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

COPY scripts/fetch_manuals.py /app/scripts/
COPY data/prices/ /app/data/prices/
COPY --chmod=755 deploy/backend-entrypoint.sh /usr/local/bin/mechanic-entrypoint
RUN groupadd --gid 10001 mechanic \
    && useradd --uid 10001 --gid 10001 --no-create-home mechanic \
    && install -d -o mechanic -g mechanic /app/var \
    && mkdir -p /app/data/manuals \
    && ln -s /etc/mechanic /app/config \
    && ln -s /app/index /app/data/index
USER mechanic
EXPOSE 8000
ENTRYPOINT ["mechanic-entrypoint"]
CMD ["uvicorn", "mechanic.bootstrap:app", "--host", "0.0.0.0", "--port", "8000"]
