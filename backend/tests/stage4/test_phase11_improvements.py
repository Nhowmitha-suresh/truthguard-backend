"""Regression tests for Phase 11 benchmark-driven engine improvements."""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.base import Base
from app.database.session import get_db
from app.main import create_app
from app.repositories.documents import find_documents_by_reference
from app.schemas.enums import (
    AbstentionReasonCode,
    ComparisonType,
    DocumentType,
    GraphEdgeType,
    VerificationDecision,
)
from app.schemas.reasoning import ReasoningClassification
from app.services.claim_comparison import compare_claims_by_ids
from app.services.document_classification import classify_document
from app.services.knowledge_graph import build_graph_from_db, to_graph_response
from app.services.temporal_reasoning import resolve_document_effective_date


@pytest.fixture
def phase11_ctx(
    tmp_path: Path,
) -> Generator[tuple[TestClient, sessionmaker[Session], Settings], None, None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    settings = Settings(
        APP_ENV="testing",
        UPLOAD_DIR=tmp_path / "uploads",
        GRAPH_PERSIST_PATH=tmp_path / "graph.json",
        AUTH_REQUIRED=False,
    )
    app = create_app(settings=settings)

    def _override_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as client:
        yield client, session_factory, settings
    app.dependency_overrides.clear()
    engine.dispose()


def _upload_extract_all(
    client: TestClient,
    filename: str,
    content: bytes,
) -> str:
    up = client.post(
        "/api/v1/documents/upload",
        files=[("files", (filename, content, "text/plain"))],
    )
    assert up.status_code == 200
    doc_id = up.json()["items"][0]["document_id"]
    assert client.post(f"/api/v1/documents/{doc_id}/evidence/extract").status_code == 200
    claims_ext = client.post(
        f"/api/v1/documents/{doc_id}/claims/extract",
        json={"use_llm": False},
    )
    assert claims_ext.status_code == 200
    return doc_id


def test_paraphrased_and_table_claim_extraction_with_inline_dates(
    phase11_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, _session_factory, _settings = phase11_ctx
    doc_id = _upload_extract_all(
        client,
        "paraphrased_policy.txt",
        (
            b"Vendor Procurement Policy.\n"
            b"Document Reference: POL-2025-11\n"
            b"Effective Date: 2025-01-01\n"
            b"Clause 3.1: Personnel shall observe a payment period of 30 calendar days "
            b"from invoice approval, valid from 2025-01-01 until 2025-12-31.\n"
            b"| Daily Meal Cap | $75 per day |\n"
        ),
    )

    detail = client.get(f"/api/v1/documents/{doc_id}").json()
    assert detail["metadata"].get("document_ref") == "POL-2025-11"

    claims = client.get(f"/api/v1/documents/{doc_id}/claims").json()["items"]
    non_meta = [
        c for c in claims if not (c["subject"] == "Document" and c["claim_type"] == "DEADLINE")
    ]
    assert len(non_meta) >= 2
    assert any(
        "30" in str(c.get("normalized_value") or c.get("object_value"))
        and c["metadata"].get("valid_from") == "2025-01-01"
        and c["metadata"].get("valid_to") == "2025-12-31"
        for c in non_meta
    )
    assert any("75" in str(c.get("normalized_value") or c.get("object_value")) for c in non_meta)


def test_weighted_classification_and_cross_unit_equivalence(
    phase11_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, session_factory, _settings = phase11_ctx
    cls_res = classify_document(
        "Compliance Audit Summary.\nThis compliance report documents quarterly audit findings."
    )
    assert cls_res.predicted_type == DocumentType.COMPLIANCE_REPORT

    doc_weeks = _upload_extract_all(
        client,
        "policy_weeks.txt",
        (
            b"Corporate Leave Policy.\n"
            b"Effective Date: 2025-01-01\n"
            b"Clause 2.1: Employees are entitled to 2 weeks annual leave per year.\n"
        ),
    )
    doc_days = _upload_extract_all(
        client,
        "policy_days.txt",
        (
            b"Staff Handbook.\n"
            b"Effective Date: 2025-01-01\n"
            b"Clause 5.1: Staff are entitled to 14 days annual leave per year.\n"
        ),
    )
    claims_w = [
        c
        for c in client.get(f"/api/v1/documents/{doc_weeks}/claims").json()["items"]
        if c["subject"] != "Document"
    ]
    claims_d = [
        c
        for c in client.get(f"/api/v1/documents/{doc_days}/claims").json()["items"]
        if c["subject"] != "Document"
    ]
    with session_factory() as db:
        comps = compare_claims_by_ids(
            db,
            [claims_w[0]["claim_id"], claims_d[0]["claim_id"]],
            as_of_date=date(2025, 6, 1),
        )
        assert len(comps) == 1
        assert comps[0].comparison_type == ComparisonType.SEMANTIC_AGREEMENT


def test_retroactive_amendment_doc_ref_and_bitemporal_graph(
    phase11_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, session_factory, _settings = phase11_ctx
    base_id = _upload_extract_all(
        client,
        "remote_base.txt",
        (
            b"Corporate Policy Manual.\n"
            b"Document Reference: POL-REM-01\n"
            b"Effective Date: 2024-01-01\n"
            b"Clause 4.2: Employees are entitled to 2 days per week remote work.\n"
        ),
    )
    amend_id = _upload_extract_all(
        client,
        "retro_amendment.txt",
        (
            b"Retroactive Amendment Notice (Ref: POL-REM-01).\n"
            b"Execution Date: 2025-07-01\n"
            b"Effective Date: 2025-02-01\n"
            b"Clause 4.2 of Policy POL-REM-01 is amended "
            b"from 2 days to 3 days per week remote work.\n"
        ),
    )
    ext = client.post(f"/api/v1/documents/{amend_id}/amendments/extract")
    assert ext.status_code == 200
    assert ext.json()["extracted_count"] >= 1
    am_item = ext.json()["amendments"][0]
    assert am_item["target_document_id"] == base_id
    assert am_item["effective_date"] == "2025-02-01"

    with session_factory() as db:
        matches = find_documents_by_reference(db, "POL-REM-01")
        assert any(d.document_id == base_id for d in matches)
        from app.repositories.documents import get_document_by_id

        amend_doc = get_document_by_id(db, amend_id)
        assert amend_doc is not None
        eff_dt, dt_reasons = resolve_document_effective_date(db, amend_doc)
        assert eff_dt == date(2025, 2, 1)
        assert AbstentionReasonCode.DATE_UNRESOLVED not in dt_reasons

        graph = build_graph_from_db(db)
        pre_view = to_graph_response(graph, valid_at=date(2024, 6, 1))
        assert all(e.relationship_type != GraphEdgeType.AMENDS for e in pre_view.edges)
        post_view = to_graph_response(graph, valid_at=date(2025, 4, 1))
        assert any(
            e.relationship_type in {GraphEdgeType.AMENDS, GraphEdgeType.SUPERSEDES}
            for e in post_view.edges
        )
        past_tx_view = to_graph_response(
            graph, transaction_at=datetime.now(UTC) - timedelta(days=1)
        )
        assert past_tx_view.node_count == 0


def test_missing_evidence_equal_rank_agreement_and_amendment_verification(
    phase11_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, _session_factory, _settings = phase11_ctx
    doc_a = _upload_extract_all(
        client,
        "contract_a.txt",
        (
            b"Employment Contract A.\n"
            b"Effective Date: 2025-01-01\n"
            b"Clause 1.1: Employees are entitled to 20 days annual leave.\n"
        ),
    )
    doc_b = _upload_extract_all(
        client,
        "contract_b.txt",
        (
            b"Master Service Contract B.\n"
            b"Effective Date: 2025-01-01\n"
            b"Clause 1.1: Employees are entitled to 20 days annual leave.\n"
        ),
    )
    doc_conflict = _upload_extract_all(
        client,
        "contract_c.txt",
        (
            b"Employment Contract C.\n"
            b"Effective Date: 2025-01-01\n"
            b"Clause 1.1: Employees are entitled to 15 days annual leave.\n"
        ),
    )

    # 1. Equal-rank agreeing contracts must VERIFY without spurious MULTI_AUTHORITY_CONFLICT
    agree_resp = client.post(
        "/api/v1/verification/run",
        json={
            "query": "How many annual leave days are employees entitled to?",
            "document_ids": [doc_a, doc_b],
            "as_of_date": "2025-06-01",
        },
    )
    assert agree_resp.status_code == 200
    assert agree_resp.json()["decision"] == VerificationDecision.VERIFIED.value
    assert agree_resp.json()["reason_codes"] == []

    # 2. Equal-rank conflicting contracts MUST still escalate to HUMAN_REVIEW_REQUIRED
    conflict_resp = client.post(
        "/api/v1/verification/run",
        json={
            "query": "How many annual leave days are employees entitled to?",
            "document_ids": [doc_a, doc_conflict],
            "as_of_date": "2025-06-01",
        },
    )
    assert conflict_resp.status_code == 200
    assert conflict_resp.json()["decision"] == VerificationDecision.HUMAN_REVIEW_REQUIRED.value
    assert (
        AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT.value in conflict_resp.json()["reason_codes"]
    )

    # 3. Query on uncovered topic (remote work) MUST abstain cleanly, never VERIFIED
    missing_ver = client.post(
        "/api/v1/verification/run",
        json={
            "query": "How many remote work days per week are permitted?",
            "document_ids": [doc_a],
            "as_of_date": "2025-06-01",
        },
    )
    assert missing_ver.status_code == 200
    assert missing_ver.json()["decision"] == VerificationDecision.ABSTAINED.value
    assert AbstentionReasonCode.UNCOVERED_MATERIAL_CLAIM.value in missing_ver.json()["reason_codes"]

    missing_reason = client.post(
        "/api/v1/reasoning/run",
        json={
            "query": "How many remote work days per week are permitted?",
            "document_ids": [doc_a],
            "as_of_date": "2025-06-01",
        },
    )
    assert missing_reason.status_code == 200
    assert (
        missing_reason.json()["classification"]
        == ReasoningClassification.INSUFFICIENT_EVIDENCE.value
    )
    assert missing_reason.json()["abstained"] is True

    # 4. Clean amendment superseding base policy resolves amended value & AMENDMENT_AFFECTED
    base_pol = _upload_extract_all(
        client,
        "leave_base.txt",
        (
            b"Remote Work Policy.\n"
            b"Document Reference: POL-RW-99\n"
            b"Effective Date: 2024-01-01\n"
            b"Clause 4.2: Employees are entitled to 2 days per week remote work.\n"
        ),
    )
    amend_pol = _upload_extract_all(
        client,
        "leave_amend.txt",
        (
            b"Amendment 1 to Policy POL-RW-99.\n"
            b"Effective Date: 2025-03-01\n"
            b"Clause 4.2 of Policy POL-RW-99 is replaced to allow 3 days "
            b"per week remote work (replaces 2 days per week).\n"
        ),
    )
    assert client.post(f"/api/v1/documents/{amend_pol}/amendments/extract").status_code == 200

    sup_ver = client.post(
        "/api/v1/verification/run",
        json={
            "query": "How many remote work days are permitted?",
            "document_ids": [base_pol, amend_pol],
            "as_of_date": "2025-06-01",
        },
    )
    assert sup_ver.status_code == 200
    assert sup_ver.json()["decision"] == VerificationDecision.VERIFIED.value
    assert sup_ver.json()["resolved_value"] == "3"

    sup_reason = client.post(
        "/api/v1/reasoning/run",
        json={
            "query": "How many remote work days are permitted?",
            "document_ids": [base_pol, amend_pol],
            "as_of_date": "2025-06-01",
        },
    )
    assert sup_reason.status_code == 200
    assert sup_reason.json()["classification"] == ReasoningClassification.AMENDMENT_AFFECTED.value
    assert sup_reason.json()["abstained"] is False


def test_paraphrased_inline_effective_and_version_suffix_extraction(
    phase11_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, _session_factory, _settings = phase11_ctx
    doc_id = _upload_extract_all(
        client,
        "corp_notice_policy.txt",
        (
            b"Document Reference: HGS-TERM-01\n"
            b"Effective Date: 2025-01-01\n"
            b"Clause 9.1 - Notice\n"
            b"For operational alignment at Helios Grid Systems Inc. (State of New Albion), "
            b"all divisions are governed by a standard termination notice of 60 days, "
            b"effective 2025-01-01.\n"
            b"Contracting parties (all divisions) have a termination notice of 90 days "
            b"under Version 2.0.\n"
        ),
    )
    claims_resp = client.get(f"/api/v1/documents/{doc_id}/claims")
    assert claims_resp.status_code == 200
    items = [c for c in claims_resp.json()["items"] if c["predicate"] != "effective_date"]
    values = {(c["normalized_value"], c["normalized_unit"]) for c in items}
    assert ("60", "days") in values
    assert ("90", "days") in values

    eff_claim = next(c for c in items if c["normalized_value"] == "60")
    assert eff_claim["metadata"].get("effective_from") == "2025-01-01"
    ver_claim = next(c for c in items if c["normalized_value"] == "90")
    assert ver_claim["metadata"].get("policy_version") == "2.0"


def test_subgroup_divergence_vs_topic_mismatch_and_predicate_alignment(
    phase11_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, session_factory, _settings = phase11_ctx
    doc_emp = _upload_extract_all(
        client,
        "emp_meal_policy.txt",
        (
            b"Document Reference: POL-MEAL-EMP\n"
            b"Effective Date: 2025-01-01\n"
            b"Full-time employees are entitled to $75 per day daily meal allowance.\n"
        ),
    )
    doc_ctr = _upload_extract_all(
        client,
        "ctr_meal_policy.txt",
        (
            b"Document Reference: POL-MEAL-CTR\n"
            b"Effective Date: 2025-01-01\n"
            b"Contractors must adhere to a daily meal allowance of $120 per day.\n"
        ),
    )
    doc_sick = _upload_extract_all(
        client,
        "emp_sick_policy.txt",
        (
            b"Document Reference: POL-SICK-EMP\n"
            b"Effective Date: 2025-01-01\n"
            b"Employees are entitled to 10 days of sick leave.\n"
        ),
    )

    with session_factory() as db:
        emp_id = next(
            c["claim_id"]
            for c in client.get(f"/api/v1/documents/{doc_emp}/claims").json()["items"]
            if c["predicate"] != "effective_date"
        )
        ctr_id = next(
            c["claim_id"]
            for c in client.get(f"/api/v1/documents/{doc_ctr}/claims").json()["items"]
            if c["predicate"] != "effective_date"
        )
        comps = compare_claims_by_ids(db, [emp_id, ctr_id], as_of_date=date(2025, 6, 1))
        assert len(comps) == 1
        assert comps[0].comparison_type == ComparisonType.CONTEXTUAL_DIFFERENCE
        assert comps[0].eligibility.predicates_compatible is True
        assert comps[0].eligibility.units_compatible is True
        assert comps[0].eligibility.subjects_compatible is False

    ver_sub = client.post(
        "/api/v1/verification/run",
        json={
            "query": "What is the daily meal allowance?",
            "document_ids": [doc_emp, doc_ctr],
            "as_of_date": "2025-06-01",
        },
    )
    assert ver_sub.status_code == 200
    assert ver_sub.json()["decision"] == VerificationDecision.VERIFIED.value

    reason_sub = client.post(
        "/api/v1/reasoning/run",
        json={
            "query": "What is the daily meal allowance?",
            "document_ids": [doc_emp, doc_ctr],
            "as_of_date": "2025-06-01",
        },
    )
    assert reason_sub.status_code == 200
    assert reason_sub.json()["classification"] == ReasoningClassification.PARTIALLY_SUPPORTED.value
    assert reason_sub.json()["abstained"] is False

    # Negative: distinct policy topics (meal allowance vs sick leave) MUST abstain
    ver_diff_topic = client.post(
        "/api/v1/verification/run",
        json={
            "query": "Compare employee policies",
            "document_ids": [doc_emp, doc_sick],
            "as_of_date": "2025-06-01",
        },
    )
    assert ver_diff_topic.status_code == 200
    assert ver_diff_topic.json()["decision"] == VerificationDecision.ABSTAINED.value
    assert AbstentionReasonCode.UNSUPPORTED_INFERENCE.value in ver_diff_topic.json()["reason_codes"]


def test_amendment_superseding_with_header_and_supporting_doc_isolation(
    phase11_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, _session_factory, _settings = phase11_ctx
    _base_doc = _upload_extract_all(
        client,
        "bbl_msa.txt",
        (
            b"Document Reference: BBL-MSA-20\n"
            b"Effective Date: 2024-01-01\n"
            b"Clause 3.4: Employees are entitled to $75 per day daily meal cap.\n"
        ),
    )
    amend_doc = _upload_extract_all(
        client,
        "amend_20a.txt",
        (
            b"Amendment 20A to BBL-MSA-20\n"
            b"Document Reference: BBL-AMD-20A\n"
            b"Effective Date: 2025-03-01\n"
            b"Clause 3.4 \xc2\xb7 Amendment Provision\n"
            b"Amendment No. 1 hereby amends Clause 3.4 of BBL-MSA-20, "
            b"superseding 75 USD with 120 USD for daily meal cap effective 2025-03-01.\n"
        ),
    )
    ext = client.post(f"/api/v1/documents/{amend_doc}/amendments/extract")
    assert ext.status_code == 200
    data = ext.json()
    assert data["persisted_count"] == 1
    assert data["flags"] == []
    assert data["amendments"][0]["original_value"] == "75"
    assert data["amendments"][0]["new_value"] == "120"
    assert data["relationships_created"] == 1

    # Descriptive supporting evidence mention must NOT be extracted as an AmendmentRecord
    sup_email = _upload_extract_all(
        client,
        "supporting_approval_email.txt",
        (
            b"Document Type: Supporting Evidence\n"
            b"Attachment A - Proof of Completion and Approval\n"
            b"Document Reference: SUP-EMAIL-20\n"
            b"Effective Date: 2025-03-02\n"
            b"Supporting evidence approval email confirming Amendment 20A.\n"
        ),
    )
    assert client.get(f"/api/v1/documents/{sup_email}").json()["document_type"] == (
        DocumentType.SUPPORTING_EVIDENCE.value
    )
    sup_ext = client.post(f"/api/v1/documents/{sup_email}/amendments/extract")
    assert sup_ext.status_code == 200
    assert sup_ext.json()["persisted_count"] == 0

    # Negative: genuine vague enacting amendment still preserves blocking flags
    vague_doc = _upload_extract_all(
        client,
        "vague_incomplete_amendment.txt",
        (
            b"Document Reference: VAGUE-AMD-1\n"
            b"Amends the company policy without specifying clause or date.\n"
        ),
    )
    vague_ext = client.post(f"/api/v1/documents/{vague_doc}/amendments/extract")
    assert vague_ext.status_code == 200
    assert vague_ext.json()["persisted_count"] == 1
    assert "SCOPE_VAGUE" in vague_ext.json()["flags"]
    assert "TARGET_UNRESOLVED" in vague_ext.json()["flags"]
    assert vague_ext.json()["relationships_created"] == 0


def test_clarify_amendment_resolves_equal_rank_conflict_but_never_higher_authority(
    phase11_ctx: tuple[TestClient, sessionmaker[Session], Settings],
) -> None:
    client, _session_factory, _settings = phase11_ctx
    pol_a = _upload_extract_all(
        client,
        "hgs_pol_a.txt",
        (
            b"Document Reference: HGS-POL-18A\n"
            b"Effective Date: 2024-01-01\n"
            b"Clause 4.1: All engagements are governed by a standard payment period of 30 days.\n"
        ),
    )
    pol_b = _upload_extract_all(
        client,
        "hgs_pol_b.txt",
        (
            b"Document Reference: HGS-POL-18B\n"
            b"Effective Date: 2024-01-01\n"
            b"Clause 4.1: Vendor invoices must observe a payment period of 45 days.\n"
        ),
    )
    # Unresolved equal-rank conflict without amendment -> HUMAN_REVIEW_REQUIRED
    pre_ver = client.post(
        "/api/v1/verification/run",
        json={
            "query": "What is the governing payment period?",
            "document_ids": [pol_a, pol_b],
            "as_of_date": "2025-06-01",
        },
    )
    assert pre_ver.status_code == 200
    assert pre_ver.json()["decision"] == VerificationDecision.HUMAN_REVIEW_REQUIRED.value

    clarify_doc = _upload_extract_all(
        client,
        "hgs_clarify_18.txt",
        (
            b"Amendment No. 18 Resolving Conflict\n"
            b"Document Reference: HGS-AMD-18\n"
            b"Effective Date: 2025-01-01\n"
            b"Clause 4.1 \xc2\xb7 Amendment Provision\n"
            b"Amendment No. 18 hereby amends HGS-POL-18A Clause 4.1 to clarify and standardize "
            b"payment period at 60 days, effective 2025-01-01.\n"
        ),
    )
    clarify_ext = client.post(f"/api/v1/documents/{clarify_doc}/amendments/extract")
    assert clarify_ext.status_code == 200
    assert clarify_ext.json()["flags"] == []

    post_ver = client.post(
        "/api/v1/verification/run",
        json={
            "query": "What is the governing payment period?",
            "document_ids": [pol_a, pol_b, clarify_doc],
            "as_of_date": "2025-06-01",
        },
    )
    assert post_ver.status_code == 200
    assert post_ver.json()["decision"] == VerificationDecision.VERIFIED.value
    assert post_ver.json()["resolved_value"] == "60"

    post_reason = client.post(
        "/api/v1/reasoning/run",
        json={
            "query": "What is the governing payment period?",
            "document_ids": [pol_a, pol_b, clarify_doc],
            "as_of_date": "2025-06-01",
        },
    )
    assert post_reason.status_code == 200
    assert post_reason.json()["classification"] == ReasoningClassification.AMENDMENT_AFFECTED.value
    assert post_reason.json()["abstained"] is False

    # Higher-authority Regulation MUST NOT be overridden by company policy clarification amendment
    reg_doc = _upload_extract_all(
        client,
        "statutory_payment_regulation.txt",
        (
            b"Government Gazette - Regulatory Directive (Ref: REG-PAY-18)\n"
            b"Issued by the Regulator. Statutory Order.\n"
            b"Effective Date: 2024-01-01\n"
            b"Vendor invoices must observe a payment period of 30 days.\n"
        ),
    )
    reg_meta = client.get(f"/api/v1/documents/{reg_doc}").json()
    assert reg_meta["document_type"] == DocumentType.REGULATORY.value
    reg_reason = client.post(
        "/api/v1/reasoning/run",
        json={
            "query": "What is the governing payment period?",
            "document_ids": [pol_a, reg_doc, clarify_doc],
            "as_of_date": "2025-06-01",
        },
    )
    assert reg_reason.status_code == 200
    assert reg_reason.json()["classification"] == ReasoningClassification.CONTRADICTED.value
