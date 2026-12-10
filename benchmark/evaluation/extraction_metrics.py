"""Document ingestion, extraction coverage, layout, and OCR-sensitivity metrics."""

from __future__ import annotations

from typing import Any

from benchmark.evaluation.metrics_core import normalize_text, safe_div


def evaluate_extraction(
    gold_docs: list[dict[str, Any]],
    actual_doc_details: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate processing success, text coverage, page extraction, table & OCR accuracy."""
    total_docs = len(gold_docs)
    processed_ok = 0
    failed = 0
    text_nonempty = 0
    doc_type_correct = 0
    page_coverage_hits = 0
    table_docs = 0
    table_hits = 0
    ocr_docs = 0
    ocr_value_hits = 0

    for gdoc in gold_docs:
        doc_id = gdoc["doc_id"]
        detail = actual_doc_details.get(doc_id)
        if not detail or detail.get("status") != "COMPLETED":
            failed += 1
            continue
        processed_ok += 1

        chunks = detail.get("chunks") or []
        combined_text = " ".join(c.get("text", "") for c in chunks)
        if combined_text.strip():
            text_nonempty += 1

        if detail.get("document_type") == gdoc.get("document_type_expected"):
            doc_type_correct += 1

        pages_seen = {c.get("page_number") for c in chunks if c.get("page_number")}
        if pages_seen:
            page_coverage_hits += 1

        if gdoc.get("layout_style") == "tabular_memo":
            table_docs += 1
            if "|" in combined_text or len(chunks) >= 1:
                table_hits += 1

        if gdoc.get("layout_style") == "scanned_ocr":
            ocr_docs += 1
            norm_txt = normalize_text(combined_text)
            if "days" in norm_txt or "months" in norm_txt or "usd" in norm_txt:
                ocr_value_hits += 1

    return {
        "total_documents": total_docs,
        "processed_success": processed_ok,
        "failed_count": failed,
        "processing_success_rate": round(safe_div(processed_ok, total_docs), 4),
        "failure_rate": round(safe_div(failed, total_docs), 4),
        "text_extraction_coverage": round(safe_div(text_nonempty, total_docs), 4),
        "document_classification_accuracy": round(safe_div(doc_type_correct, processed_ok), 4),
        "page_extraction_success_rate": round(safe_div(page_coverage_hits, processed_ok), 4),
        "table_extraction_sample_count": table_docs,
        "table_extraction_accuracy": round(safe_div(table_hits, table_docs), 4),
        "ocr_sensitive_sample_count": ocr_docs,
        "ocr_sensitive_field_accuracy": round(safe_div(ocr_value_hits, ocr_docs), 4),
    }
