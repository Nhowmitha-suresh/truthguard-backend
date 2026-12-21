"""Database operations for document ingestion and retrieval."""

from __future__ import annotations

import re
from pathlib import Path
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
    *,
    temporary_session_id: str | None = None,
) -> Document | None:
    """Find an existing document by SHA-256 checksum strictly within permanent or session scope."""
    statement = select(Document).where(Document.sha256 == sha256)
    if temporary_session_id is not None:
        statement = statement.where(Document.temporary_session_id == temporary_session_id)
    else:
        statement = statement.where(Document.temporary_session_id.is_(None))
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
    include_archived: bool = False,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
):
    if temporary_session_id is not None:
        statement = statement.where(Document.temporary_session_id == temporary_session_id)
    elif not include_temporary:
        statement = statement.where(Document.temporary_session_id.is_(None))
    if not include_archived:
        statement = statement.where(Document.is_archived.is_(False))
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
    include_archived: bool = False,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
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
        include_archived=include_archived,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
    )
    statement = statement.order_by(order_expr, Document.document_id).offset(offset).limit(limit)
    return list(db.scalars(statement).all())


def count_documents(
    db: Session,
    *,
    document_type: str | None = None,
    status: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> int:
    """Return the total number of stored documents matching the given filters."""
    statement = select(func.count()).select_from(Document)
    statement = _apply_document_filters(
        statement,
        document_type=document_type,
        status=status,
        search=search,
        include_archived=include_archived,
        temporary_session_id=temporary_session_id,
        include_temporary=include_temporary,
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


_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _normalize_doc_ref(value: str) -> str:
    return _NON_ALNUM_RE.sub(" ", value.lower()).strip()


def _normalize_stem(filename: str) -> str:
    return _normalize_doc_ref(Path(filename).stem)


def list_documents_all(
    db: Session,
    *,
    temporary_session_id: str | None = None,
    include_temporary: bool = False,
) -> list[Document]:
    """Return stored documents ordered deterministically within scope."""
    statement = select(Document)
    if temporary_session_id is not None:
        statement = statement.where(Document.temporary_session_id == temporary_session_id)
    elif not include_temporary:
        statement = statement.where(Document.temporary_session_id.is_(None))
    statement = statement.order_by(Document.created_at.asc(), Document.document_id.asc())
    return list(db.scalars(statement).all())


def _compact_doc_ref(value: str) -> str:
    return _NON_ALNUM_RE.sub("", value.lower())


def find_documents_by_reference(
    db: Session,
    reference: str,
    *,
    exclude_document_id: str | None = None,
    temporary_session_id: str | None = None,
) -> list[Document]:
    """Resolve target documents via UUID, filename variants, metadata IDs, or header refs."""
    cleaned = reference.strip()
    if not cleaned:
        return []

    docs = [
        doc
        for doc in list_documents_all(db, temporary_session_id=temporary_session_id)
        if exclude_document_id is None or doc.document_id != exclude_document_id
    ]
    if not docs:
        return []

    # 1. Exact UUID match
    exact_id = [doc for doc in docs if doc.document_id == cleaned]
    if exact_id:
        return exact_id

    lower_ref = cleaned.lower()
    exact_filename = [doc for doc in docs if doc.filename.lower() == lower_ref]
    if exact_filename:
        return exact_filename

    norm_ref = _normalize_doc_ref(cleaned)
    norm_ref_stem = _normalize_stem(cleaned) if "." in cleaned else norm_ref
    compact_ref = _compact_doc_ref(norm_ref_stem or cleaned)
    if not norm_ref_stem:
        return []

    # 2. Exact stem or canonical metadata reference ID match (handles filename vs ref punctuation)
    meta_keys = ("title", "policy_name", "document_ref", "reference_id", "doc_id", "short_ref")
    exact_stem: list[Document] = []
    for doc in docs:
        meta = doc.document_metadata or {}
        meta_refs = [str(meta.get(key, "")) for key in meta_keys if meta.get(key)]
        if (
            _normalize_stem(doc.filename) == norm_ref_stem
            or _compact_doc_ref(Path(doc.filename).stem) == compact_ref
            or any(
                _normalize_doc_ref(val) == norm_ref_stem or _compact_doc_ref(val) == compact_ref
                for val in meta_refs
            )
        ):
            exact_stem.append(doc)
    if exact_stem:
        return exact_stem

    # 3. Structured header identifier lookup in DocumentChunk texts ("Document Reference: XXX")
    if len(compact_ref) >= 4:
        header_matches: list[Document] = []
        seen_doc_ids: set[str] = set()
        chunk_rows = list(
            db.scalars(select(DocumentChunk).where(DocumentChunk.text.ilike(f"%{cleaned}%"))).all()
        )
        ref_line_re = re.compile(
            rf"(?:Document\s+Reference|Reference\s+ID|Doc(?:ument)?\s+ID)\s*[:\-]\s*{re.escape(cleaned)}\b",
            re.IGNORECASE,
        )
        amend_title_re = re.compile(rf"^\s*{re.escape(cleaned)}\b", re.IGNORECASE | re.MULTILINE)
        docs_by_id = {d.document_id: d for d in docs}
        for chunk in chunk_rows:
            if chunk.document_id not in docs_by_id or chunk.document_id in seen_doc_ids:
                continue
            if ref_line_re.search(chunk.text) or (
                lower_ref.startswith(("amendment", "addendum"))
                and amend_title_re.search(chunk.text)
            ):
                seen_doc_ids.add(chunk.document_id)
                header_matches.append(docs_by_id[chunk.document_id])
        if header_matches:
            return header_matches

    # 4. Multi-token conservative intersection across filename and indexed metadata
    raw_tokens = [tok for tok in norm_ref_stem.split() if tok]
    ref_tokens: list[str] = []
    for idx_tok, tok in enumerate(raw_tokens):
        if len(tok) > 1 or tok.isdigit():
            ref_tokens.append(tok)
        elif idx_tok > 0 and raw_tokens[idx_tok - 1] in {"amendment", "version", "part", "option"}:
            ref_tokens.append(tok)
    if len(ref_tokens) < 2:
        return []

    token_matches: list[Document] = []
    for doc in docs:
        candidate_text = _normalize_stem(doc.filename)
        meta = doc.document_metadata or {}
        for key in meta_keys:
            if meta.get(key):
                candidate_text = f"{candidate_text} {_normalize_doc_ref(str(meta[key]))}"
        cand_tokens = set(candidate_text.split())
        if all(tok in cand_tokens for tok in ref_tokens):
            token_matches.append(doc)
    return token_matches
