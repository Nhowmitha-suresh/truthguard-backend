"""Non-destructive corpus reconciliation after Alembic upgrade head.

Preserves all existing Document IDs, DocumentVersion IDs, Chunk IDs, Evidence IDs,
Claim IDs, VerificationRecord history, HumanReviewCase decisions, AuditEvent logs,
and uploaded files. Refreshes document classification, header metadata, cross-document
relationships, ChromaDB vector index, and knowledge_graph.json safely.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.models.document import Document, DocumentChunk, DocumentVersion
from app.database.models.relationship import AmendmentRecord
from app.database.session import SessionLocal
from app.schemas.enums import DocumentType
from app.services.cross_document_analysis import analyze_and_persist_document_relationships
from app.services.document_classification import classify_document, get_authority_rank
from app.services.document_extraction import extract_document
from app.services.document_management import _extract_document_header_metadata
from app.services.knowledge_graph import rebuild_and_persist_graph
from app.services.persistence_integrity import inspect_persistence_integrity
from app.services.temporal_reasoning import (
    _extract_amendment_fields,
    extract_amendments_from_document,
    resolve_document_effective_date,
)
from app.services.vector_store import index_document_chunks, prune_orphan_vectors


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _find_upload_path(upload_dir: Path, doc: Document, sha_index: dict[str, Path]) -> Path | None:
    meta = dict(doc.document_metadata or {})
    stored_rel = meta.get("stored_filename")
    if isinstance(stored_rel, str) and stored_rel.strip():
        candidate = (upload_dir / stored_rel).resolve()
        if candidate.exists() and candidate.is_file():
            return candidate
    return sha_index.get(doc.sha256)


def reconcile_live_corpus(db: Session, *, dry_run: bool = False) -> dict[str, object]:
    """Safely re-classify, index into Chroma, compute cross-doc edges, and sync KG."""
    settings = get_settings()
    settings.ensure_directories()
    upload_dir = Path(settings.UPLOAD_DIR).resolve()

    before = inspect_persistence_integrity(db, settings).model_dump(mode="json")

    sha_index: dict[str, Path] = {}
    if upload_dir.exists():
        for entry in sorted(upload_dir.iterdir()):
            if entry.is_file() and entry.name != ".gitkeep":
                sha_index[_sha256_file(entry)] = entry

    docs = list(
        db.scalars(
            select(Document)
            .where(Document.temporary_session_id.is_(None))
            .order_by(Document.created_at.asc())
        ).all()
    )

    updated_docs: list[dict[str, object]] = []
    chroma_indexed_total = 0

    for doc in docs:
        disk_path = _find_upload_path(upload_dir, doc, sha_index)
        old_type = doc.document_type
        old_eff = doc.effective_date.isoformat() if doc.effective_date else None

        if disk_path is not None and doc.filename.lower() != "readme.txt":
            raw_bytes = disk_path.read_bytes()
            extracted = extract_document(doc.filename, raw_bytes)
            classification = classify_document(extracted.full_text)
            header_meta, eff_date = _extract_document_header_metadata(extracted.full_text)

            computed_rank = get_authority_rank(classification.predicted_type)
            if str(header_meta.get("approval_status") or "").upper() in {"DRAFT", "UNAPPROVED"}:
                computed_rank = min(computed_rank, 10)

            old_meta = dict(doc.document_metadata or {})
            merged_meta = {
                **old_meta,
                **extracted.metadata,
                **header_meta,
                "authority_type": classification.predicted_type.value,
                "authority_rank": computed_rank,
            }
            if "stored_filename" not in merged_meta:
                merged_meta["stored_filename"] = disk_path.name

            if not dry_run:
                doc.document_type = classification.predicted_type.value
                doc.classification_confidence = classification.confidence
                doc.classification_method = classification.method.value
                doc.classification_evidence_span = classification.evidence_span
                doc.authority_rank = computed_rank
                if eff_date is not None:
                    doc.effective_date = eff_date
                doc.document_metadata = merged_meta

                ver_label = (
                    f"v{header_meta['header_version']}"
                    if header_meta.get("header_version")
                    else None
                )
                for ver in db.scalars(
                    select(DocumentVersion).where(DocumentVersion.document_id == doc.document_id)
                ).all():
                    if eff_date is not None:
                        ver.effective_date = eff_date
                    if ver_label:
                        ver.version_label = ver_label

            updated_docs.append(
                {
                    "document_id": doc.document_id,
                    "filename": doc.filename,
                    "old_type": old_type,
                    "new_type": classification.predicted_type.value,
                    "old_effective_date": old_eff,
                    "new_effective_date": eff_date.isoformat() if eff_date else old_eff,
                    "new_rank": computed_rank,
                }
            )
        else:
            updated_docs.append(
                {
                    "document_id": doc.document_id,
                    "filename": doc.filename,
                    "old_type": old_type,
                    "new_type": old_type,
                    "old_effective_date": old_eff,
                    "new_effective_date": old_eff,
                    "skipped_reextract": True,
                }
            )

    if dry_run:
        db.rollback()
        return {
            "dry_run": True,
            "before": before,
            "planned_document_updates": updated_docs,
        }

    db.commit()

    # Refresh existing AmendmentRecord resolution targets/dates non-destructively
    # where updated document metadata now resolves target_document_id or effective_date.
    amendment_updates = 0
    for am in db.scalars(select(AmendmentRecord)).all():
        src_doc = db.get(Document, am.amendment_document_id)
        if src_doc is None or not am.evidence_id:
            continue
        ev = src_doc.evidence_records
        matched_ev = next((item for item in ev if item.evidence_id == am.evidence_id), None)
        if matched_ev is None:
            continue
        doc_eff, _ = resolve_document_effective_date(db, src_doc)
        recomputed, flags = _extract_amendment_fields(
            db,
            source_doc=src_doc,
            evidence=matched_ev,
            doc_effective_date=doc_eff,
        )
        changed = False
        if recomputed.target_document_id and am.target_document_id != recomputed.target_document_id:
            am.target_document_id = recomputed.target_document_id
            changed = True
        if recomputed.effective_date and am.effective_date != recomputed.effective_date:
            am.effective_date = recomputed.effective_date
            changed = True
        new_flags = [f.value for f in flags]
        if list(am.flags or []) != new_flags:
            am.flags = new_flags
            changed = True
        if changed:
            amendment_updates += 1

    # Extract missing amendments cleanly on amendment docs if none existed
    for doc in docs:
        if doc.document_type == DocumentType.AMENDMENT.value:
            extract_amendments_from_document(db, doc.document_id, create_relationships=True)

    db.commit()

    # Re-run corpus-wide cross-document analysis to create validated CONTRADICTS,
    # SUPERSEDES, PARTIALLY_SUPERSEDES, DUPLICATE_OF, AGREES_WITH edges.
    new_rels = analyze_and_persist_document_relationships(db)

    # Index all clean chunks across all persisted docs (including legacy SQLite chunks)
    for doc in docs:
        res = index_document_chunks(db, settings, doc.document_id)
        chroma_indexed_total += int(res.get("indexed_count", 0))

    valid_chunk_ids = {str(cid) for cid in db.scalars(select(DocumentChunk.chunk_id)).all()}
    pruned_orphans = prune_orphan_vectors(settings, valid_chunk_ids)

    graph_res = rebuild_and_persist_graph(db, settings.GRAPH_PERSIST_PATH)
    after = inspect_persistence_integrity(db, settings).model_dump(mode="json")

    return {
        "dry_run": False,
        "updated_documents": len(updated_docs),
        "amendments_updated": amendment_updates,
        "new_relationships_persisted": len(new_rels),
        "chroma_chunks_indexed": chroma_indexed_total,
        "chroma_orphans_pruned": pruned_orphans,
        "graph_node_count": graph_res.node_count,
        "graph_edge_count": graph_res.edge_count,
        "before": before,
        "after": after,
        "document_diff": updated_docs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Non-destructive TruthGuard corpus reconciliation")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without committing")
    args = parser.parse_args()

    with SessionLocal() as db:
        report = reconcile_live_corpus(db, dry_run=args.dry_run)
        print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
