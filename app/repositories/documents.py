"""Database operations for document ingestion and retrieval."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database.models.document import (
    Document,
    DocumentChunk,
    DocumentVersion,
)


def get_document_by_sha256(
    db: Session,
    sha256: str,
) -> Document | None:
    """Find an existing document by its SHA-256 checksum."""
    statement = select(Document).where(Document.sha256 == sha256)
    return db.scalar(statement)


def get_document_by_id(
    db: Session,
    document_id: str,
) -> Document | None:
    """Retrieve a document by its primary key."""
    return db.get(Document, document_id)


def get_document_with_versions(
    db: Session,
    document_id: str,
) -> Document | None:
    """Retrieve a document with eagerly loaded versions."""
    statement = (
        select(Document)
        .options(selectinload(Document.versions))
        .where(Document.document_id == document_id)
    )
    return db.scalar(statement)


def create_document(
    db: Session,
    document: Document,
) -> Document:
    """Add a document record without committing the transaction."""
    db.add(document)
    db.flush()
    return document


def create_document_version(
    db: Session,
    version: DocumentVersion,
) -> DocumentVersion:
    """Add a document version without committing the transaction."""
    db.add(version)
    db.flush()
    return version


def create_document_chunks(
    db: Session,
    chunks: list[DocumentChunk],
) -> list[DocumentChunk]:
    """Add extracted chunks without committing the transaction."""
    db.add_all(chunks)
    db.flush()
    return chunks


def save_document_ingestion(
    db: Session,
    document: Document,
    version: DocumentVersion,
    chunks: list[DocumentChunk],
) -> Document:
    """Persist a document, its version, and chunks atomically."""
    try:
        db.add(document)
        db.flush()

        version.document_id = document.document_id
        db.add(version)
        db.flush()

        for chunk in chunks:
            chunk.document_id = document.document_id
            chunk.version_id = version.version_id

        db.add_all(chunks)

        document.chunk_count = len(chunks)

        db.commit()
        db.refresh(document)

        return document

    except Exception:
        db.rollback()
        raise


def _apply_document_filters(
    statement,
    *,
    document_type: str | None = None,
    status: str | None = None,
    search: str | None = None,
):
    if document_type is not None:
        statement = statement.where(Document.document_type == document_type)
    if status is not None:
        statement = statement.where(Document.status == status)
    if search is not None and search.strip():
        pattern = f"%{search.strip()}%"
        statement = statement.where(Document.filename.ilike(pattern))
    return statement


def list_documents(
    db: Session,
    offset: int = 0,
    limit: int = 20,
    *,
    document_type: str | None = None,
    status: str | None = None,
    search: str | None = None,
    sort_by: Literal["created_at", "filename", "authority_rank", "file_size_bytes"] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
) -> list[Document]:
    """Retrieve paginated documents with optional filtering and safe sorting."""
    sort_columns = {
        "created_at": Document.created_at,
        "filename": Document.filename,
        "authority_rank": Document.authority_rank,
        "file_size_bytes": Document.file_size_bytes,
    }
    column = sort_columns[sort_by]
    order_expr = column.asc() if sort_order == "asc" else column.desc()

    statement = select(Document).options(selectinload(Document.versions))
    statement = _apply_document_filters(
        statement,
        document_type=document_type,
        status=status,
        search=search,
    )
    statement = statement.order_by(order_expr, Document.document_id).offset(offset).limit(limit)
    return list(db.scalars(statement).all())


def count_documents(
    db: Session,
    *,
    document_type: str | None = None,
    status: str | None = None,
    search: str | None = None,
) -> int:
    """Return the total number of stored documents matching the given filters."""
    statement = select(func.count()).select_from(Document)
    statement = _apply_document_filters(
        statement,
        document_type=document_type,
        status=status,
        search=search,
    )
    return db.scalar(statement) or 0


def get_document_versions(
    db: Session,
    document_id: str,
) -> list[DocumentVersion]:
    """Retrieve all versions for a document in chronological order."""
    statement = (
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.created_at.asc(), DocumentVersion.version_id.asc())
    )
    return list(db.scalars(statement).all())


def get_document_chunks(
    db: Session,
    document_id: str,
    *,
    offset: int = 0,
    limit: int | None = None,
) -> list[DocumentChunk]:
    """Retrieve a document's chunks in their original text order."""
    statement = (
        select(DocumentChunk)
        .where(DocumentChunk.document_id == document_id)
        .order_by(
            DocumentChunk.page_number,
            DocumentChunk.char_start,
            DocumentChunk.chunk_id,
        )
        .offset(offset)
    )
    if limit is not None:
        statement = statement.limit(limit)
    return list(db.scalars(statement).all())


def count_document_chunks(db: Session, document_id: str) -> int:
    """Return the total number of persisted chunks for a document."""
    statement = (
        select(func.count())
        .select_from(DocumentChunk)
        .where(DocumentChunk.document_id == document_id)
    )
    return db.scalar(statement) or 0
