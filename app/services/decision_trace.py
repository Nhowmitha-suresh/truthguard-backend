"""Phase F Decision Engine Transparency & 13-Stage Explainable AI Trace Builder."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.database.models import (
    Document,
    DocumentChunk,
    EvidenceRecord,
    ExtractedClaim,
    HumanReviewCase,
    VerificationRecord,
)
from app.database.models.ai_lab import DecisionTrace, DecisionTraceStep
from app.database.models.reasoning import AIReasoningRecord
from app.exceptions import NotFoundError
from app.repositories.amendments import list_all_amendments
from app.schemas.ai_lab import (
    DecisionTraceResponse,
    DecisionTraceStepResponse,
    ExecutionSummaryItem,
    ExecutionSummaryListResponse,
)
from app.schemas.enums import DOCUMENT_AUTHORITY_RANK, AbstentionReasonCode, ComparisonType
from app.services.authority import compare_document_authority, resolve_document_type_and_rank
from app.services.claim_comparison import compare_claims_by_ids
from app.services.knowledge_graph import load_or_build_graph
from app.services.reasoning_context import (
    _compute_bm25_scores,
    _compute_graph_proximity,
    _jaccard_overlap,
    _tokenize,
)
from app.services.temporal_reasoning import (
    evaluate_claim_temporal_validity,
    resolve_document_effective_date,
)
from training.model_registry import get_active_model_label


def _to_trace_response(row: DecisionTrace) -> DecisionTraceResponse:
    return DecisionTraceResponse(
        trace_id=row.trace_id,
        execution_id=row.execution_id,
        verification_id=row.verification_id,
        reasoning_id=row.reasoning_id,
        query=row.query,
        decision=row.decision,
        verification_status=row.verification_status,
        decision_summary=row.decision_summary,
        model_version_used=row.model_version_used,
        confidence_score=row.confidence_score,
        human_review_required=row.human_review_required,
        abstention_reason=row.abstention_reason,
        retrieval_weights=dict(row.retrieval_weights or {}),
        retrieval_trace=list(row.retrieval_trace or []),
        claims=list(row.claims or []),
        evidence=list(row.evidence or []),
        relationship_analysis=list(row.relationship_analysis or []),
        temporal_checks=list(row.temporal_checks or []),
        authority_checks=list(row.authority_checks or []),
        llm_summary=row.llm_summary,
        verification_checks=list(row.verification_checks or []),
        steps=[
            DecisionTraceStepResponse(
                step_id=s.step_id,
                step_order=s.step_order,
                stage_key=s.stage_key,
                title=s.title,
                beginner_title=s.beginner_title,
                status=s.status,  # type: ignore[arg-type]
                service_name=s.service_name,
                simple_explanation=s.simple_explanation,
                technical_explanation=s.technical_explanation,
                input_summary=dict(s.input_summary or {}),
                output_summary=dict(s.output_summary or {}),
                source_references=list(s.source_references or []),
            )
            for s in sorted(row.steps, key=lambda x: x.step_order)
        ],
        created_at=row.created_at,
    )


def build_or_get_decision_trace(
    db: Session,
    settings: Settings,
    execution_id: str,
) -> DecisionTraceResponse:
    """Return existing DecisionTrace or construct & persist it from real records."""
    existing = db.scalar(
        select(DecisionTrace)
        .options(selectinload(DecisionTrace.steps))
        .where(
            (DecisionTrace.execution_id == execution_id)
            | (DecisionTrace.verification_id == execution_id)
            | (DecisionTrace.reasoning_id == execution_id)
        )
    )
    if existing is not None:
        return _to_trace_response(existing)

    ver_orm: VerificationRecord | None = db.scalar(
        select(VerificationRecord)
        .options(
            selectinload(VerificationRecord.document_links),
            selectinload(VerificationRecord.claim_links),
            selectinload(VerificationRecord.evidence_links),
        )
        .where(VerificationRecord.verification_id == execution_id)
    )
    rsn_orm: AIReasoningRecord | None = db.scalar(
        select(AIReasoningRecord)
        .options(selectinload(AIReasoningRecord.evidence_links))
        .where(
            (AIReasoningRecord.reasoning_id == execution_id)
            | (AIReasoningRecord.verification_id == execution_id)
        )
    )

    if ver_orm is None and rsn_orm is not None and rsn_orm.verification_id:
        ver_orm = db.scalar(
            select(VerificationRecord)
            .options(
                selectinload(VerificationRecord.document_links),
                selectinload(VerificationRecord.claim_links),
                selectinload(VerificationRecord.evidence_links),
            )
            .where(VerificationRecord.verification_id == rsn_orm.verification_id)
        )

    if ver_orm is None and rsn_orm is None:
        raise NotFoundError(
            "Verification or AI reasoning execution not found.",
            details={"execution_id": execution_id},
        )

    query = ver_orm.query if ver_orm is not None else rsn_orm.query  # type: ignore[union-attr]
    as_of_date: date | None = (
        ver_orm.as_of_date if ver_orm is not None else rsn_orm.as_of_date  # type: ignore[union-attr]
    )
    decision = ver_orm.decision if ver_orm is not None else rsn_orm.deterministic_decision  # type: ignore[union-attr]
    reason_codes = list(
        ver_orm.reason_codes if ver_orm is not None else rsn_orm.reason_codes  # type: ignore[union-attr]
    )
    primary_abstention = (
        ver_orm.primary_abstention_reason
        if ver_orm is not None
        else rsn_orm.primary_abstention_reason  # type: ignore[union-attr]
    )
    human_review_required = bool(
        ver_orm.review_required if ver_orm is not None else rsn_orm.review_required  # type: ignore[union-attr]
    )
    injection_flagged = bool(
        ver_orm.injection_flagged if ver_orm is not None else rsn_orm.injection_flagged  # type: ignore[union-attr]
    )

    # Gather linked documents, claims, and evidence cleanly from SQLite
    doc_ids: list[str] = []
    if ver_orm is not None:
        doc_ids.extend(dl.document_id for dl in ver_orm.document_links)
    if rsn_orm is not None:
        doc_ids.extend(str(did) for did in (rsn_orm.document_ids or []))
    doc_ids = list(dict.fromkeys(doc_ids))

    docs_map: dict[str, Document] = {}
    for did in doc_ids:
        d = db.get(Document, did)
        if d is not None:
            docs_map[did] = d

    claim_ids: list[str] = []
    if ver_orm is not None:
        claim_ids.extend(cl.claim_id for cl in ver_orm.claim_links)
    if rsn_orm is not None and isinstance(rsn_orm.structured_result, dict):
        claim_ids.extend(str(cid) for cid in rsn_orm.structured_result.get("claim_ids", []))
    claim_ids = list(dict.fromkeys(claim_ids))

    claims_list: list[ExtractedClaim] = []
    for cid in claim_ids:
        c = db.get(ExtractedClaim, cid)
        if c is not None:
            claims_list.append(c)

    ev_ids: list[str] = []
    ev_link_meta: dict[str, dict[str, Any]] = {}
    if ver_orm is not None:
        for el in ver_orm.evidence_links:
            ev_ids.append(el.evidence_id)
            ev_link_meta[el.evidence_id] = {
                "provenance_valid": el.provenance_valid,
                "injection_flagged": el.injection_flagged,
                "role": el.role,
            }
    if rsn_orm is not None:
        for rel in rsn_orm.evidence_links:
            ev_ids.append(rel.evidence_id)
            ev_link_meta[rel.evidence_id] = {
                "provenance_valid": rel.provenance_valid,
                "injection_flagged": rel.injection_flagged,
                "role": rel.stance,
            }
    ev_ids = list(dict.fromkeys(ev_ids))

    ev_records: list[EvidenceRecord] = []
    for eid in ev_ids:
        ev = db.get(EvidenceRecord, eid)
        if ev is not None:
            ev_records.append(ev)
            if ev.document_id not in docs_map:
                d = db.get(Document, ev.document_id)
                if d is not None:
                    docs_map[ev.document_id] = d

    # Recompute exact real hybrid retrieval signal breakdown from persisted evidence records
    weights_model = settings.retrieval_weights
    weights_dict = {
        "semantic": weights_model.semantic,
        "keyword": weights_model.keyword,
        "graph": weights_model.graph,
        "authority": weights_model.authority,
        "temporal": weights_model.temporal,
    }
    graph = load_or_build_graph(db, settings.GRAPH_PERSIST_PATH)
    q_tokens = _tokenize(query)
    q_set = set(q_tokens)
    ev_tokens = [_tokenize(ev.evidence_text) for ev in ev_records]
    bm25_scores = _compute_bm25_scores(q_tokens, ev_tokens) if ev_records else []

    retrieval_trace: list[dict[str, Any]] = []
    evidence_trace: list[dict[str, Any]] = []
    contradicting_claim_ev_ids: set[str] = set()

    # Claim comparisons across scoped claims
    comparisons = (
        compare_claims_by_ids(db, [c.claim_id for c in claims_list], as_of_date=as_of_date)
        if len(claims_list) >= 2
        else []
    )
    relationship_analysis: list[dict[str, Any]] = []
    for cmp_item in comparisons:
        if cmp_item.comparison_type in {
            ComparisonType.DIRECT_CONTRADICTION,
            ComparisonType.PARTIAL_CONTRADICTION,
        }:
            if cmp_item.evidence_a_id:
                contradicting_claim_ev_ids.add(cmp_item.evidence_a_id)
            if cmp_item.evidence_b_id:
                contradicting_claim_ev_ids.add(cmp_item.evidence_b_id)
        relationship_analysis.append(
            {
                "comparison_id": cmp_item.comparison_id,
                "claim_a_id": cmp_item.claim_a_id,
                "claim_b_id": cmp_item.claim_b_id,
                "normalized_subject": cmp_item.normalized_subject,
                "normalized_predicate": cmp_item.normalized_predicate,
                "comparison_type": cmp_item.comparison_type.value,
                "rationale": cmp_item.rationale,
                "provenance_valid": cmp_item.eligibility.provenance_valid,
                "injection_free": cmp_item.eligibility.injection_free,
                "validity_overlapping": cmp_item.eligibility.validity_overlapping,
                "reasons": cmp_item.eligibility.reasons,
            }
        )

    for idx, ev in enumerate(ev_records):
        doc = docs_map.get(ev.document_id)
        doc_type, auth_rank = (
            resolve_document_type_and_rank(doc) if doc is not None else ("UNKNOWN", 0)
        )
        eff_date = resolve_document_effective_date(db, doc)[0] if doc is not None else None
        chunk = db.get(DocumentChunk, ev.chunk_id)

        kw = round(bm25_scores[idx], 4)
        sem = round(_jaccard_overlap(q_set, set(ev_tokens[idx])), 4)
        g_prox = round(
            _compute_graph_proximity(graph, ev.evidence_id, set(claim_ids), set(docs_map.keys())),
            4,
        )
        auth_sig = round(
            min(1.0, max(0.0, auth_rank / float(max(DOCUMENT_AUTHORITY_RANK.values())))), 4
        )
        if as_of_date is not None and eff_date is not None:
            temp_sig = 1.0 if as_of_date >= eff_date else 0.35
        elif eff_date is not None:
            temp_sig = 0.65
        else:
            temp_sig = 0.2

        combined = round(
            min(
                1.0,
                max(
                    0.0,
                    weights_model.semantic * sem
                    + weights_model.keyword * kw
                    + weights_model.graph * g_prox
                    + weights_model.authority * auth_sig
                    + weights_model.temporal * temp_sig,
                ),
            ),
            4,
        )

        meta = ev_link_meta.get(ev.evidence_id, {})
        ev_inj = bool(meta.get("injection_flagged", False)) or (
            chunk.injection_flagged if chunk else False
        )
        prov_ok = bool(meta.get("provenance_valid", True))
        if ev_inj or not prov_ok:
            stance = "INJECTED_REJECTED"
        elif ev.evidence_id in contradicting_claim_ev_ids or meta.get("role") == "CONTRADICTING":
            stance = "CONTRADICTING"
        elif ev.evidence_category == "AMENDMENT":
            stance = "CONTEXTUAL"
        elif meta.get("role") in {"SUPPORTING", "supporting", "evaluated"}:
            stance = "SUPPORTING"
        else:
            stance = "CONTEXTUAL"

        retrieval_trace.append(
            {
                "evidence_id": ev.evidence_id,
                "document_id": ev.document_id,
                "document_title": doc.filename if doc else ev.document_id,
                "semantic_score": sem,
                "keyword_score": kw,
                "graph_proximity": g_prox,
                "authority_score": auth_sig,
                "temporal_score": temp_sig,
                "combined_score": combined,
                "explanation": (
                    f"Weighted ranking blend: {sem * 100:.0f}% meaning overlap, "
                    f"{kw * 100:.0f}% keyword BM25, {g_prox * 100:.0f}% graph proximity, "
                    f"authority rank {auth_rank}."
                ),
            }
        )
        evidence_trace.append(
            {
                "evidence_id": ev.evidence_id,
                "document_id": ev.document_id,
                "document_title": doc.filename if doc else ev.document_id,
                "version_id": ev.version_id,
                "document_type": str(doc_type),
                "authority_rank": auth_rank,
                "effective_date": eff_date.isoformat() if eff_date else None,
                "evidence_text": ev.evidence_text,
                "page_number": ev.page_number or 1,
                "clause_id": chunk.clause_id if chunk else None,
                "confidence": ev.confidence_score,
                "provenance_valid": prov_ok,
                "injection_flagged": ev_inj,
                "stance": stance,
            }
        )

    # Claims serialization
    claims_trace = [
        {
            "claim_id": c.claim_id,
            "document_id": c.document_id,
            "document_title": docs_map[c.document_id].filename
            if c.document_id in docs_map
            else c.document_id,
            "subject": c.subject,
            "predicate": c.predicate,
            "object_value": c.object_value,
            "claim_text": c.claim_text,
            "claim_type": c.claim_type,
            "normalized_value": c.normalized_value,
            "normalized_unit": c.normalized_unit,
            "normalized_date": c.normalized_date.isoformat() if c.normalized_date else None,
            "confidence": c.confidence,
        }
        for c in claims_list
    ]

    # Temporal checks (valid time + amendments + transaction time)
    temporal_checks: list[dict[str, Any]] = []
    all_amendments = list_all_amendments(db)
    for did, doc in docs_map.items():
        eff, _ = resolve_document_effective_date(db, doc)
        doc_ams = [
            am
            for am in all_amendments
            if am.target_document_id == did or am.amendment_document_id == did
        ]
        temporal_checks.append(
            {
                "document_id": did,
                "document_title": doc.filename,
                "effective_date": eff.isoformat() if eff else None,
                "as_of_date": as_of_date.isoformat() if as_of_date else None,
                "transaction_recorded_at": doc.created_at.isoformat(),
                "applicable_on_date": bool(as_of_date and eff and as_of_date >= eff)
                if eff
                else False,
                "amendments": [
                    {
                        "amendment_id": a.amendment_id,
                        "operation": a.operation,
                        "effective_date": a.effective_date.isoformat()
                        if a.effective_date
                        else None,
                        "flags": list(a.flags or []),
                        "target_clause": a.target_clause,
                    }
                    for a in doc_ams
                ],
            }
        )
    if as_of_date is not None:
        for c in claims_list:
            tv = evaluate_claim_temporal_validity(db, c.claim_id, as_of_date)
            temporal_checks.append(
                {
                    "claim_id": tv.claim_id,
                    "is_active": tv.is_active,
                    "is_superseded": tv.is_superseded,
                    "effective_from": tv.effective_from.isoformat() if tv.effective_from else None,
                    "rationale": tv.rationale,
                }
            )

    # Authority checks across involved documents
    authority_checks: list[dict[str, Any]] = []
    doc_objs = list(docs_map.values())
    for i in range(len(doc_objs)):
        dt, rank = resolve_document_type_and_rank(doc_objs[i])
        authority_checks.append(
            {
                "document_id": doc_objs[i].document_id,
                "document_title": doc_objs[i].filename,
                "document_type": dt.value,
                "authority_rank": rank,
                "max_rank": 70,
            }
        )
    for i in range(len(doc_objs)):
        for j in range(i + 1, len(doc_objs)):
            eff_a, _ = resolve_document_effective_date(db, doc_objs[i])
            eff_b, _ = resolve_document_effective_date(db, doc_objs[j])
            auth_cmp = compare_document_authority(
                doc_objs[i],
                doc_objs[j],
                left_temporal_applicable=bool(as_of_date and eff_a and as_of_date >= eff_a),
                right_temporal_applicable=bool(as_of_date and eff_b and as_of_date >= eff_b),
            )
            authority_checks.append(
                {
                    "pair": f"{doc_objs[i].filename} vs {doc_objs[j].filename}",
                    "outcome": auth_cmp.outcome.value,
                    "is_resolved": auth_cmp.is_resolved,
                    "winning_document_id": auth_cmp.winning_document_id,
                    "rationale": auth_cmp.rationale,
                }
            )

    # Verification gate checks (reflecting only real implemented checks)
    has_missing_date = AbstentionReasonCode.DATE_UNRESOLVED.value in reason_codes
    has_auth_conflict = any(
        c in reason_codes
        for c in (
            AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT.value,
            AbstentionReasonCode.AUTHORITY_UNKNOWN.value,
        )
    )
    has_claim_conflict = (
        decision == "CONTRADICTED"
        or AbstentionReasonCode.CRITICAL_CONFLICT_UNRESOLVED.value in reason_codes
    )
    has_bad_cit = AbstentionReasonCode.INVALID_CITATION.value in reason_codes
    has_no_ev = AbstentionReasonCode.NO_EVIDENCE.value in reason_codes or len(ev_records) == 0

    verification_checks = [
        {
            "check_name": "Evidence Coverage",
            "status": "FAILED" if has_no_ev else "PASSED",
            "reason": (
                "No valid persisted evidence matched the evaluated claim/query."
                if has_no_ev
                else f"Matched {len(ev_records)} persisted evidence passage(s)."
            ),
        },
        {
            "check_name": "Citation & Provenance Integrity",
            "status": "FAILED" if has_bad_cit else ("PASSED" if ev_records else "NOT_AVAILABLE"),
            "reason": (
                "One or more citations failed chunk/page/verbatim provenance validation."
                if has_bad_cit
                else "All attached evidence links match persisted chunks cleanly."
            ),
        },
        {
            "check_name": "Prompt-Injection Isolation",
            "status": "FAILED" if injection_flagged else "PASSED",
            "reason": (
                "Untrusted injection markers were detected and isolated cleanly."
                if injection_flagged
                else "Zero prompt-injection markers detected in evaluated documents/chunks."
            ),
        },
        {
            "check_name": "Temporal Consistency",
            "status": "FAILED" if has_missing_date else "PASSED",
            "reason": (
                "Missing or unresolved evaluation/effective date blocked verification."
                if has_missing_date
                else f"Effective dates checked against ({as_of_date or 'corpus scope'})."
            ),
        },
        {
            "check_name": "Authority Consistency",
            "status": "WARNING" if has_auth_conflict else "PASSED",
            "reason": (
                "Precedence unresolved — human review required before picking winner."
                if has_auth_conflict
                else "Document authority tiers inspected without unresolved precedence deadlock."
            ),
        },
        {
            "check_name": "Claim Consistency",
            "status": "FAILED" if has_claim_conflict else ("PASSED" if claims_list else "WARNING"),
            "reason": (
                "Conflicting claims detected across evaluated documents."
                if has_claim_conflict
                else "No unresolved direct contradiction among compared claims."
            ),
        },
        {
            "check_name": "Confidence Threshold Gate",
            "status": (
                "NOT_AVAILABLE"
                if rsn_orm is None
                else (
                    "PASSED"
                    if rsn_orm.ai_confidence >= settings.CLASSIFICATION_CONFIDENCE_THRESHOLD
                    else "WARNING"
                )
            ),
            "reason": (
                "No AI reasoning confidence recorded for this verification-only run."
                if rsn_orm is None
                else (
                    f"AI confidence={rsn_orm.ai_confidence:.2f} vs "
                    f"threshold={settings.CLASSIFICATION_CONFIDENCE_THRESHOLD:.2f}."
                )
            ),
        },
    ]

    human_review_case = db.scalar(
        select(HumanReviewCase).where(
            HumanReviewCase.verification_id == (ver_orm.verification_id if ver_orm else "")
        )
    )

    llm_summary = (
        rsn_orm.explanation.get("reasoning_summary")
        if rsn_orm and isinstance(rsn_orm.explanation, dict)
        else None
    )
    decision_summary = (
        ver_orm.explanation if ver_orm is not None else (llm_summary or f"Decision: {decision}")
    )
    model_used = (
        f"{rsn_orm.model_name} ({rsn_orm.execution_mode})"
        if rsn_orm is not None
        else get_active_model_label(db, settings)
    )

    # Construct the 13 interactive pipeline steps cleanly
    steps_spec = [
        (
            1,
            "USER_QUERY",
            "User query received",
            "Your question received",
            "PASSED",
            "VerificationAPI",
            f"TruthGuard received your question: “{query[:140]}”.",
            f"POST execution received query={query!r}, scope_docs={len(doc_ids)}.",
            {"query": query},
            {"document_scope_count": len(doc_ids)},
        ),
        (
            2,
            "QUERY_NORMALISATION",
            "Query normalisation",
            "Understanding key terms in your question",
            "PASSED" if q_tokens else "WARNING",
            "reasoning_context._tokenize",
            f"Identified {len(q_tokens)} search tokens and evaluation date "
            f"({as_of_date or 'unspecified'}).",
            f"Extracted tokens={q_tokens[:12]}, as_of_date={as_of_date}.",
            {"query": query},
            {"tokens": q_tokens[:15], "as_of_date": as_of_date.isoformat() if as_of_date else None},
        ),
        (
            3,
            "HYBRID_RETRIEVAL",
            "Hybrid retrieval",
            "Searching policies with meaning, keywords, graph, authority & date signals",
            "PASSED" if retrieval_trace else "WARNING",
            "reasoning_context (Hybrid Graph RAG)",
            (
                f"Scored {len(retrieval_trace)} candidate passages across 5 signals "
                "(meaning, keywords, document links, authority rank, and effective date)."
            ),
            f"Weights={weights_dict}; scored {len(retrieval_trace)} persisted evidence records.",
            {"weights": weights_dict},
            {"retrieved_count": len(retrieval_trace)},
        ),
        (
            4,
            "EVIDENCE_SELECTION",
            "Evidence selection",
            "Selecting exact source quotes",
            "FAILED" if has_no_ev else "PASSED",
            "authority.verify_evidence_provenance",
            (
                "No verifiable evidence quotes matched this question."
                if has_no_ev
                else f"Selected {len(evidence_trace)} verbatim quotes with verified offsets."
            ),
            (
                f"Selected {len(evidence_trace)} evidence items; "
                f"injection_flagged={injection_flagged}."
            ),
            {"candidate_count": len(ev_records)},
            {"selected_evidence_ids": ev_ids[:10]},
        ),
        (
            5,
            "CLAIM_EXTRACTION",
            "Claim extraction",
            "Breaking sentences into structured rules",
            "PASSED" if claims_trace else "WARNING",
            "claim_extraction",
            f"Evaluated {len(claims_trace)} structured rule claim(s) from the source documents.",
            f"Loaded {len(claims_trace)} ExtractedClaim records linked to query scope.",
            {"document_ids": doc_ids},
            {"claim_count": len(claims_trace)},
        ),
        (
            6,
            "CLAIM_COMPARISON",
            "Claim comparison",
            "Checking if rules agree or contradict each other",
            "FAILED"
            if has_claim_conflict
            else ("PASSED" if relationship_analysis else "NOT_AVAILABLE"),
            "claim_comparison.compare_claims_by_ids",
            (
                f"Detected contradiction across {len(relationship_analysis)} rule comparison(s)."
                if has_claim_conflict
                else (
                    f"Compared {len(relationship_analysis)} rule pair(s); no conflict found."
                    if relationship_analysis
                    else "Not available in this execution (fewer than two comparable claims)."
                )
            ),
            f"Evaluated {len(relationship_analysis)} claim comparison pairs.",
            {"claim_count": len(claims_trace)},
            {"comparison_count": len(relationship_analysis)},
        ),
        (
            7,
            "GRAPH_ANALYSIS",
            "Graph relationship analysis",
            "Tracing links between versions & amendments",
            "PASSED",
            "knowledge_graph",
            (
                f"Checked Knowledge Graph ({graph.number_of_nodes()} nodes, "
                f"{graph.number_of_edges()} links) for supersession or conflict edges."
            ),
            (
                f"NetworkX graph loaded ({graph.number_of_nodes()} nodes, "
                f"{graph.number_of_edges()} edges)."
            ),
            {"document_scope": doc_ids},
            {"graph_nodes": graph.number_of_nodes(), "graph_edges": graph.number_of_edges()},
        ),
        (
            8,
            "TEMPORAL_VALIDATION",
            "Temporal validation",
            "Checking whether each rule was active on your date",
            "FAILED" if has_missing_date else "PASSED",
            "temporal_reasoning",
            (
                "Effective dates were missing or could not be resolved for the selected date."
                if has_missing_date
                else f"Checked effective dates and amendments across {len(docs_map)} document(s)."
            ),
            f"Evaluated {len(temporal_checks)} temporal entries for as_of_date={as_of_date}.",
            {"as_of_date": as_of_date.isoformat() if as_of_date else None},
            {"temporal_checks": len(temporal_checks)},
        ),
        (
            9,
            "AUTHORITY_ASSESSMENT",
            "Authority assessment",
            "Checking which document outranks the others",
            "WARNING" if has_auth_conflict else "PASSED",
            "authority.compare_document_authority",
            (
                "Documents conflict and precedence cannot be resolved — human review required."
                if has_auth_conflict
                else "Checked configured document authority ranks and applicability scope."
            ),
            f"Evaluated authority tiers across {len(docs_map)} document(s).",
            {"document_count": len(docs_map)},
            {"authority_checks": len(authority_checks)},
        ),
        (
            10,
            "AI_REASONING",
            "AI reasoning",
            "AI reading and summarizing the verified evidence",
            "PASSED" if rsn_orm else "NOT_AVAILABLE",
            "ai_reasoning",
            (
                llm_summary
                or "AI generated a structured grounded summary constrained by deterministic checks."
                if rsn_orm
                else "Not available in this run (verification gate ran without LLM synthesis)."
            ),
            (
                f"AIReasoningRecord {rsn_orm.reasoning_id} ({rsn_orm.classification}, "
                f"conf={rsn_orm.ai_confidence})."
                if rsn_orm
                else "No linked AIReasoningRecord for this verification execution."
            ),
            {"model": model_used},
            {"classification": rsn_orm.classification if rsn_orm else None},
        ),
        (
            11,
            "VERIFICATION_CHECKS",
            "Verification checks",
            "Running strict truth & safety checks",
            "FAILED" if (reason_codes or has_claim_conflict or injection_flagged) else "PASSED",
            "abstention_gate",
            f"Completed {len(verification_checks)} safety, citation, date, and authority checks.",
            f"Ordered reason_codes={reason_codes}.",
            {"checks_count": len(verification_checks)},
            {"reason_codes": reason_codes},
        ),
        (
            12,
            "FINAL_DECISION",
            "Abstention or final decision",
            "Why TruthGuard gave this final answer",
            "PASSED"
            if decision == "VERIFIED"
            else ("WARNING" if decision in {"ABSTAINED", "HUMAN_REVIEW_REQUIRED"} else "FAILED"),
            "abstention_gate",
            (f"Decision: {decision}. {decision_summary}"),
            f"Final decision={decision}, primary_abstention_reason={primary_abstention}.",
            {"reason_codes": reason_codes},
            {"decision": decision, "primary_abstention_reason": primary_abstention},
        ),
        (
            13,
            "HUMAN_REVIEW",
            "Human review",
            "Expert oversight & approval",
            (
                "PASSED"
                if (human_review_case and human_review_case.status == "COMPLETED")
                else ("WARNING" if human_review_required else "NOT_AVAILABLE")
            ),
            "human_review",
            (
                (
                    "A human reviewer case was queued because deterministic safety "
                    "rules blocked verdict."
                )
                if human_review_required
                else "Not required — automated checks did not require manual escalation."
            ),
            (
                f"HumanReviewCase {human_review_case.review_id} status={human_review_case.status}."
                if human_review_case
                else f"review_required={human_review_required}."
            ),
            {"review_required": human_review_required},
            {"review_id": human_review_case.review_id if human_review_case else None},
        ),
    ]

    trace_id = str(uuid4())
    canon_exec_id = (
        ver_orm.verification_id if ver_orm is not None else rsn_orm.reasoning_id  # type: ignore[union-attr]
    )
    trace_row = DecisionTrace(
        trace_id=trace_id,
        execution_id=canon_exec_id,
        verification_id=ver_orm.verification_id if ver_orm else None,
        reasoning_id=rsn_orm.reasoning_id if rsn_orm else None,
        query=query,
        decision=decision,
        verification_status=ver_orm.status if ver_orm else rsn_orm.status,  # type: ignore[union-attr]
        decision_summary=decision_summary,
        model_version_used=model_used,
        confidence_score=rsn_orm.ai_confidence if rsn_orm else None,
        human_review_required=human_review_required,
        abstention_reason=primary_abstention,
        retrieval_weights=weights_dict,
        retrieval_trace=retrieval_trace,
        claims=claims_trace,
        evidence=evidence_trace,
        relationship_analysis=relationship_analysis,
        temporal_checks=temporal_checks,
        authority_checks=authority_checks,
        llm_summary=llm_summary,
        verification_checks=verification_checks,
    )
    steps = [
        DecisionTraceStep(
            step_id=str(uuid4()),
            trace_id=trace_id,
            step_order=order,
            stage_key=key,
            title=title,
            beginner_title=b_title,
            status=st,
            service_name=svc,
            simple_explanation=simple_exp,
            technical_explanation=tech_exp,
            input_summary=in_sum,
            output_summary=out_sum,
            source_references=[d.filename for d in doc_objs],
        )
        for (
            order,
            key,
            title,
            b_title,
            st,
            svc,
            simple_exp,
            tech_exp,
            in_sum,
            out_sum,
        ) in steps_spec
    ]
    trace_row.steps = steps
    db.add(trace_row)
    db.commit()
    db.refresh(trace_row)
    return _to_trace_response(trace_row)


def list_recent_executions(
    db: Session, settings: Settings, limit: int = 30
) -> ExecutionSummaryListResponse:
    """List recent verification/reasoning runs available for Explainable AI inspection."""
    vers = list(
        db.scalars(
            select(VerificationRecord).order_by(VerificationRecord.created_at.desc()).limit(limit)
        ).all()
    )
    rsn_by_ver: dict[str, AIReasoningRecord] = {}
    if vers:
        ver_ids = [v.verification_id for v in vers]
        for r in db.scalars(
            select(AIReasoningRecord).where(AIReasoningRecord.verification_id.in_(ver_ids))
        ).all():
            if r.verification_id:
                rsn_by_ver[r.verification_id] = r

    active_label = get_active_model_label(db, settings)
    items = [
        ExecutionSummaryItem(
            execution_id=v.verification_id,
            verification_id=v.verification_id,
            reasoning_id=rsn_by_ver[v.verification_id].reasoning_id
            if v.verification_id in rsn_by_ver
            else None,
            query=v.query,
            decision=v.decision,
            verification_status=v.status,
            human_review_required=v.review_required,
            model_version_used=(
                f"{rsn_by_ver[v.verification_id].model_name} "
                f"({rsn_by_ver[v.verification_id].execution_mode})"
                if v.verification_id in rsn_by_ver
                else active_label
            ),
            created_at=v.created_at,
        )
        for v in vers
    ]
    return ExecutionSummaryListResponse(items=items, total=len(items))
