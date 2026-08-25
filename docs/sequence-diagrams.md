# Sequence Diagrams

`docs/architecture.md` §5 has the full happy-path chat request flow with
its block-branches inlined as `alt` blocks. This page pulls each blocked
path out as its own diagram (easier to point at when explaining "what
happens when X blocks"), plus two flows architecture.md doesn't cover:
policy pack activation and a standalone PII redact call.

## 1. Happy path — every stage allows

```mermaid
sequenceDiagram
    participant Client
    participant Chat as ChatService
    participant Pipeline as GuardrailPipeline
    participant InGuard as GuardrailService
    participant PII as PIIService
    participant Intent as IntentClassifierService
    participant Policy as PolicyService
    participant LLM as LLMService
    participant OutGuard as GuardrailService
    participant Risk as RiskAssessmentService
    participant Audit as GuardrailAuditLogRepository

    Client->>Chat: POST /api/v1/chat
    Chat->>Pipeline: run(prompt, context, category)
    Pipeline->>InGuard: check_input(prompt)
    InGuard->>Audit: write stage=input row
    InGuard-->>Pipeline: verdict=allow
    Pipeline->>PII: redact(prompt)
    PII->>Audit: write stage=pii row
    PII-->>Pipeline: redacted_text, verdict=allow
    Pipeline->>Intent: classify(redacted_text)
    Intent-->>Pipeline: action (e.g. "chat_completion")
    Pipeline->>Policy: evaluate(action, redacted_text, category)
    Policy->>Audit: write stage=policy row
    Policy-->>Pipeline: verdict=allow
    Pipeline->>LLM: generate(redacted_text)
    LLM->>Audit: write stage=llm row
    LLM-->>Pipeline: reply
    Pipeline->>OutGuard: check_output(reply)
    OutGuard->>Audit: write stage=output row
    OutGuard-->>Pipeline: verdict=allow
    Pipeline-->>Chat: reply, trace
    Chat->>Risk: create_assessment(risk_score, risk_level)
    Chat-->>Client: 200 ChatResponse
```

## 2. Blocked at the input guardrail

The earliest possible exit — PII/Policy/LLM/Output never run.

```mermaid
sequenceDiagram
    participant Client
    participant Chat as ChatService
    participant Pipeline as GuardrailPipeline
    participant InGuard as GuardrailService
    participant Audit as GuardrailAuditLogRepository
    participant ErrH as error_handler middleware

    Client->>Chat: POST /api/v1/chat
    Chat->>Pipeline: run(prompt, context, category)
    Pipeline->>InGuard: check_input(prompt)
    InGuard->>Audit: write stage=input, verdict=block
    InGuard-->>Pipeline: raise InputGuardrailViolation
    Pipeline-->>Chat: propagates (no partial_trace yet — nothing else ran)
    Chat-->>ErrH: InputGuardrailViolation
    ErrH-->>Client: 400 {error: {code: INPUT_GUARDRAIL_VIOLATION, ...}}
```

## 3. Blocked at the policy stage

Input and PII already ran and are attached as `partial_trace`.

```mermaid
sequenceDiagram
    participant Client
    participant Chat as ChatService
    participant Pipeline as GuardrailPipeline
    participant InGuard as GuardrailService
    participant PII as PIIService
    participant Intent as IntentClassifierService
    participant Policy as PolicyService
    participant Audit as GuardrailAuditLogRepository
    participant ErrH as error_handler middleware

    Client->>Chat: POST /api/v1/chat
    Chat->>Pipeline: run(prompt, context, category)
    Pipeline->>InGuard: check_input(prompt)
    InGuard->>Audit: write stage=input, verdict=allow
    InGuard-->>Pipeline: verdict=allow
    Pipeline->>PII: redact(prompt)
    PII->>Audit: write stage=pii, verdict=allow|flag
    PII-->>Pipeline: redacted_text
    Pipeline->>Intent: classify(redacted_text)
    Intent-->>Pipeline: action (e.g. "export")
    Pipeline->>Policy: evaluate(action, redacted_text, category)
    Policy->>Audit: write stage=policy, verdict=block
    Policy-->>Pipeline: raise PolicyDenialError
    Pipeline-->>Chat: propagates, details.partial_trace = {input_guardrail, pii_detection, detected_action}
    Chat-->>ErrH: PolicyDenialError
    ErrH-->>Client: 403 {error: {code: POLICY_DENIED, details: {partial_trace, matched_rules, reason}}}
```

`Verdict.ESCALATE` follows the identical shape — `PolicyService` raises
`PolicyEscalationError` instead of `PolicyDenialError`, and the client gets
back `403 {error: {code: POLICY_ESCALATION_REQUIRED, ...}}` — the same
status as `403 POLICY_DENIED`, distinguished only by `code` (this used to
be `202`, a bug: a 2xx status paired with an error-shaped body breaks any
standard HTTP client's default success detection). `Verdict.REDACT` does
*not* follow this shape — it
never raises; `GuardrailPipeline` continues to the LLM stage with an
added system instruction (see `_build_redact_notice`) instead of stopping
the request, since OPA's decision doesn't include an exact text span to
strip from the prompt.

## 4. Blocked at the output guardrail

The LLM call already happened (and cost tokens) before this stage catches
an unsafe completion.

```mermaid
sequenceDiagram
    participant Client
    participant Chat as ChatService
    participant Pipeline as GuardrailPipeline
    participant LLM as LLMService
    participant OutGuard as GuardrailService
    participant Audit as GuardrailAuditLogRepository
    participant ErrH as error_handler middleware

    Note over Pipeline: Input/PII/Policy already ran and allowed
    Pipeline->>LLM: generate(redacted_text)
    LLM->>Audit: write stage=llm, verdict=allow
    LLM-->>Pipeline: reply
    Pipeline->>OutGuard: check_output(reply)
    OutGuard->>Audit: write stage=output, verdict=block
    OutGuard-->>Pipeline: raise OutputGuardrailViolation
    Pipeline-->>Chat: propagates, partial_trace = {input, pii, policy, llm_latency_ms}
    Chat-->>ErrH: OutputGuardrailViolation
    ErrH-->>Client: 502 {error: {code: OUTPUT_GUARDRAIL_VIOLATION, ...}}
```

## 5. Standalone PII redact call

`POST /api/v1/pii/redact` — bypasses the full pipeline entirely; used to
preview redaction without sending anything to an LLM.

```mermaid
sequenceDiagram
    participant Client
    participant Router as pii_router
    participant PII as PIIService
    participant Detector as PIIDetector adapter
    participant Audit as GuardrailAuditLogRepository

    Client->>Router: POST /api/v1/pii/redact {text}
    Router->>PII: redact(text, context)
    PII->>Detector: detect(text)
    Detector-->>PII: PIIDetectionResult (entities, contains_pii)
    PII->>Audit: write stage=pii row
    PII->>Detector: redact(text, entities)
    Detector-->>PII: redacted_text
    PII-->>Router: redacted_text, entities_found
    Router-->>Client: 200 {redacted_text, entities_found}
```

## 6. Policy pack activation

`POST /api/v1/policy-packs/{id}/activate` — pushes a pack's Rego source
into OPA and ensures it's the only active pack for its category, in one
bulk statement (no per-row N+1).

```mermaid
sequenceDiagram
    participant Client
    participant Router as policy_pack_router
    participant Svc as PolicyPackService
    participant Repo as PolicyPackRepository
    participant OPA as PolicyEngine (OPA)

    Client->>Router: POST /policy-packs/{id}/activate
    Router->>Svc: activate_pack(id)
    Svc->>Repo: get(id)
    Repo-->>Svc: PolicyPack row (404 if missing)
    Svc->>OPA: load_policies(category, rego_source)
    OPA-->>Svc: ok (or PolicyEngineProviderError/Timeout)
    Svc->>Repo: deactivate_siblings(category, exclude_id=id)
    Note over Repo: single bulk UPDATE — every other active pack\nin this category, one round trip
    Svc->>Repo: update(pack) [is_active=true]
    Repo-->>Svc: updated row
    Svc-->>Router: PolicyPackRead
    Router-->>Client: 200
```
