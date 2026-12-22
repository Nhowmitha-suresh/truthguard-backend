"""Unified cross-entity search across documents, evidence, claims, amendments, and verifications."""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document
from app.database.models.evidence import EvidenceRecord
from app.database.models.relationship import AmendmentRecord
from app.database.models.verification import VerificationRecord
from app.schemas.platform import GlobalSearchResponse, SearchHit


def search_platform(
    db: Session,
    *,
    query: str,
    limit: int = 25,
    types: list[str] | None = None,
    allowed_doc_ids: set[str] | None = None,
) -> GlobalSearchResponse:
    """Search across persisted documents, evidence, claims, amendments, and verification runs."""
    cleaned = query.strip()
    if not cleaned or (allowed_doc_ids is not None and len(allowed_doc_ids) == 0):
        return GlobalSearchResponse(query=query, total=0, hits=[])

    pattern = f"%{cleaned}%"
    allowed_types = (
        {item.strip().lower() for item in types if item.strip()}
        if types
        else {"document", "evidence", "claim", "amendment", "verification"}
    )
    hits: list[SearchHit] = []
    per_type_limit = max(3, min(15, limit))
    allowed_sorted = sorted(allowed_doc_ids) if allowed_doc_ids is not None else None

    if "document" in allowed_types:
        stmt = (
            select(Document)
            .where(
                Document.temporary_session_id.is_(None),
                Document.is_archived.is_(False),
                Document.filename.ilike(pattern),
            )
            .order_by(Document.created_at.desc())
            .limit(per_type_limit)
        )
        if allowed_sorted is not None:
            stmt = stmt.where(Document.document_id.in_(allowed_sorted))
        docs = list(db.scalars(stmt).all())
        for doc in docs:
            hits.append(
                SearchHit(
                    item_type="document",
                    item_id=doc.document_id,
                    title=doc.filename,
                    snippet=(
                        f"{doc.document_type} | {doc.chunk_count} chunks | {doc.claim_count} claims"
                    ),
                    document_id=doc.document_id,
                    metadata={
                        "document_type": doc.document_type,
                        "authority_rank": doc.authority_rank,
                        "injection_flagged": doc.injection_flagged,
                    },
                    created_at=doc.created_at,
                )
            )

    if "evidence" in allowed_types:
        ev_stmt = (
            select(EvidenceRecord)
            .where(
                EvidenceRecord.document.has(Document.temporary_session_id.is_(None)),
                EvidenceRecord.evidence_text.ilike(pattern),
            )
            .order_by(EvidenceRecord.created_at.desc())
            .limit(per_type_limit)
        )
        if allowed_sorted is not None:
            ev_stmt = ev_stmt.where(EvidenceRecord.document_id.in_(allowed_sorted))
        evidences = list(db.scalars(ev_stmt).all())
        for ev in evidences:
            hits.append(
                SearchHit(
                    item_type="evidence",
                    item_id=ev.evidence_id,
                    title=f"Evidence ({ev.evidence_category})",
                    snippet=ev.evidence_text[:220],
                    document_id=ev.document_id,
                    metadata={
                        "evidence_category": ev.evidence_category,
                        "page_number": ev.page_number,
                    },
                    created_at=ev.created_at,
                )
            )

    if "claim" in allowed_types:
        cl_stmt = (
            select(ExtractedClaim)
            .where(
                ExtractedClaim.document.has(Document.temporary_session_id.is_(None)),
                or_(
                    ExtractedClaim.claim_text.ilike(pattern),
                    ExtractedClaim.subject.ilike(pattern),
                    ExtractedClaim.predicate.ilike(pattern),
                ),
            )
            .order_by(ExtractedClaim.created_at.desc())
            .limit(per_type_limit)
        )
        if allowed_sorted is not None:
            cl_stmt = cl_stmt.where(ExtractedClaim.document_id.in_(allowed_sorted))
        claims = list(db.scalars(cl_stmt).all())
        for claim in claims:
            hits.append(
                SearchHit(
                    item_type="claim",
                    item_id=claim.claim_id,
                    title=f"{claim.subject} — {claim.predicate}",
                    snippet=claim.claim_text[:220],
                    document_id=claim.document_id,
                    metadata={"claim_type": claim.claim_type},
                    created_at=claim.created_at,
                )
            )

    if "amendment" in allowed_types:
        am_stmt = (
            select(AmendmentRecord)
            .where(
                AmendmentRecord.amendment_document.has(Document.temporary_session_id.is_(None)),
                or_(
                    AmendmentRecord.source_reference.ilike(pattern),
                    AmendmentRecord.target_clause.ilike(pattern),
                    AmendmentRecord.target_document_ref.ilike(pattern),
                    AmendmentRecord.new_value.ilike(pattern),
                ),
            )
            .order_by(AmendmentRecord.created_at.desc())
            .limit(per_type_limit)
        )
        if allowed_sorted is not None:
            am_stmt = am_stmt.where(AmendmentRecord.amendment_document_id.in_(allowed_sorted))
        amendments = list(db.scalars(am_stmt).all())
        for am in amendments:
            hits.append(
                SearchHit(
                    item_type="amendment",
                    item_id=am.amendment_id,
                    title=f"{am.operation} -> Clause {am.target_clause or 'Unresolved'}",
                    snippet=(am.source_reference or am.new_value or "")[:220],
                    document_id=am.target_document_id or am.amendment_document_id,
                    metadata={"operation": am.operation, "flags": am.flags},
                    created_at=am.created_at,
                )
            )

    if "verification" in allowed_types and allowed_sorted is None:
        verifications = list(
            db.scalars(
                select(VerificationRecord)
                .where(
                    or_(
                        VerificationRecord.query.ilike(pattern),
                        VerificationRecord.explanation.ilike(pattern),
                    )
                )
                .order_by(VerificationRecord.created_at.desc())
                .limit(per_type_limit)
            ).all()
        )
        for ver in verifications:
            hits.append(
                SearchHit(
                    item_type="verification",
                    item_id=ver.verification_id,
                    title=ver.query[:120],
                    snippet=f"Decision: {ver.decision} | {ver.explanation[:180]}",
                    metadata={
                        "decision": ver.decision,
                        "review_required": ver.review_required,
                    },
                    created_at=ver.created_at,
                )
            )

    truncated = hits[:limit]
    return GlobalSearchResponse(query=query, total=len(hits), hits=truncated)
