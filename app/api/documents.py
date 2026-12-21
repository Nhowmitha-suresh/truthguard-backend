"""Document upload and management API routes for TruthGuard."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.llm.factory import create_llm_client
from app.repositories.audit import record_audit_event
from app.schemas.amendments import AmendmentExtractionRequest, AmendmentExtractionResponse
from app.schemas.claims import (
    ClaimExtractionRequest,
    ClaimExtractionResponse,
    ClaimListResponse,
)
from app.schemas.documents import (
    DocumentArchiveRequest,
    DocumentChunkListResponse,
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentSummary,
    DocumentUploadItemResult,
    DocumentUploadResponse,
    DocumentVersionListResponse,
)
from app.schemas.enums import (
    ClaimType,
    DocumentType,
    EvidenceCategory,
    ProcessingStatus,
    UserRole,
)
from app.schemas.evidence import DocumentEvidenceListResponse, EvidenceExtractionResponse
from app.schemas.verification import ErrorResponse
from app.security.auth import AuthenticatedUser, get_current_user, require_roles
from app.security.rate_limit import resolve_client_ip
from app.services.claim_extraction import (
    extract_and_persist_document_claims,
    list_document_claims,
)
from app.services.document_management import (
    get_document_detail,
    ingest_uploaded_content,
    list_document_chunks,
    list_document_versions,
    list_documents_paginated,
    resolve_document_download,
    set_document_archive_state,
)
from app.services.evidence_management import (
    extract_and_store_document_evidence,
    list_document_evidence,
)
from app.services.temporal_reasoning import extract_amendments_from_document
from app.services.workflow_engine import create_and_enqueue_document_workflow

router = APIRouter(tags=["documents"])


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    summary="Upload and ingest one or more documents",
    description=(
        "Upload PDF, DOCX, or TXT files for signature validation, extraction, "
        "classification, and chunking."
    ),
)
async def upload_documents(
    request: Request,
    files: list[UploadFile] = File(...),
    auto_process: bool = Query(
        default=False,
        description="Trigger end-to-end durable workflow automatically after upload.",
    ),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> DocumentUploadResponse:
    """Upload, extract, classify, and persist one or more documents."""
    settings = request.app.state.settings
    workflow_manager = getattr(request.app.state, "workflow_manager", None)
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    results: list[DocumentUploadItemResult] = []
    audit_ready = inspect(db.connection()).has_table("audit_events")

    for uploaded_file in files:
        filename = uploaded_file.filename or "unnamed"
        try:
            content = await uploaded_file.read(max_bytes + 1)
            session_factory = getattr(request.app.state, "session_factory", None)
            item = ingest_uploaded_content(
                db, settings, filename, content, session_factory=session_factory
            )
            if (
                auto_process
                and item.status == ProcessingStatus.COMPLETED
                and item.document_id is not None
                and not item.is_duplicate
            ):
                from app.repositories.documents import get_document_by_id

                doc_row = get_document_by_id(db, item.document_id)
                if doc_row is not None:
                    doc_row.status = ProcessingStatus.PENDING.value
                    db.commit()
                wf = create_and_enqueue_document_workflow(
                    db,
                    settings,
                    item.document_id,
                    trigger_source="UPLOAD",
                    actor=user.username,
                    workflow_manager=workflow_manager,
                    async_mode=True,
                )
                item = item.model_copy(
                    update={
                        "status": ProcessingStatus.PENDING,
                        "workflow_id": wf.workflow_id,
                    }
                )
            if audit_ready and item.document_id is not None:
                record_audit_event(
                    db,
                    entity_type="document",
                    entity_id=item.document_id,
                    action="DOCUMENT_UPLOADED",
                    actor=user.username,
                    actor_role=user.role.value,
                    request_id=getattr(request.state, "request_id", None),
                    ip_address=resolve_client_ip(request),
                    payload={"filename": filename, "is_duplicate": item.is_duplicate},
                )
            results.append(item)
        finally:
            await uploaded_file.close()

    failed_count = sum(item.status == ProcessingStatus.FAILED for item in results)
    duplicate_count = sum(
        item.status != ProcessingStatus.FAILED and item.is_duplicate for item in results
    )
    uploaded_count = len(results) - failed_count - duplicate_count
    return DocumentUploadResponse(
        uploaded_count=uploaded_count,
        duplicate_count=duplicate_count,
        failed_count=failed_count,
        items=results,
    )


@router.get(
    "",
    response_model=DocumentListResponse,
    summary="List documents",
    description=(
        "Return a paginated, filtered, and sorted list of uploaded documents "
        "(newest first by default)."
    ),
)
def list_documents_endpoint(
    offset: int = Query(default=0, ge=0, description="Number of documents to skip."),
    limit: int = Query(default=20, ge=1, le=100, description="Maximum documents per page (1-100)."),
    document_type: DocumentType | None = Query(
        default=None, description="Filter by classified document type."
    ),
    status: ProcessingStatus | None = Query(
        default=None, description="Filter by ingestion processing status."
    ),
    search: str | None = Query(
        default=None, max_length=255, description="Case-insensitive substring match on filename."
    ),
    sort_by: Literal["created_at", "filename", "authority_rank", "file_size_bytes"] = Query(
        default="created_at", description="Field to sort by."
    ),
    sort_order: Literal["desc", "asc"] = Query(
        default="desc", description="Sort direction ('desc' or 'asc')."
    ),
    include_archived: bool = Query(default=False, description="Include archived documents."),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentListResponse:
    """Retrieve paginated documents from persistent storage."""
    return list_documents_paginated(
        db,
        offset=offset,
        limit=limit,
        document_type=document_type,
        status=status,
        search=search,
        include_archived=include_archived,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.get(
    "/{document_id}",
    response_model=DocumentDetailResponse,
    summary="Get document details",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def get_document_endpoint(
    document_id: UUID,
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentDetailResponse:
    """Retrieve metadata, classification, versions, and chunks for a document."""
    return get_document_detail(db, str(document_id))


@router.get(
    "/{document_id}/download",
    summary="Download stored original document binary safely",
    responses={404: {"model": ErrorResponse, "description": "Document or file not found"}},
)
def download_document_endpoint(
    request: Request,
    document_id: UUID,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Stream original uploaded document after storage containment check."""
    settings = request.app.state.settings
    file_path, safe_filename = resolve_document_download(db, settings, str(document_id))
    if inspect(db.connection()).has_table("audit_events"):
        record_audit_event(
            db,
            entity_type="document",
            entity_id=str(document_id),
            action="DOCUMENT_DOWNLOADED",
            actor=user.username,
            actor_role=user.role.value,
            request_id=getattr(request.state, "request_id", None),
            ip_address=resolve_client_ip(request),
            payload={"filename": safe_filename},
        )
    return FileResponse(
        path=file_path,
        filename=safe_filename,
        media_type="application/octet-stream",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.patch(
    "/{document_id}/archive",
    response_model=DocumentSummary,
    summary="Soft-archive or restore a document without deleting history",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def archive_document_endpoint(
    request: Request,
    document_id: UUID,
    payload: DocumentArchiveRequest = Body(default=DocumentArchiveRequest()),
    user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> DocumentSummary:
    """Soft-archive or restore a document."""
    summary = set_document_archive_state(db, str(document_id), archived=payload.archived)
    if inspect(db.connection()).has_table("audit_events"):
        record_audit_event(
            db,
            entity_type="document",
            entity_id=str(document_id),
            action="DOCUMENT_ARCHIVED" if payload.archived else "DOCUMENT_RESTORED",
            actor=user.username,
            actor_role=user.role.value,
            request_id=getattr(request.state, "request_id", None),
            ip_address=resolve_client_ip(request),
        )
    return summary


@router.get(
    "/{document_id}/versions",
    response_model=DocumentVersionListResponse,
    summary="List document versions",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def get_document_versions_endpoint(
    document_id: UUID,
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentVersionListResponse:
    """Retrieve all versions associated with a document."""
    return list_document_versions(db, str(document_id))


@router.get(
    "/{document_id}/chunks",
    response_model=DocumentChunkListResponse,
    summary="List document chunks",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def get_document_chunks_endpoint(
    document_id: UUID,
    offset: int = Query(default=0, ge=0, description="Number of chunks to skip."),
    limit: int = Query(default=50, ge=1, le=200, description="Maximum chunks per page (1-200)."),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentChunkListResponse:
    """Retrieve ordered, paginated chunks for a document."""
    return list_document_chunks(db, str(document_id), offset=offset, limit=limit)


@router.post(
    "/{document_id}/evidence/extract",
    response_model=EvidenceExtractionResponse,
    summary="Extract evidence from document",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def extract_document_evidence_endpoint(
    request: Request,
    document_id: UUID,
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> EvidenceExtractionResponse:
    """Extract and persist traceable evidence spans from a document's chunks."""
    llm_client = create_llm_client(request.app.state.settings)
    return extract_and_store_document_evidence(db, str(document_id), llm_client=llm_client)


@router.get(
    "/{document_id}/evidence",
    response_model=DocumentEvidenceListResponse,
    summary="List evidence for a document",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def get_document_evidence_endpoint(
    document_id: UUID,
    offset: int = Query(default=0, ge=0, description="Number of evidence records to skip."),
    limit: int = Query(default=50, ge=1, le=100, description="Maximum records per page (1-100)."),
    category: EvidenceCategory | None = Query(
        default=None, description="Filter by evidence category."
    ),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentEvidenceListResponse:
    """Retrieve persisted evidence records belonging to a specific document."""
    return list_document_evidence(
        db,
        str(document_id),
        offset=offset,
        limit=limit,
        category=category,
    )


@router.post(
    "/{document_id}/claims/extract",
    response_model=ClaimExtractionResponse,
    summary="Extract claims from document evidence",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def extract_document_claims_endpoint(
    request: Request,
    document_id: UUID,
    payload: ClaimExtractionRequest | None = Body(default=None),
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> ClaimExtractionResponse:
    """Extract, normalize, and persist structured claims from document evidence."""
    llm_client = create_llm_client(request.app.state.settings)
    use_llm = payload.use_llm if payload is not None else True
    return extract_and_persist_document_claims(
        db,
        str(document_id),
        llm_client=llm_client,
        use_llm=use_llm,
    )


@router.get(
    "/{document_id}/claims",
    response_model=ClaimListResponse,
    summary="List claims for a document",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def get_document_claims_endpoint(
    document_id: UUID,
    offset: int = Query(default=0, ge=0, description="Number of claims to skip."),
    limit: int = Query(default=50, ge=1, le=100, description="Maximum claims per page (1-100)."),
    claim_type: ClaimType | None = Query(default=None, description="Filter by claim type."),
    _user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClaimListResponse:
    """Retrieve persisted claims belonging to a specific document."""
    return list_document_claims(
        db,
        str(document_id),
        offset=offset,
        limit=limit,
        claim_type=claim_type,
    )


@router.post(
    "/{document_id}/amendments/extract",
    response_model=AmendmentExtractionResponse,
    summary="Extract and validate amendments from a document",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def extract_document_amendments_endpoint(
    document_id: UUID,
    payload: AmendmentExtractionRequest | None = Body(default=None),
    _user: AuthenticatedUser = Depends(require_roles(UserRole.ANALYST, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> AmendmentExtractionResponse:
    """Deterministically extract, validate, and persist amendments from document evidence."""
    create_relationships = payload.create_relationships if payload is not None else True
    return extract_amendments_from_document(
        db,
        str(document_id),
        create_relationships=create_relationships,
    )
