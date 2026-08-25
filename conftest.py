"""
Ensures the repo root is on `sys.path` so `tests/` can `import backend.*`
regardless of invocation directory, and sets test-only environment
defaults *before* `backend.config.settings` is ever imported (its
`get_settings()` accessor is process-wide cached, so this must run first).
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

# FastAPI's TestClient sends requests with Host: testserver; allow it here
# without weakening the production default in `.env.example`.
os.environ.setdefault("ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")

# Keep test runs off the dev SQLite file so `pytest` never pollutes (or
# depends on the contents of) `backend/data/eagg.db`.
os.environ.setdefault("DATABASE_URL", "sqlite:///./data/test_eagg.db")

# Tracing/metrics infra isn't under test here and the default OTLP endpoint
# has nothing listening in CI/local test runs — disabling it keeps test
# output free of background exporter connection-refused noise. Individual
# observability tests re-enable/exercise these modules directly instead of
# going through the process-wide `configure_tracing` startup path.
os.environ.setdefault("OTEL_ENABLED", "false")

# `backend.main`'s lifespan re-activates every default policy pack against
# OPA on every startup (see `backend/scripts/seed_policy_packs.py`) — real
# behavior worth having in dev/prod, but every `TestClient(app)`
# instantiation across the integration suite re-runs that same lifespan, so
# leaving this on would add a real OPA network round-trip per category to
# every one of those tests. `test_seed_policy_packs.py` exercises the
# function directly and isn't affected by this.
os.environ.setdefault("POLICY_PACK_AUTO_ACTIVATE_ON_STARTUP", "false")

# Same reasoning, different lifespan step: `backend.main`'s shutdown calls
# `LangfuseTracer.shutdown()`, which flushes to the real Langfuse Cloud
# host whenever `.env` has real keys configured. `get_langfuse_tracer()`
# is already a no-op unless both keys are set (see
# `backend/observability/langfuse_tracer.py`), so blanking them here for
# every test run — not just `setdefault`, since `.env` already sets real
# ones for local dev — makes every `TestClient(app)` instantiation's
# lifespan skip Langfuse entirely instead of doing a real network flush on
# every single one of the integration suite's 17+ instantiations.
os.environ["LANGFUSE_PUBLIC_KEY"] = ""
os.environ["LANGFUSE_SECRET_KEY"] = ""
