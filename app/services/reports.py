"""Report export generator producing PDF (ReportLab), JSON, and CSV reports."""

from __future__ import annotations

import csv
import json
from io import BytesIO, StringIO

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy.orm import Session

from app.exceptions import NotFoundError
from app.repositories.review import get_review_case_by_verification_id
from app.services.abstention_gate import get_verification_detail
from app.services.ai_reasoning import get_reasoning_detail
from app.services.document_management import get_document_detail


def _build_pdf_bytes(title: str, sections: list[tuple[str, list[str]]]) -> bytes:
    """Render a structured multi-section PDF document using ReportLab."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, title=title)
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"<b>TruthGuard Report:</b> {title}", styles["Title"]),
        Spacer(1, 12),
    ]
    for heading, lines in sections:
        story.append(Paragraph(f"<b>{heading}</b>", styles["Heading2"]))
        story.append(Spacer(1, 4))
        for line in lines:
            safe_line = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            story.append(Paragraph(safe_line, styles["BodyText"]))
            story.append(Spacer(1, 3))
        story.append(Spacer(1, 8))
    doc.build(story)
    return buffer.getvalue()


def generate_verification_report(
    db: Session,
    verification_id: str,
    fmt: str,
) -> tuple[bytes, str, str]:
    """Build verification report payload returning (content_bytes, media_type, filename)."""
    record = get_verification_detail(db, verification_id)
    review_case = get_review_case_by_verification_id(db, verification_id)

    payload = {
        "report_type": "verification_report",
        "verification": record.model_dump(mode="json"),
        "human_review_overlay": (
            {
                "review_id": review_case.review_id,
                "status": review_case.status,
                "reviewer_decision": review_case.reviewer_decision,
                "reviewer_explanation": review_case.reviewer_explanation,
                "reviewed_by": review_case.reviewed_by,
                "reviewed_at": (
                    review_case.reviewed_at.isoformat() if review_case.reviewed_at else None
                ),
            }
            if review_case is not None
            else None
        ),
    }

    short_id = verification_id[:8]
    if fmt == "json":
        return (
            json.dumps(payload, indent=2).encode("utf-8"),
            "application/json",
            f"truthguard-verification-{short_id}.json",
        )

    if fmt == "csv":
        out = StringIO()
        writer = csv.writer(out)
        writer.writerow(
            [
                "verification_id",
                "query",
                "decision",
                "primary_abstention_reason",
                "reason_codes",
                "review_required",
                "injection_flagged",
                "execution_mode",
                "resolved_value",
                "resolved_unit",
                "human_reviewer_decision",
                "created_at",
            ]
        )
        writer.writerow(
            [
                str(record.verification_id),
                record.query,
                record.decision.value,
                record.primary_abstention_reason.value if record.primary_abstention_reason else "",
                ";".join(c.value for c in record.reason_codes),
                str(record.review_required),
                str(record.injection_flagged),
                record.execution_mode.display_label,
                record.resolved_value or "",
                record.resolved_unit or "",
                review_case.reviewer_decision
                if review_case and review_case.reviewer_decision
                else "",
                record.created_at.isoformat(),
            ]
        )
        return (
            out.getvalue().encode("utf-8"),
            "text/csv",
            f"truthguard-verification-{short_id}.csv",
        )

    as_of_str = record.as_of_date.isoformat() if record.as_of_date else "Current / Latest"
    primary_str = (
        record.primary_abstention_reason.value if record.primary_abstention_reason else "None"
    )
    reasons_str = ", ".join(c.value for c in record.reason_codes) or "None"
    resolved_str = f"{record.resolved_value or 'N/A'} {record.resolved_unit or ''}".strip()

    sections: list[tuple[str, list[str]]] = [
        (
            "Verification Summary",
            [
                f"Verification ID: {record.verification_id}",
                f"Query: {record.query}",
                f"Decision: {record.decision.value}",
                f"Execution Mode: {record.execution_mode.display_label}",
                f"As-Of Date: {as_of_str}",
                f"Human Review Required: {record.review_required}",
                f"Injection Flagged: {record.injection_flagged}",
                f"Created At: {record.created_at.isoformat()}",
            ],
        ),
        (
            "Abstention & Safety Evaluation",
            [
                f"Primary Reason: {primary_str}",
                f"All Triggered Reasons (Ordered): {reasons_str}",
                f"Resolved Value: {resolved_str}",
                f"Explanation: {record.explanation or 'N/A'}",
            ],
        ),
        (
            "Linked Provenance References",
            [
                f"Linked Documents: {len(record.document_links)}",
                f"Linked Claims: {len(record.claim_links)}",
                f"Linked Evidence Spans: {len(record.evidence_links)}",
            ]
            + [
                f"- Evidence {ev.evidence_id} (doc={ev.document_id}, role={ev.role}, "
                f"provenance_valid={ev.provenance_valid}, injection={ev.injection_flagged})"
                for ev in record.evidence_links[:15]
            ],
        ),
    ]
    if review_case is not None:
        sections.append(
            (
                "Human Review Overlay",
                [
                    f"Review ID: {review_case.review_id}",
                    f"Status: {review_case.status}",
                    f"Reviewer Decision: {review_case.reviewer_decision or 'PENDING'}",
                    f"Reviewer: {review_case.reviewed_by or 'Unassigned'}",
                    f"Explanation: {review_case.reviewer_explanation or 'Pending review'}",
                ],
            )
        )

    pdf_bytes = _build_pdf_bytes(f"Verification {short_id}", sections)
    return pdf_bytes, "application/pdf", f"truthguard-verification-{short_id}.pdf"


def generate_reasoning_report(
    db: Session,
    reasoning_id: str,
    fmt: str,
) -> tuple[bytes, str, str]:
    """Build Phase 5 AI reasoning audit report in PDF, JSON, or CSV format."""
    record = get_reasoning_detail(db, reasoning_id)
    short_id = reasoning_id[:8]
    if fmt == "json":
        return (
            json.dumps(record.model_dump(mode="json"), indent=2).encode("utf-8"),
            "application/json",
            f"truthguard-reasoning-{short_id}.json",
        )
    if fmt == "csv":
        out = StringIO()
        writer = csv.writer(out)
        writer.writerow(
            [
                "reasoning_id",
                "reasoning_type",
                "query",
                "classification",
                "deterministic_decision",
                "safety_override_applied",
                "injection_flagged",
                "execution_mode",
                "model_name",
                "created_at",
            ]
        )
        writer.writerow(
            [
                str(record.reasoning_id),
                record.reasoning_type.value,
                record.query,
                record.classification.value,
                record.deterministic_decision.value,
                str(record.safety_override_applied),
                str(record.injection_flagged),
                record.execution_mode.display_label,
                record.model_name,
                record.created_at.isoformat(),
            ]
        )
        return (
            out.getvalue().encode("utf-8"),
            "text/csv",
            f"truthguard-reasoning-{short_id}.csv",
        )

    sections: list[tuple[str, list[str]]] = [
        (
            "AI Reasoning Overview",
            [
                f"Reasoning ID: {record.reasoning_id}",
                f"Type: {record.reasoning_type.value}",
                f"Query: {record.query}",
                f"Classification: {record.classification.value}",
                f"Deterministic Decision: {record.deterministic_decision.value}",
                f"Execution Mode: {record.execution_mode.display_label} ({record.model_name})",
                f"Safety Override Applied: {record.safety_override_applied}",
                f"Injection Flagged: {record.injection_flagged}",
            ],
        ),
        (
            "Grounded Explanation",
            [
                f"Summary: {record.explanation.reasoning_summary}",
                f"Recommended Interpretation: {record.explanation.recommended_interpretation}",
                f"Supporting Evidence Citations: {len(record.evidence_links)}",
                f"AI Confidence Band: {record.explanation.confidence.confidence_band.value} "
                f"({record.ai_confidence:.2f})",
                f"Token Budget Used: {record.token_budget_used}",
            ],
        ),
    ]
    pdf_bytes = _build_pdf_bytes(f"Reasoning {short_id}", sections)
    return pdf_bytes, "application/pdf", f"truthguard-reasoning-{short_id}.pdf"


def generate_document_report(
    db: Session,
    document_id: str,
    fmt: str,
) -> tuple[bytes, str, str]:
    """Generate document dossier report in PDF or JSON format."""
    detail = get_document_detail(db, document_id)
    if detail is None:
        raise NotFoundError("Document not found.", details={"document_id": document_id})
    short_id = document_id[:8]
    if fmt == "json":
        return (
            json.dumps(detail.model_dump(mode="json"), indent=2).encode("utf-8"),
            "application/json",
            f"truthguard-document-{short_id}.json",
        )

    sections: list[tuple[str, list[str]]] = [
        (
            "Document Metadata",
            [
                f"Filename: {detail.filename}",
                f"Document ID: {detail.document_id}",
                (
                    f"Classified Type: {detail.document_type.value} "
                    f"(Authority Rank {detail.authority_rank})"
                ),
                (
                    f"Classification Confidence: {detail.classification_confidence:.2f} "
                    f"({detail.classification_method.value})"
                ),
                f"SHA-256: {detail.sha256}",
                (
                    f"Chunks: {detail.chunk_count} | Claims: {detail.claim_count} | "
                    f"Injection Flagged: {detail.injection_flagged}"
                ),
            ],
        ),
        (
            "Extracted Passages Sample",
            [
                f"[Page {chunk.page_number}, Clause {chunk.clause_id or 'N/A'}] {chunk.text[:280]}"
                for chunk in detail.chunks[:12]
            ],
        ),
    ]
    pdf_bytes = _build_pdf_bytes(f"Document {detail.filename}", sections)
    return pdf_bytes, "application/pdf", f"truthguard-document-{short_id}.pdf"
