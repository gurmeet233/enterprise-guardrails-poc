# syntax=docker/dockerfile:1
#
# Bakes the gated Llama-Prompt-Guard-2-86M weights into the image at BUILD
# time, using a BuildKit secret — the HF token is mounted only into the one
# RUN layer that downloads the model and never lands in the image itself or
# the running container's environment. This also means the deployed
# container needs zero HF credentials at runtime and doesn't depend on HF
# being reachable on every cold start.
#
# Build:
#   DOCKER_BUILDKIT=1 docker build --secret id=hf_token,env=HF_TOKEN -t local-prompt-guard .
# (HF_TOKEN must be set in your shell — the same token from
#  local-prompt-guard/README.md's setup step.)

FROM python:3.11-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.10.7 /uv /uvx /bin/

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    HF_HOME=/app/.hf-cache

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen

# Pre-downloads the model weights into HF_HOME so they're baked into this
# image layer — the running container never calls out to Hugging Face.
RUN --mount=type=secret,id=hf_token \
    HF_TOKEN="$(cat /run/secrets/hf_token)" \
    python -c "from transformers import pipeline; pipeline('text-classification', model='meta-llama/Llama-Prompt-Guard-2-86M')"

COPY server.py ./

RUN useradd --create-home --uid 1000 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8090

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8090/health')" || exit 1

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8090"]
