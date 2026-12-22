"""FastAPI authentication and RBAC dependencies."""

from __future__ import annotations

import hmac
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.session import get_db
from app.exceptions import AuthenticationError, AuthorizationError
from app.repositories.users import get_user_by_id
from app.schemas.enums import UserRole
from app.security.tokens import decode_access_token

ACCESS_COOKIE_NAME = "truthguard_access"
REFRESH_COOKIE_NAME = "truthguard_refresh"
CSRF_COOKIE_NAME = "truthguard_csrf"
CSRF_HEADER_NAME = "x-csrf-token"

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True)
class AuthenticatedUser:
    """Resolved principal for the active request."""

    user_id: str
    username: str
    email: str
    role: UserRole
    is_anonymous: bool = False


_ROLE_PERMISSIONS: dict[UserRole, list[str]] = {
    UserRole.ADMIN: [
        "users:manage",
        "access:manage",
        "audit:read",
        "review:read",
        "review:assign",
        "review:decide",
        "documents:read_all",
        "documents:upload_permanent",
        "documents:analyze",
        "ask:query",
        "temp_sessions:use",
    ],
    UserRole.REVIEWER: [
        "review:read",
        "review:decide",
        "documents:read_authorized",
        "documents:analyze",
        "ask:query",
        "temp_sessions:use",
    ],
    UserRole.ANALYST: [
        "documents:read_authorized",
        "documents:upload_permanent",
        "documents:analyze",
        "ask:query",
        "temp_sessions:use",
    ],
    UserRole.VIEWER: [
        "documents:read_authorized",
        "ask:query",
        "temp_sessions:use",
    ],
}


def get_effective_permissions(role: UserRole) -> list[str]:
    """Return the deterministic effective permission list for an RBAC role."""
    return list(_ROLE_PERMISSIONS.get(role, _ROLE_PERMISSIONS[UserRole.VIEWER]))


def get_dashboard_persona(role: UserRole) -> str:
    """Map persisted RBAC role to its UI dashboard persona without altering permissions."""
    if role is UserRole.ADMIN:
        return "ADMIN"
    if role is UserRole.REVIEWER:
        return "MANAGER"
    return "EMPLOYEE"


def _extract_bearer_or_cookie_token(request: Request) -> tuple[str | None, bool]:
    """Return (raw_jwt, used_cookie_auth)."""
    auth_header = request.headers.get("authorization")
    if auth_header:
        parts = auth_header.split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise AuthenticationError("Invalid Authorization header.")
        return parts[1].strip(), False

    cookie_token = request.cookies.get(ACCESS_COOKIE_NAME)
    if cookie_token:
        return cookie_token, True

    return None, False


def get_current_user(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> AuthenticatedUser:
    """Resolve and validate the current authenticated user, enforcing CSRF on cookie mutations."""
    raw_token, used_cookie = _extract_bearer_or_cookie_token(request)

    if raw_token is None:
        if not settings.is_auth_required:
            principal = AuthenticatedUser(
                user_id="system-test",
                username="system-test",
                email="system-test@truthguard.local",
                role=UserRole.ADMIN,
                is_anonymous=True,
            )
            request.state.actor = principal.username
            request.state.actor_role = principal.role.value
            return principal
        raise AuthenticationError("Authentication credentials are required.")

    if used_cookie and request.method.upper() in _MUTATING_METHODS:
        csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
        csrf_header = request.headers.get(CSRF_HEADER_NAME)
        if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
            raise AuthorizationError("CSRF validation failed for cookie-authenticated request.")

    claims = decode_access_token(raw_token, secret_key=settings.effective_auth_secret)
    user = get_user_by_id(db, str(claims["sub"]))
    if user is None or not user.is_active:
        raise AuthenticationError("Authenticated user account is missing or inactive.")

    principal = AuthenticatedUser(
        user_id=user.user_id,
        username=user.username,
        email=user.email,
        role=UserRole(user.role),
        is_anonymous=False,
    )
    request.state.actor = principal.username
    request.state.actor_role = principal.role.value
    return principal


def require_roles(*allowed_roles: UserRole) -> Callable[[AuthenticatedUser], AuthenticatedUser]:
    """Build a FastAPI dependency requiring one of the specified RBAC roles."""
    allowed_set = frozenset(allowed_roles)

    def _dependency(
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if user.role not in allowed_set:
            raise AuthorizationError(
                "You do not have permission to perform this action.",
                details={
                    "required_roles": sorted(r.value for r in allowed_set),
                    "current_role": user.role.value,
                },
            )
        return user

    return _dependency
