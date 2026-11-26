FROM ghcr.io/astral-sh/uv:python3.14-trixie-slim@sha256:b093dbbd7963c765325ecdf866d42915f5327e135569f9dae9c77cac63559bf2

COPY requirements.lock /tmp/requirements.lock
RUN --mount=type=cache,target=/root/.cache/uv \
    uv --no-config pip install --system --link-mode copy --no-build --require-hashes \
    -r /tmp/requirements.lock

ENTRYPOINT ["uvicorn"]
