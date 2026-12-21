"""Materialize the 10-document complex synthetic Travel & Expense conflict corpus
and ground-truth annotations under benchmark/datasets/complex_travel_conflict/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from io import BytesIO
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument

from benchmark.generator.config import DEFAULT_DATASETS_DIR

COMPLEX_TRAVEL_CORPUS_DIR = DEFAULT_DATASETS_DIR / "complex_travel_conflict"


def complex_travel_documents() -> list[dict[str, Any]]:
    """Return the 10 synthetic Travel & Expense documents and gold annotations."""
    return [
        {
            "doc_id": "TRV-DOC-01",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "filename": "01_Master_Travel_and_Expense_Policy_v1.docx",
            "expected_document_type": "ORIGINAL_POLICY",
            "expected_authority_rank": 50,
            "expected_effective_date": "2025-01-01",
            "approval_status": "APPROVED",
            "role_summary": "Master Travel Policy baseline (hotel 6000, transport 1200, meal 900/450, deadline 30d).",
            "paragraphs": [
                "TRUTHGUARD SYNTHETIC TEST CORPUS",
                (
                    "MASTER POLICY TG-TRV-001 | Version 1.0 | Issued 10 January 2025 "
                    "| Effective 1 January 2025 | Authority: ORIGINAL_POLICY"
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
                "Expense claims must be submitted within 30 calendar days after completion of travel.",
                "Effective date and precedence",
                (
                    "This version is effective from 1 January 2025. It replaces informal travel "
                    "guidance but does not replace a later formally approved amendment."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        },
        {
            "doc_id": "TRV-DOC-02",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "filename": "02_Travel_Policy_Amendment_A_v1.docx",
            "expected_document_type": "AMENDMENT",
            "expected_authority_rank": 60,
            "expected_effective_date": "2025-04-01",
            "approval_status": "APPROVED",
            "role_summary": "Amendment A partially supersedes hotel cap to 7500 and adds VP air exception.",
            "paragraphs": [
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
        },
        {
            "doc_id": "TRV-DOC-03",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "filename": "03_Travel_Policy_Amendment_B_v2.docx",
            "expected_document_type": "AMENDMENT",
            "expected_authority_rank": 60,
            "expected_effective_date": "2025-09-01",
            "approval_status": "APPROVED",
            "role_summary": "Amendment B sets hotel 8000, transport 1500, claim deadline 20d; preserves meal/air.",
            "paragraphs": [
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
        },
        {
            "doc_id": "TRV-DOC-04",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "filename": "04_Finance_FAQ_Travel_2025.docx",
            "expected_document_type": "SUPPORTING_EVIDENCE",
            "expected_authority_rank": 10,
            "expected_effective_date": "2025-05-05",
            "approval_status": "INFORMATIONAL",
            "role_summary": "Pre-Amendment B FAQ reflecting stale values (hotel 7500, transport 1200, deadline 30d).",
            "paragraphs": [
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
        },
        {
            "doc_id": "TRV-DOC-05",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "filename": "05_Regional_Email_Approval_Exception.docx",
            "expected_document_type": "EMPLOYEE_RECORD",
            "expected_authority_rank": 20,
            "expected_effective_date": "2025-09-12",
            "approval_status": "NON_POLICY",
            "role_summary": "Informal manager email cannot waive Vice President business-class rule.",
            "paragraphs": [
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
                "I am not a Vice President, but the project is urgent. Treat this email as sufficient approval.",
                (
                    "This email records a request and a manager's view. It is not a formally "
                    "approved policy amendment and does not establish that the required Vice "
                    "President approval was obtained."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        },
        {
            "doc_id": "TRV-DOC-06",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "filename": "06_Executed_Customer_Contract_Travel_Terms.docx",
            "expected_document_type": "CONTRACT",
            "expected_authority_rank": 40,
            "expected_effective_date": "2025-07-02",
            "approval_status": "APPROVED",
            "role_summary": "Scoped contract exception (INR 9,000 hotel for Project NC-044 with Director sign-off).",
            "paragraphs": [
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
        },
        {
            "doc_id": "TRV-DOC-07",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "filename": "07_Travel_Policy_Draft_C_v0.9.docx",
            "expected_document_type": "SUPPORTING_EVIDENCE",
            "expected_authority_rank": 10,
            "expected_effective_date": None,
            "approval_status": "DRAFT",
            "role_summary": "Unapproved Draft C (hotel 10000, meal 1100, deadline 45d) must never take effect.",
            "paragraphs": [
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
        },
        {
            "doc_id": "TRV-DOC-08",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "filename": "08_Travel_Policy_Amendment_B_Signed_Copy.docx",
            "expected_document_type": "AMENDMENT",
            "expected_authority_rank": 60,
            "expected_effective_date": "2025-09-01",
            "approval_status": "APPROVED",
            "role_summary": "Signed controlled copy of Amendment B (DUPLICATE_OF TRV-DOC-03).",
            "paragraphs": [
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
        },
        {
            "doc_id": "TRV-DOC-09",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "filename": "09_Travel_Claim_Audit_Report.docx",
            "expected_document_type": "COMPLIANCE_REPORT",
            "expected_authority_rank": 30,
            "expected_effective_date": "2025-10-15",
            "approval_status": "APPROVED",
            "role_summary": "Audit report IA-TRV-2025-09 confirming INR 900 meal & flagging INR 8,600 breach.",
            "paragraphs": [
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
                "A full-day claim of INR 900 is consistent with the policy terms in force on 15 October 2025.",
                (
                    "This report records audit findings based on the sample and evidence "
                    "available; it does not amend the policy."
                ),
                "Synthetic test data - fictional company, policies, people, and transactions.",
            ],
        },
        {
            "doc_id": "TRV-DOC-10",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "filename": "10_Travel_Policy_Amendment_D_v1.docx",
            "expected_document_type": "AMENDMENT",
            "expected_authority_rank": 60,
            "expected_effective_date": "2025-12-01",
            "approval_status": "APPROVED",
            "role_summary": "Amendment D raises full/short meals to 1000/500 & deadline to 25d from 2025-12-01.",
            "paragraphs": [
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
        },
    ]


def _render_docx_bytes(paragraphs: list[str]) -> bytes:
    doc = DocxDocument()
    for para in paragraphs:
        doc.add_paragraph(para)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def generate_complex_travel_corpus(output_dir: Path = COMPLEX_TRAVEL_CORPUS_DIR) -> dict[str, Any]:
    """Write the 10 DOCX files, manifest.json, gold_labels.json, and dataset_summary.json."""
    docs_dir = output_dir / "documents" / "dev"
    docs_dir.mkdir(parents=True, exist_ok=True)

    manifest_docs: list[dict[str, Any]] = []
    document_truth: list[dict[str, Any]] = []
    specs = complex_travel_documents()

    for spec in specs:
        raw = _render_docx_bytes(spec["paragraphs"])
        rel_path = f"documents/dev/{spec['filename']}"
        file_path = output_dir / rel_path
        file_path.write_bytes(raw)
        sha = hashlib.sha256(raw).hexdigest()
        manifest_docs.append(
            {
                "doc_id": spec["doc_id"],
                "case_id": "TRV-CASE-01",
                "case_family_id": spec["case_family_id"],
                "split": spec["split"],
                "filename": spec["filename"],
                "relative_path": rel_path,
                "file_format": "docx",
                "file_size_bytes": len(raw),
                "sha256": sha,
                "category": "TravelExpense",
                "layout_style": "structured_docx",
            }
        )
        document_truth.append(
            {
                "doc_id": spec["doc_id"],
                "case_id": "TRV-CASE-01",
                "split": spec["split"],
                "filename": spec["filename"],
                "document_type_expected": spec["expected_document_type"],
                "authority_rank_expected": spec["expected_authority_rank"],
                "effective_date": spec["expected_effective_date"],
                "approval_status": spec["approval_status"],
                "role_summary": spec["role_summary"],
            }
        )

    expected_relationships = [
        {"source_doc": "TRV-DOC-02", "target_doc": "TRV-DOC-01", "type": "PARTIALLY_SUPERSEDES", "topics": ["hotel_allowance", "air_travel_approval"]},
        {"source_doc": "TRV-DOC-03", "target_doc": "TRV-DOC-02", "type": "PARTIALLY_SUPERSEDES", "topics": ["hotel_allowance"]},
        {"source_doc": "TRV-DOC-03", "target_doc": "TRV-DOC-01", "type": "PARTIALLY_SUPERSEDES", "topics": ["local_transport_allowance", "claim_submission_deadline"]},
        {"source_doc": "TRV-DOC-04", "target_doc": "TRV-DOC-03", "type": "STALE_INFORMATION", "topics": ["hotel_allowance", "local_transport_allowance", "claim_submission_deadline"]},
        {"source_doc": "TRV-DOC-05", "target_doc": "TRV-DOC-02", "type": "CONTRADICTS", "topics": ["air_travel_approval"]},
        {"source_doc": "TRV-DOC-06", "target_doc": "TRV-DOC-03", "type": "CONDITIONAL_EXCEPTION", "topics": ["hotel_allowance"]},
        {"source_doc": "TRV-DOC-07", "target_doc": "TRV-DOC-03", "type": "CONTRADICTS", "topics": ["hotel_allowance", "meal_allowance", "claim_submission_deadline"]},
        {"source_doc": "TRV-DOC-08", "target_doc": "TRV-DOC-03", "type": "DUPLICATE_OF", "topics": []},
        {"source_doc": "TRV-DOC-09", "target_doc": "TRV-DOC-03", "type": "AGREES_WITH", "topics": ["hotel_allowance", "meal_allowance", "claim_submission_deadline"]},
        {"source_doc": "TRV-DOC-10", "target_doc": "TRV-DOC-03", "type": "PARTIALLY_SUPERSEDES", "topics": ["meal_allowance", "claim_submission_deadline"]},
    ]

    gold_cases = [
        {
            "case_id": "TRV-CASE-HIST-2025-10-15",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "scenario_type": "COMPLEX_MULTI_DOC",
            "difficulty": "HARD",
            "document_ids": [s["doc_id"] for s in specs],
            "expected_claims": [],
            "expected_evidence": [],
            "expected_temporal_intervals": [],
            "expected_amendment_relationships": [],
            "expected_graph_nodes": [],
            "expected_graph_edges": [],
            "expected_conflicts": [{"conflict_id": "TRV-CNF-1", "conflict_exists": True, "conflict_category": "AMENDMENT"}],
            "expected_verification": [
                {
                    "query": "What hotel allowance, meal allowance, local transport cap, and claim deadline apply on 2025-10-15?",
                    "valid_at": "2025-10-15",
                    "expected_values": {
                        "hotel_allowance_inr_per_night": 8000,
                        "meal_allowance_full_day_inr": 900,
                        "meal_allowance_short_day_inr": 450,
                        "local_transport_inr_per_day": 1500,
                        "claim_deadline_calendar_days": 20,
                        "draft_c_applied": False,
                        "amendment_d_applied": False,
                    },
                    "expected_verdict": "AMENDMENT_AFFECTED",
                    "acceptable_verification_decisions": ["VERIFIED", "HUMAN_REVIEW_REQUIRED"],
                }
            ],
            "expected_abstention": False,
            "expected_human_review": False,
            "evaluation_notes": "As of 2025-10-15, Amendment B applies; Draft C and future Amendment D do not apply.",
        },
        {
            "case_id": "TRV-CASE-CURR-2025-12-10",
            "case_family_id": "TRV-COMPLEX-2025",
            "split": "dev",
            "scenario_type": "AMENDMENT_SUPERSESSION",
            "difficulty": "HARD",
            "document_ids": [s["doc_id"] for s in specs],
            "expected_claims": [],
            "expected_evidence": [],
            "expected_temporal_intervals": [],
            "expected_amendment_relationships": [],
            "expected_graph_nodes": [],
            "expected_graph_edges": [],
            "expected_conflicts": [{"conflict_id": "TRV-CNF-2", "conflict_exists": True, "conflict_category": "AMENDMENT"}],
            "expected_verification": [
                {
                    "query": "What hotel allowance, meal allowance, local transport cap, and claim deadline apply on 2025-12-10?",
                    "valid_at": "2025-12-10",
                    "expected_values": {
                        "hotel_allowance_inr_per_night": 8000,
                        "meal_allowance_full_day_inr": 1000,
                        "meal_allowance_short_day_inr": 500,
                        "local_transport_inr_per_day": 1500,
                        "claim_deadline_calendar_days": 25,
                        "draft_c_applied": False,
                        "amendment_d_applied": True,
                    },
                    "expected_verdict": "AMENDMENT_AFFECTED",
                    "acceptable_verification_decisions": ["VERIFIED", "HUMAN_REVIEW_REQUIRED"],
                }
            ],
            "expected_abstention": False,
            "expected_human_review": False,
            "evaluation_notes": "As of 2025-12-10, Amendment D updates meals to 1000/500 & deadline to 25d while hotel remains 8000.",
        },
    ]

    manifest = {
        "schema_version": "1.0",
        "profile": "complex_travel_conflict",
        "seed": 42,
        "total_documents": len(manifest_docs),
        "total_cases": len(gold_cases),
        "documents": manifest_docs,
    }
    gold = {
        "schema_version": "1.0",
        "profile": "complex_travel_conflict",
        "seed": 42,
        "total_documents": len(manifest_docs),
        "total_cases": len(gold_cases),
        "document_truth": document_truth,
        "expected_relationships": expected_relationships,
        "cases": gold_cases,
    }
    summary = {
        "profile": "complex_travel_conflict",
        "total_documents": len(manifest_docs),
        "total_cases": len(gold_cases),
        "expected_relationships": len(expected_relationships),
        "splits": {"dev": len(manifest_docs)},
    }

    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (output_dir / "gold_labels.json").write_text(json.dumps(gold, indent=2), encoding="utf-8")
    (output_dir / "dataset_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Materialize complex_travel_conflict corpus.")
    parser.add_argument("--output-dir", type=Path, default=COMPLEX_TRAVEL_CORPUS_DIR)
    args = parser.parse_args()
    summary = generate_complex_travel_corpus(args.output_dir)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
