"""Service layer for document ingestion and management operations."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models.document import Document, DocumentChunk, DocumentVersion
from app.exceptions import DocumentIngestionError, NotFoundError
from app.logging_config import get_logger
from app.repositories.documents import (
    count_document_chunks,
    count_documents,
    get_document_by_id,
    get_document_by_sha256,
    get_document_chunks,
    get_document_versions,
    get_document_with_versions,
    list_documents,
    save_document_ingestion,
)
from app.schemas.documents import (
    ChunkSchema,
    DocumentChunkItem,
    DocumentChunkListResponse,
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentSummary,
    DocumentUploadItemResult,
    DocumentVersionListResponse,
    DocumentVersionSchema,
)
from app.schemas.enums import (
    DocumentFormat,
    DocumentType,
    ExtractionMethod,
    ProcessingStatus,
)
from app.services.document_classification import classify_document, get_authority_rank
from app.services.document_extraction import build_chunks, extract_document

logger = get_logger(__name__)

_INTERNAL_METADATA_KEYS = frozenset({"stored_filename"})


def _sanitize_public_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Remove internal server storage keys from document metadata before API serialization."""
    if not metadata:
        return {}
    return {k: v for k, v in metadata.items() if k not in _INTERNAL_METADATA_KEYS}


def _to_document_summary(doc: Document) -> DocumentSummary:
    version_label = doc.versions[-1].version_label if doc.versions else "v1"
    return DocumentSummary(
        document_id=doc.document_id,
        filename=doc.filename,
        file_format=DocumentFormat(doc.file_format.lower()),
        file_size_bytes=doc.file_size_bytes,
        sha256=doc.sha256,
        document_type=DocumentType(doc.document_type),
        classification_confidence=doc.classification_confidence,
        classification_method=ExtractionMethod(doc.classification_method.lower()),
        authority_rank=doc.authority_rank,
        status=ProcessingStatus(doc.status),
        effective_date=doc.effective_date,
        version_label=version_label,
        is_duplicate_of=doc.is_duplicate_of,
        error_message=doc.error_message,
        chunk_count=doc.chunk_count,
        claim_count=doc.claim_count,
        injection_flagged=doc.injection_flagged,
        created_at=doc.created_at,
    )


def _to_version_schema(version: DocumentVersion) -> DocumentVersionSchema:
    return DocumentVersionSchema(
        version_id=version.version_id,
        document_id=version.document_id,
        version_label=version.version_label,
        effective_date=version.effective_date,
        supersedes_version_id=version.supersedes_version_id,
        created_at=version.created_at,
    )


def _to_chunk_schema(chunk: DocumentChunk) -> ChunkSchema:
    return ChunkSchema(
        chunk_id=chunk.chunk_id,
        document_id=chunk.document_id,
        version_id=chunk.version_id,
        filename=chunk.filename,
        page_number=chunk.page_number,
        clause_id=chunk.clause_id,
        char_start=chunk.char_start,
        char_end=chunk.char_end,
        text=chunk.text,
        injection_flagged=chunk.injection_flagged,
        injection_patterns=list(chunk.injection_patterns or []),
    )


def ingest_uploaded_content(
    db: Session,
    settings: Settings,
    filename: str,
    content: bytes,
) -> DocumentUploadItemResult:
    """Validate, extract, classify, and atomically persist an uploaded document."""
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_path: Path | None = None

    try:
        if len(content) > max_bytes:
            raise ValueError(f"File exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB upload limit.")

        if not content:
            raise ValueError("The uploaded file is empty.")

        sha256 = hashlib.sha256(content).hexdigest()
        existing = get_document_by_sha256(db, sha256)
        if existing is not None:
            return DocumentUploadItemResult(
                filename=filename,
                document_id=existing.document_id,
                status=ProcessingStatus(existing.status),
                document_type=DocumentType(existing.document_type),
                is_duplicate=True,
            )

        extracted = extract_document(filename, content)
        classification = classify_document(extracted.full_text)
        extracted_chunks = build_chunks(extracted)

        document_id = str(uuid4())
        version_id = str(uuid4())

        stored_filename = f"{uuid4().hex}{Path(extracted.filename).suffix.lower()}"
        stored_path = upload_dir / stored_filename
        stored_path.write_bytes(content)

        document = Document(
            document_id=document_id,
            filename=extracted.filename[:255],
            file_format=extracted.file_format.value,
            file_size_bytes=len(content),
            sha256=sha256,
            document_type=classification.predicted_type.value,
            classification_confidence=classification.confidence,
            classification_method=classification.method.value,
            classification_evidence_span=classification.evidence_span,
            authority_rank=get_authority_rank(classification.predicted_type),
            status=ProcessingStatus.COMPLETED.value,
            chunk_count=len(extracted_chunks),
            injection_flagged=any(chunk.injection_flagged for chunk in extracted_chunks),
            document_metadata={
                **extracted.metadata,
                "stored_filename": stored_filename,
            },
        )

        version = DocumentVersion(
            version_id=version_id,
            document_id=document_id,
            version_label="v1",
        )

        chunks = [
            DocumentChunk(
                chunk_id=str(uuid4()),
                document_id=document_id,
                version_id=version_id,
                filename=extracted.filename[:255],
                page_number=chunk.page_number,
                clause_id=chunk.clause_id,
                char_start=chunk.char_start,
                char_end=chunk.char_end,
                text=chunk.text,
                injection_flagged=chunk.injection_flagged,
                injection_patterns=list(chunk.injection_patterns),
            )
            for chunk in extracted_chunks
        ]

        saved_document = save_document_ingestion(db, document, version, chunks)
        return DocumentUploadItemResult(
            filename=filename,
            document_id=saved_document.document_id,
            status=ProcessingStatus.COMPLETED,
            document_type=classification.predicted_type,
            is_duplicate=False,
        )

    except DocumentIngestionError as exc:
        db.rollback()
        if stored_path is not None:
            stored_path.unlink(missing_ok=True)
        return DocumentUploadItemResult(
            filename=filename,
            status=ProcessingStatus.FAILED,
            error_message=exc.message,
        )

    except ValueError as exc:
        db.rollback()
        if stored_path is not None:
            stored_path.unlink(missing_ok=True)
        return DocumentUploadItemResult(
            filename=filename,
            status=ProcessingStatus.FAILED,
            error_message=str(exc),
        )

    except Exception as exc:
        db.rollback()
        if stored_path is not None:
            stored_path.unlink(missing_ok=True)
        logger.exception("document_ingestion_unexpected_failure", exc_type=type(exc).__name__)
        return DocumentUploadItemResult(
            filename=filename,
            status=ProcessingStatus.FAILED,
            error_message="Document processing failed. Check the file format and server logs.",
        )


def list_documents_paginated(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    document_type: DocumentType | None = None,
    status: ProcessingStatus | None = None,
    search: str | None = None,
    sort_by: Literal["created_at", "filename", "authority_rank", "file_size_bytes"] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
) -> DocumentListResponse:
    """Return a paginated, filtered, and sorted document summary page."""
    doc_type_val = document_type.value if document_type is not None else None
    status_val = status.value if status is not None else None

    rows = list_documents(
        db,
        offset=offset,
        limit=limit,
        document_type=doc_type_val,
        status=status_val,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    total = count_documents(
        db,
        document_type=doc_type_val,
        status=status_val,
        search=search,
    )
    return DocumentListResponse(
        items=[_to_document_summary(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


def get_document_detail(db: Session, document_id: str) -> DocumentDetailResponse:
    """Retrieve complete details, versions, and ordered chunks for a single document."""
    doc = get_document_with_versions(db, document_id)
    if doc is None:
        raise NotFoundError(
            "Document not found.",
            details={"document_id": document_id},
        )
    chunks = get_document_chunks(db, document_id)
    summary = _to_document_summary(doc)
    return DocumentDetailResponse(
        **summary.model_dump(),
        classification_evidence_span=doc.classification_evidence_span,
        metadata=_sanitize_public_metadata(doc.document_metadata),
        versions=[_to_version_schema(v) for v in doc.versions],
        chunks=[_to_chunk_schema(c) for c in chunks],
    )


def list_document_versions(db: Session, document_id: str) -> DocumentVersionListResponse:
    """Retrieve all versions associated with an existing document."""
    doc = get_document_by_id(db, document_id)
    if doc is None:
        raise NotFoundError(
            "Document not found.",
            details={"document_id": document_id},
        )
    versions = get_document_versions(db, document_id)
    return DocumentVersionListResponse(
        document_id=document_id,
        items=[_to_version_schema(v) for v in versions],
        total=len(versions),
    )


def list_document_chunks(
    db: Session,
    document_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
) -> DocumentChunkListResponse:
    """Retrieve paginated, ordered chunks associated with an existing document."""
    doc = get_document_by_id(db, document_id)
    if doc is None:
        raise NotFoundError(
            "Document not found.",
            details={"document_id": document_id},
        )
    chunks = get_document_chunks(db, document_id, offset=offset, limit=limit)
    total = count_document_chunks(db, document_id)
    items = [
        DocumentChunkItem(
            **_to_chunk_schema(chunk).model_dump(),
            chunk_index=offset + idx,
        )
        for idx, chunk in enumerate(chunks)
    ]
    return DocumentChunkListResponse(
        document_id=document_id,
        items=items,
        total=total,
        offset=offset,
        limit=limit,
    )
