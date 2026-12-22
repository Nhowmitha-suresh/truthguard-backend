"""Admin-only user provisioning and RBAC management routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.repositories.users import get_user_by_id
from app.schemas.access import DocumentAccessListResponse
from app.schemas.auth import (
    AdminCreateUserRequest,
    AdminUpdateUserRequest,
    UserListResponse,
    UserSummary,
)
from app.schemas.enums import UserRole
from app.schemas.verification import ErrorResponse
from app.security.auth import AuthenticatedUser, require_roles
from app.security.rate_limit import resolve_client_ip
from app.services.auth_service import (
    admin_create_user,
    admin_revoke_user_sessions,
    admin_update_user,
    list_users_paginated,
)
from app.services.document_access import list_document_access_policies

router = APIRouter(prefix="/api/v1/users", tags=["users"])


@router.get(
    "",
    response_model=UserListResponse,
    summary="List platform users (Admin only)",
)
def list_users_endpoint(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    role: UserRole | None = Query(default=None),
    _admin: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> UserListResponse:
    """Return paginated users with RBAC role filters."""
    return list_users_paginated(db, offset=offset, limit=limit, role=role)


@router.post(
    "",
    response_model=UserSummary,
    summary="Provision a user with an explicit RBAC role (Admin only)",
    responses={409: {"model": ErrorResponse, "description": "Duplicate email or username"}},
)
def create_user_endpoint(
    request: Request,
    payload: AdminCreateUserRequest,
    admin: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Provision a new account with an explicit RBAC role."""
    return admin_create_user(
        db,
        payload,
        admin_actor=admin.username,
        admin_role=admin.role.value,
        ip_address=resolve_client_ip(request),
    )


@router.patch(
    "/{user_id}",
    response_model=UserSummary,
    summary="Update user role, activation status, or lockout (Admin only)",
    responses={404: {"model": ErrorResponse, "description": "User not found"}},
)
def update_user_endpoint(
    request: Request,
    user_id: UUID,
    payload: AdminUpdateUserRequest,
    admin: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Update user RBAC role, activation state, profile name, or clear lockout."""
    return admin_update_user(
        db,
        str(user_id),
        payload,
        admin_actor=admin.username,
        admin_role=admin.role.value,
        ip_address=resolve_client_ip(request),
    )


@router.post(
    "/{user_id}/revoke-sessions",
    response_model=UserSummary,
    summary="Revoke all active refresh sessions for a user (Admin only)",
    responses={404: {"model": ErrorResponse, "description": "User not found"}},
)
def revoke_user_sessions_endpoint(
    request: Request,
    user_id: UUID,
    admin: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Revoke all active refresh token sessions for the target user."""
    return admin_revoke_user_sessions(
        db,
        str(user_id),
        admin_actor=admin.username,
        admin_role=admin.role.value,
        ip_address=resolve_client_ip(request),
    )


@router.get(
    "/{user_id}/access",
    response_model=DocumentAccessListResponse,
    summary="List document access policies effective for a user (Admin only)",
    responses={404: {"model": ErrorResponse, "description": "User not found"}},
)
def list_user_document_access_endpoint(
    user_id: UUID,
    _admin: AuthenticatedUser = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> DocumentAccessListResponse:
    """Return active user-specific and role-based document access grants for a user."""
    from app.exceptions import NotFoundError

    target = get_user_by_id(db, str(user_id))
    if target is None:
        raise NotFoundError("User not found.", details={"user_id": str(user_id)})
    all_policies = list_document_access_policies(db)
    matched = [
        p
        for p in all_policies.items
        if p.user_id == target.user_id or (p.role is not None and p.role == target.role)
    ]
    return DocumentAccessListResponse(items=matched, total=len(matched))
