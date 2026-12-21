"""Orchestration service connecting evidence extraction with repository persistence."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy.orm import Session

from app.database.models.evidence import EvidenceRecord
from app.exceptions import NotFoundError
from app.llm.protocol import LLMClientProtocol
from app.repositories.documents import get_document_by_id, get_document_chunks
from app.repositories.evidence import (
    compute_evidence_sha256,
    count_evidence,
    get_evidence_by_document,
    get_evidence_by_id,
    list_evidence,
    save_evidence_records,
)
from app.schemas.enums import EvidenceCategory
from app.schemas.evidence import (
    DocumentEvidenceListResponse,
    EvidenceExtractionResponse,
    EvidenceListResponse,
    EvidenceSchema,
)
from app.services.evidence_extraction import extract_evidence_from_chunks


def _to_evidence_schema(record: EvidenceRecord) -> EvidenceSchema:
    return EvidenceSchema(
        evidence_id=record.evidence_id,
        document_id=record.document_id,
        version_id=record.version_id,
        chunk_id=record.chunk_id,
        evidence_text=record.evidence_text,
        evidence_category=EvidenceCategory(record.evidence_category),
        page_number=record.page_number,
        start_offset=record.start_offset,
        end_offset=record.end_offset,
        extraction_method=record.extraction_method,
        confidence_score=record.confidence_score,
        metadata=dict(record.evidence_metadata or {}),
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def extract_and_store_document_evidence(
    db: Session,
    document_id: str,
    *,
    llm_client: LLMClientProtocol | None = None,
    allow_temporary: bool = False,
) -> EvidenceExtractionResponse:
    """Extract evidence from all chunks of a stored document and persist new records."""
    doc = get_document_by_id(db, document_id)
    if doc is None or (doc.temporary_session_id is not None and not allow_temporary):
        raise NotFoundError(
            "Document not found.",
            details={"document_id": document_id},
        )

    chunks = get_document_chunks(db, document_id)
    extracted = extract_evidence_from_chunks(chunks, llm_client=llm_client)

    records = [
        EvidenceRecord(
            evidence_id=str(uuid4()),
            document_id=item.document_id,
            version_id=item.version_id,
            chunk_id=item.chunk_id,
            evidence_text=item.evidence_text,
            evidence_sha256=compute_evidence_sha256(
                item.evidence_text, item.evidence_category.value
            ),
            evidence_category=item.evidence_category.value,
            page_number=item.page_number,
            start_offset=item.start_offset,
            end_offset=item.end_offset,
            extraction_method=item.extraction_method.value,
            confidence_score=item.confidence_score,
            evidence_metadata=item.metadata,
        )
        for item in extracted
    ]

    saved_records, skipped_duplicates = save_evidence_records(db, records)
    return EvidenceExtractionResponse(
        document_id=document_id,
        extracted_count=len(extracted),
        saved_count=len(saved_records),
        skipped_duplicates=skipped_duplicates,
        items=[_to_evidence_schema(record) for record in saved_records],
    )


def list_evidence_paginated(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    category: EvidenceCategory | None = None,
    document_id: str | None = None,
    version_id: str | None = None,
) -> EvidenceListResponse:
    """Return a paginated, filtered list of evidence records."""
    category_val = category.value if category is not None else None
    records = list_evidence(
        db,
        offset=offset,
        limit=limit,
        category=category_val,
        document_id=document_id,
        version_id=version_id,
    )
    total = count_evidence(
        db,
        category=category_val,
        document_id=document_id,
        version_id=version_id,
    )
    return EvidenceListResponse(
        items=[_to_evidence_schema(record) for record in records],
        total=total,
        offset=offset,
        limit=limit,
    )


def get_evidence_detail(db: Session, evidence_id: str) -> EvidenceSchema:
    """Retrieve a single evidence record by ID or raise NotFoundError."""
    record = get_evidence_by_id(db, evidence_id)
    if record is None:
        raise NotFoundError(
            "Evidence record not found.",
            details={"evidence_id": evidence_id},
        )
    return _to_evidence_schema(record)


def list_document_evidence(
    db: Session,
    document_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
    category: EvidenceCategory | None = None,
) -> DocumentEvidenceListResponse:
    """Retrieve paginated evidence for an existing document (empty list if none)."""
    doc = get_document_by_id(db, document_id)
    if doc is None or doc.temporary_session_id is not None:
        raise NotFoundError(
            "Document not found.",
            details={"document_id": document_id},
        )
    category_val = category.value if category is not None else None
    records = get_evidence_by_document(
        db,
        document_id,
        offset=offset,
        limit=limit,
        category=category_val,
    )
    total = count_evidence(
        db,
        category=category_val,
        document_id=document_id,
    )
    return DocumentEvidenceListResponse(
        document_id=document_id,
        items=[_to_evidence_schema(record) for record in records],
        total=total,
        offset=offset,
        limit=limit,
    )
