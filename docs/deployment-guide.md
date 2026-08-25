# Deployment Guide

Four ways to run EAGG, from lightest to heaviest: local processes,
docker-compose, Cloud Run + Firebase, Kubernetes. Pick based on what
you're doing — local for active development, docker-compose for a
full-stack demo/integration test, Cloud Run + Firebase for the cheapest
way to put a real, internet-reachable POC in front of someone, Kubernetes
for anything resembling a real production deployment.

## Prerequisites (all paths)

- A real `OPENAI_API_KEY`. There is no LLM mock anywhere in this
  codebase — every request needs a working LLM call to complete, even
  ones only nominally testing an earlier stage (PII/Policy).
- Decide now whether the Input Guardrail will be real or disabled. Unlike
  every other stage, `LlamaPromptGuardAdapter` has **no offline mock** —
  if `INPUT_GUARDRAIL_ENABLED=true` and `PROMPT_GUARD_API_BASE_URL` is
  unset, **every** chat request fails with `INPUT_GUARDRAIL_PROVIDER_ERROR`,
  not just attack prompts. See [`docs/troubleshooting.md`](troubleshooting.md).

## 1. Local processes

```bash
cd backend
uv sync --extra dev              # creates backend/.venv from pyproject.toml + uv.lock
cp ../.env.example ../.env       # edit: GEMINI_PROJECT_ID at minimum (or LLM_PROVIDER=openai + OPENAI_API_KEY)
uv run alembic upgrade head
uv run uvicorn backend.main:app --reload --app-dir ..

# separate terminal
cd frontend
cp .env.example .env
npm install
npm run dev
```

No OPA, no Jaeger/Prometheus/Grafana — `POLICY_ENGINE_FORCE_MOCK=true` (or
just leave OPA unreachable; the adapter auto-degrades to its mock rules)
and `OTEL_ENABLED=false`/`PROMETHEUS_ENABLED=false` keep this path
dependency-free. Good for iterating on business logic; not representative
of production behavior for policy decisions.

## 2. docker-compose (full local stack)

```bash
cp .env.example .env      # edit: OPENAI_API_KEY at minimum
docker compose up --build
```

Starts everything: `backend`, `frontend`, `opa` (starts with **no**
policies loaded — see step below), `jaeger`, `prometheus`, `grafana`,
`alertmanager`.

| Service | URL | Notes |
|---|---|---|
| Frontend | http://localhost:5173 | |
| Backend | http://localhost:8000/api/v1/health | `docker-compose.yml`'s healthcheck gates the frontend's `depends_on` on this |
| Jaeger | http://localhost:16686 | Trace UI |
| Prometheus | http://localhost:9090 | Scrapes `backend:8000/metrics` every 15s |
| Grafana | http://localhost:3000 | admin/admin, anonymous viewer enabled; pre-provisioned dashboard `EAGG Overview` |
| Alertmanager | http://localhost:9093 | No real notification channel configured — see `docker/alertmanager/alertmanager.yml`'s header comment |
| OPA | http://localhost:8181 | Empty until you activate a policy pack (next) |

**Load the starter policy packs** (run once, from the repo root, with the
stack up):

```bash
docker compose exec backend python -m backend.scripts.seed_policy_packs
```

This creates one `PolicyPack` row per category (healthcare/hr/financial/
enterprise) from `docker/opa/policies/*.rego`, but does **not** activate
any of them — activation is deliberately a separate step:

```bash
curl -X POST http://localhost:8000/api/v1/policy-packs/{id}/activate
```

(get `{id}` from `GET /api/v1/policy-packs`). Repeat per category you want
live.

### Stopping / resetting

```bash
docker compose down          # stop, keep the backend-data volume (SQLite file)
docker compose down -v       # stop and delete it — full reset
```

## 3. Cloud Run + Firebase (cheapest real deployment)

The cost-effective shape for a low-traffic POC: **Firebase Hosting** for
the static frontend (generous free tier, global CDN), **Cloud Run** for
the backend (pay-per-request, scales to zero when idle), a second small
**Cloud Run** service for OPA. PII (DLP), the LLM (Vertex AI), Prompt
Guard (Hugging Face's free Inference API), and the Output Guardrail
(OpenRouter) all stay exactly as configured today — already pay-per-use,
nothing to change.

**Deliberately skipped**: Jaeger, Prometheus, Grafana, Alertmanager. Real
always-on infrastructure cost for a POC that doesn't need it — Langfuse
(already cloud-hosted, already free-tier, see `backend/observability/langfuse_tracer.py`)
covers the "what happened on this request" need, and Cloud Run's own
built-in request logs/Cloud Monitoring cover basic health/latency without
running four extra containers yourself. `OTEL_ENABLED=false` and
`PROMETHEUS_ENABLED=false` in this deployment's env.

### The SQLite decision: accept it as ephemeral, not migrate to Postgres

Unlike the Kubernetes path below (which *must* move off SQLite before
`replicas` can exceed 1), this path deliberately keeps SQLite and accepts
that `backend/data/eagg.db` does not survive a cold start, redeploy, or
scale-out — no persistent volume, no Cloud SQL, no code change at all.
This is safe specifically *because*:

- `PolicyPack` rows re-seed and re-activate automatically on every backend
  startup (`activate_default_policy_packs`, `backend/main.py`'s
  lifespan) — a fresh instance's local, empty SQLite file doesn't matter,
  the policy packs come back on their own.
- `GuardrailAuditLogRecord`/`RequestLog`/`RiskAssessment` rows are
  observability data, not state anything else depends on to function —
  losing them on a cold start means losing that request's local audit
  row, not breaking the pipeline. Langfuse already carries the
  request-level trace externally and durably for anything that actually
  needs to survive past the instance's lifetime.

Pin `--min-instances=1 --max-instances=1` on the backend's Cloud Run
service if you want a single long-lived SQLite file to persist across
requests within a session without a redeploy in between (still scales to
*zero* when there's no traffic — this only caps concurrency at 1, so
SQLite's single-writer limitation is never actually exercised). Don't
raise `max-instances` above 1 without first migrating off SQLite, for the
same reason the Kubernetes path below can't run multiple replicas either.

If audit history ever needs to survive a redeploy for real (not just a
POC), the cheapest fix that doesn't reintroduce an always-on database cost
is Firestore — pay-per-operation, no instance to scale, free tier covers
a POC's volume — via a new `backend/repositories/*` implementation behind
the same interfaces the SQLAlchemy repositories implement today; nothing
above the repository layer would change.

### The OPA decision: bake policies into the image, don't push them dynamically

`docker-compose.yml`'s `opa` service (and the Kubernetes manifests below)
intentionally start OPA **empty** and rely on the backend's
`activate_default_policy_packs` to push policies in dynamically on its own
startup — fine when OPA and the backend restart together or close enough
in practice, since a human is around to notice if not. On Cloud Run, OPA
and the backend can each scale to zero and cold-start **independently**;
a freshly-started OPA instance would sit with zero policies loaded until
the backend happened to restart too, which might be never on a
long-running backend.

`docker/opa/Dockerfile` fixes this for this deployment path specifically:
it bakes `docker/opa/policies/*.rego` into the image at build time, so
every fresh OPA cold start loads its own complete policy bundle from
local disk immediately — no coordination with the backend needed, so this
OPA service can safely scale to zero too. Build and deploy it as its own
service, independent of the plain `openpolicyagent/opa` image
docker-compose/Kubernetes use:

```bash
docker build -f docker/opa/Dockerfile -t <registry>/eagg-opa:latest .
docker push <registry>/eagg-opa:latest
gcloud run deploy eagg-opa \
  --image <registry>/eagg-opa:latest \
  --port 8181 --min-instances 0 --no-allow-unauthenticated
```

Point the backend's `OPA_SERVER_URL` at this service's Cloud Run URL.

**Trade-off worth knowing**: `POST /api/v1/policy-packs/{id}/activate`
still works against a container built from this image — it's a real,
unmodified OPA server, nothing about the dynamic API is disabled — but it
only patches *that one running instance's* memory. A fresh scale-up
instance reverts to whatever's baked into the image, not whatever was
last activated live. That's the right default once policy content is a
build/deploy-time decision (which it should be, past a POC) — ship a
policy change by rebuilding and redeploying this image, not by relying on
the live-activate flow staying in effect.

### Rough shape of the rest

```bash
# Backend
docker build -f docker/backend/Dockerfile -t <registry>/eagg-backend:latest .
docker push <registry>/eagg-backend:latest
gcloud run deploy eagg-backend \
  --image <registry>/eagg-backend:latest \
  --port 8000 --min-instances 0 --max-instances 1 \
  --set-env-vars OTEL_ENABLED=false,PROMETHEUS_ENABLED=false,OPA_SERVER_URL=<eagg-opa Cloud Run URL>

# Frontend — VITE_API_BASE_URL is a *build-time* Vite env var (baked into
# the static bundle), so it must point at the backend's real Cloud Run
# URL when you build, same caveat as the Kubernetes path's Ingress host.
cd frontend
VITE_API_BASE_URL=<eagg-backend Cloud Run URL>/api/v1 npm run build
firebase deploy --only hosting
```

Not yet turned into a real one-shot script or wired into CI — this is the
documented shape, not a tested end-to-end pipeline; treat the exact flags
above as a starting point, not gospel, especially around IAM/service
account permissions for Cloud Run-to-Cloud Run calls (`OPA_SERVER_URL`)
and Vertex AI/DLP access, which aren't spelled out here.

## 4. Kubernetes

Manifests live in `k8s/` (kustomize). They mirror docker-compose's
services **except** the observability stack — see "Observability in a
real cluster" below for why.

```bash
kubectl apply -k k8s/
```

### Before you apply

1. **Images.** `k8s/13-backend-deployment.yaml` and
   `k8s/20-frontend-deployment.yaml` reference
   `ghcr.io/your-org/eagg-backend:latest` / `eagg-frontend:latest` —
   build and push your own using `docker/backend/Dockerfile` /
   `docker/frontend/Dockerfile`, and update the image references.
   The frontend's `VITE_API_BASE_URL` is a **build-time** Vite env var
   (baked into the static bundle), so it must point at the backend's
   externally-reachable URL (your Ingress host) *when you build the
   image* — not something you can override at pod runtime.
2. **Secrets.** `k8s/11-backend-secret.yaml` ships with placeholder
   values. Either edit it before applying, or (recommended) generate it
   out-of-band and never commit real values:
   ```bash
   kubectl create secret generic eagg-backend-secrets -n eagg \
     --from-literal=OPENAI_API_KEY=sk-... \
     --from-literal=SECRET_KEY="$(openssl rand -hex 32)"
   ```
3. **Ingress host.** Edit `k8s/40-ingress.yaml`'s `eagg.example.com` to
   your real hostname, and uncomment/configure the TLS block once you
   have a cert-manager `ClusterIssuer` (or your own cert).
4. **ConfigMap review.** `k8s/10-backend-configmap.yaml` sets
   `ALLOWED_ORIGINS` to `https://eagg.example.com` — keep this in sync
   with your Ingress host, since `Settings` rejects a wildcard origin
   outright (CORS is configured with credentials on).

### The SQLite constraint

`k8s/13-backend-deployment.yaml` is pinned to `replicas: 1`, backed by
the PVC in `k8s/12-backend-pvc.yaml`. This isn't a resource-limit choice —
SQLite does not support multiple processes writing to the same file
concurrently, so multiple backend pods would corrupt or lose data. Before
raising `replicas`, migrate `DATABASE_URL` to a real RDBMS (Postgres is
the natural choice — SQLAlchemy's ORM layer isn't SQLite-specific, so
this only touches `backend/config/settings.py`'s default and the
connection string; see `docs/architecture.md` §7). Once that's done, an
HPA becomes a trivial addition — there isn't one in `k8s/` today because
adding it without fixing the database first would actively encourage a
broken configuration.

### Observability in a real cluster

`docker-compose.yml`'s Prometheus/Grafana/Jaeger/Alertmanager services are
for local/demo use — hand-rolling their Kubernetes equivalents (StatefulSets,
persistent storage, HA, alerting routes) would mean re-implementing what
`kube-prometheus-stack` (Prometheus Operator + Grafana + Alertmanager) and
a Jaeger Operator/Helm chart already do properly. Install those instead:

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm install prometheus prometheus-community/kube-prometheus-stack -n monitoring --create-namespace
```

Then rename `k8s/90-servicemonitor.yaml.example` to drop the `.example`
suffix, add it to `kustomization.yaml`'s `resources`, and adjust its
`release: prometheus` label to match your Helm release name — that's the
hook that gets `eagg-backend`'s `/metrics` scraped by the Operator-managed
Prometheus. Import `docker/grafana/dashboards/eagg-overview.json` into
your Grafana instance, and port `docker/prometheus/alert_rules.yml`'s
rule groups into a `PrometheusRule` CRD.

### Verifying

```bash
kubectl get pods -n eagg
kubectl port-forward -n eagg svc/eagg-backend 8000:8000
curl http://localhost:8000/api/v1/health/ready
```

## CI/CD

`.github/workflows/ci.yml` lints/type-checks/tests the backend, lints/
builds the frontend, and validates `docker-compose.yml` on every push/PR.
`.github/workflows/promptfoo.yml` runs the guardrail red-team/regression
suites (blocking tier gates the job; advisory tier is informational —
see `promptfoo/README.md`). Neither workflow builds or pushes container
images or deploys anywhere — wire that up (e.g. `docker/build-push-action`
+ `kubectl apply` or an ArgoCD/Flux sync) once you have a real registry
and cluster to target; it's deliberately not guessed at here.
