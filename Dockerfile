# syntax=docker/dockerfile:1
# One image for both the API and the daemon (they differ only by command). The
# React SPA is built in a first stage and copied into frontend/dist, which the
# API serves at / in production.

# ---- Stage 1: build the React SPA ----
FROM node:24.24.0-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS web
WORKDIR /web
# IBM Carbon's packages report each install to IBM unless this is set.
ENV IBM_TELEMETRY_DISABLED=true
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/ ./
# frontend/.env.production pins VITE_API_URL='' -> a same-origin build.
RUN npm run build          # -> /web/dist

# ---- Stage 2: Python runtime (shared by the api + daemon services) ----
FROM python:3.12-slim AS app
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY pyproject.toml ./
COPY app/ ./app/
COPY scripts/ ./scripts/
COPY vendor/ ./vendor/
# The trigger/learner-model engine is the agent-lm-packages submodule under vendor/.
# Install it editable first so app can import learner_models / log_parser_delta_engine.
# pyproject.toml is the single source of truth for the rest of the deps.
RUN pip install -e ./vendor/agent-lm-packages && pip install -e .
COPY --from=web /web/dist ./frontend/dist
EXPOSE 8000
# Default is the API; the daemon service overrides this command in compose.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
