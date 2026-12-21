"""Regression tests for deterministic linguistic analysis (polarity, modality, negation, scope)."""

from __future__ import annotations

from types import SimpleNamespace

from app.services.claim_extraction import _extract_deterministic_candidates
from app.services.nlp_pipeline import (
    analyze_policy_clause,
    is_negated_amendment_statement,
    strip_legal_preamble,
)


def test_seven_reference_policy_sentences_a_through_g() -> None:
    a = analyze_policy_clause("Employees must submit receipts.")
    assert a.polarity == "POSITIVE"
    assert a.modality == "REQUIRED"

    b = analyze_policy_clause("Employees may submit receipts.")
    assert b.polarity == "POSITIVE"
    assert b.modality == "PERMITTED"

    c = analyze_policy_clause("Employees need not submit receipts.")
    assert c.polarity == "NEGATIVE"
    assert c.modality == "PERMITTED"
    assert c.negation_scope is not None and "need not" in c.negation_scope.lower()

    d = analyze_policy_clause("Employees must submit receipts unless exempted.")
    assert d.polarity == "POSITIVE"
    assert d.modality == "REQUIRED"
    assert d.exception is not None and "unless exempted" in d.exception.lower()

    e = analyze_policy_clause("This document does not amend the previous document.")
    assert e.polarity == "NEGATIVE"
    assert e.is_negated_amendment is True
    assert is_negated_amendment_statement("It does not, by itself, amend the employer policy.")

    f = analyze_policy_clause("This document replaces only Clause 4 of the previous policy.")
    assert f.partial_clause_scope is not None
    assert f.partial_clause_scope.lower() == "clause 4"

    g = analyze_policy_clause(
        "Employees are not required to obtain approval for expenses below INR 5,000."
    )
    assert g.polarity == "NEGATIVE"
    assert g.modality == "PERMITTED"
    assert g.negation_scope is not None and "not required" in g.negation_scope.lower()


def test_preamble_stripping_and_candidate_metadata_enrichment() -> None:
    raw = (
        "It is agreed by Northstar Maritime Logistics Corp. and Harborline Drydock Services Ltd. "
        "that all operational engagements must adhere to the payment period of 30 days."
    )
    assert strip_legal_preamble(raw).startswith("all operational engagements must adhere")

    ev = SimpleNamespace(
        evidence_id="ev-1",
        document_id="doc-1",
        version_id="ver-1",
        chunk_id="chk-1",
        page_number=1,
        evidence_text=raw,
        evidence_metadata={},
    )
    cands = _extract_deterministic_candidates(ev)
    assert len(cands) >= 1
    assert not cands[0].subject.lower().startswith("it is agreed")
    assert cands[0].metadata["polarity"] == "POSITIVE"
    assert cands[0].metadata["deontic_modality"] == "REQUIRED"


def test_expanded_linguistic_categories_and_negated_amendment_db_safety(tmp_path) -> None:
    from datetime import UTC, datetime
    from uuid import uuid4

    from app.database.base import Base
    from app.database.models.document import Document, DocumentChunk, DocumentVersion
    from app.database.models.evidence import EvidenceRecord
    from app.database.models.relationship import DocumentRelationship
    from app.database.session import create_engine_for_url, create_session_factory
    from app.schemas.enums import DocumentType, EvidenceCategory, ExtractionMethod, ProcessingStatus
    from app.services.temporal_reasoning import extract_amendments_from_document

    # Phase 4: Provided that, passive voice, must vs may vs must not vs need not
    p_prov = analyze_policy_clause(
        "Employees may book business class provided that Vice President approval is obtained."
    )
    assert p_prov.modality == "PERMITTED"
    assert p_prov.condition is not None and "provided that" in p_prov.condition.lower()

    p_pass = analyze_policy_clause("Receipts are required to be submitted within 20 days.")
    assert p_pass.polarity == "POSITIVE"
    assert p_pass.modality == "REQUIRED"

    p_prohib = analyze_policy_clause("Employees must not claim personal entertainment expenses.")
    assert p_prohib.polarity == "NEGATIVE"
    assert p_prohib.modality == "PROHIBITED"

    # Phase 3: Negated amendment must NOT create AmendmentRecord or AMENDS/SUPERSEDES edge
    db_path = tmp_path / "neg_amend.db"
    engine = create_engine_for_url(f"sqlite:///{db_path}")
    Base.metadata.create_all(bind=engine)
    SessionLocal = create_session_factory(engine)
    with SessionLocal() as db:
        doc_id = str(uuid4())
        ver_id = str(uuid4())
        chk_id = str(uuid4())
        ev_id = str(uuid4())
        now = datetime.now(UTC)
        db.add(
            Document(
                document_id=doc_id,
                filename="negated_note.txt",
                file_format="TXT",
                file_size_bytes=120,
                sha256="a" * 64,
                document_type=DocumentType.AMENDMENT.value,
                classification_confidence=0.9,
                classification_method="RULE_BASED",
                authority_rank=60,
                status=ProcessingStatus.COMPLETED.value,
                created_at=now,
            )
        )
        db.add(
            DocumentVersion(
                version_id=ver_id,
                document_id=doc_id,
                version_label="v1.0",
                created_at=now,
            )
        )
        db.add(
            DocumentChunk(
                chunk_id=chk_id,
                document_id=doc_id,
                version_id=ver_id,
                filename="negated_note.txt",
                page_number=1,
                char_start=0,
                char_end=48,
                text="This document does not amend the previous policy.",
            )
        )
        db.add(
            EvidenceRecord(
                evidence_id=ev_id,
                document_id=doc_id,
                version_id=ver_id,
                chunk_id=chk_id,
                page_number=1,
                evidence_text="This document does not amend the previous policy.",
                evidence_sha256="d" * 64,
                evidence_category=EvidenceCategory.AMENDMENT.value,
                extraction_method=ExtractionMethod.RULE_BASED.value,
                confidence_score=0.9,
                created_at=now,
            )
        )
        db.commit()
        res = extract_amendments_from_document(db, doc_id, create_relationships=True)
        assert len(res.amendments) == 0
        rels = db.query(DocumentRelationship).all()
        assert len(rels) == 0
    engine.dispose()
