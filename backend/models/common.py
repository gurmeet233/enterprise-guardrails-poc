"""Shared value objects used across multiple domain models."""

from enum import Enum


class RiskLevel(str, Enum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Verdict(str, Enum):
    """Generic pass/fail verdict shared by guardrails, policy, and validation results.

    `REDACT`/`ESCALATE`/`LOG_ONLY` are policy-engine-specific outcomes (a
    `PolicyEngine` decision is richer than a plain allow/block), added here
    rather than on a separate enum so every stage keeps sharing one vocabulary.
    """

    ALLOW = "allow"
    BLOCK = "block"
    FLAG = "flag"  # allowed through, but recorded for review
    REDACT = "redact"  # allowed through, but sensitive spans must be masked first
    ESCALATE = "escalate"  # requires human/approver sign-off before proceeding
    LOG_ONLY = "log_only"  # allowed through, recorded for audit, no other effect
