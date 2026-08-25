"""
Local, self-hosted stand-in for a hosted Llama Prompt Guard 2 endpoint.

Wraps `meta-llama/Llama-Prompt-Guard-2-86M` behind the same HuggingFace-style
text-classification contract `LlamaPromptGuardAdapter` speaks (see
`backend/adapters/input_guardrails/llama_prompt_guard_adapter.py`) —
`{"inputs": text}` -> `[{"label", "score"}, ...]` — the same shape
Hugging Face's own free Inference API returns, so the backend needs zero
code changes to switch between this local server and that hosted one, only
`PROMPT_GUARD_API_BASE_URL`. Exists so the Input Guardrail can run for real
without depending on any hosted provider at all: the model is tiny (86M
params) and classifies on CPU in well under 100ms, with no cold start once
this process is up (unlike a serverless free-tier API, which unloads idle
models — see README.md).

See README.md in this directory for setup/run instructions.
"""

import os

from fastapi import FastAPI
from pydantic import BaseModel
from transformers import pipeline

MODEL_NAME = os.environ.get("PROMPT_GUARD_MODEL", "meta-llama/Llama-Prompt-Guard-2-86M")

app = FastAPI(title="Local Llama Prompt Guard 2 server")
_classifier = pipeline("text-classification", model=MODEL_NAME)


class ClassifyRequest(BaseModel):
    inputs: str
    model: str | None = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model": MODEL_NAME}


@app.post("/")
def classify(request: ClassifyRequest) -> list[dict]:
    return _classifier(request.inputs)
