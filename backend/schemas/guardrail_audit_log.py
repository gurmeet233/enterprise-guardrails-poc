"""
Read-only schema for the `/guardrail-audit-logs` endpoint.

`details` is a plain `dict` at the API boundary; the service layer (de)
serializes it to `GuardrailAuditLogRecord.details_json`. There is no
`*Create` schema here — every row is written internally by
`GuardrailService`/`PolicyService`/`PIIService`/`LLMService` as part of
handling a request, never submitted directly by a client (mirrors
`RequestLogRead`'s "system-generated, never client-submitted" convention).
"""

from datetime import datetime

from pydantic import BaseModel


class GuardrailAuditLogRead(BaseModel):
    id: str
    request_id: str
    stage: str  # input | pii | policy | llm | output
    provider_name: str
    verdict: str
    details: dict
    created_at: datetime
