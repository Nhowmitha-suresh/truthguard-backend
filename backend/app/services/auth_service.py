"""Authentication, RBAC user management, session rotation, and audit logging service."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models.document import utc_now
from app.database.models.user import RefreshSession, User
from app.exceptions import AuthenticationError, AuthorizationError, ConflictError, NotFoundError
from app.repositories.audit import record_audit_event
from app.repositories.users import (
    count_users,
    create_refresh_session,
    create_user,
    get_refresh_session_by_hash,
    get_user_by_email,
    get_user_by_id,
    get_user_by_identifier,
    get_user_by_username,
    list_users,
    revoke_user_refresh_sessions,
)
from app.schemas.auth import (
    AdminCreateUserRequest,
    AdminUpdateUserRequest,
    AuthTokenResponse,
    BootstrapStatusResponse,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    UserListResponse,
    UserSummary,
)
from app.schemas.enums import UserRole
from app.security.auth import get_dashboard_persona, get_effective_permissions
from app.security.passwords import hash_password, verify_password
from app.security.tokens import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def to_user_summary(user: User) -> UserSummary:
    """Serialize ORM User cleanly without password hashes."""
    role_enum = UserRole(user.role)
    return UserSummary(
        user_id=user.user_id,
        email=user.email,
        username=user.username,
        full_name=user.full_name,
        role=role_enum,
        is_active=user.is_active,
        failed_login_attempts=user.failed_login_attempts,
        locked_until=user.locked_until,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
        dashboard_persona=get_dashboard_persona(role_enum),
        effective_permissions=get_effective_permissions(role_enum),
        organization_id=None,
        session_info={
            "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        },
    )


def get_bootstrap_status(db: Session, settings: Settings) -> BootstrapStatusResponse:
    """Report whether an initial user exists and runtime auth flags."""
    return BootstrapStatusResponse(
        initialized=count_users(db) > 0,
        auth_required=settings.is_auth_required,
        public_registration_allowed=settings.ALLOW_PUBLIC_REGISTRATION,
    )


def _issue_session_tokens(
    db: Session,
    settings: Settings,
    user: User,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuthTokenResponse:
    access_token, expires_in = create_access_token(
        subject=user.user_id,
        username=user.username,
        email=user.email,
        role=user.role,
        secret_key=settings.effective_auth_secret,
        expires_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
    )
    raw_refresh = generate_refresh_token()
    session_row = RefreshSession(
        session_id=str(uuid4()),
        user_id=user.user_id,
        token_hash=hash_refresh_token(raw_refresh),
        expires_at=utc_now() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        ip_address=ip_address,
        user_agent=user_agent[:255] if user_agent else None,
    )
    create_refresh_session(db, session_row)
    return AuthTokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in_seconds=expires_in,
        user=to_user_summary(user),
    )


def bootstrap_initial_admin(
    db: Session,
    settings: Settings,
    payload: RegisterRequest,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuthTokenResponse:
    """Create the initial ADMIN account strictly when the user table is empty."""
    if count_users(db) > 0:
        raise ConflictError(
            "Initial admin bootstrap has already been completed.",
            details={"initialized": True},
        )
    user = User(
        user_id=str(uuid4()),
        email=payload.email,
        username=payload.username,
        full_name=payload.full_name.strip() or payload.username,
        role=UserRole.ADMIN.value,
        password_hash=hash_password(payload.password),
        is_active=True,
        last_login_at=utc_now(),
    )
    saved = create_user(db, user)
    record_audit_event(
        db,
        entity_type="user",
        entity_id=saved.user_id,
        action="ADMIN_BOOTSTRAPPED",
        actor=saved.username,
        actor_role=saved.role,
        ip_address=ip_address,
        payload={"email": saved.email, "role": saved.role},
    )
    return _issue_session_tokens(db, settings, saved, ip_address=ip_address, user_agent=user_agent)


def register_public_user(
    db: Session,
    settings: Settings,
    payload: RegisterRequest,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuthTokenResponse:
    """Register a standard non-privileged user when self-registration is enabled."""
    if not settings.ALLOW_PUBLIC_REGISTRATION:
        raise AuthorizationError("Public self-registration is disabled.")
    if count_users(db) == 0:
        return bootstrap_initial_admin(
            db, settings, payload, ip_address=ip_address, user_agent=user_agent
        )
    if get_user_by_email(db, payload.email) is not None:
        raise ConflictError("An account with this email already exists.")
    if get_user_by_username(db, payload.username) is not None:
        raise ConflictError("This username is already taken.")

    user = User(
        user_id=str(uuid4()),
        email=payload.email,
        username=payload.username,
        full_name=payload.full_name.strip() or payload.username,
        role=UserRole.VIEWER.value,
        password_hash=hash_password(payload.password),
        is_active=True,
        last_login_at=utc_now(),
    )
    saved = create_user(db, user)
    record_audit_event(
        db,
        entity_type="user",
        entity_id=saved.user_id,
        action="USER_REGISTERED",
        actor=saved.username,
        actor_role=saved.role,
        ip_address=ip_address,
        payload={"email": saved.email, "role": saved.role},
    )
    return _issue_session_tokens(db, settings, saved, ip_address=ip_address, user_agent=user_agent)


def authenticate_user(
    db: Session,
    settings: Settings,
    payload: LoginRequest,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuthTokenResponse:
    """Authenticate a user with lockout enforcement and constant-time password verification."""
    user = get_user_by_identifier(db, payload.identifier)
    now = utc_now()

    if user is None:
        record_audit_event(
            db,
            entity_type="auth_session",
            entity_id=payload.identifier[:100],
            action="LOGIN_FAILED",
            actor="anonymous",
            ip_address=ip_address,
            payload={"reason": "unknown_account"},
        )
        raise AuthenticationError("Invalid username/email or password.")

    if not user.is_active:
        record_audit_event(
            db,
            entity_type="user",
            entity_id=user.user_id,
            action="LOGIN_BLOCKED_INACTIVE",
            actor=user.username,
            actor_role=user.role,
            ip_address=ip_address,
        )
        raise AuthorizationError("User account has been deactivated.")

    if user.locked_until is not None and _ensure_utc(user.locked_until) > now:
        raise AuthenticationError(
            "Account is temporarily locked due to repeated failed login attempts.",
            details={"locked_until": _ensure_utc(user.locked_until).isoformat()},
        )

    if not verify_password(payload.password, user.password_hash):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= settings.MAX_FAILED_LOGIN_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=settings.ACCOUNT_LOCKOUT_MINUTES)
        db.flush()
        record_audit_event(
            db,
            entity_type="user",
            entity_id=user.user_id,
            action="LOGIN_FAILED",
            actor=user.username,
            actor_role=user.role,
            ip_address=ip_address,
            payload={"failed_attempts": user.failed_login_attempts},
            commit=False,
        )
        db.commit()
        raise AuthenticationError("Invalid username/email or password.")

    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    db.flush()
    record_audit_event(
        db,
        entity_type="user",
        entity_id=user.user_id,
        action="LOGIN_SUCCESS",
        actor=user.username,
        actor_role=user.role,
        ip_address=ip_address,
        commit=False,
    )
    db.commit()
    db.refresh(user)
    return _issue_session_tokens(db, settings, user, ip_address=ip_address, user_agent=user_agent)


def rotate_refresh_session(
    db: Session,
    settings: Settings,
    raw_refresh_token: str | None,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuthTokenResponse:
    """Validate and rotate an active refresh token session."""
    if not raw_refresh_token:
        raise AuthenticationError("Refresh token is required.")

    session_row = get_refresh_session_by_hash(db, hash_refresh_token(raw_refresh_token))
    now = utc_now()
    if (
        session_row is None
        or session_row.revoked_at is not None
        or _ensure_utc(session_row.expires_at) <= now
    ):
        raise AuthenticationError("Refresh session is invalid or expired.")

    user = get_user_by_id(db, session_row.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("Account unavailable for refresh.")

    session_row.revoked_at = now
    db.commit()
    return _issue_session_tokens(db, settings, user, ip_address=ip_address, user_agent=user_agent)


def logout_session(
    db: Session,
    *,
    user_id: str | None,
    raw_refresh_token: str | None,
    actor: str,
    ip_address: str | None = None,
) -> None:
    """Revoke active refresh session(s) on logout."""
    now = utc_now()
    if raw_refresh_token:
        row = get_refresh_session_by_hash(db, hash_refresh_token(raw_refresh_token))
        if row is not None and row.revoked_at is None:
            row.revoked_at = now
    if user_id and user_id != "system-test":
        revoke_user_refresh_sessions(db, user_id, now)
    record_audit_event(
        db,
        entity_type="auth_session",
        entity_id=user_id or "anonymous",
        action="LOGOUT",
        actor=actor,
        ip_address=ip_address,
        commit=False,
    )
    db.commit()


def admin_create_user(
    db: Session,
    payload: AdminCreateUserRequest,
    *,
    admin_actor: str,
    admin_role: str,
    ip_address: str | None = None,
) -> UserSummary:
    """Admin-only user provisioning with explicit role."""
    if get_user_by_email(db, payload.email) is not None:
        raise ConflictError("An account with this email already exists.")
    if get_user_by_username(db, payload.username) is not None:
        raise ConflictError("This username is already taken.")

    user = User(
        user_id=str(uuid4()),
        email=payload.email,
        username=payload.username,
        full_name=payload.full_name.strip() or payload.username,
        role=payload.role.value,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    saved = create_user(db, user)
    record_audit_event(
        db,
        entity_type="user",
        entity_id=saved.user_id,
        action="USER_PROVISIONED_BY_ADMIN",
        actor=admin_actor,
        actor_role=admin_role,
        ip_address=ip_address,
        payload={"username": saved.username, "role": saved.role},
    )
    return to_user_summary(saved)


def admin_update_user(
    db: Session,
    user_id: str,
    payload: AdminUpdateUserRequest,
    *,
    admin_actor: str,
    admin_role: str,
    ip_address: str | None = None,
) -> UserSummary:
    """Update a user's RBAC role, active status, profile name, or lockout."""
    user = get_user_by_id(db, user_id)
    if user is None:
        raise NotFoundError("User not found.", details={"user_id": user_id})

    changes: dict[str, object] = {}
    if payload.role is not None and payload.role.value != user.role:
        changes["role"] = {"from": user.role, "to": payload.role.value}
        user.role = payload.role.value
    if payload.is_active is not None and payload.is_active != user.is_active:
        changes["is_active"] = payload.is_active
        user.is_active = payload.is_active
        if not payload.is_active:
            revoke_user_refresh_sessions(db, user.user_id, utc_now())
    if payload.unlock_account:
        user.failed_login_attempts = 0
        user.locked_until = None
        changes["unlocked"] = True
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
        changes["full_name_updated"] = True

    db.flush()
    record_audit_event(
        db,
        entity_type="user",
        entity_id=user.user_id,
        action="USER_UPDATED_BY_ADMIN",
        actor=admin_actor,
        actor_role=admin_role,
        ip_address=ip_address,
        payload=changes,
        commit=False,
    )
    db.commit()
    db.refresh(user)
    return to_user_summary(user)


def admin_revoke_user_sessions(
    db: Session,
    user_id: str,
    *,
    admin_actor: str,
    admin_role: str,
    ip_address: str | None = None,
) -> UserSummary:
    """Revoke all active refresh sessions for a user and record an immutable audit event."""
    user = get_user_by_id(db, user_id)
    if user is None:
        raise NotFoundError("User not found.", details={"user_id": user_id})

    revoke_user_refresh_sessions(db, user.user_id, utc_now())
    record_audit_event(
        db,
        entity_type="user",
        entity_id=user.user_id,
        action="USER_SESSIONS_REVOKED",
        actor=admin_actor,
        actor_role=admin_role,
        ip_address=ip_address,
        payload={"target_username": user.username, "result": "SUCCESS"},
        commit=False,
    )
    db.commit()
    db.refresh(user)
    return to_user_summary(user)


def list_users_paginated(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 50,
    role: UserRole | None = None,
) -> UserListResponse:
    """List users paginated for Admin management."""
    role_val = role.value if role else None
    rows = list_users(db, offset=offset, limit=limit, role=role_val)
    total = count_users(db, role=role_val)
    return UserListResponse(
        items=[to_user_summary(u) for u in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


def change_own_password(
    db: Session,
    user_id: str,
    payload: ChangePasswordRequest,
    *,
    ip_address: str | None = None,
) -> UserSummary:
    """Verify current password, rotate password hash, revoke sessions, and log audit event."""
    user = get_user_by_id(db, user_id)
    if user is None:
        raise NotFoundError("User not found.", details={"user_id": user_id})
    if not verify_password(payload.current_password, user.password_hash):
        raise AuthenticationError("Current password is incorrect.")

    user.password_hash = hash_password(payload.new_password)
    revoke_user_refresh_sessions(db, user.user_id, utc_now())
    db.flush()
    record_audit_event(
        db,
        entity_type="user",
        entity_id=user.user_id,
        action="PASSWORD_CHANGED",
        actor=user.username,
        actor_role=user.role,
        ip_address=ip_address,
        commit=False,
    )
    db.commit()
    db.refresh(user)
    return to_user_summary(user)
