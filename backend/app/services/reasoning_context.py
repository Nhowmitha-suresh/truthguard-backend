"""Evidence-aware context construction and hybrid deterministic/semantic retrieval."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

import networkx as nx
from rank_bm25 import BM25Okapi
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models import Document, DocumentChunk, EvidenceRecord, ExtractedClaim
from app.exceptions import NotFoundError
from app.llm.prompts import estimate_token_count
from app.repositories.claims import get_claim_by_id
from app.repositories.documents import get_document_by_id, get_document_chunks
from app.repositories.evidence import get_evidence_by_id
from app.repositories.verification import get_verification_by_id, to_verification_record_response
from app.schemas.amendments import (
    AuthorityComparisonResult,
    TemporalResolutionRequest,
    TemporalValidityAssessment,
)
from app.schemas.claims import CrossDocumentClaimComparison
from app.schemas.enums import (
    DOCUMENT_AUTHORITY_RANK,
    AbstentionReasonCode,
    ComparisonType,
    GraphEdgeType,
    QualityLevel,
    VerificationDecision,
)
from app.schemas.reasoning import (
    EvidenceDirectness,
    EvidenceStance,
    ReasoningAmendmentContextItem,
    ReasoningClaimContextItem,
    ReasoningContextBundle,
    ReasoningEvidenceContextItem,
    ReasoningGraphContextItem,
    ReasoningType,
)
from app.schemas.verification import (
    EvidenceQualityDimension,
    EvidenceQualityReport,
    RetrievalScoreBreakdown,
    VerificationEvaluateRequest,
    VerificationRecordResponse,
)
from app.services.abstention_gate import run_verification_evaluation
from app.services.authority import (
    compare_document_authority,
    order_abstention_reasons,
    resolve_claim_authority,
    resolve_document_type_and_rank,
    verify_evidence_provenance,
)
from app.services.claim_comparison import compare_claims_by_ids
from app.services.knowledge_graph import (
    claim_node_id,
    doc_node_id,
    evidence_node_id,
    get_document_subgraph,
    load_or_build_graph,
)
from app.services.policy_resolution import is_boilerplate_or_header
from app.services.temporal_reasoning import (
    _claim_clause_id,
    _claim_matches_query,
    _load_all_document_claims,
    _load_all_document_evidence,
    evaluate_claim_temporal_validity,
    get_document_amendment_lineage,
    resolve_document_effective_date,
    resolve_temporal_policy,
)
from app.services.vector_store import semantic_search_chunks_detailed

_TOKEN_RE = re.compile(r"[a-z0-9]+")


@dataclass
class BuiltReasoningInputs:
    """Bundled deterministic context, verification results, and lookup tables."""

    context: ReasoningContextBundle
    verification_record: VerificationRecordResponse
    evidence_quality: EvidenceQualityReport
    comparisons: list[CrossDocumentClaimComparison]
    authority_results: list[AuthorityComparisonResult]
    evidence_lookup: dict[UUID, EvidenceRecord]
    chunk_lookup: dict[str, DocumentChunk]
    claim_lookup: dict[UUID, ExtractedClaim]
    document_lookup: dict[UUID, Document]


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _jaccard_overlap(query_tokens: set[str], doc_tokens: set[str]) -> float:
    if not query_tokens or not doc_tokens:
        return 0.0
    union = query_tokens | doc_tokens
    if not union:
        return 0.0
    # Combine recall on query tokens + Jaccard so concise clauses score well.
    recall = len(query_tokens & doc_tokens) / len(query_tokens)
    jaccard = len(query_tokens & doc_tokens) / len(union)
    return min(1.0, 0.7 * recall + 0.3 * jaccard)


def _compute_bm25_scores(query_tokens: list[str], doc_token_lists: list[list[str]]) -> list[float]:
    if not doc_token_lists or not query_tokens:
        return [0.0 for _ in doc_token_lists]
    non_empty = [tokens if tokens else ["__empty__"] for tokens in doc_token_lists]
    if len(non_empty) == 1:
        doc_set = set(non_empty[0])
        q_set = set(query_tokens)
        return [min(1.0, len(q_set & doc_set) / max(1, len(q_set)))]

    bm25 = BM25Okapi(non_empty)
    raw_scores = [max(0.0, float(score)) for score in bm25.get_scores(query_tokens)]
    max_score = max(raw_scores) if raw_scores else 0.0
    if max_score <= 0.0:
        return [
            min(1.0, len(set(query_tokens) & set(tokens)) / max(1, len(set(query_tokens))))
            for tokens in non_empty
        ]
    return [min(1.0, s / max_score) for s in raw_scores]


def _compute_graph_proximity(
    graph: nx.MultiDiGraph,
    ev_id: str,
    target_claim_ids: set[str],
    target_doc_ids: set[str],
) -> float:
    ev_node = evidence_node_id(ev_id)
    if ev_node not in graph:
        return 0.2
    anchor_nodes = {claim_node_id(cid) for cid in target_claim_ids} | {
        doc_node_id(did) for did in target_doc_ids
    }
    for anchor in anchor_nodes:
        if anchor not in graph:
            continue
        if graph.has_edge(ev_node, anchor) or graph.has_edge(anchor, ev_node):
            return 1.0
    neighbors = set(graph.successors(ev_node)) | set(graph.predecessors(ev_node))
    if neighbors & anchor_nodes:
        return 0.85
    for neigh in neighbors:
        second_hop = set(graph.successors(neigh)) | set(graph.predecessors(neigh))
        if second_hop & anchor_nodes:
            return 0.6
    return 0.25


def _build_evidence_quality_report(
    *,
    evidence_items: list[ReasoningEvidenceContextItem],
    comparisons: list[CrossDocumentClaimComparison],
    authority_results: list[AuthorityComparisonResult],
    deterministic_reason_codes: list[AbstentionReasonCode],
    truncated_count: int,
) -> EvidenceQualityReport:
    valid_items = [
        item for item in evidence_items if item.provenance_valid and not item.injection_flagged
    ]
    reason_set = set(deterministic_reason_codes)

    if not valid_items:
        auth_level = QualityLevel.LOW
        rel_level = QualityLevel.LOW
        qual_level = QualityLevel.LOW
    else:
        max_rank = max(item.authority_rank for item in valid_items)
        if AbstentionReasonCode.AUTHORITY_UNKNOWN in reason_set or max_rank < 30:
            auth_level = QualityLevel.LOW
        elif AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT in reason_set or max_rank < 50:
            auth_level = QualityLevel.MEDIUM
        else:
            auth_level = QualityLevel.HIGH

        avg_signal = sum(
            item.ranking_signals.combined_ranking_signal for item in valid_items
        ) / len(valid_items)
        rel_level = (
            QualityLevel.HIGH
            if avg_signal >= 0.65
            else QualityLevel.MEDIUM
            if avg_signal >= 0.35
            else QualityLevel.LOW
        )

        conf_vals = [
            item.extraction_confidence
            for item in valid_items
            if item.extraction_confidence is not None
        ]
        avg_conf = sum(conf_vals) / len(conf_vals) if conf_vals else 0.75
        if AbstentionReasonCode.LOW_EXTRACTION_QUALITY in reason_set or avg_conf < 0.6:
            qual_level = QualityLevel.LOW
        elif avg_conf < 0.8 or truncated_count > 0:
            qual_level = QualityLevel.MEDIUM
        else:
            qual_level = QualityLevel.HIGH

    if AbstentionReasonCode.INJECTION_SUSPECTED in reason_set or len(valid_items) < len(
        evidence_items
    ):
        reliability_level = QualityLevel.LOW
    elif not valid_items:
        reliability_level = QualityLevel.LOW
    elif len(valid_items) >= 2:
        reliability_level = QualityLevel.HIGH
    else:
        reliability_level = QualityLevel.MEDIUM

    if (
        AbstentionReasonCode.DATE_UNRESOLVED in reason_set
        or AbstentionReasonCode.LINEAGE_UNKNOWN in reason_set
    ):
        temp_level = QualityLevel.LOW
    elif AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS in reason_set:
        temp_level = QualityLevel.MEDIUM
    elif valid_items:
        temp_level = QualityLevel.HIGH
    else:
        temp_level = QualityLevel.LOW

    has_contra = any(
        c.comparison_type
        in {ComparisonType.DIRECT_CONTRADICTION, ComparisonType.PARTIAL_CONTRADICTION}
        for c in comparisons
    )
    has_agree = any(
        c.comparison_type in {ComparisonType.EXACT_AGREEMENT, ComparisonType.SEMANTIC_AGREEMENT}
        for c in comparisons
    )
    if has_contra:
        agree_level = QualityLevel.LOW
    elif has_agree and not comparisons == []:
        agree_level = QualityLevel.HIGH
    else:
        agree_level = QualityLevel.MEDIUM if valid_items else QualityLevel.LOW

    if (
        AbstentionReasonCode.INVALID_CITATION in reason_set
        or AbstentionReasonCode.NO_EVIDENCE in reason_set
    ):
        cit_level = QualityLevel.LOW
    elif valid_items:
        cit_level = QualityLevel.HIGH
    else:
        cit_level = QualityLevel.LOW

    return EvidenceQualityReport(
        source_authority=EvidenceQualityDimension(
            dimension="source_authority",
            level=auth_level,
            explanation="Assessed from persisted document types and authority policy checks.",
        ),
        source_reliability=EvidenceQualityDimension(
            dimension="source_reliability",
            level=reliability_level,
            explanation="Assessed from provenance integrity and prompt-injection screening.",
        ),
        relevance=EvidenceQualityDimension(
            dimension="relevance",
            level=rel_level,
            explanation="Assessed from deterministic scope filtering and BM25/graph ranking.",
        ),
        temporal_validity=EvidenceQualityDimension(
            dimension="temporal_validity",
            level=temp_level,
            explanation="Assessed from explicit effective dates, expiry windows, and amendments.",
        ),
        independent_agreement=EvidenceQualityDimension(
            dimension="independent_agreement",
            level=agree_level,
            explanation="Assessed from pairwise cross-document claim comparisons.",
        ),
        extraction_quality=EvidenceQualityDimension(
            dimension="extraction_quality",
            level=qual_level,
            explanation="Assessed from extraction confidence scores and context coverage.",
        ),
        citation_validity=EvidenceQualityDimension(
            dimension="citation_validity",
            level=cit_level,
            explanation="Assessed from persisted document/version/chunk/evidence bindings.",
        ),
    )


def build_reasoning_context(
    db: Session,
    settings: Settings,
    *,
    query: str,
    document_ids: list[UUID] | None = None,
    claim_ids: list[UUID] | None = None,
    verification_id: UUID | None = None,
    as_of_date: date | None = None,
    entity: str | None = None,
    attribute: str | None = None,
    clause_id: str | None = None,
    token_budget: int | None = None,
) -> BuiltReasoningInputs:
    """Build an evidence-aware, token-bounded Phase 5 reasoning context from SQLite & Phase 4."""
    resolved_budget = token_budget or settings.REASONING_CONTEXT_TOKEN_BUDGET

    # 1. Load existing verification record if explicitly supplied, validating existence (404).
    existing_ver_resp: VerificationRecordResponse | None = None
    doc_uuids: list[UUID] = list(dict.fromkeys(document_ids or []))
    claim_uuids: list[UUID] = list(dict.fromkeys(claim_ids or []))

    if verification_id is not None:
        ver_orm = get_verification_by_id(db, str(verification_id))
        if ver_orm is None:
            raise NotFoundError(
                "Verification record not found.",
                details={"verification_id": str(verification_id)},
            )
        existing_ver_resp = to_verification_record_response(ver_orm)
        if not doc_uuids:
            doc_uuids = list(
                dict.fromkeys(link.document_id for link in existing_ver_resp.document_links)
            )
        if not claim_uuids:
            claim_uuids = list(
                dict.fromkeys(link.claim_id for link in existing_ver_resp.claim_links)
            )
        if as_of_date is None:
            as_of_date = existing_ver_resp.as_of_date

    # 2. Validate explicit document and claim UUIDs exist.
    document_lookup: dict[UUID, Document] = {}
    for did in doc_uuids:
        doc = get_document_by_id(db, str(did))
        if doc is None:
            raise NotFoundError("Document not found.", details={"document_id": str(did)})
        document_lookup[did] = doc

    claim_lookup: dict[UUID, ExtractedClaim] = {}
    for cid in claim_uuids:
        claim = get_claim_by_id(db, str(cid))
        if claim is None:
            raise NotFoundError("Claim not found.", details={"claim_id": str(cid)})
        claim_lookup[cid] = claim
        c_doc_uuid = UUID(claim.document_id)
        if c_doc_uuid not in document_lookup:
            doc = get_document_by_id(db, claim.document_id)
            if doc is not None:
                document_lookup[c_doc_uuid] = doc
                doc_uuids.append(c_doc_uuid)

    # Ensure claims from explicit documents are gathered (filtered first by clause/entity/attr).
    if not claim_lookup and document_lookup:
        for doc in document_lookup.values():
            for claim in _load_all_document_claims(db, doc.document_id):
                if entity and attribute:
                    if not _claim_matches_query(
                        claim, entity=entity, attribute=attribute, clause_id=clause_id
                    ):
                        continue
                elif clause_id and _claim_clause_id(claim) != clause_id:
                    continue
                claim_lookup[UUID(claim.claim_id)] = claim

    # Determine reasoning type cleanly.
    if len(document_lookup) > 1 or len({c.document_id for c in claim_lookup.values()}) > 1:
        reasoning_type = ReasoningType.MULTI_DOCUMENT_REASONING
    elif claim_ids and len(claim_ids) >= 1 and len(document_lookup) <= 1:
        reasoning_type = ReasoningType.CLAIM_REASONING
    else:
        reasoning_type = ReasoningType.DOCUMENT_REASONING

    # 3. Execute or reuse Phase 4 deterministic verification without bypassing its rules.
    if existing_ver_resp is not None:
        verification_record = existing_ver_resp
    else:
        active_eval_doc_ids = [
            uid
            for uid, doc in document_lookup.items()
            if not (
                bool((doc.document_metadata or {}).get("is_draft"))
                and int(doc.authority_rank or 0) <= 10
            )
        ]
        if not active_eval_doc_ids:
            active_eval_doc_ids = list(document_lookup.keys())
        eval_req = VerificationEvaluateRequest(
            query=query,
            document_ids=active_eval_doc_ids,
            claim_ids=list(claim_lookup.keys()) if claim_ids else [],
            as_of_date=as_of_date,
            entity=entity,
            attribute=attribute,
            clause_id=clause_id,
        )
        verification_record = run_verification_evaluation(
            db,
            eval_req,
            execution_mode=settings.execution_mode,
        )

    # 4. Run Phase 4 deterministic comparison, temporal, authority, and amendment lineage helpers.
    all_claim_ids_str = [str(cid) for cid in claim_lookup]
    if AbstentionReasonCode.UNCOVERED_MATERIAL_CLAIM in verification_record.reason_codes:
        scoped_cmp_claim_ids: list[str] = []
    elif verification_record.claim_links:
        scoped_cmp_claim_ids = list(
            dict.fromkeys(str(link.claim_id) for link in verification_record.claim_links)
        )
    else:
        scoped_cmp_claim_ids = all_claim_ids_str
    comparisons: list[CrossDocumentClaimComparison] = (
        compare_claims_by_ids(db, scoped_cmp_claim_ids, as_of_date=as_of_date)
        if len(scoped_cmp_claim_ids) >= 2
        else []
    )

    contradicting_ev_ids: set[str] = set()
    supporting_cmp_ev_ids: set[str] = set()
    comparison_summaries: list[dict[str, Any]] = []
    for cmp_item in comparisons:
        comparison_summaries.append(
            {
                "claim_a_id": cmp_item.claim_a_id,
                "claim_b_id": cmp_item.claim_b_id,
                "comparison_type": cmp_item.comparison_type.value,
                "rationale": cmp_item.rationale,
                "provenance_valid": cmp_item.eligibility.provenance_valid,
                "injection_free": cmp_item.eligibility.injection_free,
                "validity_overlapping": cmp_item.eligibility.validity_overlapping,
            }
        )
        if cmp_item.comparison_type in {
            ComparisonType.DIRECT_CONTRADICTION,
            ComparisonType.PARTIAL_CONTRADICTION,
        }:
            if cmp_item.evidence_a_id:
                contradicting_ev_ids.add(cmp_item.evidence_a_id)
            if cmp_item.evidence_b_id:
                contradicting_ev_ids.add(cmp_item.evidence_b_id)
        elif cmp_item.comparison_type in {
            ComparisonType.EXACT_AGREEMENT,
            ComparisonType.SEMANTIC_AGREEMENT,
        }:
            if cmp_item.evidence_a_id:
                supporting_cmp_ev_ids.add(cmp_item.evidence_a_id)
            if cmp_item.evidence_b_id:
                supporting_cmp_ev_ids.add(cmp_item.evidence_b_id)

    # Authority summaries across involved documents
    authority_results: list[AuthorityComparisonResult] = []
    ordered_claims = list(claim_lookup.values())
    covered_pairs: set[tuple[str, str]] = set()
    needs_context_authority = verification_record.decision != VerificationDecision.VERIFIED or bool(
        verification_record.reason_codes
    )
    if len(document_lookup) >= 2 and needs_context_authority:
        for idx in range(len(ordered_claims)):
            for jdx in range(idx + 1, len(ordered_claims)):
                if ordered_claims[idx].document_id != ordered_claims[jdx].document_id:
                    authority_results.append(
                        resolve_claim_authority(
                            db, ordered_claims[idx], ordered_claims[jdx], as_of_date=as_of_date
                        )
                    )
                    pair = tuple(
                        sorted((ordered_claims[idx].document_id, ordered_claims[jdx].document_id))
                    )
                    covered_pairs.add((pair[0], pair[1]))
        doc_objs = list(document_lookup.values())
        for idx in range(len(doc_objs)):
            for jdx in range(idx + 1, len(doc_objs)):
                pair = tuple(sorted((doc_objs[idx].document_id, doc_objs[jdx].document_id)))
                if (pair[0], pair[1]) not in covered_pairs:
                    eff_a, _ = resolve_document_effective_date(db, doc_objs[idx])
                    eff_b, _ = resolve_document_effective_date(db, doc_objs[jdx])
                    temp_a = as_of_date is not None and eff_a is not None and as_of_date >= eff_a
                    temp_b = as_of_date is not None and eff_b is not None and as_of_date >= eff_b
                    authority_results.append(
                        compare_document_authority(
                            doc_objs[idx],
                            doc_objs[jdx],
                            left_temporal_applicable=temp_a,
                            right_temporal_applicable=temp_b,
                        )
                    )
    authority_summaries = [
        {
            "left_document_id": auth.left_document_id,
            "right_document_id": auth.right_document_id,
            "outcome": auth.outcome.value,
            "winning_document_id": auth.winning_document_id,
            "is_resolved": auth.is_resolved,
            "rationale": auth.rationale,
        }
        for auth in authority_results
    ]

    # Temporal + amendment lineage context
    amendment_context: list[ReasoningAmendmentContextItem] = []
    amendment_ev_ids: set[str] = set()
    seen_am_keys: set[tuple[str | None, str | None]] = set()
    temporal_summaries: list[dict[str, Any]] = []
    claim_temporal_map: dict[str, TemporalValidityAssessment] = {}

    if as_of_date is not None:
        if entity and attribute:
            t_res = resolve_temporal_policy(
                db,
                TemporalResolutionRequest(
                    entity=entity,
                    attribute=attribute,
                    as_of_date=as_of_date,
                    target_document_id=(
                        str(next(iter(document_lookup.keys())))
                        if len(document_lookup) == 1
                        else None
                    ),
                ),
                clause_id=clause_id,
            )
            temporal_summaries.append(
                {
                    "entity": t_res.entity,
                    "attribute": t_res.attribute,
                    "resolved": t_res.resolved,
                    "effective_value": t_res.effective_value,
                    "unit": t_res.unit,
                    "rationale": t_res.rationale,
                }
            )
        for claim in ordered_claims:
            t_val = evaluate_claim_temporal_validity(db, claim.claim_id, as_of_date)
            claim_temporal_map[claim.claim_id] = t_val
            temporal_summaries.append(
                {
                    "claim_id": t_val.claim_id,
                    "is_active": t_val.is_active,
                    "is_superseded": t_val.is_superseded,
                    "rationale": t_val.rationale,
                }
            )
    else:
        temporal_summaries.append(
            {
                "resolved": False,
                "rationale": "No evaluation as_of_date provided; temporal validity unresolved.",
            }
        )

    # Also gather amendment lineage for every evaluated document (including source doc refs)
    for doc in list(document_lookup.values()):
        lineage_resp = get_document_amendment_lineage(
            db,
            doc.document_id,
            as_of_date=as_of_date,
            clause_id=clause_id,
        )
        for step in lineage_resp.lineage_steps:
            key = (step.amendment_id, step.relationship_id)
            if key in seen_am_keys:
                continue
            seen_am_keys.add(key)
            amendment_context.append(
                ReasoningAmendmentContextItem(
                    amendment_id=UUID(step.amendment_id) if step.amendment_id else None,
                    relationship_id=UUID(step.relationship_id) if step.relationship_id else None,
                    source_document_id=UUID(step.source_document_id),
                    target_document_id=(
                        UUID(step.target_document_id) if step.target_document_id else None
                    ),
                    target_clause=step.target_clause,
                    relationship_type=step.relationship_type,
                    operation=step.operation.value if step.operation else None,
                    scope=step.scope,
                    effective_date=step.effective_date,
                    expiry_date=step.expiry_date,
                    is_authoritative=step.is_authoritative,
                    flags=step.flags,
                    summary=step.rationale or step.evidence_reference,
                )
            )
            src_doc_uuid = UUID(step.source_document_id)
            if src_doc_uuid not in document_lookup:
                src_doc = get_document_by_id(db, step.source_document_id)
                if src_doc is not None:
                    document_lookup[src_doc_uuid] = src_doc

    # 5. Build graph context from SQLite-synchronized NetworkX graph
    graph = load_or_build_graph(db, settings.GRAPH_PERSIST_PATH)
    graph_relationships: list[ReasoningGraphContextItem] = []
    seen_graph_edges: set[tuple[str, str, str, str]] = set()
    for doc in document_lookup.values():
        subgraph = get_document_subgraph(db, graph, doc.document_id)
        for edge in subgraph.edges:
            if edge.relationship_type in {
                GraphEdgeType.AMENDS,
                GraphEdgeType.SUPERSEDES,
                GraphEdgeType.CONTRADICTS,
                GraphEdgeType.SUPPORTS,
                GraphEdgeType.REFERENCES,
            }:
                edge_key = (
                    edge.source_id,
                    edge.target_id,
                    edge.relationship_type.value,
                    edge.evidence_reference,
                )
                if edge_key in seen_graph_edges:
                    continue
                seen_graph_edges.add(edge_key)
                graph_relationships.append(
                    ReasoningGraphContextItem(
                        source_id=edge.source_id,
                        target_id=edge.target_id,
                        relationship_type=edge.relationship_type,
                        evidence_reference=edge.evidence_reference,
                        confidence=edge.confidence,
                    )
                )

    # 6. Collect candidate evidence records deterministically, rank, and enforce token budget.
    evidence_lookup: dict[UUID, EvidenceRecord] = {}
    chunk_lookup: dict[str, DocumentChunk] = {}
    version_snapshot: dict[str, set[str]] = {}
    doc_eff_dates: dict[str, date | None] = {}

    for doc in document_lookup.values():
        version_snapshot.setdefault(doc.document_id, set()).update(
            ver.version_id for ver in (doc.versions or [])
        )
        if doc.document_id not in doc_eff_dates:
            eff_d, _ = resolve_document_effective_date(db, doc)
            doc_eff_dates[doc.document_id] = eff_d
        for chunk in get_document_chunks(db, doc.document_id):
            chunk_lookup[chunk.chunk_id] = chunk
        for ev in _load_all_document_evidence(db, doc.document_id):
            # Deterministic pre-filter when clause_id is requested: keep matching clause,
            # linked claim evidence, amendment evidence, and comparison evidence.
            ev_chunk = chunk_lookup.get(ev.chunk_id)
            ev_clause = ev_chunk.clause_id if ev_chunk is not None else None
            is_direct_claim_ev = any(c.evidence_id == ev.evidence_id for c in ordered_claims)
            is_amendment_ev = ev.evidence_category == "AMENDMENT"
            if (
                clause_id is not None
                and ev_clause is not None
                and ev_clause != clause_id
                and not is_direct_claim_ev
                and not is_amendment_ev
                and ev.evidence_id not in contradicting_ev_ids
            ):
                continue
            evidence_lookup[UUID(ev.evidence_id)] = ev
            if is_amendment_ev:
                amendment_ev_ids.add(ev.evidence_id)

    for claim in ordered_claims:
        if claim.evidence_id and UUID(claim.evidence_id) not in evidence_lookup:
            ev = get_evidence_by_id(db, claim.evidence_id)
            if ev is not None:
                evidence_lookup[UUID(ev.evidence_id)] = ev

    for link in verification_record.evidence_links:
        if link.evidence_id not in evidence_lookup:
            ev = get_evidence_by_id(db, str(link.evidence_id))
            if ev is None:
                continue
            ev_chunk = chunk_lookup.get(ev.chunk_id) or db.get(DocumentChunk, ev.chunk_id)
            ev_clause = ev_chunk.clause_id if ev_chunk is not None else None
            if (
                clause_id is not None
                and ev_clause is not None
                and ev_clause != clause_id
                and not link.injection_flagged
                and link.provenance_valid
                and ev.evidence_id not in contradicting_ev_ids
            ):
                continue
            evidence_lookup[link.evidence_id] = ev

    # Hybrid scoring via BM25 + concept overlap + graph proximity + authority + temporal signal
    candidate_evidences = sorted(evidence_lookup.values(), key=lambda item: item.evidence_id)
    query_tokens = _tokenize(
        " ".join(
            [
                query,
                entity or "",
                attribute or "",
                clause_id or "",
                *(c.claim_text for c in ordered_claims[:3]),
            ]
        )
    )
    query_token_set = set(query_tokens)
    ev_token_lists = [_tokenize(ev.evidence_text) for ev in candidate_evidences]
    bm25_scores = _compute_bm25_scores(query_tokens, ev_token_lists)
    candidate_doc_ids = list({ev.document_id for ev in candidate_evidences})
    candidate_ver_ids = list({ev.version_id for ev in candidate_evidences if ev.version_id})
    chroma_res = semantic_search_chunks_detailed(
        settings,
        query=query,
        document_ids=candidate_doc_ids,
        version_ids=candidate_ver_ids or None,
        as_of_date=as_of_date,
        exclude_drafts=True,
        exclude_superseded=True,
        allow_unfiltered_explicit_docs=bool(document_ids),
        n_results=max(50, len(candidate_evidences) * 2),
    )
    chroma_chunk_scores: dict[str, float] = dict(chroma_res.get("scores") or {})
    semantic_available = bool(chroma_res.get("semantic_available", False))
    weights = settings.retrieval_weights
    direct_claim_ev_ids = {c.evidence_id for c in ordered_claims if c.evidence_id}
    target_claim_id_set = {c.claim_id for c in ordered_claims}
    target_doc_id_set = {str(did) for did in document_lookup}

    scored_candidates: list[tuple[tuple[bool, float, str], ReasoningEvidenceContextItem]] = []
    injection_detected = verification_record.injection_flagged
    extra_context_reasons: list[AbstentionReasonCode] = list(verification_record.reason_codes)

    for idx, ev in enumerate(candidate_evidences):
        doc = document_lookup.get(UUID(ev.document_id)) or get_document_by_id(db, ev.document_id)
        if doc is None:
            continue
        document_lookup[UUID(doc.document_id)] = doc
        doc_type, auth_rank = resolve_document_type_and_rank(doc)
        prov_ok, prov_reasons = verify_evidence_provenance(
            db,
            document_id=ev.document_id,
            evidence_id=ev.evidence_id,
            evidence=ev,
            version_id=ev.version_id,
            document=doc,
        )
        ev_inj = AbstentionReasonCode.INJECTION_SUSPECTED in prov_reasons
        if ev_inj:
            injection_detected = True
        extra_context_reasons.extend(prov_reasons)

        ev_chunk = chunk_lookup.get(ev.chunk_id) or db.get(DocumentChunk, ev.chunk_id)
        if ev_chunk is not None:
            chunk_lookup[ev_chunk.chunk_id] = ev_chunk
        ev_clause = ev_chunk.clause_id if ev_chunk is not None else None

        kw_score = bm25_scores[idx]
        lexical_sem = _jaccard_overlap(query_token_set, set(ev_token_lists[idx]))
        chroma_sem = chroma_chunk_scores.get(ev.chunk_id)
        if semantic_available and chroma_sem is not None:
            sem_score = chroma_sem
            effective_kw = kw_score
            score_note = "Hybrid Graph RAG ranking signal (semantic vector + BM25); not a truth probability."
        else:
            # Never mislabel lexical overlap as semantic retrieval when embeddings are unavailable
            sem_score = 0.0
            effective_kw = max(kw_score, lexical_sem)
            score_note = (
                "Semantic retrieval unavailable (lexical_fallback_only); semantic_score=0.0."
            )
        g_prox = _compute_graph_proximity(
            graph, ev.evidence_id, target_claim_id_set, target_doc_id_set
        )
        auth_score = min(1.0, max(0.0, auth_rank / float(max(DOCUMENT_AUTHORITY_RANK.values()))))
        eff_dt = doc_eff_dates.get(doc.document_id)
        if as_of_date is not None and eff_dt is not None:
            temp_score = 1.0 if as_of_date >= eff_dt else 0.35
        elif eff_dt is not None:
            temp_score = 0.65
        else:
            temp_score = 0.2

        is_metadata_or_header = (
            not ev_inj
            and (
                (ev.evidence_category == "EFFECTIVE_DATE" and len(ev.evidence_text.strip()) < 80)
                or is_boilerplate_or_header(ev.evidence_text)
            )
        )
        combined = min(
            1.0,
            max(
                0.0,
                weights.semantic * sem_score
                + weights.keyword * effective_kw
                + weights.graph * g_prox
                + weights.authority * auth_score
                + weights.temporal * temp_score,
            ),
        )
        if is_metadata_or_header:
            combined = round(combined * 0.25, 4)
        signals = RetrievalScoreBreakdown(
            semantic_score=round(sem_score, 4),
            keyword_score=round(effective_kw, 4),
            graph_proximity=round(g_prox, 4),
            authority_score=round(auth_score, 4),
            temporal_validity=round(temp_score, 4),
            combined_ranking_signal=round(combined, 4),
            note=score_note,
        )

        if ev_inj or not prov_ok:
            stance_hint = EvidenceStance.INJECTED_REJECTED
        elif ev.evidence_id in contradicting_ev_ids:
            stance_hint = EvidenceStance.CONTRADICTING
        elif ev.evidence_id in amendment_ev_ids or ev.evidence_category == "AMENDMENT":
            stance_hint = EvidenceStance.AMENDMENT
        elif ev.evidence_id in direct_claim_ev_ids or ev.evidence_id in supporting_cmp_ev_ids:
            stance_hint = EvidenceStance.SUPPORTING
        elif combined >= 0.4:
            stance_hint = EvidenceStance.SUPPORTING
        else:
            stance_hint = EvidenceStance.CONTEXTUAL

        directness_hint = (
            EvidenceDirectness.DIRECT
            if (ev.evidence_id in direct_claim_ev_ids or ev.evidence_id in contradicting_ev_ids)
            else EvidenceDirectness.INDIRECT
        )

        # Estimate token footprint and enforce token budget deterministically.
        item = ReasoningEvidenceContextItem(
            evidence_id=UUID(ev.evidence_id),
            document_id=UUID(ev.document_id),
            version_id=UUID(ev.version_id),
            document_filename=doc.filename,
            document_type=doc_type,
            authority_rank=auth_rank,
            chunk_id=UUID(ev.chunk_id),
            page_number=ev.page_number or 1,
            clause_id=ev_clause,
            evidence_category=ev.evidence_category,
            evidence_text=ev.evidence_text,
            extraction_confidence=ev.confidence_score,
            provenance_valid=prov_ok,
            injection_flagged=ev_inj,
            document_effective_date=eff_dt,
            ranking_signals=signals,
            stance_hint=stance_hint,
            directness_hint=directness_hint,
            estimated_tokens=estimate_token_count(ev.evidence_text) + 32,
        )
        is_priority = (
            not is_metadata_or_header
            and (
                ev.evidence_id in direct_claim_ev_ids
                or ev.evidence_id in contradicting_ev_ids
                or ev.evidence_id in amendment_ev_ids
                or ev_inj
            )
        )
        scored_candidates.append(((is_priority, combined, ev.evidence_id), item))

    # Highest priority/signal first; deterministic tie-breaker on evidence_id.
    scored_candidates.sort(key=lambda pair: (-int(pair[0][0]), -pair[0][1], pair[0][2]))

    selected_evidence: list[ReasoningEvidenceContextItem] = []
    # Reserve base prompt overhead within resolved_budget
    base_tokens = (
        estimate_token_count(query) + 250 + len(ordered_claims) * 45 + len(amendment_context) * 40
    )
    tokens_used = min(resolved_budget, base_tokens)
    truncated_count = 0

    for _sort_key, item in scored_candidates:
        if len(selected_evidence) >= settings.REASONING_MAX_EVIDENCE_ITEMS:
            truncated_count += 1
            continue
        if tokens_used + item.estimated_tokens > resolved_budget and selected_evidence:
            truncated_count += 1
            continue
        selected_evidence.append(item)
        tokens_used += item.estimated_tokens

    claim_context_items = [
        ReasoningClaimContextItem(
            claim_id=UUID(c.claim_id),
            document_id=UUID(c.document_id),
            document_version_id=UUID(c.document_version_id),
            evidence_id=UUID(c.evidence_id),
            subject=c.subject,
            predicate=c.predicate,
            object_value=c.object_value,
            claim_text=c.claim_text,
            claim_type=c.claim_type,
            clause_id=_claim_clause_id(c),
            normalized_value=c.normalized_value,
            normalized_unit=c.normalized_unit,
            normalized_date=c.normalized_date,
            confidence=c.confidence,
            is_temporally_active=(
                claim_temporal_map[c.claim_id].is_active
                if c.claim_id in claim_temporal_map
                else None
            ),
            is_superseded=(
                claim_temporal_map[c.claim_id].is_superseded
                if c.claim_id in claim_temporal_map
                else False
            ),
        )
        for c in ordered_claims
    ]

    ordered_reasons, _ = order_abstention_reasons(extra_context_reasons)
    det_decision = verification_record.decision
    det_review = verification_record.review_required
    if injection_detected and det_decision == VerificationDecision.VERIFIED:
        det_decision = VerificationDecision.HUMAN_REVIEW_REQUIRED
        det_review = True

    final_version_snapshot = {
        doc_id: sorted(ver_ids) for doc_id, ver_ids in sorted(version_snapshot.items())
    }
    context_bundle = ReasoningContextBundle(
        query=query,
        reasoning_type=reasoning_type,
        as_of_date=as_of_date,
        entity=entity,
        attribute=attribute,
        clause_id=clause_id,
        token_budget=resolved_budget,
        tokens_used=tokens_used,
        truncated_evidence_count=truncated_count,
        document_ids=sorted(document_lookup.keys(), key=str),
        version_snapshot=final_version_snapshot,
        claims=claim_context_items,
        evidence_items=selected_evidence,
        amendments=amendment_context,
        graph_relationships=graph_relationships[:50],
        comparison_summaries=comparison_summaries,
        authority_summaries=authority_summaries,
        temporal_summaries=temporal_summaries,
        deterministic_decision=det_decision,
        deterministic_reason_codes=ordered_reasons,
        deterministic_review_required=det_review,
        injection_detected=injection_detected,
    )

    evidence_quality = _build_evidence_quality_report(
        evidence_items=selected_evidence,
        comparisons=comparisons,
        authority_results=authority_results,
        deterministic_reason_codes=ordered_reasons,
        truncated_count=truncated_count,
    )

    return BuiltReasoningInputs(
        context=context_bundle,
        verification_record=verification_record,
        evidence_quality=evidence_quality,
        comparisons=comparisons,
        authority_results=authority_results,
        evidence_lookup=evidence_lookup,
        chunk_lookup=chunk_lookup,
        claim_lookup=claim_lookup,
        document_lookup=document_lookup,
    )
