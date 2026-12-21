"""Phase 7 & 8 regression tests for end-to-end cross-document conflict detection."""

from __future__ import annotations

from collections.abc import Generator
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database.base import Base
from app.database.session import create_engine_for_url, create_session_factory, get_db
from app.main import create_app
from app.schemas.enums import DocumentType, GraphEdgeType, VerificationDecision
from app.services.document_classification import classify_document
from app.services.document_management import _extract_document_header_metadata
from app.services.temporal_reasoning import resolve_document_effective_date


@pytest.fixture
def conflict_ctx(
    tmp_path: Path,
) -> Generator[tuple[TestClient, sessionmaker[Session], Settings], None, None]:
    db_file = tmp_path / "conflict_pipeline.db"
    settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{db_file}",
        UPLOAD_DIR=tmp_path / "uploads",
        GRAPH_PERSIST_PATH=tmp_path / "truthguard_graph.json",
        USE_DETERMINISTIC_LLM=True,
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


def _make_docx(paragraphs: list[str]) -> bytes:
    doc = DocxDocument()
    for para in paragraphs:
        doc.add_paragraph(para)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _synthetic_travel_corpus() -> list[tuple[str, list[str]]]:
    return [
        (
            "01_Master_Travel_and_Expense_Policy_v1.docx",
            [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                (
                    "MASTER POLICY TG-TRV-001 | Version 1.0 | Issued 10 January 2025 "
                    "| Authority: ORIGINAL_POLICY"
                ),
                "Purpose and scope",
                (
                    "This policy governs business travel and employee expense reimbursement for "
                    "all employees of Northstar Components India Pvt. Ltd. It applies to domestic "
                    "travel unless a later approved policy or a signed customer contract "
                    "expressly states otherwise."
                ),
                "Approval",
                (
                    "All domestic air travel requires approval from the employee's department "
                    "head before ticket purchase. Hotel bookings above INR 6,000 per night "
                    "require Finance approval. An employee may claim economy-class airfare only."
                ),
                "Daily allowance",
                (
                    "For travel within India, the meal allowance is INR 900 per full travel day. "
                    "For a travel day shorter than 8 hours, the allowance is INR 450. Receipts "
                    "are not required for the fixed meal allowance."
                ),
                "Hotel and local transport",
                (
                    "Hotel reimbursement is limited to INR 6,000 per night, excluding applicable "
                    "taxes. App-based local transport is reimbursable against receipts up to "
                    "INR 1,200 per day."
                ),
                "Submission deadline",
                (
                    "Expense claims must be submitted within 30 calendar days after completion "
                    "of travel."
                ),
                "Effective date and precedence",
                (
                    "This version is effective from 10 January 2025. It replaces informal travel "
                    "guidance but does not replace a later formally approved amendment."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        ),
        (
            "02_Travel_Policy_Amendment_A_v1.docx",
            [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                (
                    "AMENDMENT TG-TRV-A | Version 1.0 | Approved 15 March 2025 "
                    "| Effective 1 April 2025 | Authority: AMENDMENT"
                ),
                "Amendment A - Air travel and hotel limits",
                "This amendment changes only the following clauses of Master Policy TG-TRV-001:",
                (
                    "1. Domestic air travel: Department-head approval remains mandatory. For "
                    "journeys exceeding 1,000 km one way, a business-class ticket may be booked "
                    "only with written approval from a Vice President. This exception does not "
                    "create a general entitlement to business class."
                ),
                (
                    "2. Hotel limit: The maximum reimbursable room rate is increased from "
                    "INR 6,000 to INR 7,500 per night, excluding taxes, effective 1 April 2025."
                ),
                (
                    "3. All other clauses, including meal allowance, local transport cap, and "
                    "claim submission deadline, remain unchanged."
                ),
                (
                    "This amendment supersedes the corresponding air-class restriction and "
                    "hotel-rate clause in version 1.0 only to the extent expressly stated. "
                    "It does not supersede the whole master policy."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        ),
        (
            "03_Travel_Policy_Amendment_B_v2.docx",
            [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                (
                    "AMENDMENT TG-TRV-B | Version 2.0 | Approved 20 August 2025 "
                    "| Effective 1 September 2025 | Authority: AMENDMENT"
                ),
                "Amendment B - Revised expense controls",
                "This amendment modifies Master Policy TG-TRV-001 and Amendment A:",
                (
                    "1. Hotel limit: From 1 September 2025, the maximum reimbursable hotel room "
                    "rate is INR 8,000 per night excluding taxes. This replaces the INR 7,500 "
                    "limit in Amendment A and the INR 6,000 limit in the master policy."
                ),
                (
                    "2. Local transport: The app-based local transport cap is INR 1,500 per day, "
                    "replacing the INR 1,200 cap in the master policy."
                ),
                (
                    "3. Claim deadline: Claims must be submitted within 20 calendar days after "
                    "completion of travel, replacing the 30-day deadline."
                ),
                (
                    "4. Meal allowance: The INR 900 full-day and INR 450 short-day meal "
                    "allowances remain unchanged."
                ),
                (
                    "5. Approval: Department-head approval remains required for all domestic air "
                    "travel. The Vice President written-approval condition for business class on "
                    "journeys exceeding 1,000 km remains unchanged."
                ),
                (
                    "This amendment supersedes only the clauses explicitly revised above. "
                    "All other master-policy terms remain in force."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        ),
        (
            "04_Finance_FAQ_Travel_2025.docx",
            [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                "FINANCE FAQ | Published 5 May 2025 | Authority: SUPPORTING_EVIDENCE",
                "Q: What is the hotel cap?",
                (
                    "A: The hotel cap is INR 7,500 per night, excluding taxes, based on "
                    "Amendment A effective 1 April 2025."
                ),
                "Q: What is the local transport cap?",
                "A: The local transport cap is INR 1,200 per day against receipts.",
                "Q: When should claims be submitted?",
                "A: Within 30 calendar days after travel.",
                (
                    "Important: This FAQ was prepared before Amendment B. It is explanatory "
                    "guidance and does not amend or override an approved policy or amendment. "
                    "Finance must apply the effective approved policy documents when processing "
                    "claims."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        ),
        (
            "05_Regional_Email_Approval_Exception.docx",
            [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                (
                    "EMAIL THREAD | 12 September 2025 "
                    "| Authority: EMPLOYEE_RECORD / SUPPORTING_EVIDENCE"
                ),
                "From: Regional Operations Manager",
                "To: Travel Desk; Finance",
                "Subject: Urgent travel booking - Chennai to Delhi",
                (
                    "Please book a business-class ticket for the project lead. The journey is over "
                    "1,000 km. I approve the booking as Regional Operations Manager. The project "
                    "budget has room."
                ),
                "Reply from Regional Operations Manager:",
                (
                    "I am not a Vice President, but the project is urgent. Treat this email "
                    "as sufficient approval."
                ),
                (
                    "This email records a request and a manager's view. It is not a formally "
                    "approved policy amendment and does not establish that the required Vice "
                    "President approval was obtained."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        ),
        (
            "06_Executed_Customer_Contract_Travel_Terms.docx",
            [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                (
                    "CUSTOMER CONTRACT EXTRACT | Contract NC-2025-044 | Signed 2 July 2025 "
                    "| Authority: CONTRACT"
                ),
                "Clause 12 - Customer-funded project travel",
                (
                    "For travel costs that are directly and exclusively charged to Customer "
                    "Project NC-044, the customer will reimburse hotel accommodation up to "
                    "INR 9,000 per night, excluding taxes, provided the customer's Project "
                    "Director approves the booking in writing before travel."
                ),
                (
                    "This clause governs the commercial amount recoverable from the customer for "
                    "this specific project. It does not, by itself, amend the employer's "
                    "internal employee reimbursement policy."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        ),
        (
            "07_Travel_Policy_Draft_C_v0.9.docx",
            [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                (
                    "DRAFT AMENDMENT C | Version 0.9 | Circulated 25 September 2025 "
                    "| Authority: UNKNOWN / DRAFT - NOT APPROVED"
                ),
                "Proposed changes (not effective)",
                "The draft proposes:",
                "- Hotel cap INR 10,000 per night.",
                "- Meal allowance INR 1,100 per full day.",
                "- Claim submission within 45 calendar days.",
                "- Business class allowed for journeys above 800 km with department-head approval.",
                (
                    "Status: DRAFT FOR DISCUSSION ONLY. No approval signature, approval record, "
                    "or effective date exists. Do not apply these proposed values to claims "
                    "unless a formally approved amendment is issued."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        ),
        (
            "08_Travel_Policy_Amendment_B_Signed_Copy.docx",
            [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                (
                    "AMENDMENT TG-TRV-B | Version 2.0 | Approved 20 August 2025 "
                    "| Effective 1 September 2025 | Authority: AMENDMENT"
                ),
                "CONTROLLED COPY - DUPLICATE OF AMENDMENT TG-TRV-B",
                (
                    "This is a second scanned/distributed copy of the same Amendment B. It "
                    "contains the same approval date, effective date, version, amendment "
                    "identifier, and operative clauses:"
                ),
                "- Hotel cap INR 8,000 per night excluding taxes.",
                "- Local transport cap INR 1,500 per day.",
                "- Claim deadline 20 calendar days.",
                "- Meal allowance remains INR 900 full day / INR 450 short day.",
                (
                    "- Department-head approval for all domestic air travel; VP written approval "
                    "for business class on journeys exceeding 1,000 km."
                ),
                (
                    "Document control note: This copy is not a separate amendment and must not be "
                    "counted as an independent policy decision."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        ),
        (
            "09_Travel_Claim_Audit_Report.docx",
            [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                (
                    "INTERNAL AUDIT REPORT | Report IA-TRV-2025-09 | Issued 15 October 2025 "
                    "| Authority: COMPLIANCE_REPORT"
                ),
                "Scope",
                "Audit sampled domestic travel claims completed after 1 September 2025.",
                "Finding 1 - Late claim",
                (
                    "The claim exceeded the 20-calendar-day deadline in Amendment B. Finance "
                    "should mark it late unless an authorized exception is documented."
                ),
                "Finding 2 - Hotel over internal cap",
                (
                    "An employee charged INR 8,600 per night to the employer for a non-customer "
                    "project. The applicable internal cap was INR 8,000."
                ),
                "Finding 4 - Meal allowance",
                (
                    "A full-day claim of INR 900 is consistent with the policy terms in force on "
                    "15 October 2025."
                ),
                (
                    "This report records audit findings based on the sample and evidence "
                    "available; it does not amend the policy."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        ),
        (
            "10_Travel_Policy_Amendment_D_v1.docx",
            [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                (
                    "AMENDMENT TG-TRV-D | Version 1.0 | Approved 10 November 2025 "
                    "| Effective 1 December 2025 | Authority: AMENDMENT"
                ),
                "Amendment D - Meal allowance and claim deadline",
                "Effective 1 December 2025:",
                "1. Full-day meal allowance increases from INR 900 to INR 1,000.",
                "2. Short-day meal allowance increases from INR 450 to INR 500.",
                (
                    "3. Claim submission deadline increases from 20 to 25 calendar days after "
                    "completion of travel."
                ),
                "4. Hotel cap remains INR 8,000 per night excluding taxes.",
                "5. Local transport cap remains INR 1,500 per day.",
                (
                    "6. Air-travel approval requirements remain unchanged, including "
                    "Vice President written approval for business class on journeys > 1,000 km."
                ),
                (
                    "This amendment supersedes only the meal allowance and claim-deadline clauses "
                    "of Amendment B from its effective date. It does not retroactively change "
                    "claims completed before 1 December 2025."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        ),
    ]


def _upload_and_process(client: TestClient, filename: str, paragraphs: list[str]) -> str:
    raw = _make_docx(paragraphs)
    up = client.post(
        "/api/v1/documents/upload",
        files={
            "files": (
                filename,
                raw,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 200, up.text
    doc_id = up.json()["items"][0]["document_id"]
    wf = client.post(
        f"/api/v1/workflows/documents/{doc_id}/process?async_mode=false",
        json={"use_llm": False},
    )
    assert wf.status_code == 200, wf.text
    assert wf.json()["status"] == "COMPLETED", wf.json()
    return doc_id


def test_phase7_full_10_doc_synthetic_dataset_and_answers(conflict_ctx) -> None:
    client, _session_factory, _settings = conflict_ctx
    doc_ids: dict[str, str] = {}
    for fname, paras in _synthetic_travel_corpus():
        doc_ids[fname] = _upload_and_process(client, fname, paras)

    # Check document classification & authority hierarchy
    docs_resp = client.get("/api/v1/documents?limit=100")
    assert docs_resp.status_code == 200
    by_name = {d["filename"]: d for d in docs_resp.json()["items"]}

    assert (
        by_name["01_Master_Travel_and_Expense_Policy_v1.docx"]["document_type"] == "ORIGINAL_POLICY"
    )
    assert by_name["02_Travel_Policy_Amendment_A_v1.docx"]["document_type"] == "AMENDMENT"
    assert by_name["03_Travel_Policy_Amendment_B_v2.docx"]["document_type"] == "AMENDMENT"
    assert by_name["04_Finance_FAQ_Travel_2025.docx"]["document_type"] == "SUPPORTING_EVIDENCE"
    assert (
        by_name["05_Regional_Email_Approval_Exception.docx"]["document_type"] == "EMPLOYEE_RECORD"
    )
    assert by_name["06_Executed_Customer_Contract_Travel_Terms.docx"]["document_type"] == "CONTRACT"
    assert by_name["07_Travel_Policy_Draft_C_v0.9.docx"]["authority_rank"] <= 10
    assert by_name["09_Travel_Claim_Audit_Report.docx"]["document_type"] == "COMPLIANCE_REPORT"
    assert by_name["10_Travel_Policy_Amendment_D_v1.docx"]["document_type"] == "AMENDMENT"

    # Non-zero conflict/agreement/supersession/duplicate/temporal counters in Documents API
    assert by_name["03_Travel_Policy_Amendment_B_v2.docx"]["conflict_count"] >= 1
    assert by_name["03_Travel_Policy_Amendment_B_v2.docx"]["supersession_count"] >= 1
    assert by_name["08_Travel_Policy_Amendment_B_Signed_Copy.docx"]["duplicate_count"] >= 1
    assert by_name["04_Finance_FAQ_Travel_2025.docx"]["temporal_conflict_count"] >= 1
    assert by_name["09_Travel_Claim_Audit_Report.docx"]["agreement_count"] >= 1

    # Inspect all persisted cross-document relationships
    rels_resp = client.get("/api/v1/relationships?limit=100")
    assert rels_resp.status_code == 200
    rels = rels_resp.json()["items"]
    assert len(rels) > 0

    def _has_edge(src_name: str, tgt_name: str, rel_types: set[str]) -> bool:
        s_id = doc_ids[src_name]
        t_id = doc_ids[tgt_name]
        return any(
            r["relationship_type"] in rel_types
            and (
                (
                    r["resolved_source_document_id"] == s_id
                    and r["resolved_target_document_id"] == t_id
                )
                or (
                    r["resolved_source_document_id"] == t_id
                    and r["resolved_target_document_id"] == s_id
                )
            )
            for r in rels
        )

    # All 8 Phase 7 expected dataset relationships + Contract conditional exception
    assert _has_edge(
        "02_Travel_Policy_Amendment_A_v1.docx",
        "01_Master_Travel_and_Expense_Policy_v1.docx",
        {"PARTIALLY_SUPERSEDES"},
    )
    assert _has_edge(
        "03_Travel_Policy_Amendment_B_v2.docx",
        "02_Travel_Policy_Amendment_A_v1.docx",
        {"PARTIALLY_SUPERSEDES", "SUPERSEDES"},
    )
    assert _has_edge(
        "04_Finance_FAQ_Travel_2025.docx",
        "03_Travel_Policy_Amendment_B_v2.docx",
        {"STALE_INFORMATION"},
    )
    assert _has_edge(
        "04_Finance_FAQ_Travel_2025.docx",
        "03_Travel_Policy_Amendment_B_v2.docx",
        {"TEMPORALLY_CONFLICTS"},
    )
    assert _has_edge(
        "05_Regional_Email_Approval_Exception.docx",
        "02_Travel_Policy_Amendment_A_v1.docx",
        {"CONTRADICTS"},
    ) or _has_edge(
        "05_Regional_Email_Approval_Exception.docx",
        "03_Travel_Policy_Amendment_B_v2.docx",
        {"CONTRADICTS"},
    )
    assert _has_edge(
        "07_Travel_Policy_Draft_C_v0.9.docx",
        "03_Travel_Policy_Amendment_B_v2.docx",
        {"CONTRADICTS"},
    )
    assert _has_edge(
        "08_Travel_Policy_Amendment_B_Signed_Copy.docx",
        "03_Travel_Policy_Amendment_B_v2.docx",
        {"DUPLICATE_OF"},
    )
    assert _has_edge(
        "09_Travel_Claim_Audit_Report.docx",
        "03_Travel_Policy_Amendment_B_v2.docx",
        {"AGREES_WITH"},
    )
    assert _has_edge(
        "10_Travel_Policy_Amendment_D_v1.docx",
        "03_Travel_Policy_Amendment_B_v2.docx",
        {"PARTIALLY_SUPERSEDES"},
    )
    assert _has_edge(
        "06_Executed_Customer_Contract_Travel_Terms.docx",
        "03_Travel_Policy_Amendment_B_v2.docx",
        {"CONDITIONAL_EXCEPTION"},
    )

    # Knowledge graph API returns persisted semantic relationships & rebuilds cleanly
    graph_resp = client.get("/api/v1/graph?refresh=true&limit=2000")
    assert graph_resp.status_code == 200
    edge_types = {e["relationship_type"] for e in graph_resp.json()["edges"]}
    assert "PARTIALLY_SUPERSEDES" in edge_types
    assert "DUPLICATE_OF" in edge_types
    assert "CONTRADICTS" in edge_types
    assert "AGREES_WITH" in edge_types

    # Example compliance questions answered independently via AI reasoning + verification APIs
    q_oct = client.post(
        "/api/v1/reasoning/run",
        json={
            "query": "What is the maximum reimbursable hotel rate per night on 15 October 2025?",
            "document_ids": [
                doc_ids["01_Master_Travel_and_Expense_Policy_v1.docx"],
                doc_ids["02_Travel_Policy_Amendment_A_v1.docx"],
                doc_ids["03_Travel_Policy_Amendment_B_v2.docx"],
                doc_ids["04_Finance_FAQ_Travel_2025.docx"],
                doc_ids["07_Travel_Policy_Draft_C_v0.9.docx"],
            ],
            "as_of_date": "2025-10-15",
        },
    )
    assert q_oct.status_code == 200, q_oct.text
    oct_body = q_oct.json()
    assert (
        oct_body["explanation"]["supporting_evidence"]
        or oct_body["explanation"]["contradicting_evidence"]
    )

    q_dec = client.post(
        "/api/v1/reasoning/run",
        json={
            "query": (
                "What is the full-day meal allowance and claim deadline after 1 December 2025?"
            ),
            "document_ids": [
                doc_ids["03_Travel_Policy_Amendment_B_v2.docx"],
                doc_ids["10_Travel_Policy_Amendment_D_v1.docx"],
            ],
            "as_of_date": "2025-12-15",
        },
    )
    assert q_dec.status_code == 200, q_dec.text
    assert q_dec.json()["classification"] in {
        "AMENDMENT_AFFECTED",
        "SUPPORTED",
        "PARTIALLY_SUPPORTED",
        "CONTRADICTED",
    }

    # Verification API also checks query against email exception conflict safely
    v_email = client.post(
        "/api/v1/verification/run",
        json={
            "query": (
                "Can a Regional Operations Manager approve business-class airfare without "
                "Vice President written approval?"
            ),
            "document_ids": [
                doc_ids["02_Travel_Policy_Amendment_A_v1.docx"],
                doc_ids["05_Regional_Email_Approval_Exception.docx"],
            ],
            "as_of_date": "2025-10-15",
        },
    )
    assert v_email.status_code == 200, v_email.text
    assert v_email.json()["decision"] != VerificationDecision.VERIFIED.value


def test_phase8_classification_drafts_emails_contracts_and_missing_dates() -> None:
    email_res = classify_document(
        "EMAIL THREAD | 12 September 2025\n"
        "From: Regional Operations Manager\n"
        "It is not a formally approved policy amendment and does not establish VP approval."
    )
    assert email_res.predicted_type == DocumentType.EMPLOYEE_RECORD

    draft_res = classify_document(
        "DRAFT AMENDMENT C | Version 0.9 | Authority: UNKNOWN / DRAFT - NOT APPROVED\n"
        "Status: DRAFT FOR DISCUSSION ONLY. No approval signature or effective date exists."
    )
    assert draft_res.predicted_type != DocumentType.AMENDMENT

    contract_res = classify_document(
        "CUSTOMER CONTRACT EXTRACT | Contract NC-2025-044 | Signed 2 July 2025\n"
        "Clause 12 - The customer will reimburse hotel accommodation up to INR 9,000 per night."
    )
    assert contract_res.predicted_type == DocumentType.CONTRACT

    hdr_missing, eff_missing = _extract_document_header_metadata(
        "DRAFT AMENDMENT C | Version 0.9 | Circulated 25 September 2025\n"
        "No approval signature or effective date exists."
    )
    assert hdr_missing["approval_status"] == "DRAFT"
    assert eff_missing is None


def test_phase8_missing_effective_date_triggers_abstention(conflict_ctx) -> None:
    client, _session_factory, _settings = conflict_ctx
    d1 = _upload_and_process(
        client,
        "policy_alpha.docx",
        [
            (
                "INTERNAL POLICY ALPHA | Version 1.0 | Effective 1 January 2025 "
                "| Authority: ORIGINAL_POLICY"
            ),
            "Hotel reimbursement is limited to INR 5,000 per night.",
        ],
    )
    d2 = _upload_and_process(
        client,
        "undated_note.docx",
        [
            "INTERNAL POLICY BETA | Version 1.1 | Authority: ORIGINAL_POLICY",
            "Hotel reimbursement is limited to INR 7,000 per night.",
        ],
    )

    with conflict_ctx[1]() as db:
        from app.repositories.documents import get_document_by_id

        doc_undated = get_document_by_id(db, d2)
        assert doc_undated is not None
        eff, flags = resolve_document_effective_date(db, doc_undated)
        assert eff is None
        assert flags

    ver = client.post(
        "/api/v1/verification/run",
        json={
            "query": "Is hotel reimbursement INR 7,000 per night?",
            "document_ids": [d1, d2],
            "as_of_date": "2025-06-01",
        },
    )
    assert ver.status_code == 200
    assert ver.json()["decision"] in {
        VerificationDecision.ABSTAINED.value,
        VerificationDecision.HUMAN_REVIEW_REQUIRED.value,
        VerificationDecision.CONTRADICTED.value,
    }
    assert ver.json()["decision"] != VerificationDecision.VERIFIED.value


def test_phase8_temporal_conflict_without_supersession(conflict_ctx) -> None:
    client, _session_factory, _settings = conflict_ctx
    d1 = _upload_and_process(
        client,
        "policy_jan.docx",
        [
            (
                "TRAVEL POLICY ONE | Version 1.0 | Effective 1 January 2025 "
                "| Authority: ORIGINAL_POLICY"
            ),
            "App-based local transport is reimbursable against receipts up to INR 1,000 per day.",
        ],
    )
    d2 = _upload_and_process(
        client,
        "policy_sep.docx",
        [
            (
                "TRAVEL POLICY TWO | Version 1.0 | Effective 1 September 2025 "
                "| Authority: ORIGINAL_POLICY"
            ),
            "App-based local transport is reimbursable against receipts up to INR 1,800 per day.",
        ],
    )
    rels = client.get("/api/v1/relationships?limit=50").json()["items"]
    assert any(
        r["relationship_type"] == GraphEdgeType.TEMPORALLY_CONFLICTS.value
        and {r["resolved_source_document_id"], r["resolved_target_document_id"]} == {d1, d2}
        for r in rels
    )


def test_phase8_insufficient_evidence_and_no_evidence_abstention(conflict_ctx) -> None:
    client, _session_factory, _settings = conflict_ctx
    d1 = _upload_and_process(
        client,
        "only_hotel_policy.docx",
        [
            "HOTEL POLICY | Version 1.0 | Effective 1 January 2025 | Authority: ORIGINAL_POLICY",
            "Hotel reimbursement is limited to INR 6,000 per night.",
        ],
    )
    ver = client.post(
        "/api/v1/verification/run",
        json={
            "query": "What is the orbital satellite docking protocol?",
            "document_ids": [d1],
            "as_of_date": "2025-06-01",
        },
    )
    assert ver.status_code == 200
    body = ver.json()
    assert body["decision"] == VerificationDecision.ABSTAINED.value
    assert set(body["reason_codes"]) & {"NO_EVIDENCE", "UNSUPPORTED_INFERENCE"}

    # Empty-evidence document triggers NO_EVIDENCE abstention
    d_empty = _upload_and_process(
        client,
        "title_only_stub.docx",
        ["GENERAL GOVERNANCE NOTICE"],
    )
    ver_empty = client.post(
        "/api/v1/verification/run",
        json={
            "query": "What is the hotel reimbursement ceiling?",
            "document_ids": [d_empty],
            "as_of_date": "2025-06-01",
        },
    )
    assert ver_empty.status_code == 200
    assert ver_empty.json()["decision"] == VerificationDecision.ABSTAINED.value
    assert "NO_EVIDENCE" in ver_empty.json()["reason_codes"]

    ver_mismatch = client.post(
        "/api/v1/verification/run",
        json={
            "query": "What is the cryptocurrency hardware wallet reimbursement ceiling?",
            "document_ids": [d1],
            "as_of_date": "2025-06-01",
        },
    )
    assert ver_mismatch.status_code == 200
    assert ver_mismatch.json()["decision"] == VerificationDecision.ABSTAINED.value

    # Must NOT appear in Conflict Detection table for CONTRADICTS filter
    contradicts = client.get("/api/v1/relationships?relationship_type=CONTRADICTS").json()["items"]
    assert contradicts == []


def test_phase12_classification_and_incomplete_amendment_routing(conflict_ctx) -> None:
    """Verify secondary docs mentioning amendments keep true types & incomplete ones review."""
    client, _sf, _settings = conflict_ctx

    inv_res = classify_document(
        "Vendor Invoice Schedule #20-INV\nSection 2.3 · Financial Statement\n"
        "Supporting evidence invoice #20-INV under MSA applies 25 days despite Amendment 20A."
    )
    assert inv_res.predicted_type == DocumentType.COMPLIANCE_REPORT

    eml_res = classify_document(
        "Signed Approval Communication — BBL-MSA-20\n"
        "Supporting evidence approval email confirming Amendment 20A (28 days)."
    )
    assert eml_res.predicted_type == DocumentType.SUPPORTING_EVIDENCE

    aud_res = classify_document(
        "Internal Compliance Report — BBL-MSA-20\nSection 2.3 — Audit Findings\n"
        "Compliance report audit findings: variance detected between Amendment 20A and #20-INV."
    )
    assert aud_res.predicted_type == DocumentType.COMPLIANCE_REPORT

    ack_res = classify_document(
        "NML Branch Acknowledgement Copy\nClause 4.1 — Supporting Evidence\n"
        "Supporting evidence copy signed acknowledgement.\n"
        "Standard Terms: payment period 30 days. Effective Date: 2025-01-01."
    )
    assert ack_res.predicted_type == DocumentType.SUPPORTING_EVIDENCE

    brf_res = classify_document(
        "Quarterly Executive Briefing — Engineering\nSummary Observations\n"
        "Internal review notes without clauses. Effective Date: 2025-03-01."
    )
    assert brf_res.predicted_type == DocumentType.COMPLIANCE_REPORT

    # Incomplete amendment lacking effective date & extractable rule must trigger REVIEW_REQUIRED
    inc_id = _upload_and_process(
        client,
        "incomplete_amendment_stub.docx",
        [
            "AMENDMENT NO. 19 TO POLICY POL-19",
            "Authority: AMENDMENT",
            "Target clause to be determined once Finance confirms effective schedule.",
        ],
    )
    rs = client.post(
        "/api/v1/reasoning/run",
        json={
            "query": "Apply Amendment No. 19 effective date",
            "document_ids": [inc_id],
            "as_of_date": "2025-06-01",
        },
    )
    assert rs.status_code == 200, rs.text
    assert rs.json()["classification"] == "REVIEW_REQUIRED"
    assert rs.json()["review_required"] is True
