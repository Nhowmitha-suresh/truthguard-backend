"""Read-only persistence integrity checks across SQLite, uploads, Chroma, and graph JSON."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from app.config import BACKEND_ROOT, Settings
from app.database.models.document import Document, DocumentChunk
from app.schemas.platform import PersistenceIntegrityResponse
from app.services.knowledge_graph import (
    _compute_graph_source_fingerprint,
    doc_node_id,
    load_graph_json,
)
from app.services.vector_store import get_embedding_health, inspect_vector_store


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_persistence_integrity(db: Session, settings: Settings) -> PersistenceIntegrityResponse:
    """Audit storage alignment non-destructively without modifying files or database rows."""
    warnings: list[str] = []
    db_path = settings.resolved_database_path()
    db_exists = db_path.exists() if db_path is not None else True

    alembic_ver: str | None = None
    try:
        if inspect(db.connection()).has_table("alembic_version"):
            alembic_ver = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:
        alembic_ver = None

    docs = list(db.scalars(select(Document).order_by(Document.created_at.asc())).all())
    chunks = list(db.scalars(select(DocumentChunk)).all())

    upload_dir = Path(settings.UPLOAD_DIR).resolve()
    disk_by_sha: dict[str, str] = {}
    disk_names: set[str] = set()
    if upload_dir.exists():
        for entry in sorted(upload_dir.iterdir()):
            if entry.is_file() and entry.name != ".gitkeep":
                rel_name = entry.name
                disk_names.add(rel_name)
                disk_by_sha[_sha256_file(entry)] = rel_name

    # Also track files under temp_sessions/ cleanly if stored there.
    db_shas = {d.sha256 for d in docs}
    missing_upload_files: list[dict[str, Any]] = []
    for doc in docs:
        meta = dict(doc.document_metadata or {})
        stored_rel = str(meta.get("stored_filename") or "")
        stored_exists = bool(stored_rel and (upload_dir / stored_rel).exists())
        sha_exists = doc.sha256 in disk_by_sha
        if not stored_exists and not sha_exists:
            missing_upload_files.append(
                {
                    "document_id": doc.document_id,
                    "filename": doc.filename,
                    "sha256": doc.sha256,
                    "stored_filename": stored_rel or None,
                    "temporary_session_id": doc.temporary_session_id,
                }
            )

    orphan_upload_files: list[dict[str, Any]] = []
    for sha, rel_name in disk_by_sha.items():
        if sha not in db_shas:
            p = upload_dir / rel_name
            orphan_upload_files.append(
                {
                    "stored_filename": rel_name,
                    "sha256": sha,
                    "size_bytes": p.stat().st_size if p.exists() else 0,
                }
            )

    if missing_upload_files:
        warnings.append(
            f"{len(missing_upload_files)} database document(s) have no matching physical file."
        )
    if orphan_upload_files:
        warnings.append(
            f"{len(orphan_upload_files)} file(s) in UPLOAD_DIR have no matching database record."
        )

    # Knowledge Graph synchronization check
    graph_path = Path(settings.GRAPH_PERSIST_PATH).resolve()
    graph_exists = graph_path.exists()
    graph_in_sync = False
    graph_node_count = 0
    graph_doc_count = 0
    missing_graph_doc_ids: list[str] = []
    if graph_exists:
        try:
            g = load_graph_json(graph_path)
            graph_node_count = g.number_of_nodes()
            graph_doc_nodes = {
                nid for nid, attrs in g.nodes(data=True) if attrs.get("node_type") == "DOCUMENT"
            }
            graph_doc_count = len(graph_doc_nodes)
            expected_fp = _compute_graph_source_fingerprint(db)
            cached_fp = g.graph.get("source_fingerprint")
            graph_in_sync = bool(cached_fp and cached_fp == expected_fp)
            permanent_docs = [d for d in docs if not d.temporary_session_id and not d.is_archived]
            missing_graph_doc_ids = [
                d.document_id
                for d in permanent_docs
                if doc_node_id(d.document_id) not in graph_doc_nodes
            ]
        except Exception as exc:
            warnings.append(f"Graph cache could not be validated: {type(exc).__name__}")
    else:
        warnings.append("Persisted knowledge_graph.json does not exist yet.")

    if graph_exists and not graph_in_sync:
        warnings.append(
            "Persisted knowledge_graph.json source_fingerprint is out of sync with SQLite."
        )

    # Chroma vector store synchronization check (read-only)
    vec_health = get_embedding_health(settings)
    emb_status = vec_health["embedding_status"].value
    emb_error = vec_health["embedding_error"]
    chroma_diag = inspect_vector_store(settings)
    indexed_ids: set[str] = chroma_diag.get("indexed_chunk_ids") or set()
    doc_inj_map = {d.document_id: bool(d.injection_flagged) for d in docs}
    clean_chunks = [
        c
        for c in chunks
        if not c.injection_flagged and not doc_inj_map.get(c.document_id, False) and c.text.strip()
    ]
    missing_embedding_chunk_ids = [
        c.chunk_id for c in clean_chunks if c.chunk_id not in indexed_ids
    ]
    pending_embedding_docs = [
        d.document_id
        for d in docs
        if str((d.document_metadata or {}).get("embedding_status") or "").upper()
        in {"PENDING", "INITIALIZING", "DEGRADED"}
    ]
    if missing_embedding_chunk_ids:
        warnings.append(
            f"{len(missing_embedding_chunk_ids)} clean chunk(s) are not yet indexed in ChromaDB."
        )
    if emb_status != "READY":
        warnings.append(
            f"Vector embedding service state is {emb_status}: {emb_error or 'lexical fallback active.'}"
        )

    # Check if an accidental root DB sits next to backend/ without merging/deleting it.
    root_candidate = (BACKEND_ROOT.parent / "data" / "truthguard.db").resolve()
    accidental_root_db: str | None = None
    if db_path is not None and root_candidate.exists() and root_candidate != db_path:
        accidental_root_db = str(root_candidate)
        warnings.append(f"Separate root SQLite database exists at {root_candidate}; untouched.")

    healthy = (
        db_exists
        and not missing_upload_files
        and not missing_embedding_chunk_ids
        and emb_status in {"READY", "INITIALIZING"}
        and (graph_in_sync or len(docs) == 0)
    )

    return PersistenceIntegrityResponse(
        checked_at=datetime.now(UTC),
        backend_root=str(BACKEND_ROOT),
        database_path=str(db_path) if db_path else None,
        database_exists=db_exists,
        alembic_version=alembic_ver,
        upload_dir=str(upload_dir),
        chroma_dir=str(Path(settings.CHROMA_PERSIST_DIR).resolve()),
        graph_path=str(graph_path),
        ai_lab_dir=str(Path(settings.AI_LAB_DIR).resolve()),
        document_count=len(docs),
        chunk_count=len(chunks),
        missing_upload_files=missing_upload_files,
        orphan_upload_files=orphan_upload_files,
        graph_exists=graph_exists,
        graph_in_sync=graph_in_sync,
        graph_node_count=graph_node_count,
        graph_document_node_count=graph_doc_count,
        missing_graph_document_ids=missing_graph_doc_ids,
        chroma_file_count=int(chroma_diag.get("file_count") or 0),
        chroma_indexed_chunks=int(chroma_diag.get("indexed_count") or 0),
        missing_embedding_chunk_ids=missing_embedding_chunk_ids,
        embedding_status=emb_status,
        embedding_error=emb_error,
        pending_embedding_documents=pending_embedding_docs,
        accidental_root_db_path=accidental_root_db,
        warnings=warnings,
        healthy=healthy,
    )
