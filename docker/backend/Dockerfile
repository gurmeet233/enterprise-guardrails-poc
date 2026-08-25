# syntax=docker/dockerfile:1
FROM python:3.11-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.10.7 /uv /uvx /bin/

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/backend/.venv/bin:$PATH"

# Dependencies in their own layer, cached across source-only changes.
# `--frozen` refuses to update uv.lock — a lockfile drift here should fail
# the build, not silently re-resolve. `backend/pyproject.toml` has
# `[tool.uv] package = false`: this installs the declared dependencies
# into .venv without trying to build/install "eagg-backend" itself, since
# the app is run in place (`backend.main:app`), never pip-installed.
COPY backend/pyproject.toml backend/uv.lock ./backend/
RUN cd backend && uv sync --frozen --no-dev

COPY backend ./backend
# `backend/scripts/seed_policy_packs.py` (invoked on every startup by
# `backend/main.py`'s lifespan) reads the starter Rego bundle from
# `docker/opa/policies/*.rego` relative to the repo root — needed here too,
# not just for local/host runs, or the container's lifespan crashes with
# FileNotFoundError before the app ever comes up.
COPY docker/opa/policies ./docker/opa/policies

RUN useradd --create-home --uid 1000 appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health')" || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
