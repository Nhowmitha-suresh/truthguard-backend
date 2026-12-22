"""Pydantic v2 schemas for authentication, user management, and RBAC."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.enums import UserRole


def _validate_email_format(value: str) -> str:
    cleaned = value.strip().lower()
    if "@" not in cleaned or "." not in cleaned.split("@", 1)[-1] or len(cleaned) < 5:
        raise ValueError("Must be a valid email address.")
    return cleaned


def _validate_password_strength(value: str) -> str:
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    if not any(ch.isalpha() for ch in value) or not any(ch.isdigit() for ch in value):
        raise ValueError("Password must contain at least one letter and one digit.")
    return value


class UserSummary(BaseModel):
    """Public user profile returned in auth responses and admin user listings."""

    model_config = ConfigDict(extra="forbid")

    user_id: str
    email: str
    username: str
    full_name: str
    role: UserRole
    is_active: bool
    failed_login_attempts: int = Field(ge=0)
    locked_until: datetime | None = None
    last_login_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    dashboard_persona: str = "EMPLOYEE"
    effective_permissions: list[str] = Field(default_factory=list)
    organization_id: str | None = None
    session_info: dict[str, Any] = Field(default_factory=dict)


class LoginRequest(BaseModel):
    """Email or username + password login payload."""

    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=2, max_length=255)
    password: str = Field(min_length=1, max_length=256)


class RegisterRequest(BaseModel):
    """Public self-registration or initial system bootstrap payload."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=5, max_length=255)
    username: str = Field(min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9_.-]+$")
    full_name: str = Field(default="", max_length=150)
    password: str = Field(min_length=8, max_length=256)

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return _validate_email_format(value)

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        return _validate_password_strength(value)


class AdminCreateUserRequest(RegisterRequest):
    """Admin-only user provisioning payload allowing explicit role assignment."""

    role: UserRole = UserRole.VIEWER


class AdminUpdateUserRequest(BaseModel):
    """Admin-only role/activation/unlock update payload."""

    model_config = ConfigDict(extra="forbid")

    role: UserRole | None = None
    is_active: bool | None = None
    unlock_account: bool = False
    full_name: str | None = Field(default=None, max_length=150)


class ChangePasswordRequest(BaseModel):
    """Password change request for authenticated users."""

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, value: str) -> str:
        return _validate_password_strength(value)


class AuthTokenResponse(BaseModel):
    """Authenticated session response."""

    model_config = ConfigDict(extra="forbid")

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user: UserSummary


class RefreshTokenRequest(BaseModel):
    """Optional explicit refresh token payload when cookies are unavailable."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = None


class BootstrapStatusResponse(BaseModel):
    """Indicates whether the installation requires initial Admin account creation."""

    model_config = ConfigDict(extra="forbid")

    initialized: bool
    auth_required: bool
    public_registration_allowed: bool


class UserListResponse(BaseModel):
    """Paginated user listing for Admin console."""

    model_config = ConfigDict(extra="forbid")

    items: list[UserSummary]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1)


class UserRoleChangeAudit(BaseModel):
    """Target user identifier metadata."""

    user_id: UUID
