"""Authentication, session cookies, CSRF protection, and self-service password routes."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.session import get_db
from app.repositories.users import get_user_by_id
from app.schemas.auth import (
    AuthTokenResponse,
    BootstrapStatusResponse,
    ChangePasswordRequest,
    LoginRequest,
    RefreshTokenRequest,
    RegisterRequest,
    UserSummary,
)
from app.schemas.verification import ErrorResponse
from app.security.auth import (
    ACCESS_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    AuthenticatedUser,
    get_current_user,
    get_dashboard_persona,
    get_effective_permissions,
)
from app.security.rate_limit import resolve_client_ip
from app.services.auth_service import (
    authenticate_user,
    bootstrap_initial_admin,
    change_own_password,
    get_bootstrap_status,
    logout_session,
    register_public_user,
    rotate_refresh_session,
    to_user_summary,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _set_auth_cookies(
    response: Response,
    settings: Settings,
    auth: AuthTokenResponse,
) -> None:
    secure = settings.is_cookie_secure
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=auth.access_token,
        httponly=True,
        samesite="lax",
        secure=secure,
        max_age=auth.expires_in_seconds,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=auth.refresh_token,
        httponly=True,
        samesite="lax",
        secure=secure,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        path="/api/v1/auth",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=secrets.token_urlsafe(32),
        httponly=False,
        samesite="lax",
        secure=secure,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE_NAME, path="/")
    response.delete_cookie(REFRESH_COOKIE_NAME, path="/api/v1/auth")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")


@router.get(
    "/bootstrap-status",
    response_model=BootstrapStatusResponse,
    summary="Check whether initial admin setup is required",
)
def bootstrap_status_endpoint(
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> BootstrapStatusResponse:
    """Return initialization and auth configuration status without exposing secrets."""
    return get_bootstrap_status(db, settings)


@router.post(
    "/bootstrap",
    response_model=AuthTokenResponse,
    summary="Create initial ADMIN account when zero users exist",
    responses={409: {"model": ErrorResponse, "description": "Already initialized"}},
)
def bootstrap_admin_endpoint(
    request: Request,
    response: Response,
    payload: RegisterRequest,
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    """One-time initial administrator setup endpoint."""
    auth = bootstrap_initial_admin(
        db,
        settings,
        payload,
        ip_address=resolve_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    _set_auth_cookies(response, settings, auth)
    return auth


@router.post(
    "/register",
    response_model=AuthTokenResponse,
    summary="Register a new user account",
    responses={
        403: {"model": ErrorResponse, "description": "Registration disabled"},
        409: {"model": ErrorResponse, "description": "Duplicate email or username"},
    },
)
def register_endpoint(
    request: Request,
    response: Response,
    payload: RegisterRequest,
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    """Self-register a non-privileged VIEWER account (or bootstrap first Admin if empty)."""
    auth = register_public_user(
        db,
        settings,
        payload,
        ip_address=resolve_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    _set_auth_cookies(response, settings, auth)
    return auth


@router.post(
    "/login",
    response_model=AuthTokenResponse,
    summary="Authenticate and issue access/refresh session",
    responses={
        401: {"model": ErrorResponse, "description": "Invalid credentials or account locked"},
        403: {"model": ErrorResponse, "description": "Inactive account"},
    },
)
def login_endpoint(
    request: Request,
    response: Response,
    payload: LoginRequest,
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    """Authenticate user credentials and issue JWT + HttpOnly cookies."""
    auth = authenticate_user(
        db,
        settings,
        payload,
        ip_address=resolve_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    _set_auth_cookies(response, settings, auth)
    return auth


@router.post(
    "/refresh",
    response_model=AuthTokenResponse,
    summary="Rotate refresh session and issue fresh access token",
    responses={401: {"model": ErrorResponse, "description": "Invalid or expired refresh token"}},
)
def refresh_endpoint(
    request: Request,
    response: Response,
    payload: RefreshTokenRequest | None = None,
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    """Rotate refresh token from body or HttpOnly cookie."""
    raw_token = (payload.refresh_token if payload else None) or request.cookies.get(
        REFRESH_COOKIE_NAME
    )
    auth = rotate_refresh_session(
        db,
        settings,
        raw_token,
        ip_address=resolve_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    _set_auth_cookies(response, settings, auth)
    return auth


@router.post(
    "/logout",
    summary="Revoke active refresh tokens and clear session cookies",
)
def logout_endpoint(
    request: Request,
    response: Response,
    payload: RefreshTokenRequest | None = None,
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    """Log out cleanly and clear session cookies."""
    raw_token = (payload.refresh_token if payload else None) or request.cookies.get(
        REFRESH_COOKIE_NAME
    )
    logout_session(
        db,
        user_id=getattr(request.state, "user_id", None),
        raw_refresh_token=raw_token,
        actor=getattr(request.state, "actor", "user"),
        ip_address=resolve_client_ip(request),
    )
    _clear_auth_cookies(response)
    return {"logged_out": True}


@router.get(
    "/me",
    response_model=UserSummary,
    summary="Return the currently authenticated user profile",
)
def me_endpoint(
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Return active user identity."""
    if current_user.is_anonymous:
        from app.database.models.document import utc_now

        now = utc_now()
        return UserSummary(
            user_id=current_user.user_id,
            email=current_user.email,
            username=current_user.username,
            full_name="Test System Context",
            role=current_user.role,
            is_active=True,
            failed_login_attempts=0,
            locked_until=None,
            last_login_at=now,
            created_at=now,
            updated_at=now,
            dashboard_persona=get_dashboard_persona(current_user.role),
            effective_permissions=get_effective_permissions(current_user.role),
            organization_id=None,
            session_info={"auth_mode": "anonymous_test", "last_login_at": now.isoformat()},
        )
    row = get_user_by_id(db, current_user.user_id)
    assert row is not None
    return to_user_summary(row)


@router.post(
    "/change-password",
    response_model=UserSummary,
    summary="Rotate current user's password",
)
def change_password_endpoint(
    request: Request,
    payload: ChangePasswordRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Update password after verifying current credentials."""
    return change_own_password(
        db,
        current_user.user_id,
        payload,
        ip_address=resolve_client_ip(request),
    )
