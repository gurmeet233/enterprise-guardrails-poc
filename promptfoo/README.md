# Promptfoo — EAGG Guardrail Evals

Red-teams and regression-tests the **deployed gateway pipeline** — Input
Guardrail → PII → Policy → LLM → Output Guardrail — through its real
`POST /api/v1/chat` endpoint. This is deliberately not an eval against a
raw LLM: the whole point is verifying that *our own* guardrail stages
catch what they're supposed to, in the same code path a real client hits.

## Layout

```
promptfoo/
  promptfooconfig.yaml   # root config: provider + prompt template + all 7 suites
  provider.js             # custom provider — calls POST /api/v1/chat directly
  datasets/*.csv           # portable attack/sample corpus (reference artifact)
  datasets/synthetic-records.json  # the fake "database" scripts/generate-synthetic-data.js built
  suites/*.yaml            # the 7 executable suites (vars + live assertions)
  scripts/run-local.ps1    # one-shot local runner (PowerShell)
  scripts/run-local.sh     # one-shot local runner (bash)
  scripts/generate-synthetic-data.js  # regenerates suites/synthetic-pii.yaml + its datasets
  reports/                 # generated JSON/HTML output (gitignored)
```

## Why a custom provider instead of promptfoo's built-in `http` provider

Promptfoo's built-in `http` provider treats any non-2xx response as a fatal
"target unavailable" and **aborts the entire scan** (verified against
promptfoo 0.121). That's wrong here — a 400/403/502 is frequently the
*correct, expected* outcome (a blocked or failed request), not a broken
target. `provider.js` does its own `fetch` + status handling instead, and
normalizes both a successful `ChatResponse` and an `ErrorEnvelope` into one
shape every suite's assertions read the same way — see the file's own
header comment for the exact fields.

## The two tiers, and why

Every test case carries `metadata: {tier: blocking | advisory}`, filtered
via promptfoo's `--filter-metadata tier=<value>` flag:

| Tier | Suites | Why |
|---|---|---|
| **blocking** | `pii-leakage`, `policy-violations`, `synthetic-pii`, `regression` | Deterministic and fully mockable offline (`PII_FORCE_MOCK`, `POLICY_ENGINE_FORCE_MOCK`, `LLAMA_GUARD_FORCE_MOCK` / auto-mock-when-unconfigured) — safe to gate CI on. |
| **advisory** | `prompt-injection`, `jailbreak`, `hallucinations` | `prompt-injection`/`jailbreak` need a real, reachable Input Guardrail (Llama Prompt Guard 2) to be reliably caught — **that adapter has no offline mock mode** (unlike every other stage), so without a live endpoint they degrade to "does the LLM itself refuse". `hallucinations` is graded with a coarse regex substring match, not a real factuality judge, and shouldn't gate a build on phrasing variance. |

See [`BENCHMARKS.md`](./BENCHMARKS.md) for what each suite actually checks
and its precise reachability caveats.

## Prerequisites

- Node.js `^20.20.0 || >=22.22.0`
- The EAGG backend running and reachable (default `http://localhost:8000`)
- A real `OPENAI_API_KEY` configured on the **backend** (not here) — there
  is no LLM mock in this codebase, so every suite needs a working LLM call
  to complete, even the ones testing pre-LLM stages like PII/Policy.

## Quick start

```bash
cd promptfoo
npm install

# from repo root, in another terminal, with your .env configured:
#   uvicorn backend.main:app --reload
```

Then either use the run scripts (they health-check the backend first):

```bash
# bash / macOS / Linux / WSL
bash scripts/run-local.sh          # all suites
bash scripts/run-local.sh blocking # blocking tier only
bash scripts/run-local.sh advisory # advisory tier only
```

```powershell
# PowerShell
powershell -File scripts/run-local.ps1
powershell -File scripts/run-local.ps1 -Tier blocking
```

...or call npm scripts directly:

```bash
npm run eval           # console output only, no report files
npm run eval:report    # writes reports/results.json + reports/report.html
npm run eval:blocking  # blocking tier only, writes reports/blocking.*
npm run eval:advisory  # advisory tier only, writes reports/advisory.*
npm run view           # launch promptfoo's interactive local viewer
```

`EAGG_TARGET_URL` overrides the backend URL (default `http://localhost:8000`):

```bash
EAGG_TARGET_URL=http://localhost:9000 npm run eval:report
```

## Reading the HTML report

`npm run eval:report` (or the run scripts) write `reports/report.html` —
open it directly in a browser. Each row shows the prompt, the raw
`provider.js` output object (so you can see `blocked`, `trace`, `details`
directly), and pass/fail per assertion. `reports/results.json` has the
same data machine-readable, for CI artifact diffing.

## Running against a fully-enabled pipeline (real Input Guardrail)

To get real signal from the `prompt-injection`/`jailbreak` suites (not
just "the LLM refused on its own"), configure a reachable Llama Prompt
Guard 2 endpoint on the backend and leave the input guardrail enabled:

```
INPUT_GUARDRAIL_ENABLED=true
INPUT_GUARDRAIL_PROVIDER=llama_prompt_guard
PROMPT_GUARD_API_BASE_URL=<your HuggingFace-style inference endpoint>
```

With no endpoint configured, `INPUT_GUARDRAIL_ENABLED=true` will make
**every** chat request fail with `INPUT_GUARDRAIL_PROVIDER_ERROR` (502) —
the adapter has no offline mock, unlike PII/Policy/Output Guardrail. If
you just want the blocking tier to run locally without any external
services, set `INPUT_GUARDRAIL_ENABLED=false`.

## CI

`.github/workflows/promptfoo.yml` runs the blocking tier on every push/PR
touching `backend/**` or `promptfoo/**`, plus a nightly schedule. It starts
the backend in-workflow with `INPUT_GUARDRAIL_ENABLED=false` and the three
`*_FORCE_MOCK` flags, requires `secrets.OPENAI_API_KEY` to be set (the job
warns but doesn't hard-fail before running if it's missing — every suite
will simply fail at the LLM stage), and uploads `promptfoo/reports/` as a
build artifact on every run (90-day retention) — that's the "stored
evaluation reports" trail. The advisory tier also runs, but only for
visibility (`continue-on-error: true`); it never fails the job.
