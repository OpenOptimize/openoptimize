# One image runs both the web app and the worker. See compose.yaml.

# --- build the frontend -------------------------------------------------------
FROM public.ecr.aws/docker/library/node:22-slim AS frontend
WORKDIR /src
COPY package.json package-lock.json ./
COPY packages/scorer/package.json packages/scorer/package.json
COPY packages/google-docs/package.json packages/google-docs/package.json
COPY frontend/package.json frontend/package.json
RUN npm ci
COPY packages/scorer packages/scorer
COPY frontend frontend
RUN npm run build --workspace @openoptimize/frontend

# --- install the Python dependencies -----------------------------------------
# Same base as the final stage, so the virtual environment can be copied across.
# uv and its download cache stay behind in this stage.
FROM public.ecr.aws/docker/library/python:3.13-slim AS python-deps
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# --- the app ------------------------------------------------------------------
FROM public.ecr.aws/docker/library/python:3.13-slim
# The release number, set only when a version tag publishes the image (image.yml).
# Empty means a local build, which the entrypoint says at start-up (decision 0032).
ARG OPENOPTIMIZE_RELEASE=""
# Node runs the scorer and the WordPress renderer on the server, from their TypeScript.
COPY --from=frontend /usr/local/bin/node /usr/local/bin/node
COPY --from=python-deps /opt/venv /opt/venv

ENV PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    OPENOPTIMIZE_DATA_DIR=/data \
    OPENOPTIMIZE_CACHE_DIR=/data/cache \
    OPENOPTIMIZE_RELEASE=$OPENOPTIMIZE_RELEASE

WORKDIR /app/backend
COPY backend /app/backend
COPY packages/scorer/src /app/packages/scorer/src
COPY packages/render/src /app/packages/render/src
COPY --from=frontend /src/frontend/dist /app/frontend/dist
COPY docker/entrypoint.sh /usr/local/bin/openoptimize
COPY LICENSE /app/LICENSE

RUN useradd --system --create-home --uid 10001 openoptimize \
    && mkdir -p /data && chown openoptimize /data \
    && chmod +x /usr/local/bin/openoptimize
USER openoptimize
VOLUME /data
EXPOSE 8000

ENTRYPOINT ["openoptimize"]
CMD ["web"]
