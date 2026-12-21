"""Regression tests covering approved Issues 1-6 fixes and Ruff-verified services."""

from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database.base import Base
from app.database.models import AuditEvent, EvidenceRecord, HumanReviewCase, VerificationRecord
from app.database.session import create_engine_for_url, create_session_factory, get_db
from app.main import create_app
from app.schemas.enums import AmendmentFlag, DocumentType, VerificationDecision
from app.services.evidence_extraction import validate_evidence_span


@pytest.fixture
def stage9_ctx(
    tmp_path: Path,
) -> Generator[tuple[TestClient, sessionmaker[Session], Settings], None, None]:
    db_file = tmp_path / "stage9_regression.db"
    settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{db_file}",
        UPLOAD_DIR=tmp_path / "uploads",
        GRAPH_PERSIST_PATH=tmp_path / "graph_cache.json",
    )
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    engine = create_engine_for_url(settings.DATABASE_URL)
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = create_session_factory(engine)

    def override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app(settings)
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, TestingSessionLocal, settings
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _make_pdf(lines: list[str]) -> bytes:
    pdf = pymupdf.open()
    page = pdf.new_page()
    y = 60
    for line in lines:
        page.insert_text((50, y), line)
        y += 16
    raw = pdf.tobytes()
    pdf.close()
    return raw


def _make_docx(paragraphs: list[str]) -> bytes:
    doc = DocxDocument()
    for para in paragraphs:
        doc.add_paragraph(para)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_issue1_duplicate_upload_counts_audit_and_no_workflow(stage9_ctx) -> None:
    """Duplicates increment duplicate_count, keep uploaded_count=0, skip workflow, and audit."""
    client, SessionLocal, _ = stage9_ctx
    content = (
        b"Remote Work Policy HR-POL-901.\n"
        b"Effective Date: 2025-01-01.\n"
        b"Employees may work remotely 2 days per week."
    )

    first = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files={"files": ("policy_orig.txt", content, "text/plain")},
    )
    assert first.status_code == 200
    f_body = first.json()
    assert f_body["uploaded_count"] == 1
    assert f_body["duplicate_count"] == 0
    assert f_body["failed_count"] == 0
    assert f_body["items"][0]["is_duplicate"] is False
    assert f_body["items"][0]["workflow_id"] is not None

    dup = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files=[
            ("files", ("policy_dup.txt", content, "text/plain")),
            (
                "files",
                (
                    "new_extra.txt",
                    (b"Travel and Expense Policy.\nEmployees must submit receipts within 14 days."),
                    "text/plain",
                ),
            ),
            ("files", ("invalid.exe", b"bad", "application/octet-stream")),
        ],
    )
    assert dup.status_code == 200
    d_body = dup.json()
    assert d_body["uploaded_count"] == 1
    assert d_body["duplicate_count"] == 1
    assert d_body["failed_count"] == 1
    dup_item = next(i for i in d_body["items"] if i["filename"] == "policy_dup.txt")
    assert dup_item["is_duplicate"] is True
    assert dup_item["workflow_id"] is None
    assert dup_item["document_id"] == f_body["items"][0]["document_id"]

    with SessionLocal() as db:
        audits = list(
            db.scalars(
                select(AuditEvent).where(
                    AuditEvent.entity_id == dup_item["document_id"],
                    AuditEvent.action == "DOCUMENT_UPLOADED",
                )
            ).all()
        )
        assert len(audits) == 2
        assert any(bool((ev.payload or {}).get("is_duplicate")) for ev in audits)


def test_issue2_metadata_extraction_and_policy_classification(stage9_ctx) -> None:
    """Travel Expense & InfoSec headers extract metadata/dates without fabricating missing."""
    client, _, _ = stage9_ctx

    infosec_pdf = _make_pdf(
        [
            "Information Security and Confidentiality Policy",
            "Document ID: IT-POL-006 | Issued: 15 March 2024 | Effective: 1 April 2024",
            "Authority: Chief Information",
            "Security Officer",
            "1. Scope",
            "This policy applies to all permanent employees and contractors handling records.",
            "2. Data handling",
            "Employees must encrypt confidential records stored on portable media.",
        ]
    )
    travel_docx = _make_docx(
        [
            "Travel and Expense Policy",
            "Document ID: FIN-POL-011",
            "Issued: 10 February 2024",
            "Effective: 1 March 2024",
            "Authority: Chief Financial Officer",
            "1. Scope",
            "This policy applies to reimbursable business travel and meal expenses.",
            "4. Approval and records",
            "Managers must approve travel expense claims exceeding 500 USD.",
        ]
    )
    untyped_txt = b"General office note reminding teams to label shared folders neatly."

    up = client.post(
        "/api/v1/documents/upload?auto_process=false",
        files=[
            ("files", ("07_Information_Security_Policy.pdf", infosec_pdf, "application/pdf")),
            (
                "files",
                (
                    "08_Travel_Expense_Policy.docx",
                    travel_docx,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            ),
            ("files", ("note.txt", untyped_txt, "text/plain")),
        ],
    )
    assert up.status_code == 200
    items = {item["filename"]: item["document_id"] for item in up.json()["items"]}

    infosec_detail = client.get(
        f"/api/v1/documents/{items['07_Information_Security_Policy.pdf']}"
    ).json()
    assert infosec_detail["document_type"] == DocumentType.ORIGINAL_POLICY.value
    assert infosec_detail["authority_rank"] == 50
    assert infosec_detail["effective_date"] == "2024-04-01"
    assert infosec_detail["metadata"]["document_ref"] == "IT-POL-006"
    assert infosec_detail["metadata"]["publication_date"] == "2024-03-15"
    assert infosec_detail["metadata"]["authority"] == "Chief Information Security Officer"

    travel_detail = client.get(f"/api/v1/documents/{items['08_Travel_Expense_Policy.docx']}").json()
    assert travel_detail["document_type"] == DocumentType.ORIGINAL_POLICY.value
    assert travel_detail["authority_rank"] == 50
    assert travel_detail["effective_date"] == "2024-03-01"
    assert travel_detail["metadata"]["document_ref"] == "FIN-POL-011"
    assert travel_detail["metadata"]["publication_date"] == "2024-02-10"
    assert travel_detail["metadata"]["authority"] == "Chief Financial Officer"

    note_detail = client.get(f"/api/v1/documents/{items['note.txt']}").json()
    assert note_detail["document_type"] == DocumentType.UNKNOWN.value
    assert note_detail["authority_rank"] == 0
    assert note_detail["effective_date"] is None


def test_issue3_claim_extraction_excludes_headings_and_metadata_pdf_and_docx(stage9_ctx) -> None:
    """Headings stay unjoined in PDFs and titles/headings/pure metadata dates emit no claims."""
    client, SessionLocal, _ = stage9_ctx

    pdf_bytes = _make_pdf(
        [
            "Information Security and Confidentiality Policy",
            "Document ID: IT-POL-006 | Issued: 15 March 2024 | Effective: 1 April 2024",
            "Effective Date: 2024-04-01.",
            "1. Data handling",
            "Employees must classify confidential records before external transmission.",
            "2. Access control",
            "Users must enable multi-factor authentication on all accounts.",
        ]
    )
    docx_bytes = _make_docx(
        [
            "Travel and Expense Policy",
            "Effective Date: 2024-03-01.",
            "It is effective from 1 March 2024.",
            "4. Approval and records",
            "Managers must approve travel expenses within 5 days.",
        ]
    )

    up = client.post(
        "/api/v1/documents/upload?auto_process=false",
        files=[
            ("files", ("infosec.pdf", pdf_bytes, "application/pdf")),
            (
                "files",
                (
                    "travel.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            ),
        ],
    )
    assert up.status_code == 200
    doc_ids = {item["filename"]: item["document_id"] for item in up.json()["items"]}

    for fname, doc_id in doc_ids.items():
        assert client.post(f"/api/v1/documents/{doc_id}/evidence/extract").status_code == 200
        claims_resp = client.post(f"/api/v1/documents/{doc_id}/claims/extract")
        assert claims_resp.status_code == 200
        claims = claims_resp.json()["items"]
        assert len(claims) >= 1, f"Expected policy claims for {fname}"
        for claim in claims:
            assert claim["predicate"] != "effective_date"
            assert not claim["subject"].startswith(
                ("1.", "2.", "4.", "Data handling", "Access control", "Approval and records")
            )

    with SessionLocal() as db:
        evs = list(db.scalars(select(EvidenceRecord)).all())
        assert evs
        for ev in evs:
            if ev.chunk is not None:
                assert validate_evidence_span(
                    ev.chunk.text,
                    ev.evidence_text,
                    ev.chunk.char_start,
                    ev.start_offset,
                    ev.end_offset,
                )


def test_issue4_issue5_zero_amendments_and_hr_pol_017_resolution(stage9_ctx) -> None:
    """Zero-amendment lineage succeeds cleanly and HR-POL-017 amendment resolves unambiguously."""
    client, _, _ = stage9_ctx

    legacy_txt = (
        b"Remote Work Policy\nDocument ID: HR-LEGACY-01\nEffective Date: 2024-01-01.\n"
        b"Clause 4.2: Employees may work remotely up to 1 day per week."
    )
    target_pdf = _make_pdf(
        [
            "Remote Work Policy",
            "Document ID: HR-POL-017 | Version: 1.0 | Effective: 1 January 2025",
            "Clause 4.2: Eligible permanent employees may work remotely up to 2 days per week.",
        ]
    )
    amend_pdf = _make_pdf(
        [
            "Policy Amendment Notice",
            "Document ID: HR-AMD-01 | Effective: 1 January 2026 | Authority: HR Director",
            "This amendment amends Clause 4.2 of Remote Work Policy HR-POL-017, Version 1.0.",
            "2. Replacement wording",
            "With effect from 1 January 2026, eligible permanent employees may work",
            "remotely up to 3 days per calendar week.",
            "Replaced provision: Employees may work remotely up to 2 days per week",
            "(superseded from 1 January 2026).",
        ]
    )
    ambiguous_amd = _make_pdf(
        [
            "Policy Amendment Notice",
            "Document ID: HR-AMD-99 | Effective: 1 February 2026",
            "This amendment amends Clause 4.2 of Remote Work Policy.",
        ]
    )
    standalone_pdf = _make_pdf(
        [
            "Data Retention Policy",
            "Document ID: IT-POL-020 | Effective: 1 January 2025",
            "Clause 1.1: Audit records shall be retained for 7 years.",
        ]
    )

    up = client.post(
        "/api/v1/documents/upload?auto_process=false",
        files=[
            ("files", ("remote_work_policy.txt", legacy_txt, "text/plain")),
            ("files", ("01_Remote_Work_Policy_v1.pdf", target_pdf, "application/pdf")),
            ("files", ("03_Remote_Work_Amendment_01.pdf", amend_pdf, "application/pdf")),
            ("files", ("04_Ambiguous_Amendment.pdf", ambiguous_amd, "application/pdf")),
            ("files", ("10_Data_Retention_Policy.pdf", standalone_pdf, "application/pdf")),
        ],
    )
    assert up.status_code == 200
    docs = {item["filename"]: item["document_id"] for item in up.json()["items"]}

    for doc_id in docs.values():
        assert client.post(f"/api/v1/documents/{doc_id}/evidence/extract").status_code == 200
        assert client.post(f"/api/v1/documents/{doc_id}/claims/extract").status_code == 200

    # Zero-amendment document lineage (Issue 4 backend contract)
    zero_lineage = client.get(
        f"/api/v1/amendments/documents/{docs['10_Data_Retention_Policy.pdf']}/lineage"
    )
    assert zero_lineage.status_code == 200
    zl_body = zero_lineage.json()
    assert zl_body["total_steps"] == 0
    assert zl_body["lineage_steps"] == []
    assert zl_body["unresolved_amendments"] == []
    assert zl_body["document_effective_date"] == "2025-01-01"

    # Unambiguous HR-POL-017 amendment resolution (Issue 5)
    am_resp = client.post(
        f"/api/v1/documents/{docs['03_Remote_Work_Amendment_01.pdf']}/amendments/extract"
    )
    assert am_resp.status_code == 200
    am_body = am_resp.json()
    assert am_body["relationships_created"] >= 1
    assert len(am_body["amendments"]) == 1
    am_item = am_body["amendments"][0]
    assert am_item["target_document_id"] == docs["01_Remote_Work_Policy_v1.pdf"]
    assert am_item["target_clause"] == "4.2"
    assert am_item["effective_date"] == date(2026, 1, 1).isoformat()
    assert am_item["new_value"] == "3"
    assert am_item["flags"] == []

    # Ambiguous amendment referencing "Remote Work Policy" matches multiple docs -> unresolved
    amb_resp = client.post(
        f"/api/v1/documents/{docs['04_Ambiguous_Amendment.pdf']}/amendments/extract"
    )
    assert amb_resp.status_code == 200
    amb_body = amb_resp.json()
    assert amb_body["relationships_created"] == 0
    assert len(amb_body["amendments"]) == 1
    assert amb_body["amendments"][0]["target_document_id"] is None
    assert AmendmentFlag.TARGET_UNRESOLVED.value in amb_body["amendments"][0]["flags"]


def test_issue6_verification_idempotency_concurrent_and_non_contradiction(stage9_ctx) -> None:
    """Identical verification requests reuse 1 record; NO_EVIDENCE is not contradiction."""
    client, SessionLocal, _ = stage9_ctx

    up = client.post(
        "/api/v1/documents/upload?auto_process=false",
        files=[
            (
                "files",
                (
                    "leave_policy.txt",
                    b"Company Policy. Policy statement.\nEffective Date: 2025-01-01.\n"
                    b"Clause 2.1: Employees are entitled to 20 days annual leave per year.",
                    "text/plain",
                ),
            ),
            (
                "files",
                (
                    "empty_memo.txt",
                    b"General informational reminder without quantitative rules or obligations.",
                    "text/plain",
                ),
            ),
        ],
    )
    doc_ids = {item["filename"]: item["document_id"] for item in up.json()["items"]}
    doc_id = doc_ids["leave_policy.txt"]
    empty_doc_id = doc_ids["empty_memo.txt"]
    assert client.post(f"/api/v1/documents/{doc_id}/evidence/extract").status_code == 200
    assert client.post(f"/api/v1/documents/{doc_id}/claims/extract").status_code == 200

    no_ev_payload = {
        "query": "What is the probation period under company policy?",
        "document_ids": [empty_doc_id],
        "as_of_date": "2025-06-01",
    }
    first = client.post("/api/v1/verification/run", json=no_ev_payload)
    assert first.status_code == 200
    first_data = first.json()
    assert first_data["decision"] == VerificationDecision.ABSTAINED.value
    assert first_data["primary_abstention_reason"] == "NO_EVIDENCE"
    assert first_data["gate_summary"]["contradiction_confirmed"] is False

    # Repeat sequential with extra whitespace/case normalization -> identical verification_id
    second = client.post(
        "/api/v1/verification/run",
        json={
            **no_ev_payload,
            "query": "  what is the   probation period under company policy? ",
        },
    )
    assert second.status_code == 200
    assert second.json()["verification_id"] == first_data["verification_id"]

    # Concurrent identical requests -> single VerificationRecord + single HumanReviewCase if any
    fresh_payload = {
        "query": "Do employees receive 20 days annual leave?",
        "document_ids": [doc_id],
        "as_of_date": "2025-06-01",
    }

    import threading

    barrier = threading.Barrier(4)

    def _call() -> str:
        barrier.wait(timeout=10)
        res = client.post("/api/v1/verification/run", json=fresh_payload)
        assert res.status_code == 200
        return res.json()["verification_id"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(lambda _: _call(), range(4)))
    assert len(set(ids)) == 1

    with SessionLocal() as db:
        rows = list(db.scalars(select(VerificationRecord)).all())
        assert len(rows) == 2
        reviews = list(db.scalars(select(HumanReviewCase)).all())
        assert len(reviews) <= len(rows)
