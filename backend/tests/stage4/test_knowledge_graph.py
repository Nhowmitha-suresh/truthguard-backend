"""Tests for NetworkX knowledge graph construction, JSON persistence, rebuild, and traversal."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.models import (
    AmendmentRecord,
    Document,
    DocumentChunk,
    DocumentVersion,
    EvidenceRecord,
    ExtractedClaim,
)
from app.repositories.amendments import create_amendment
from app.repositories.claims import EntitySpec, create_claim
from app.repositories.evidence import compute_evidence_sha256
from app.schemas.enums import (
    AmendmentFlag,
    AmendmentOperation,
    ClaimType,
    EntityType,
    EvidenceCategory,
    ExtractionMethod,
    GraphEdgeType,
    GraphNodeType,
    RelationshipBasis,
)
from app.schemas.graph import DocumentRelationshipCreate
from app.services.knowledge_graph import (
    build_graph_from_db,
    clause_node_id,
    find_contradiction_edges,
    get_document_subgraph,
    load_graph_json,
    rebuild_and_persist_graph,
    to_graph_response,
    trace_amendment_lineage,
)
from app.services.relationship_validation import validate_and_create_relationship


@pytest.fixture
def graph_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _seed_graph_corpus(db: Session):
    policy = Document(
        document_id=str(uuid4()),
        filename="HR_Policy_v1.docx",
        file_format="docx",
        file_size_bytes=200,
        sha256="a" * 64,
        document_type="ORIGINAL_POLICY",
        classification_confidence=0.9,
        classification_method="rule_based",
        classification_evidence_span="Company policy",
        authority_rank=50,
        status="COMPLETED",
        effective_date=date(2024, 1, 1),
        document_metadata={},
    )
    amend = Document(
        document_id=str(uuid4()),
        filename="Amendment_01.docx",
        file_format="docx",
        file_size_bytes=180,
        sha256="b" * 64,
        document_type="AMENDMENT",
        classification_confidence=0.9,
        classification_method="rule_based",
        classification_evidence_span="Amendment",
        authority_rank=60,
        status="COMPLETED",
        effective_date=date(2025, 3, 1),
        document_metadata={},
    )
    memo = Document(
        document_id=str(uuid4()),
        filename="Memo_Unverified.docx",
        file_format="docx",
        file_size_bytes=120,
        sha256="c" * 64,
        document_type="UNKNOWN",
        classification_confidence=0.0,
        classification_method="rule_based",
        classification_evidence_span="",
        authority_rank=0,
        status="COMPLETED",
        document_metadata={},
    )
    v_pol = DocumentVersion(
        version_id=str(uuid4()), document_id=policy.document_id, version_label="v1"
    )
    v_am = DocumentVersion(
        version_id=str(uuid4()), document_id=amend.document_id, version_label="v1"
    )
    v_memo = DocumentVersion(
        version_id=str(uuid4()), document_id=memo.document_id, version_label="v1"
    )

    p_text = "Clause 4.2: Remote work is 2 days per week."
    p_text_51 = "Clause 5.1: Annual leave is 20 days."
    a_text = "Clause 4.2 changes from 2 to 3 days per week."
    m_text = "Annual leave is 25 days."

    ch_42 = DocumentChunk(
        chunk_id=str(uuid4()),
        document_id=policy.document_id,
        version_id=v_pol.version_id,
        filename=policy.filename,
        page_number=1,
        clause_id="4.2",
        char_start=0,
        char_end=len(p_text),
        text=p_text,
        injection_flagged=False,
        injection_patterns=[],
    )
    ch_51 = DocumentChunk(
        chunk_id=str(uuid4()),
        document_id=policy.document_id,
        version_id=v_pol.version_id,
        filename=policy.filename,
        page_number=1,
        clause_id="5.1",
        char_start=len(p_text) + 1,
        char_end=len(p_text) + 1 + len(p_text_51),
        text=p_text_51,
        injection_flagged=False,
        injection_patterns=[],
    )
    ch_am = DocumentChunk(
        chunk_id=str(uuid4()),
        document_id=amend.document_id,
        version_id=v_am.version_id,
        filename=amend.filename,
        page_number=1,
        clause_id="4.2",
        char_start=0,
        char_end=len(a_text),
        text=a_text,
        injection_flagged=False,
        injection_patterns=[],
    )
    ch_memo = DocumentChunk(
        chunk_id=str(uuid4()),
        document_id=memo.document_id,
        version_id=v_memo.version_id,
        filename=memo.filename,
        page_number=1,
        clause_id=None,
        char_start=0,
        char_end=len(m_text),
        text=m_text,
        injection_flagged=False,
        injection_patterns=[],
    )

    ev_51 = EvidenceRecord(
        evidence_id=str(uuid4()),
        document_id=policy.document_id,
        version_id=v_pol.version_id,
        chunk_id=ch_51.chunk_id,
        evidence_text=p_text_51,
        evidence_sha256=compute_evidence_sha256(
            p_text_51, EvidenceCategory.EMPLOYEE_INFORMATION.value
        ),
        evidence_category=EvidenceCategory.EMPLOYEE_INFORMATION.value,
        page_number=1,
        start_offset=ch_51.char_start,
        end_offset=ch_51.char_end,
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence_score=0.85,
        evidence_metadata={},
    )
    ev_am = EvidenceRecord(
        evidence_id=str(uuid4()),
        document_id=amend.document_id,
        version_id=v_am.version_id,
        chunk_id=ch_am.chunk_id,
        evidence_text=a_text,
        evidence_sha256=compute_evidence_sha256(a_text, EvidenceCategory.AMENDMENT.value),
        evidence_category=EvidenceCategory.AMENDMENT.value,
        page_number=1,
        start_offset=0,
        end_offset=len(a_text),
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence_score=0.9,
        evidence_metadata={},
    )
    ev_memo = EvidenceRecord(
        evidence_id=str(uuid4()),
        document_id=memo.document_id,
        version_id=v_memo.version_id,
        chunk_id=ch_memo.chunk_id,
        evidence_text=m_text,
        evidence_sha256=compute_evidence_sha256(
            m_text, EvidenceCategory.EMPLOYEE_INFORMATION.value
        ),
        evidence_category=EvidenceCategory.EMPLOYEE_INFORMATION.value,
        page_number=1,
        start_offset=0,
        end_offset=len(m_text),
        extraction_method=ExtractionMethod.RULE_BASED.value,
        confidence_score=0.75,
        evidence_metadata={},
    )

    db.add_all(
        [
            policy,
            amend,
            memo,
            v_pol,
            v_am,
            v_memo,
            ch_42,
            ch_51,
            ch_am,
            ch_memo,
            ev_51,
            ev_am,
            ev_memo,
        ]
    )
    db.commit()

    ent_spec = EntitySpec(
        entity_type=EntityType.PERSON.value,
        original_name="Employees",
        normalized_name="employees",
        metadata={},
    )
    cl_51 = create_claim(
        db,
        ExtractedClaim(
            claim_id=str(uuid4()),
            document_id=policy.document_id,
            document_version_id=v_pol.version_id,
            evidence_id=ev_51.evidence_id,
            subject="Annual leave",
            predicate="is",
            object_value="20 days",
            claim_text=p_text_51,
            claim_sha256="",
            claim_type=ClaimType.ENTITLEMENT.value,
            normalized_value="20",
            normalized_unit="days",
            confidence=0.85,
            extraction_method=ExtractionMethod.RULE_BASED.value,
            claim_metadata={},
        ),
        entities=[ent_spec],
    )
    cl_memo = create_claim(
        db,
        ExtractedClaim(
            claim_id=str(uuid4()),
            document_id=memo.document_id,
            document_version_id=v_memo.version_id,
            evidence_id=ev_memo.evidence_id,
            subject="Annual leave",
            predicate="is",
            object_value="25 days",
            claim_text=m_text,
            claim_sha256="",
            claim_type=ClaimType.ENTITLEMENT.value,
            normalized_value="25",
            normalized_unit="days",
            confidence=0.75,
            extraction_method=ExtractionMethod.RULE_BASED.value,
            claim_metadata={},
        ),
        entities=[ent_spec],
    )

    # Validated contradiction relationship between memo claim and policy claim
    validate_and_create_relationship(
        db,
        DocumentRelationshipCreate(
            source_claim_id=UUID(cl_memo.claim_id),
            target_claim_id=UUID(cl_51.claim_id),
            evidence_id=UUID(ev_memo.evidence_id),
            evidence_reference="Memo_Unverified.docx p.1",
            relationship_type=GraphEdgeType.CONTRADICTS,
            relationship_basis=RelationshipBasis.VALIDATED_EVIDENCE,
            confidence=0.95,
        ),
    )

    # Validated AmendmentRecord targeting Clause 4.2 ONLY
    create_amendment(
        db,
        AmendmentRecord(
            amendment_id=str(uuid4()),
            amendment_document_id=amend.document_id,
            amendment_version_id=v_am.version_id,
            evidence_id=ev_am.evidence_id,
            target_document_id=policy.document_id,
            target_document_ref=policy.filename,
            target_clause="4.2",
            operation=AmendmentOperation.MODIFY.value,
            original_value="2",
            new_value="3",
            unit="days",
            effective_date=date(2025, 3, 1),
            source_reference=a_text,
            page_number=1,
            extraction_method=ExtractionMethod.RULE_BASED.value,
            confidence=0.9,
            flags=[],
            amendment_sha256="",
        ),
    )

    # Unresolved/missing-date amendment must NOT emit AMENDS edge
    create_amendment(
        db,
        AmendmentRecord(
            amendment_id=str(uuid4()),
            amendment_document_id=amend.document_id,
            amendment_version_id=v_am.version_id,
            evidence_id=ev_am.evidence_id,
            target_document_id=policy.document_id,
            target_document_ref=policy.filename,
            target_clause="5.1",
            operation=AmendmentOperation.MODIFY.value,
            original_value="20",
            new_value="22",
            unit="days",
            effective_date=None,
            source_reference="Undated draft change",
            page_number=1,
            extraction_method=ExtractionMethod.RULE_BASED.value,
            confidence=0.5,
            flags=[AmendmentFlag.DATE_MISSING.value],
            amendment_sha256="undated-" + "x" * 56,
        ),
    )

    return policy, amend, memo, cl_51, cl_memo


def test_graph_rebuild_persistence_lineage_and_contradictions(
    graph_db: Session, tmp_path: Path
) -> None:
    policy, amend, _memo, _cl_51, _cl_memo = _seed_graph_corpus(graph_db)

    graph_path = tmp_path / "processed" / "knowledge_graph.json"
    summary = rebuild_and_persist_graph(graph_db, graph_path)
    assert graph_path.exists()
    assert summary.node_count > 0
    assert summary.edge_count > 0

    # Reload from JSON and rebuild fresh from SQL: node/edge counts must match identically
    loaded_graph = load_graph_json(graph_path)
    loaded_summary = to_graph_response(loaded_graph)
    rebuilt_summary = to_graph_response(build_graph_from_db(graph_db))
    assert loaded_summary.node_count == rebuilt_summary.node_count
    assert loaded_summary.edge_count == rebuilt_summary.edge_count

    # Every edge must have a non-empty evidence_reference and valid relationship_basis
    for edge in loaded_summary.edges:
        assert edge.evidence_reference
        assert edge.relationship_basis in set(RelationshipBasis)

    # Clause 4.2 has an AMENDS edge; Clause 5.1 does NOT (missing effective_date flagged)
    lineage_42 = trace_amendment_lineage(loaded_graph, policy.document_id, "4.2")
    lineage_51 = trace_amendment_lineage(loaded_graph, policy.document_id, "5.1")
    assert len(lineage_42) == 1
    assert lineage_42[0]["relationship_type"] == GraphEdgeType.AMENDS.value
    assert lineage_51 == []
    assert clause_node_id(policy.document_id, "4.2") in loaded_graph

    # Contradiction edge preserved
    contradictions = find_contradiction_edges(loaded_graph)
    assert len(contradictions) == 1
    assert contradictions[0].relationship_basis == RelationshipBasis.VALIDATED_EVIDENCE

    # Subgraph scoped to policy contains policy document and clauses
    subgraph = get_document_subgraph(graph_db, loaded_graph, policy.document_id)
    node_types = {n.node_type for n in subgraph.nodes}
    assert GraphNodeType.DOCUMENT in node_types
    assert GraphNodeType.CLAUSE in node_types
    assert GraphNodeType.VERSION in node_types
    assert any(n.node_id == f"doc:{amend.document_id}" for n in subgraph.nodes)
