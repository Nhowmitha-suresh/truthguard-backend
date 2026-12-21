"""Cross-document claim comparison, temporal/authority adjudication,
and relationship persistence.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document, DocumentChunk, DocumentVersion
from app.database.models.evidence import EvidenceRecord
from app.database.models.relationship import AmendmentRecord
from app.repositories.documents import list_documents
from app.schemas.enums import (
    AmendmentOperation,
    ClaimType,
    ComparisonType,
    DocumentType,
    GraphEdgeType,
    ProcessingStatus,
    RelationshipBasis,
)
from app.schemas.graph import DocumentRelationshipCreate, DocumentRelationshipResponse
from app.services.authority import resolve_document_type_and_rank, verify_evidence_provenance
from app.services.claim_comparison import (
    ClaimContext,
    _extract_topic,
    _has_conditional_scope,
    _structured_attribute_key,
    compare_claim_contexts,
)
from app.services.relationship_validation import validate_and_create_relationships_batch
from app.services.temporal_reasoning import resolve_document_effective_date

_FOOTER_BOILERPLATE_RE = re.compile(
    r"\b(?:signed\s+copy|duplicate\s+copy|truthguard\s+synthetic\s+test\s+corpus|"
    r"synthetic\s+test\s+data|page\s+\d+)\b",
    re.IGNORECASE,
)


def _load_all_non_archived_docs(
    db: Session, *, temporary_session_id: str | None = None
) -> list[Document]:
    docs: list[Document] = []
    offset = 0
    while True:
        batch = list_documents(
            db,
            offset=offset,
            limit=100,
            include_archived=False,
            temporary_session_id=temporary_session_id,
            sort_by="created_at",
            sort_order="asc",
        )
        docs.extend(batch)
        if len(batch) < 100:
            break
        offset += len(batch)
    return [
        d
        for d in docs
        if d.status != ProcessingStatus.FAILED.value and not bool(d.injection_flagged)
    ]


def _bulk_load_corpus_records(
    db: Session,
    docs: list[Document],
) -> tuple[
    dict[str, list[ExtractedClaim]],
    dict[str, list[EvidenceRecord]],
    dict[str, DocumentVersion],
    dict[str, DocumentChunk],
]:
    """Load claims, evidence, versions, and chunks for all target docs in batched queries."""
    doc_ids = [d.document_id for d in docs]
    raw_claims_by_doc: dict[str, list[ExtractedClaim]] = {did: [] for did in doc_ids}
    evs_by_doc: dict[str, list[EvidenceRecord]] = {did: [] for did in doc_ids}
    ver_cache: dict[str, DocumentVersion] = {}
    chunk_cache: dict[str, DocumentChunk] = {}

    for start in range(0, len(doc_ids), 400):
        id_chunk = doc_ids[start : start + 400]
        claims = db.scalars(
            select(ExtractedClaim)
            .options(selectinload(ExtractedClaim.entities))
            .where(ExtractedClaim.document_id.in_(id_chunk))
            .order_by(ExtractedClaim.created_at.desc(), ExtractedClaim.claim_id.asc())
        ).all()
        for c in claims:
            if not (
                c.claim_type == ClaimType.DEADLINE.value
                and (c.subject or "").strip().lower() == "document"
                and (c.predicate or "").strip().lower()
                in {"effective_date", "execution_date", "publication_date", "expiry_date"}
            ):
                raw_claims_by_doc[c.document_id].append(c)

        evs = db.scalars(
            select(EvidenceRecord)
            .where(EvidenceRecord.document_id.in_(id_chunk))
            .order_by(
                EvidenceRecord.created_at.desc(),
                EvidenceRecord.page_number.asc(),
                EvidenceRecord.start_offset.asc(),
                EvidenceRecord.evidence_id.asc(),
            )
        ).all()
        for ev in evs:
            if len(evs_by_doc[ev.document_id]) < 500:
                evs_by_doc[ev.document_id].append(ev)

        vers = db.scalars(
            select(DocumentVersion).where(DocumentVersion.document_id.in_(id_chunk))
        ).all()
        for v in vers:
            ver_cache[v.version_id] = v

        chunks = db.scalars(
            select(DocumentChunk).where(DocumentChunk.document_id.in_(id_chunk))
        ).all()
        for ch in chunks:
            chunk_cache[ch.chunk_id] = ch

    return raw_claims_by_doc, evs_by_doc, ver_cache, chunk_cache


def _duplicate_candidate_pairs(
    docs: list[Document],
    claims_by_doc: dict[str, list[ExtractedClaim]],
    evs_by_doc: dict[str, list[EvidenceRecord]],
) -> list[tuple[int, int]]:
    """Use O(N) hash buckets to find candidate duplicate document index pairs (i < j)."""
    by_sha: dict[str, list[int]] = defaultdict(list)
    by_sigs: dict[frozenset[tuple[str, str, str]], list[int]] = defaultdict(list)
    by_fp: dict[str, list[int]] = defaultdict(list)
    by_ref_date: dict[tuple[str, date], list[int]] = defaultdict(list)
    by_sig_item: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    sigs_per_doc: list[frozenset[tuple[str, str, str]]] = []
    hint_indices: list[int] = []

    for idx, d in enumerate(docs):
        by_sha[d.sha256].append(idx)
        sigs = frozenset(
            _claim_signature(c)
            for c in claims_by_doc[d.document_id]
            if _extract_topic(c) or c.normalized_value
        )
        sigs_per_doc.append(sigs)
        if len(sigs) >= 2:
            by_sigs[sigs].append(idx)
            for item in sigs:
                by_sig_item[item].append(idx)
        fp = _normalized_doc_fingerprint(evs_by_doc[d.document_id])
        if fp:
            by_fp[fp].append(idx)
        ref = str((d.document_metadata or {}).get("document_ref") or "").strip().lower()
        if ref and d.effective_date is not None:
            by_ref_date[(ref, d.effective_date)].append(idx)
        if _is_signed_duplicate_hint(d):
            hint_indices.append(idx)

    pair_set: set[tuple[int, int]] = set()
    for group in (
        list(by_sha.values())
        + list(by_sigs.values())
        + list(by_fp.values())
        + list(by_ref_date.values())
    ):
        if len(group) < 2:
            continue
        for a_pos in range(len(group)):
            for b_pos in range(a_pos + 1, len(group)):
                i, j = group[a_pos], group[b_pos]
                pair_set.add((min(i, j), max(i, j)))

    for h_idx in hint_indices:
        overlap_counts: dict[int, int] = defaultdict(int)
        for item in sigs_per_doc[h_idx]:
            for other_idx in by_sig_item.get(item, ()):
                if other_idx != h_idx:
                    overlap_counts[other_idx] += 1
        for other_idx, cnt in overlap_counts.items():
            if cnt >= 2:
                pair_set.add((min(h_idx, other_idx), max(h_idx, other_idx)))

    return sorted(pair_set)


def _doc_eff_date(db: Session, doc: Document) -> date | None:
    if doc.effective_date is not None:
        return doc.effective_date
    eff, _ = resolve_document_effective_date(db, doc)
    return eff


def _doc_sort_key(doc: Document, eff_map: dict[str, date | None]) -> tuple[date, Any, str]:
    meta = doc.document_metadata or {}
    pub_raw = meta.get("publication_date") or meta.get("issued_date") or meta.get("approval_date")
    fallback_dt = date.max
    if isinstance(pub_raw, str):
        try:
            fallback_dt = date.fromisoformat(pub_raw)
        except ValueError:
            pass
    eff = eff_map.get(doc.document_id) or fallback_dt
    return (eff, doc.created_at, doc.document_id)


def _claim_signature(claim: ExtractedClaim) -> tuple[str, str, str]:
    topic = _extract_topic(claim) or claim.subject.strip().lower()
    val = str(claim.normalized_value or claim.object_value or "").strip().lower()
    unit = str(claim.normalized_unit or "").strip().lower()
    return (topic, val, unit)


def _normalized_doc_fingerprint(evidences: list[EvidenceRecord]) -> str:
    tokens: list[str] = []
    for ev in evidences:
        txt = _FOOTER_BOILERPLATE_RE.sub(" ", ev.evidence_text or "")
        cleaned = " ".join(txt.lower().split())
        if len(cleaned) >= 12:
            tokens.append(cleaned)
    return (
        hashlib.sha256("|".join(sorted(set(tokens))).encode("utf-8")).hexdigest() if tokens else ""
    )


def _is_draft_doc(doc: Document) -> bool:
    meta = doc.document_metadata or {}
    status = str(meta.get("approval_status") or "").upper()
    return status in {"DRAFT", "UNAPPROVED"} or bool(meta.get("is_draft"))


def _is_email_doc(doc: Document) -> bool:
    return (
        doc.document_type == DocumentType.EMPLOYEE_RECORD.value
        or "EMAIL THREAD" in str((doc.document_metadata or {}).get("title") or "").upper()
    )


def _is_faq_or_guidance_doc(doc: Document) -> bool:
    meta = doc.document_metadata or {}
    title = str(meta.get("title") or "").upper()
    span_upper = str(doc.classification_evidence_span).upper()
    return doc.document_type == DocumentType.SUPPORTING_EVIDENCE.value and (
        "FAQ" in title or "GUIDANCE" in title or "EXPLANATORY" in span_upper
    )


def _is_contract_doc(doc: Document) -> bool:
    return doc.document_type == DocumentType.CONTRACT.value


def _is_audit_doc(doc: Document) -> bool:
    return doc.document_type == DocumentType.COMPLIANCE_REPORT.value


def _is_signed_duplicate_hint(doc: Document) -> bool:
    meta = doc.document_metadata or {}
    title = str(meta.get("title") or "").lower()
    return (
        "signed copy" in title or "duplicate" in doc.filename.lower() or bool(doc.is_duplicate_of)
    )


def _are_duplicate_documents(
    doc_a: Document,
    doc_b: Document,
    claims_a: list[ExtractedClaim],
    claims_b: list[ExtractedClaim],
    evs_a: list[EvidenceRecord],
    evs_b: list[EvidenceRecord],
) -> bool:
    """Detect SHA-256 duplicates or substantively identical copied policy/amendment versions."""
    if doc_a.sha256 == doc_b.sha256:
        return True
    sigs_a = {_claim_signature(c) for c in claims_a if _extract_topic(c) or c.normalized_value}
    sigs_b = {_claim_signature(c) for c in claims_b if _extract_topic(c) or c.normalized_value}
    if len(sigs_a) >= 2 and sigs_a == sigs_b:
        # Exclude audit reports and unapproved drafts from duplicate collapse.
        if not (
            _is_audit_doc(doc_a)
            or _is_audit_doc(doc_b)
            or _is_draft_doc(doc_a)
            or _is_draft_doc(doc_b)
        ):
            return True
    # Also detect controlled copies / distributed duplicates sharing canonical document_ref or
    # explicit duplicate hints plus >= 2 matching normalized claims and zero topic contradictions.
    if not (
        _is_audit_doc(doc_a) or _is_audit_doc(doc_b) or _is_draft_doc(doc_a) or _is_draft_doc(doc_b)
    ):
        ref_a = str((doc_a.document_metadata or {}).get("document_ref") or "").strip().lower()
        ref_b = str((doc_b.document_metadata or {}).get("document_ref") or "").strip().lower()
        same_ref_and_date = (
            bool(ref_a)
            and ref_a == ref_b
            and doc_a.effective_date is not None
            and doc_a.effective_date == doc_b.effective_date
        )
        dup_hint = _is_signed_duplicate_hint(doc_a) or _is_signed_duplicate_hint(doc_b)
        if same_ref_and_date or dup_hint:
            by_topic_a = {t: v for t, v, _ in sigs_a}
            by_topic_b = {t: v for t, v, _ in sigs_b}
            shared_topics = set(by_topic_a) & set(by_topic_b)
            if (
                len(sigs_a & sigs_b) >= 2
                and shared_topics
                and all(by_topic_a[t] == by_topic_b[t] for t in shared_topics)
            ):
                return True
    fp_a = _normalized_doc_fingerprint(evs_a)
    fp_b = _normalized_doc_fingerprint(evs_b)
    if fp_a and fp_b and fp_a == fp_b and not (_is_audit_doc(doc_a) or _is_audit_doc(doc_b)):
        return True
    return False


def _choose_representative_evidence(
    doc: Document,
    evidences: list[EvidenceRecord],
    claims: list[ExtractedClaim],
) -> EvidenceRecord | None:
    if claims:
        for claim in claims:
            for ev in evidences:
                if ev.evidence_id == claim.evidence_id:
                    return ev
    return evidences[0] if evidences else None


def _persist_rel_safe(
    pending_specs: list[DocumentRelationshipCreate],
    *,
    source_doc: Document | None = None,
    target_doc: Document | None = None,
    source_claim: ExtractedClaim | None = None,
    target_claim: ExtractedClaim | None = None,
    source_clause_id: str | None = None,
    target_clause_id: str | None = None,
    evidence: EvidenceRecord,
    rel_type: GraphEdgeType,
    basis: RelationshipBasis,
    confidence: float,
    metadata: dict[str, Any],
) -> None:
    """Stage a typed DocumentRelationshipCreate spec for batched validation and persistence."""
    spec = DocumentRelationshipCreate(
        source_document_id=UUID(source_doc.document_id) if source_doc is not None else None,
        source_claim_id=UUID(source_claim.claim_id) if source_claim is not None else None,
        source_clause_id=source_clause_id if source_doc is not None else None,
        target_document_id=UUID(target_doc.document_id) if target_doc is not None else None,
        target_claim_id=UUID(target_claim.claim_id) if target_claim is not None else None,
        target_clause_id=target_clause_id if target_doc is not None else None,
        evidence_id=UUID(evidence.evidence_id),
        evidence_reference=(evidence.evidence_text or f"evidence:{evidence.evidence_id}")[:300],
        relationship_type=rel_type,
        relationship_basis=basis,
        confidence=round(min(1.0, max(0.0, confidence)), 4),
        metadata=metadata,
    )
    pending_specs.append(spec)


def _doc_ref_date(doc: Document, eff_map: dict[str, date | None]) -> date | None:
    meta = doc.document_metadata or {}
    for key in ("publication_date", "issued_date", "approval_date"):
        raw = meta.get(key)
        if isinstance(raw, str):
            try:
                return date.fromisoformat(raw)
            except ValueError:
                pass
    return eff_map.get(doc.document_id)


def _owner_at_date(
    topic: str,
    ref_date: date | None,
    auth_chain: list[Document],
    claims_by_doc: dict[str, list[ExtractedClaim]],
    eff_map: dict[str, date | None],
) -> tuple[Document, ExtractedClaim] | None:
    if ref_date is None:
        return None
    chosen: tuple[Document, ExtractedClaim] | None = None
    for doc in auth_chain:
        d_eff = eff_map.get(doc.document_id)
        if d_eff is not None and d_eff > ref_date:
            continue
        for cl in claims_by_doc.get(doc.document_id, []):
            if _extract_topic(cl) == topic:
                chosen = (doc, cl)
    return chosen


def _has_explicit_supersession_evidence(
    db: Session,
    amending_doc: Document,
    prev_doc: Document,
    doc_blob: str,
) -> bool:
    """Return True strictly when persisted/textual supersession evidence targets prev_doc."""
    explicit_ams = db.scalars(
        select(AmendmentRecord).where(
            AmendmentRecord.amendment_document_id == amending_doc.document_id,
            AmendmentRecord.target_document_id == prev_doc.document_id,
            AmendmentRecord.operation.in_(
                [
                    AmendmentOperation.SUPERSEDE.value,
                    AmendmentOperation.REPLACE.value,
                    AmendmentOperation.MODIFY.value,
                ]
            ),
        )
    ).all()
    if explicit_ams:
        return True
    prev_ref = str((prev_doc.document_metadata or {}).get("document_ref") or "").strip()
    targets = [t for t in (prev_ref, prev_doc.filename) if t]
    for tgt in targets:
        if re.search(
            rf"\b(?:supersedes?|replaces?|amends?|overrides?)\s+(?:[^.\n]{{0,40}})?{re.escape(tgt)}",
            doc_blob,
            re.IGNORECASE,
        ):
            return True
    return False


def analyze_and_persist_document_relationships(
    db: Session,
    *,
    document_id: str | None = None,
    as_of_date: date | None = None,
    temporary_session_id: str | None = None,
) -> list[DocumentRelationshipResponse]:
    """Analyze corpus documents, detect relationships, and persist validated edges."""
    docs = _load_all_non_archived_docs(db, temporary_session_id=temporary_session_id)
    if len(docs) < 2:
        return []

    eff_map: dict[str, date | None] = {d.document_id: _doc_eff_date(db, d) for d in docs}
    docs.sort(key=lambda d: _doc_sort_key(d, eff_map))

    raw_claims_by_doc, raw_evs_by_doc, ver_cache, chunk_cache = _bulk_load_corpus_records(db, docs)
    docs_by_id: dict[str, Document] = {d.document_id: d for d in docs}
    claims_by_doc: dict[str, list[ExtractedClaim]] = {}
    evs_by_doc: dict[str, list[EvidenceRecord]] = {}
    ctx_by_claim: dict[str, ClaimContext] = {}
    claim_cache: dict[str, ExtractedClaim] = {}
    ev_cache: dict[str, EvidenceRecord] = {}
    blob_by_doc: dict[str, str] = {}

    for doc in docs:
        d_claims = raw_claims_by_doc.get(doc.document_id, [])
        d_evs = raw_evs_by_doc.get(doc.document_id, [])
        clean_evs: list[EvidenceRecord] = []
        for ev in d_evs:
            chunk = chunk_cache.get(ev.chunk_id) if ev.chunk_id else None
            if chunk is not None and bool(chunk.injection_flagged):
                continue
            ev_ok, _ = verify_evidence_provenance(
                None, document_id=doc.document_id, evidence=ev, document=doc
            )
            if ev_ok:
                clean_evs.append(ev)
                ev_cache[ev.evidence_id] = ev
        clean_claims: list[ExtractedClaim] = []
        for cl in d_claims:
            if cl.evidence_id in ev_cache:
                clean_claims.append(cl)
                claim_cache[cl.claim_id] = cl
                ver = ver_cache.get(cl.document_version_id)
                ctx_by_claim[cl.claim_id] = ClaimContext(
                    claim=cl,
                    evidence=ev_cache[cl.evidence_id],
                    document=doc,
                    version=ver,
                )
        claims_by_doc[doc.document_id] = clean_claims
        evs_by_doc[doc.document_id] = clean_evs
        blob_by_doc[doc.document_id] = "\n".join(e.evidence_text for e in clean_evs)

    pending_specs: list[DocumentRelationshipCreate] = []

    # 1. Identify duplicate copies first so duplicates never count as independent corroboration.
    duplicate_of: dict[str, str] = {}
    for idx, jdx in _duplicate_candidate_pairs(docs, claims_by_doc, evs_by_doc):
        d_orig = docs[idx]
        d_copy = docs[jdx]
        if d_copy.document_id in duplicate_of:
            continue
        if _are_duplicate_documents(
            d_orig,
            d_copy,
            claims_by_doc[d_orig.document_id],
            claims_by_doc[d_copy.document_id],
            evs_by_doc[d_orig.document_id],
            evs_by_doc[d_copy.document_id],
        ):
            # Prefer canonical non-signed-copy first
            if _is_signed_duplicate_hint(d_orig) and not _is_signed_duplicate_hint(d_copy):
                d_orig, d_copy = d_copy, d_orig
            duplicate_of[d_copy.document_id] = d_orig.document_id
            rep_ev = _choose_representative_evidence(
                d_copy, evs_by_doc[d_copy.document_id], claims_by_doc[d_copy.document_id]
            )
            if rep_ev is not None and (
                document_id is None or document_id in {d_orig.document_id, d_copy.document_id}
            ):
                eff_str = (
                    eff_map[d_copy.document_id].isoformat() if eff_map[d_copy.document_id] else None
                )
                _persist_rel_safe(
                    pending_specs,
                    source_doc=d_copy,
                    target_doc=d_orig,
                    evidence=rep_ev,
                    rel_type=GraphEdgeType.DUPLICATE_OF,
                    basis=RelationshipBasis.VALIDATED_EVIDENCE,
                    confidence=0.96,
                    metadata={
                        "source_document_id": d_copy.document_id,
                        "target_document_id": d_orig.document_id,
                        "effective_date": eff_str,
                        "reasoning_explanation": (
                            f"{d_copy.filename} reproduces identical substantive "
                            f"clauses/content of {d_orig.filename} and does not provide "
                            "independent corroboration."
                        ),
                    },
                )

    # 2. Build authoritative policy & approved-amendment chain chronologically, tracking
    #    clause/topic supersessions without treating drafts/emails/FAQs as policy amendments.
    auth_chain: list[Document] = []
    for doc in docs:
        if doc.document_id in duplicate_of or _is_draft_doc(doc):
            continue
        d_type, rank = resolve_document_type_and_rank(doc)
        allowed_chain_types = {
            DocumentType.ORIGINAL_POLICY,
            DocumentType.AMENDMENT,
            DocumentType.REGULATORY,
        }
        if d_type in allowed_chain_types and rank >= 50:
            auth_chain.append(doc)

    auth_chain.sort(
        key=lambda d: (
            eff_map.get(d.document_id) or date.max,
            -resolve_document_type_and_rank(d)[1],
            d.document_id,
        )
    )

    # Track per-topic authoritative owners along chronological chain without using
    # insertion order or filenames to break ties on the same effective_date.
    mention_owner: dict[str, tuple[Document, ExtractedClaim]] = {}
    modifier_owner: dict[str, tuple[Document, ExtractedClaim]] = {}
    superseded_claim_ids: set[str] = set()
    same_date_conflicting_topics: set[tuple[str, str]] = set()

    for doc in auth_chain:
        doc_claims = claims_by_doc[doc.document_id]
        eff_dt = eff_map.get(doc.document_id)
        eff_str = eff_dt.isoformat() if eff_dt else None
        is_amend = doc.document_type == DocumentType.AMENDMENT.value
        _, doc_rank = resolve_document_type_and_rank(doc)

        if is_amend and auth_chain:
            # Find target policy/amendment claims overridden by this amendment
            changed_by_prev_doc: dict[str, list[tuple[ExtractedClaim, ExtractedClaim, str]]] = {}
            for curr_c in doc_claims:
                topic = _extract_topic(curr_c) or _structured_attribute_key(curr_c)
                if not topic:
                    continue
                prev_pair = mention_owner.get(topic)
                if prev_pair is not None and prev_pair[0].document_id != doc.document_id:
                    prev_doc, prev_c = prev_pair
                    prev_eff = eff_map.get(prev_doc.document_id)
                    _, prev_rank = resolve_document_type_and_rank(prev_doc)
                    cmp_res = compare_claim_contexts(
                        ctx_by_claim[prev_c.claim_id], ctx_by_claim[curr_c.claim_id]
                    )
                    if cmp_res.comparison_type in {
                        ComparisonType.DIRECT_CONTRADICTION,
                        ComparisonType.PARTIAL_CONTRADICTION,
                    }:
                        explicit_sup = _has_explicit_supersession_evidence(
                            db, doc, prev_doc, blob_by_doc.get(doc.document_id, "")
                        )
                        same_date_equal_tie = (
                            eff_dt is not None
                            and prev_eff is not None
                            and eff_dt == prev_eff
                            and doc_rank == prev_rank
                            and not explicit_sup
                        )
                        strictly_later_or_higher = (
                            explicit_sup
                            or (
                                doc_rank > prev_rank
                                and (eff_dt is None or prev_eff is None or eff_dt >= prev_eff)
                            )
                            or (eff_dt is not None and prev_eff is not None and eff_dt > prev_eff)
                        )
                        if same_date_equal_tie or not strictly_later_or_higher:
                            same_date_conflicting_topics.add(
                                (min(doc.document_id, prev_doc.document_id), topic)
                            )
                            continue
                        changed_by_prev_doc.setdefault(prev_doc.document_id, []).append(
                            (prev_c, curr_c, topic)
                        )
                        superseded_claim_ids.add(prev_c.claim_id)

            # Persist supersession relationships between prior owner docs and this amendment
            docs_by_id = {d.document_id: d for d in auth_chain}
            for prev_doc_id, pairs in changed_by_prev_doc.items():
                prev_doc = docs_by_id[prev_doc_id]
                prev_topics = {
                    _extract_topic(c) for c in claims_by_doc[prev_doc_id] if _extract_topic(c)
                }
                changed_topic_names = sorted({t for _, _, t in pairs})
                unchanged_topics = prev_topics - set(changed_topic_names)
                partial_hint = bool(unchanged_topics) or bool(
                    re.search(
                        r"\b(?:only\s+the\s+clauses|remain\s+in\s+force|remain\s+unchanged|partial)\b",
                        blob_by_doc[doc.document_id],
                        re.IGNORECASE,
                    )
                )
                doc_rel_type = (
                    GraphEdgeType.PARTIALLY_SUPERSEDES
                    if partial_hint and len(prev_topics) > len(changed_topic_names)
                    else GraphEdgeType.SUPERSEDES
                )
                if document_id is None or document_id in {doc.document_id, prev_doc_id}:
                    rep_ev = ev_cache.get(pairs[0][1].evidence_id)
                    if rep_ev is not None:
                        _persist_rel_safe(
                            pending_specs,
                            source_doc=doc,
                            target_doc=prev_doc,
                            source_clause_id=str(
                                (pairs[0][1].claim_metadata or {}).get("clause_id") or ""
                            )
                            or None,
                            target_clause_id=str(
                                (pairs[0][0].claim_metadata or {}).get("clause_id") or ""
                            )
                            or None,
                            evidence=rep_ev,
                            rel_type=doc_rel_type,
                            basis=RelationshipBasis.VALIDATED_EVIDENCE,
                            confidence=0.92,
                            metadata={
                                "source_document_id": doc.document_id,
                                "target_document_id": prev_doc.document_id,
                                "superseded_topics": changed_topic_names,
                                "effective_date": eff_str,
                                "reasoning_explanation": (
                                    f"Approved {doc.filename} ({doc_rel_type.value}) overrides "
                                    f"{', '.join(changed_topic_names)} from {prev_doc.filename}"
                                    + (f" effective {eff_str}." if eff_str else ".")
                                ),
                            },
                        )
                    for prev_c, curr_c, topic_name in pairs:
                        c_ev = ev_cache.get(curr_c.evidence_id)
                        if c_ev is not None:
                            _persist_rel_safe(
                                pending_specs,
                                source_claim=curr_c,
                                target_claim=prev_c,
                                evidence=c_ev,
                                rel_type=doc_rel_type,
                                basis=RelationshipBasis.VALIDATED_EVIDENCE,
                                confidence=0.92,
                                metadata={
                                    "source_document_id": doc.document_id,
                                    "target_document_id": prev_doc.document_id,
                                    "topic": topic_name,
                                    "effective_date": eff_str,
                                    "reasoning_explanation": (
                                        f"Clause update for '{topic_name}' in {doc.filename} "
                                        f"replaces prior term from {prev_doc.filename}."
                                    ),
                                },
                            )

        # Advance active claim owners: mention_owner always moves to latest confirming/revising
        # doc; modifier_owner stays with the doc that introduced/changed the rule when unchanged.
        for c in doc_claims:
            t = _extract_topic(c) or _structured_attribute_key(c)
            if t:
                prev_owner = mention_owner.get(t)
                if prev_owner is not None:
                    prev_doc_o, _ = prev_owner
                    pair_key = (min(doc.document_id, prev_doc_o.document_id), t)
                    if pair_key in same_date_conflicting_topics:
                        continue
                prev_mod = modifier_owner.get(t)
                prev_val = (
                    str(prev_mod[1].normalized_value or prev_mod[1].object_value or "")
                    .strip()
                    .lower()
                    if prev_mod
                    else None
                )
                curr_val = str(c.normalized_value or c.object_value or "").strip().lower()
                if prev_mod is None or prev_val != curr_val:
                    modifier_owner[t] = (doc, c)
                mention_owner[t] = (doc, c)

    # Latest authoritative claim per topic for evaluating non-amendment documents
    active_by_topic: dict[str, tuple[Document, ExtractedClaim]] = dict(mention_owner)

    # 3. Compare non-duplicate corpus pairs across topic-indexed & structured claims.
    topic_entries: dict[str, list[tuple[int, Document, ExtractedClaim]]] = defaultdict(list)
    for idx, doc in enumerate(docs):
        if doc.document_id in duplicate_of:
            continue
        for cl in claims_by_doc[doc.document_id]:
            topic = _extract_topic(cl) or _structured_attribute_key(cl)
            if topic:
                topic_entries[topic].append((idx, doc, cl))

    candidate_claim_pairs: list[
        tuple[int, int, str, Document, Document, ExtractedClaim, ExtractedClaim]
    ] = []
    for topic_a, entries in topic_entries.items():
        if len(entries) < 2:
            continue
        for a_pos in range(len(entries)):
            idx_a, doc_a, ca = entries[a_pos]
            for b_pos in range(a_pos + 1, len(entries)):
                idx_b, doc_b, cb = entries[b_pos]
                if idx_a == idx_b:
                    continue
                if document_id is not None and document_id not in {
                    doc_a.document_id,
                    doc_b.document_id,
                }:
                    continue
                candidate_claim_pairs.append((idx_a, idx_b, topic_a, doc_a, doc_b, ca, cb))

    candidate_claim_pairs.sort(key=lambda item: (item[0], item[1]))
    for _idx_a, _idx_b, topic_a, doc_a, doc_b, ca, cb in candidate_claim_pairs:
        ctx_a = ctx_by_claim[ca.claim_id]
        ctx_b = ctx_by_claim[cb.claim_id]
        cmp_res = compare_claim_contexts(ctx_a, ctx_b, as_of_date=as_of_date)

        # Skip pairs already recorded as direct clean supersession
        owner_pair = active_by_topic.get(topic_a, (None, None))
        is_superseded_pair = (ca.claim_id in superseded_claim_ids and owner_pair[0] == doc_b) or (
            cb.claim_id in superseded_claim_ids and owner_pair[0] == doc_a
        )
        if is_superseded_pair:
            continue

        # Ignore superseded policy claims when evaluating non-amendment docs,
        # except when matching FAQ/Draft/Email/Audit/Contract vs relevant owner.
        owner_doc, _owner_claim = owner_pair

        # Determine authoritative vs secondary direction (source -> target)
        src_doc, src_claim, tgt_doc, tgt_claim = doc_b, cb, doc_a, ca
        eff_a = eff_map.get(doc_a.document_id)
        eff_b = eff_map.get(doc_b.document_id)
        eff_str = (eff_b or eff_a).isoformat() if (eff_b or eff_a) else None

        rel_type: GraphEdgeType | None = None
        explanation = cmp_res.rationale
        confidence = 0.85

        # Case 3a: Customer Contract conditional/project-scoped exception
        if _is_contract_doc(doc_a) or _is_contract_doc(doc_b):
            if _is_contract_doc(doc_a):
                src_doc, src_claim, tgt_doc, tgt_claim = doc_a, ca, doc_b, cb
            contract_target = modifier_owner.get(topic_a, (owner_doc, None))[0] or owner_doc
            if contract_target is not None and tgt_doc.document_id != contract_target.document_id:
                continue
            if _has_conditional_scope(ctx_by_claim[src_claim.claim_id]) or bool(
                (src_claim.claim_metadata or {}).get("contract_project_scope")
            ):
                has_conflict = cmp_res.comparison_type in {
                    ComparisonType.DIRECT_CONTRADICTION,
                    ComparisonType.PARTIAL_CONTRADICTION,
                } or (
                    cmp_res.comparison_type == ComparisonType.CONTEXTUAL_DIFFERENCE
                    and "Contractual carve-out" in cmp_res.rationale
                    and (
                        (src_claim.normalized_value or src_claim.object_value)
                        != (tgt_claim.normalized_value or tgt_claim.object_value)
                        or (src_claim.polarity or "") != (tgt_claim.polarity or "")
                    )
                )
                rel_type = (
                    GraphEdgeType.CONDITIONAL_EXCEPTION
                    if has_conflict
                    else GraphEdgeType.RELATED_SCOPE
                )
                explanation = (
                    f"Contract {src_doc.filename} applies a project-scoped term "
                    f"({rel_type.value}) and does not alter "
                    f"internal policy {tgt_doc.filename}."
                )
                confidence = 0.88

        # Case 3b: Unapproved Draft conflict
        elif _is_draft_doc(doc_a) or _is_draft_doc(doc_b):
            if _is_draft_doc(doc_a):
                src_doc, src_claim, tgt_doc, tgt_claim = doc_a, ca, doc_b, cb
            draft_target = modifier_owner.get(topic_a, (owner_doc, None))[0] or owner_doc
            if draft_target is not None and tgt_doc.document_id != draft_target.document_id:
                continue
            if cmp_res.comparison_type in {
                ComparisonType.DIRECT_CONTRADICTION,
                ComparisonType.PARTIAL_CONTRADICTION,
            }:
                rel_type = GraphEdgeType.CONTRADICTS
                explanation = (
                    f"Unapproved draft {src_doc.filename} proposes conflicting value "
                    f"for '{topic_a}', which cannot override approved "
                    f"{tgt_doc.filename}."
                )
                confidence = 0.90

        # Case 3c: Informal Manager Email attempting to override approval rule
        elif _is_email_doc(doc_a) or _is_email_doc(doc_b):
            if _is_email_doc(doc_a):
                src_doc, src_claim, tgt_doc, tgt_claim = doc_a, ca, doc_b, cb
            mod_owner_doc, _mod_c = modifier_owner.get(topic_a, (None, None))
            target_owner = mod_owner_doc or owner_doc
            if target_owner is not None and tgt_doc.document_id != target_owner.document_id:
                continue
            if cmp_res.comparison_type in {
                ComparisonType.DIRECT_CONTRADICTION,
                ComparisonType.PARTIAL_CONTRADICTION,
            }:
                rel_type = GraphEdgeType.CONTRADICTS
                explanation = (
                    f"Informal manager email {src_doc.filename} asserts unsupported "
                    f"approval conflicting with {tgt_doc.filename}."
                )
                confidence = 0.90

        # Case 3d: Explanatory FAQ containing stale pre-amendment guidance
        elif _is_faq_or_guidance_doc(doc_a) or _is_faq_or_guidance_doc(doc_b):
            if _is_faq_or_guidance_doc(doc_a):
                src_doc, src_claim, tgt_doc, tgt_claim = doc_a, ca, doc_b, cb
            # Compare FAQ against the authoritative policy/amendment that modified it
            faq_target = modifier_owner.get(topic_a, (owner_doc, None))[0] or owner_doc
            if faq_target is not None and tgt_doc.document_id != faq_target.document_id:
                continue
            if cmp_res.comparison_type in {
                ComparisonType.DIRECT_CONTRADICTION,
                ComparisonType.PARTIAL_CONTRADICTION,
            }:
                rel_type = GraphEdgeType.STALE_INFORMATION
                explanation = (
                    f"Explanatory FAQ {src_doc.filename} reflects outdated "
                    f"pre-amendment guidance on '{topic_a}' that conflicts with "
                    f"effective {tgt_doc.filename}."
                )
                confidence = 0.91

        # Case 3e: Audit / Compliance Report corroboration or variance detection
        elif _is_audit_doc(doc_a) or _is_audit_doc(doc_b):
            if _is_audit_doc(doc_a):
                src_doc, src_claim, tgt_doc, tgt_claim = doc_a, ca, doc_b, cb
            audit_date = _doc_ref_date(src_doc, eff_map)
            audit_owner_pair = _owner_at_date(
                topic_a, audit_date, auth_chain, claims_by_doc, eff_map
            )
            audit_target = (
                audit_owner_pair[0]
                if audit_owner_pair is not None
                else modifier_owner.get(topic_a, (owner_doc, None))[0] or owner_doc
            )
            if audit_target is not None and tgt_doc.document_id != audit_target.document_id:
                continue
            if cmp_res.comparison_type in {
                ComparisonType.EXACT_AGREEMENT,
                ComparisonType.SEMANTIC_AGREEMENT,
            }:
                rel_type = GraphEdgeType.AGREES_WITH
                explanation = (
                    f"Audit report {src_doc.filename} independently confirms the "
                    f"active policy value for '{topic_a}' in {tgt_doc.filename}."
                )
                confidence = 0.92
            elif cmp_res.comparison_type in {
                ComparisonType.DIRECT_CONTRADICTION,
                ComparisonType.PARTIAL_CONTRADICTION,
            }:
                rel_type = GraphEdgeType.CONTRADICTS
                explanation = (
                    f"Audit finding in {src_doc.filename} conflicts with "
                    f"{tgt_doc.filename} on '{topic_a}'."
                )

        # Case 3f: Standard agreement, contradiction, temporal conflict, or insufficient
        else:
            if ca.claim_id in superseded_claim_ids or cb.claim_id in superseded_claim_ids:
                continue
            if cmp_res.comparison_type in {
                ComparisonType.EXACT_AGREEMENT,
                ComparisonType.SEMANTIC_AGREEMENT,
            }:
                rel_type = GraphEdgeType.AGREES_WITH
                confidence = 0.88
            elif cmp_res.comparison_type in {
                ComparisonType.DIRECT_CONTRADICTION,
                ComparisonType.PARTIAL_CONTRADICTION,
            }:
                if eff_a is not None and eff_b is not None and eff_a != eff_b:
                    rel_type = GraphEdgeType.TEMPORALLY_CONFLICTS
                    explanation = (
                        f"Claims for '{topic_a}' carry different values across "
                        f"distinct effective dates ({eff_a} vs {eff_b}) without "
                        "explicit supersession."
                    )
                else:
                    rel_type = GraphEdgeType.CONTRADICTS
            elif cmp_res.comparison_type == ComparisonType.MISSING_INFORMATION:
                rel_type = GraphEdgeType.INSUFFICIENT_EVIDENCE
                confidence = 0.60

        if rel_type is None:
            continue

        rep_ev = ev_cache.get(src_claim.evidence_id)
        if rep_ev is None:
            continue

        meta_payload: dict[str, Any] = {
            "source_document_id": src_doc.document_id,
            "target_document_id": tgt_doc.document_id,
            "source_filename": src_doc.filename,
            "target_filename": tgt_doc.filename,
            "topic": topic_a,
            "comparison_type": cmp_res.comparison_type.value,
            "effective_date": eff_str,
            "reasoning_explanation": explanation,
            "draft_not_authoritative": _is_draft_doc(src_doc) or _is_draft_doc(tgt_doc),
        }

        _persist_rel_safe(
            pending_specs,
            source_claim=src_claim,
            target_claim=tgt_claim,
            evidence=rep_ev,
            rel_type=rel_type,
            basis=RelationshipBasis.VALIDATED_EVIDENCE,
            confidence=confidence,
            metadata=meta_payload,
        )

        # Also record a matching temporal conflict edge when stale guidance
        # contradicts effective post-change policy date
        if (
            rel_type == GraphEdgeType.STALE_INFORMATION
            and eff_map.get(tgt_doc.document_id) is not None
        ):
            _persist_rel_safe(
                pending_specs,
                source_claim=src_claim,
                target_claim=tgt_claim,
                evidence=rep_ev,
                rel_type=GraphEdgeType.TEMPORALLY_CONFLICTS,
                basis=RelationshipBasis.VALIDATED_EVIDENCE,
                confidence=0.89,
                metadata={
                    **meta_payload,
                    "effective_date": eff_map[tgt_doc.document_id].isoformat(),
                    "reasoning_explanation": (
                        f"{src_doc.filename} contains pre-amendment values conflicting "
                        f"after {tgt_doc.filename} became effective on "
                        f"{eff_map[tgt_doc.document_id].isoformat()}."
                    ),
                },
            )

    return validate_and_create_relationships_batch(
        db,
        pending_specs,
        doc_cache=docs_by_id,
        claim_cache=claim_cache,
        version_cache=ver_cache,
        evidence_cache=ev_cache,
    )
