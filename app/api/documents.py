"""Document upload and management API routes for TruthGuard."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, File, Query, Request, UploadFile
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.llm.factory import create_llm_client
from app.schemas.amendments import AmendmentExtractionRequest, AmendmentExtractionResponse
from app.schemas.claims import (
    ClaimExtractionRequest,
    ClaimExtractionResponse,
    ClaimListResponse,
)
from app.schemas.documents import (
    DocumentChunkListResponse,
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentUploadItemResult,
    DocumentUploadResponse,
    DocumentVersionListResponse,
)
from app.schemas.enums import ClaimType, DocumentType, EvidenceCategory, ProcessingStatus
from app.schemas.evidence import DocumentEvidenceListResponse, EvidenceExtractionResponse
from app.schemas.verification import ErrorResponse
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
)
from app.services.evidence_management import (
    extract_and_store_document_evidence,
    list_document_evidence,
)
from app.services.temporal_reasoning import extract_amendments_from_document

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
    db: Session = Depends(get_db),
) -> DocumentUploadResponse:
    """Upload, extract, classify, and persist one or more documents."""
    settings = request.app.state.settings
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    results: list[DocumentUploadItemResult] = []

    for uploaded_file in files:
        filename = uploaded_file.filename or "unnamed"
        try:
            content = await uploaded_file.read(max_bytes + 1)
            item = ingest_uploaded_content(db, settings, filename, content)
            results.append(item)
        finally:
            await uploaded_file.close()

    failed_count = sum(item.status == ProcessingStatus.FAILED for item in results)
    return DocumentUploadResponse(
        uploaded_count=len(results) - failed_count,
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
    db: Session = Depends(get_db),
) -> DocumentDetailResponse:
    """Retrieve metadata, classification, versions, and chunks for a document."""
    return get_document_detail(db, str(document_id))


@router.get(
    "/{document_id}/versions",
    response_model=DocumentVersionListResponse,
    summary="List document versions",
    responses={404: {"model": ErrorResponse, "description": "Document not found"}},
)
def get_document_versions_endpoint(
    document_id: UUID,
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
    db: Session = Depends(get_db),
) -> AmendmentExtractionResponse:
    """Deterministically extract, validate, and persist amendments from document evidence."""
    create_relationships = payload.create_relationships if payload is not None else True
    return extract_amendments_from_document(
        db,
        str(document_id),
        create_relationships=create_relationships,
    )
