"""Pydantic v2 schemas for document-level IAM access policies."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, model_validator

from app.schemas.enums import UserRole


class DocumentAccessGrantRequest(BaseModel):
    """Request payload to grant user- or role-based access to a document."""

    model_config = ConfigDict(extra="forbid")

    user_id: UUID | None = None
    role: UserRole | None = None
    access_level: Literal["READ", "ANALYZE", "MANAGE"] = "READ"

    @model_validator(mode="after")
    def validate_subject(self) -> DocumentAccessGrantRequest:
        if self.user_id is None and self.role is None:
            raise ValueError("Either user_id or role must be specified.")
        if self.user_id is not None and self.role is not None:
            raise ValueError("Specify either user_id or role, not both.")
        return self


class DocumentAccessPolicyResponse(BaseModel):
    """Persisted document access grant record."""

    model_config = ConfigDict(extra="forbid")

    policy_id: str
    document_id: str
    filename: str | None = None
    user_id: str | None = None
    username: str | None = None
    user_email: str | None = None
    role: str | None = None
    access_level: str
    granted_by: str
    created_at: datetime
    revoked_at: datetime | None = None


class DocumentAccessListResponse(BaseModel):
    """List of document access policies."""

    model_config = ConfigDict(extra="forbid")

    items: list[DocumentAccessPolicyResponse]
    total: int
