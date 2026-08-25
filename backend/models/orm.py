"""
SQLAlchemy ORM table definitions (SQLite).

Schema-only — no query/business logic lives here. Session management
belongs in a future `backend/services/persistence.py`; these classes are
intentionally thin so that swapping SQLite for another RDBMS later only
touches `config.settings.database_url` and the engine wiring, not these
table definitions.
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ConversationRecord(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class MessageRecord(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class GuardrailAuditLogRecord(Base):
    """One row per guardrail/policy/PII/validation decision, for compliance audit trails."""

    __tablename__ = "guardrail_audit_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(36), nullable=False)
    # input | output | policy | pii | llm | validation
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class AuditLog(Base):
    """General-purpose audit trail for CRUD/admin actions across the gateway.

    Distinct from `GuardrailAuditLogRecord`, which records only guardrail/
    policy/PII/validation *decisions* made while a chat request runs. This
    table is for who-did-what-to-which-resource, independent of whether a
    guardrail pipeline was ever involved (e.g. a policy pack being edited).
    """

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(36), nullable=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False, default="-")
    action: Mapped[str] = mapped_column(String(64), nullable=False)  # e.g. "create", "update", "delete"
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=True)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class RequestLog(Base):
    """One row per inbound HTTP request, written by `LoggingMiddleware`.

    Complements the structured access-log line (same data, human-readable
    in stdout) with a queryable persisted record for the future dashboard.
    """

    __tablename__ = "request_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(36), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    path: Mapped[str] = mapped_column(String(256), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False)
    user_id: Mapped[str] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class PolicyPack(Base):
    """A named, versioned bundle of policy rules.

    `rules_json` holds a human-readable rule summary (shown in admin/API
    responses); `rego_source` holds the actual Rego module text pushed to
    the `PolicyEngine` adapter (e.g. OPA) when this pack is activated.
    `category` (e.g. "healthcare", "hr", "financial", "enterprise") selects
    which vertical/`PolicyEvaluationRequest.category` this pack governs —
    only one pack per category is active at a time.
    """

    __tablename__ = "policy_packs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="enterprise")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    rules_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    rego_source: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class RiskAssessment(Base):
    """A persisted risk score for a single request, independent of any one
    guardrail stage — the aggregate view a future risk dashboard reads from."""

    __tablename__ = "risk_assessments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(36), nullable=False)
    conversation_id: Mapped[str] = mapped_column(String(36), nullable=True)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)  # backend.models.common.RiskLevel
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    category: Mapped[str] = mapped_column(String(64), nullable=True)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
