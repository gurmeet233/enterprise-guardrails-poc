"""
Request/response schemas for the `/policy-packs` endpoints.

`rules` is a plain `list` at the API boundary; the service layer (de)
serializes it to `PolicyPack.rules_json`.
"""

from datetime import datetime

from pydantic import BaseModel


class PolicyPackCreate(BaseModel):
    name: str
    version: str
    description: str | None = None
    category: str = "enterprise"
    is_active: bool = True
    rules: list = []
    rego_source: str = ""


class PolicyPackUpdate(BaseModel):
    name: str | None = None
    version: str | None = None
    description: str | None = None
    category: str | None = None
    is_active: bool | None = None
    rules: list | None = None
    rego_source: str | None = None


class PolicyPackRead(BaseModel):
    id: str
    name: str
    version: str
    description: str | None
    category: str
    is_active: bool
    rules: list
    rego_source: str
    created_at: datetime
    updated_at: datetime
