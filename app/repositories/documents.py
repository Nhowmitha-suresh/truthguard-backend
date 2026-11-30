"""Database operations for document ingestion and retrieval."""

from sqlalchemy import select
from sqlalchemy.orm import Session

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


def list_documents(
    db: Session,
    offset: int = 0,
    limit: int = 20,
) -> list[Document]:
    """Retrieve documents in reverse chronological order."""
    statement = (
        select(Document)
        .order_by(Document.created_at.desc(), Document.document_id)
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def count_documents(db: Session) -> int:
    """Return the total number of stored documents."""
    from sqlalchemy import func

    statement = select(func.count()).select_from(Document)
    return db.scalar(statement) or 0


def get_document_chunks(
    db: Session,
    document_id: str,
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
    )
    return list(db.scalars(statement).all())
