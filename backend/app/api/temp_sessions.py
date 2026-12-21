"""Owner-isolated temporary document session endpoints for Ask TruthGuard."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.api.health import get_app_settings
from app.config import Settings
from app.database.session import get_db
from app.schemas.claims import ClaimListResponse
from app.schemas.enums import UserRole
from app.schemas.evidence import EvidenceListResponse
from app.schemas.temp_sessions import (
    TempSessionAskRequest,
    TempSessionAskResponse,
    TempSessionClearResponse,
    TempSessionCompareRequest,
    TempSessionCompareResponse,
    TempSessionCreateRequest,
    TempSessionListResponse,
    TempSessionResponse,
    TempSessionUploadResponse,
)
from app.security.auth import AuthenticatedUser, get_current_user, require_roles
from app.services.temp_sessions import (
    ask_temp_session,
    clear_temp_session,
    compare_temp_session_documents,
    create_temp_session,
    get_temp_session_detail,
    list_temp_session_claims,
    list_temp_session_evidence,
    list_temp_sessions_for_user,
    upload_documents_to_temp_session,
)

router = APIRouter(prefix="/api/v1/temp-sessions", tags=["temporary-sessions"])


@router.post(
    "",
    response_model=TempSessionResponse,
    summary="Create an isolated temporary document session",
)
def create_temp_session_endpoint(
    payload: TempSessionCreateRequest | None = None,
    user: AuthenticatedUser = Depends(
        require_roles(
            UserRole.VIEWER,
            UserRole.ANALYST,
            UserRole.ADMIN,
            UserRole.REVIEWER,
        )
    ),
    db: Session = Depends(get_db),
) -> TempSessionResponse:
    body = payload or TempSessionCreateRequest()
    return create_temp_session(db, user=user, title=body.title, ttl_hours=body.ttl_hours)


@router.get(
    "",
    response_model=TempSessionListResponse,
    summary="List active temporary sessions owned by current user",
)
def list_temp_sessions_endpoint(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TempSessionListResponse:
    return list_temp_sessions_for_user(db, user=user)


@router.get(
    "/{session_id}",
    response_model=TempSessionResponse,
    summary="Get temporary session detail and uploaded files",
)
def get_temp_session_endpoint(
    session_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TempSessionResponse:
    return get_temp_session_detail(db, session_id=str(session_id), user=user)


@router.post(
    "/{session_id}/upload",
    response_model=TempSessionUploadResponse,
    summary="Upload and analyze documents strictly inside a temporary session",
)
async def upload_temp_session_documents_endpoint(
    session_id: UUID,
    files: list[UploadFile] = File(...),
    user: AuthenticatedUser = Depends(
        require_roles(
            UserRole.VIEWER,
            UserRole.ANALYST,
            UserRole.ADMIN,
            UserRole.REVIEWER,
        )
    ),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> TempSessionUploadResponse:
    files_data: list[tuple[str, bytes]] = []
    for f in files:
        content = await f.read()
        files_data.append((f.filename or "uploaded_file", content))
    return upload_documents_to_temp_session(
        db,
        settings,
        session_id=str(session_id),
        files_data=files_data,
        user=user,
    )


@router.post(
    "/{session_id}/ask",
    response_model=TempSessionAskResponse,
    summary="Ask TruthGuard a question grounded strictly in temporary session documents",
)
def ask_temp_session_endpoint(
    session_id: UUID,
    payload: TempSessionAskRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> TempSessionAskResponse:
    return ask_temp_session(
        db,
        session_id=str(session_id),
        question=payload.question,
        as_of_date=payload.as_of_date,
        user=user,
        settings=settings,
    )


@router.post(
    "/{session_id}/compare",
    response_model=TempSessionCompareResponse,
    summary="Compare documents and inspect conflicts strictly inside a temporary session",
)
def compare_temp_session_endpoint(
    session_id: UUID,
    payload: TempSessionCompareRequest | None = None,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TempSessionCompareResponse:
    body = payload or TempSessionCompareRequest()
    return compare_temp_session_documents(
        db,
        session_id=str(session_id),
        as_of_date=body.as_of_date,
        user=user,
    )


@router.get(
    "/{session_id}/evidence",
    response_model=EvidenceListResponse,
    summary="List evidence extracted strictly within a temporary session",
)
def list_temp_session_evidence_endpoint(
    session_id: UUID,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EvidenceListResponse:
    return list_temp_session_evidence(
        db,
        session_id=str(session_id),
        user=user,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/{session_id}/claims",
    response_model=ClaimListResponse,
    summary="List claims extracted strictly within a temporary session",
)
def list_temp_session_claims_endpoint(
    session_id: UUID,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClaimListResponse:
    return list_temp_session_claims(
        db,
        session_id=str(session_id),
        user=user,
        offset=offset,
        limit=limit,
    )


@router.delete(
    "/{session_id}",
    response_model=TempSessionClearResponse,
    summary="Delete a temporary session and clean all temporary documents and files",
)
def delete_temp_session_endpoint(
    session_id: UUID,
    _request: Request,
    user: AuthenticatedUser = Depends(
        require_roles(
            UserRole.VIEWER,
            UserRole.ANALYST,
            UserRole.ADMIN,
            UserRole.REVIEWER,
        )
    ),
    settings: Settings = Depends(get_app_settings),
    db: Session = Depends(get_db),
) -> TempSessionClearResponse:
    return clear_temp_session(
        db,
        settings,
        session_id=str(session_id),
        user=user,
    )
