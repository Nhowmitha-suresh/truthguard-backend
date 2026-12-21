"""Service layer for document ingestion and management operations."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document, DocumentChunk, DocumentVersion, utc_now
from app.database.models.relationship import DocumentRelationship
from app.exceptions import DocumentIngestionError, NotFoundError
from app.logging_config import get_logger
from app.repositories.documents import (
    count_document_chunks,
    count_documents,
    get_document_by_id,
    get_document_by_sha256,
    get_document_chunks,
    get_document_versions,
    get_document_with_versions,
    list_documents,
    save_document_ingestion,
)
from app.schemas.documents import (
    ChunkSchema,
    DocumentChunkItem,
    DocumentChunkListResponse,
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentSummary,
    DocumentUploadItemResult,
    DocumentVersionListResponse,
    DocumentVersionSchema,
)
from app.schemas.enums import (
    DocumentFormat,
    DocumentType,
    ExtractionMethod,
    GraphEdgeType,
    ProcessingStatus,
)
from app.services.document_classification import classify_document, get_authority_rank
from app.services.document_extraction import build_chunks, extract_document
from app.services.normalization import normalize_date_expression
from app.services.storage import create_storage_backend
from app.services.vector_store import (
    enqueue_document_embedding,
    get_embedding_health,
    index_document_chunks,
    is_embedder_ready,
    warmup_embedder_async,
)

logger = get_logger(__name__)

_INTERNAL_METADATA_KEYS = frozenset({"stored_filename"})


def _sanitize_public_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Remove internal server storage keys from document metadata before API serialization."""
    if not metadata:
        return {}
    return {k: v for k, v in metadata.items() if k not in _INTERNAL_METADATA_KEYS}


_CONFLICT_REL_TYPES = frozenset(
    {GraphEdgeType.CONTRADICTS.value, GraphEdgeType.TEMPORALLY_CONFLICTS.value}
)
_AGREEMENT_REL_TYPES = frozenset({GraphEdgeType.AGREES_WITH.value, GraphEdgeType.SUPPORTS.value})
_SUPERSESSION_REL_TYPES = frozenset(
    {
        GraphEdgeType.SUPERSEDES.value,
        GraphEdgeType.PARTIALLY_SUPERSEDES.value,
        GraphEdgeType.AMENDS.value,
    }
)
_DUPLICATE_REL_TYPES = frozenset({GraphEdgeType.DUPLICATE_OF.value})
_TEMPORAL_CONFLICT_REL_TYPES = frozenset(
    {GraphEdgeType.TEMPORALLY_CONFLICTS.value, GraphEdgeType.STALE_INFORMATION.value}
)


def _compute_document_relationship_counts(
    db: Session,
    document_ids: list[str],
) -> dict[str, dict[str, int]]:
    """Aggregate persisted relationship counts across document- and claim-level edges."""
    counts: dict[str, dict[str, int]] = {
        doc_id: {
            "conflict_count": 0,
            "agreement_count": 0,
            "supersession_count": 0,
            "duplicate_count": 0,
            "temporal_conflict_count": 0,
        }
        for doc_id in document_ids
    }
    if not document_ids:
        return counts

    from sqlalchemy import select

    doc_id_set = set(document_ids)
    claim_doc_map: dict[str, str] = {}
    for cid, did in db.execute(select(ExtractedClaim.claim_id, ExtractedClaim.document_id)).all():
        claim_doc_map[cid] = did

    rows = db.execute(
        select(
            DocumentRelationship.relationship_type,
            DocumentRelationship.source_document_id,
            DocumentRelationship.target_document_id,
            DocumentRelationship.source_claim_id,
            DocumentRelationship.target_claim_id,
            DocumentRelationship.relationship_metadata,
        )
    ).all()

    seen_pairs: dict[str, set[tuple[str, str, str]]] = {did: set() for did in doc_id_set}
    for rel_type, src_doc, tgt_doc, src_claim, tgt_claim, rel_meta in rows:
        meta = rel_meta if isinstance(rel_meta, dict) else {}
        resolved_src = (
            src_doc or claim_doc_map.get(src_claim or "") or meta.get("source_document_id")
        )
        resolved_tgt = (
            tgt_doc or claim_doc_map.get(tgt_claim or "") or meta.get("target_document_id")
        )

        bucket_keys: list[str] = []
        if rel_type in _CONFLICT_REL_TYPES:
            bucket_keys.append("conflict_count")
        if rel_type in _AGREEMENT_REL_TYPES:
            bucket_keys.append("agreement_count")
        if rel_type in _SUPERSESSION_REL_TYPES:
            bucket_keys.append("supersession_count")
        if rel_type in _DUPLICATE_REL_TYPES:
            bucket_keys.append("duplicate_count")
        if rel_type in _TEMPORAL_CONFLICT_REL_TYPES:
            bucket_keys.append("temporal_conflict_count")
        if not bucket_keys:
            continue

        involved = {did for did in (resolved_src, resolved_tgt) if did and did in doc_id_set}
        peer_sig = f"{resolved_src or ''}:{resolved_tgt or ''}"
        for did in involved:
            for key in bucket_keys:
                dedup_sig = (key, rel_type, peer_sig)
                if dedup_sig not in seen_pairs[did]:
                    seen_pairs[did].add(dedup_sig)
                    counts[did][key] += 1
    return counts


def _to_document_summary(
    doc: Document,
    rel_counts: dict[str, int] | None = None,
) -> DocumentSummary:
    version_label = doc.versions[-1].version_label if doc.versions else "v1"
    c_map = rel_counts or {}
    return DocumentSummary(
        document_id=doc.document_id,
        filename=doc.filename,
        file_format=DocumentFormat(doc.file_format.lower()),
        file_size_bytes=doc.file_size_bytes,
        sha256=doc.sha256,
        document_type=DocumentType(doc.document_type),
        classification_confidence=doc.classification_confidence,
        classification_method=ExtractionMethod(doc.classification_method.lower()),
        authority_rank=doc.authority_rank,
        status=ProcessingStatus(doc.status),
        effective_date=doc.effective_date,
        version_label=version_label,
        is_duplicate_of=doc.is_duplicate_of,
        error_message=doc.error_message,
        chunk_count=doc.chunk_count,
        claim_count=doc.claim_count,
        conflict_count=c_map.get("conflict_count", 0),
        agreement_count=c_map.get("agreement_count", 0),
        supersession_count=c_map.get("supersession_count", 0),
        duplicate_count=c_map.get("duplicate_count", 0),
        temporal_conflict_count=c_map.get("temporal_conflict_count", 0),
        injection_flagged=doc.injection_flagged,
        is_archived=bool(getattr(doc, "is_archived", False)),
        archived_at=getattr(doc, "archived_at", None),
        created_at=doc.created_at,
    )


def _to_version_schema(version: DocumentVersion) -> DocumentVersionSchema:
    return DocumentVersionSchema(
        version_id=version.version_id,
        document_id=version.document_id,
        version_label=version.version_label,
        effective_date=version.effective_date,
        supersedes_version_id=version.supersedes_version_id,
        created_at=version.created_at,
    )


def _to_chunk_schema(chunk: DocumentChunk) -> ChunkSchema:
    return ChunkSchema(
        chunk_id=chunk.chunk_id,
        document_id=chunk.document_id,
        version_id=chunk.version_id,
        filename=chunk.filename,
        page_number=chunk.page_number,
        clause_id=chunk.clause_id,
        char_start=chunk.char_start,
        char_end=chunk.char_end,
        text=chunk.text,
        injection_flagged=chunk.injection_flagged,
        injection_patterns=list(chunk.injection_patterns or []),
    )


_HEADER_DOC_REF_RE = re.compile(
    r"(?:\b(?:Document\s+Reference|Document\s+ID|Doc(?:ument)?\s+ID|Reference\s+ID|Policy\s+ID)"
    r"\s*[:\-]\s*|\b(?:MASTER\s+POLICY|AMENDMENT|DRAFT\s+AMENDMENT|Contract|AUDIT\s+REPORT)\s+)"
    r"([A-Z0-9]{2,10}-[A-Z0-9]{2,12}(?:-[A-Z0-9]{1,12})*)\b",
    re.IGNORECASE,
)
_HEADER_EXEC_DATE_RE = re.compile(
    r"(?:\bExecution\s+Date\s*[:\-]\s*|(?:^|\n|\|)\s*Signed(?:\s+on)?\s*[:\-]?\s*)([^\n|]+)",
    re.IGNORECASE,
)
_HEADER_PUB_DATE_RE = re.compile(
    r"(?:^|\n|\||•)\s*(?:Publication\s+Date|Circulated(?:\s+Date)?|Issued(?:\s+Date)?|Published|Date|EMAIL\s+THREAD\s*\|)\s*[:\-]?\s*([^\n|•]+)",
    re.IGNORECASE,
)
_HEADER_APPROVAL_DATE_RE = re.compile(
    r"(?:^|\n|\|)\s*Approved(?:\s+Date|\s+on)?\s*[:\-]\s*([^\n|]+)|"
    r"(?:^|\n|\|)\s*Approved(?:\s+on)?\s+([0-9]{1,2}\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+[0-9]{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2})",
    re.IGNORECASE,
)
_HEADER_EFF_DATE_RE = re.compile(
    r"(?:(?:^|\n|\||•)\s*(?:Effective\s+Date|Effective|Valid\s+From)\s*[:\-]?\s*([^\n|•]+)|"
    r"\b(?:this\s+(?:version|policy|amendment)\s+(?:is\s+)?effective\s+(?:from|on|as\s+of))\s+([^.;\n]+))",
    re.IGNORECASE,
)
_HEADER_PROPOSED_EFF_DATE_RE = re.compile(
    r"(?:^|\n|\||•)\s*Proposed\s+Effective\s+Date\s*[:\-]?\s*([^\n|•]+)",
    re.IGNORECASE,
)
_HEADER_EXP_DATE_RE = re.compile(
    r"\bExpir(?:ation|y|es)\s*(?:Date|on)?\s*[:\-]?\s*([^\n|]+)",
    re.IGNORECASE,
)
_HEADER_AUTHORITY_RE = re.compile(
    r"(?:^|\n|\|)\s*Authority\s*[:\-]\s*([^\n|]+)",
    re.IGNORECASE,
)
_HEADER_OWNER_RE = re.compile(
    r"(?:^|\n|\|)\s*(?:Policy\s+Owner|Owner|Issued\s+by|Approved\s+by|From)\s*[:\-]\s*([^\n|]+)",
    re.IGNORECASE,
)
_HEADER_VERSION_RE = re.compile(
    r"(?:^|\n|\||\s)Version\s*[:\-]?\s*([0-9]+(?:\.[0-9]+)*)",
    re.IGNORECASE,
)
_SUPERSEDED_REF_RE = re.compile(
    r"\b(?:modifies|amends|replaces|supersedes)\s+"
    r"([A-Za-z0-9][A-Za-z0-9 \-]{2,80}?)(?=\s*(?:[.;\n]|$))",
    re.IGNORECASE,
)
_TITLE_SKIP_PREFIXES = (
    "document reference:",
    "document id:",
    "doc id:",
    "reference id:",
    "policy id:",
    "issued:",
    "publication date:",
    "circulated date:",
    "proposed effective date:",
    "effective date:",
    "effective:",
    "execution date:",
    "expiry date:",
    "expiration date:",
    "status:",
    "author:",
    "issued by:",
    "organization:",
    "authority:",
    "version:",
)


def _strip_next_header_label(raw_value: str) -> str:
    """Trim trailing inline header field markers if not separated by a pipe."""
    cleaned = re.split(
        r"\s+(?=(?:Authority|Issued(?:\s+Date|\s+on)?|Published|Signed(?:\s+on|\s*:|\s+\d)|"
        r"Approved(?:\s+Date|\s+on|\s*:|\s+by|\s+\d)|Effective(?:\s+Date)?\s*[:\-]|"
        r"Publication\s+Date|Execution\s+Date|Expir(?:ation|y)\s+Date|"
        r"Document\s+(?:ID|Reference)|Version\s*[:\-0-9])\b)",
        raw_value.strip(),
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    return cleaned.strip(" \t\r\n|;")


def _extract_document_header_metadata(full_text: str) -> tuple[dict[str, object], object]:
    """Extract canonical doc reference, title, authority, owner, status, dates, and provenance."""
    meta: dict[str, object] = {}
    provenance: dict[str, dict[str, object]] = {}
    eff_date_obj = None

    ref_match = _HEADER_DOC_REF_RE.search(full_text)
    if ref_match:
        doc_ref = ref_match.group(1).strip()
        meta["document_ref"] = doc_ref
        meta["reference_id"] = doc_ref
        provenance["document_ref"] = {
            "value": doc_ref,
            "source_span": ref_match.group(0).strip()[:160],
            "confidence": 0.96,
        }
        is_amend_ref = "-AMD-" in doc_ref.upper() or bool(
            re.search(rf"\bAMENDMENT\s+{re.escape(doc_ref)}", full_text, re.I)
        )
        if is_amend_ref:
            meta["amendment_ref"] = doc_ref

    for line in full_text.splitlines():
        cleaned = line.strip()
        lowered = cleaned.lower()
        if (
            not cleaned
            or set(cleaned) <= {"=", "-", "|"}
            or lowered.startswith(_TITLE_SKIP_PREFIXES)
            or "fictional synthetic benchmark" in lowered
            or "truthguard synthetic test corpus" in lowered
            or "synthetic test data" in lowered
            or "official record" in lowered
            or "governance bulletin" in lowered
        ):
            continue
        if len(cleaned) >= 4:
            meta["title"] = cleaned[:200]
            provenance["title"] = {
                "value": meta["title"],
                "source_span": cleaned[:200],
                "confidence": 0.90,
            }
            break

    is_draft_doc = bool(
        re.search(
            r"\b(?:STATUS\s*[:\-]\s*(?:DRAFT|UNAPPROVED|UNRATIFIED)|PENDING\s+(?:BOARD\s+)?RATIFICATION|NOT\s+YET\s+EFFECTIVE)\b",
            full_text,
            re.IGNORECASE,
        )
    )
    prop_eff_match = _HEADER_PROPOSED_EFF_DATE_RE.search(full_text)
    if prop_eff_match:
        prop_raw = _strip_next_header_label(prop_eff_match.group(1))
        parsed_prop = normalize_date_expression(prop_raw)
        if parsed_prop and not parsed_prop.ambiguous and parsed_prop.iso_string:
            meta["proposed_effective_date"] = parsed_prop.iso_string

    # Iterate through all candidate matches so headings like "Effective date and precedence"
    # do not shadow real date statements ("This version is effective from 10 January 2025.").
    if not is_draft_doc:
        for eff_match in _HEADER_EFF_DATE_RE.finditer(full_text):
            eff_candidate = eff_match.group(1) or eff_match.group(2) or ""
            eff_raw = _strip_next_header_label(eff_candidate)
            parsed_eff = normalize_date_expression(eff_raw)
            if parsed_eff and not parsed_eff.ambiguous and parsed_eff.normalized_date is not None:
                eff_date_obj = parsed_eff.normalized_date
                meta["extracted_effective_date"] = parsed_eff.iso_string
                meta["valid_from"] = parsed_eff.iso_string
                provenance["effective_date"] = {
                    "value": parsed_eff.iso_string,
                    "source_span": eff_match.group(0).strip()[:180],
                    "confidence": 0.95,
                }
                break

    for exec_match in _HEADER_EXEC_DATE_RE.finditer(full_text):
        exec_raw = _strip_next_header_label(exec_match.group(1))
        parsed_exec = normalize_date_expression(exec_raw)
        if parsed_exec and not parsed_exec.ambiguous and parsed_exec.iso_string:
            meta["execution_date"] = parsed_exec.iso_string
            provenance["execution_date"] = {
                "value": parsed_exec.iso_string,
                "source_span": exec_match.group(0).strip()[:160],
                "confidence": 0.92,
            }
            break

    for pub_match in _HEADER_PUB_DATE_RE.finditer(full_text):
        pub_raw = _strip_next_header_label(pub_match.group(1))
        parsed_pub = normalize_date_expression(pub_raw)
        if parsed_pub and not parsed_pub.ambiguous and parsed_pub.iso_string:
            meta["publication_date"] = parsed_pub.iso_string
            meta["issued_date"] = parsed_pub.iso_string
            provenance["publication_date"] = {
                "value": parsed_pub.iso_string,
                "source_span": pub_match.group(0).strip()[:160],
                "confidence": 0.92,
            }
            break

    if (
        eff_date_obj is None
        and not is_draft_doc
        and meta.get("publication_date")
        and re.search(r"\bimmediate\s+effect\b", full_text, re.IGNORECASE)
    ):
        parsed_imm = normalize_date_expression(str(meta["publication_date"]))
        if parsed_imm and not parsed_imm.ambiguous and parsed_imm.normalized_date is not None:
            eff_date_obj = parsed_imm.normalized_date
            meta["extracted_effective_date"] = parsed_imm.iso_string
            meta["valid_from"] = parsed_imm.iso_string
            provenance["effective_date"] = {
                "value": parsed_imm.iso_string,
                "source_span": "IMMEDIATE EFFECT + publication date",
                "confidence": 0.9,
            }

    for app_match in _HEADER_APPROVAL_DATE_RE.finditer(full_text):
        app_candidate = app_match.group(1) or app_match.group(2) or ""
        app_raw = _strip_next_header_label(app_candidate)
        parsed_app = normalize_date_expression(app_raw)
        if parsed_app and not parsed_app.ambiguous and parsed_app.iso_string:
            meta["approval_date"] = parsed_app.iso_string
            provenance["approval_date"] = {
                "value": parsed_app.iso_string,
                "source_span": app_match.group(0).strip()[:160],
                "confidence": 0.93,
            }
            break

    for exp_match in _HEADER_EXP_DATE_RE.finditer(full_text):
        exp_raw = _strip_next_header_label(exp_match.group(1))
        parsed_exp = normalize_date_expression(exp_raw)
        if parsed_exp and not parsed_exp.ambiguous and parsed_exp.iso_string:
            meta["expiry_date"] = parsed_exp.iso_string
            meta["valid_to"] = parsed_exp.iso_string
            provenance["valid_to"] = {
                "value": parsed_exp.iso_string,
                "source_span": exp_match.group(0).strip()[:160],
                "confidence": 0.92,
            }
            break

    auth_match = _HEADER_AUTHORITY_RE.search(full_text)
    if auth_match:
        authority_val = _strip_next_header_label(auth_match.group(1))
        if authority_val:
            meta["authority"] = authority_val[:200]
            provenance["authority"] = {
                "value": meta["authority"],
                "source_span": auth_match.group(0).strip()[:180],
                "confidence": 0.94,
            }

    owner_match = _HEADER_OWNER_RE.search(full_text)
    if owner_match:
        owner_val = _strip_next_header_label(owner_match.group(1))
        if owner_val:
            meta["owner"] = owner_val[:160]
            provenance["owner"] = {
                "value": meta["owner"],
                "source_span": owner_match.group(0).strip()[:160],
                "confidence": 0.90,
            }
    elif meta.get("authority") and not any(
        tok in str(meta["authority"]).upper()
        for tok in (
            "ORIGINAL_POLICY",
            "AMENDMENT",
            "CONTRACT",
            "REGULATORY",
            "COMPLIANCE_REPORT",
            "EMPLOYEE_RECORD",
            "SUPPORTING_EVIDENCE",
            "UNKNOWN",
            "DRAFT",
        )
    ):
        meta["owner"] = str(meta["authority"])[:160]

    ver_match = _HEADER_VERSION_RE.search(full_text)
    if ver_match:
        meta["header_version"] = ver_match.group(1).strip()
        provenance["version"] = {
            "value": meta["header_version"],
            "source_span": ver_match.group(0).strip()[:80],
            "confidence": 0.94,
        }

    is_draft = bool(
        re.search(
            r"\b(?:DRAFT\s+AMENDMENT|UNAPPROVED\s+DRAFT|STATUS\s*[:\-]\s*(?:DRAFT|UNAPPROVED)|"
            r"\(DRAFT\)|unapproved\s+proposal|not\s+(?:yet\s+)?formally\s+approved)\b",
            full_text,
            re.IGNORECASE,
        )
    )
    if is_draft:
        meta["approval_status"] = "DRAFT"
        meta["is_draft"] = True
        provenance["approval_status"] = {
            "value": "DRAFT",
            "source_span": "Explicit draft/unapproved header marker",
            "confidence": 0.95,
        }
    elif (
        meta.get("approval_date")
        or meta.get("execution_date")
        or re.search(
            r"\b(?:FORMALLY\s+APPROVED|SIGNED\s+COPY|EXECUTED|Approved\s+by\b.*\bon\b)\b",
            full_text,
            re.IGNORECASE,
        )
    ):
        if not re.search(r"\bnot\s+a\s+formally\s+approved\b", full_text, re.IGNORECASE):
            meta["approval_status"] = "APPROVED"
            provenance["approval_status"] = {
                "value": "APPROVED",
                "source_span": "Explicit approval/execution/signed header marker",
                "confidence": 0.93,
            }

    superseded_refs: list[str] = []
    for sup_match in _SUPERSEDED_REF_RE.finditer(full_text):
        ref_val = sup_match.group(1).strip()
        if ref_val and ref_val not in superseded_refs:
            superseded_refs.append(ref_val[:120])
    if superseded_refs:
        meta["superseded_refs"] = superseded_refs
        provenance["superseded_refs"] = {
            "value": superseded_refs,
            "source_span": ", ".join(superseded_refs)[:180],
            "confidence": 0.88,
        }

    if provenance:
        meta["metadata_provenance"] = provenance

    return meta, eff_date_obj


def ingest_uploaded_content(
    db: Session,
    settings: Settings,
    filename: str,
    content: bytes,
    *,
    temporary_session_id: str | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> DocumentUploadItemResult:
    """Validate, extract, classify, and atomically persist an uploaded document."""
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    upload_dir = Path(settings.UPLOAD_DIR)
    if temporary_session_id:
        target_dir = upload_dir / "temp_sessions" / temporary_session_id
        stored_rel_prefix = f"temp_sessions/{temporary_session_id}/"
    else:
        target_dir = upload_dir
        stored_rel_prefix = ""
    target_dir.mkdir(parents=True, exist_ok=True)
    stored_path: Path | None = None

    try:
        safe_name = Path(filename or "").name.strip()
        lower_name = safe_name.lower()
        stem_lower = Path(safe_name).stem.lower()
        if (
            not safe_name
            or lower_name.startswith(("~$", "."))
            or stem_lower == "readme"
            or stem_lower.startswith("readme.")
            or lower_name in {"thumbs.db", ".ds_store"}
            or lower_name.endswith((".tmp", ".bak", ".swp", ".swo", ".part", ".crdownload"))
        ):
            raise ValueError(
                "Irrelevant, README, lock, or temporary files cannot enter the evidence pipeline."
            )

        if len(content) > max_bytes:
            raise ValueError(f"File exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB upload limit.")

        if not content:
            raise ValueError("The uploaded file is empty.")

        sha256 = hashlib.sha256(content).hexdigest()
        existing = get_document_by_sha256(db, sha256, temporary_session_id=temporary_session_id)
        if existing is not None:
            return DocumentUploadItemResult(
                filename=filename,
                document_id=existing.document_id,
                status=ProcessingStatus(existing.status),
                document_type=DocumentType(existing.document_type),
                is_duplicate=True,
            )

        extracted = extract_document(filename, content)
        classification = classify_document(extracted.full_text)
        extracted_chunks = build_chunks(extracted)
        header_meta, extracted_eff_date = _extract_document_header_metadata(extracted.full_text)

        document_id = str(uuid4())
        version_id = str(uuid4())

        disk_ext = Path(extracted.filename).suffix.lower() or f".{extracted.file_format.value}"
        stored_filename = f"{uuid4().hex}{disk_ext}"
        stored_path = target_dir / stored_filename
        stored_path.write_bytes(content)

        computed_rank = get_authority_rank(classification.predicted_type)
        if str(header_meta.get("approval_status") or "").upper() in {"DRAFT", "UNAPPROVED"}:
            computed_rank = min(computed_rank, 10)

        authority_explicitly_unknown = (
            "UNKNOWN" in (classification.evidence_span or "").upper()
            or bool(extracted.metadata.get("ocr_noise_detected"))
        )
        document = Document(
            document_id=document_id,
            filename=extracted.filename[:255],
            file_format=extracted.file_format.value,
            file_size_bytes=len(content),
            sha256=sha256,
            document_type=classification.predicted_type.value,
            classification_confidence=classification.confidence,
            classification_method=classification.method.value,
            classification_evidence_span=classification.evidence_span,
            authority_rank=computed_rank,
            effective_date=extracted_eff_date,
            temporary_session_id=temporary_session_id,
            status=ProcessingStatus.COMPLETED.value,
            chunk_count=len(extracted_chunks),
            injection_flagged=any(chunk.injection_flagged for chunk in extracted_chunks),
            document_metadata={
                **extracted.metadata,
                **header_meta,
                "authority_type": classification.predicted_type.value,
                "authority_rank": computed_rank,
                "authority_explicitly_unknown": authority_explicitly_unknown,
                "category_fallback": (
                    classification.predicted_type == DocumentType.UNKNOWN
                    and not authority_explicitly_unknown
                ),
                "stored_filename": f"{stored_rel_prefix}{stored_filename}",
            },
        )

        ver_label = (
            f"v{header_meta['header_version']}" if header_meta.get("header_version") else "v1"
        )
        version = DocumentVersion(
            version_id=version_id,
            document_id=document_id,
            version_label=ver_label,
            effective_date=extracted_eff_date,
        )

        chunks = [
            DocumentChunk(
                chunk_id=str(uuid4()),
                document_id=document_id,
                version_id=version_id,
                filename=extracted.filename[:255],
                page_number=chunk.page_number,
                clause_id=chunk.clause_id,
                char_start=chunk.char_start,
                char_end=chunk.char_end,
                text=chunk.text,
                injection_flagged=chunk.injection_flagged,
                injection_patterns=list(chunk.injection_patterns),
            )
            for chunk in extracted_chunks
        ]

        saved_document = save_document_ingestion(db, document, version, chunks)
        doc_embedding_status = "PENDING"
        try:
            vec_health = get_embedding_health(settings)
            if (
                not is_embedder_ready(settings.EMBEDDING_MODEL)
                and settings.should_defer_cold_embedding
            ):
                if vec_health["embedding_status"].value == "UNAVAILABLE":
                    doc_embedding_status = "UNAVAILABLE"
                else:
                    doc_embedding_status = "PENDING"
                meta = dict(saved_document.document_metadata or {})
                meta["embedding_status"] = doc_embedding_status
                if vec_health.get("embedding_error"):
                    meta["embedding_error"] = vec_health["embedding_error"]
                saved_document.document_metadata = meta
                db.commit()
                if doc_embedding_status == "PENDING":
                    warmup_embedder_async(settings.EMBEDDING_MODEL)
                    if session_factory is not None:
                        enqueue_document_embedding(
                            session_factory, settings, saved_document.document_id
                        )
            else:
                vec_res = index_document_chunks(db, settings, saved_document.document_id)
                doc_embedding_status = str(vec_res.get("embedding_status") or "READY")
        except Exception as vec_exc:
            doc_embedding_status = "DEGRADED"
            logger.warning(
                "chroma_ingest_index_failed",
                document_id=saved_document.document_id,
                error=type(vec_exc).__name__,
            )
        return DocumentUploadItemResult(
            filename=filename,
            document_id=saved_document.document_id,
            status=ProcessingStatus.COMPLETED,
            document_type=classification.predicted_type,
            is_duplicate=False,
            embedding_status=doc_embedding_status,
        )

    except DocumentIngestionError as exc:
        db.rollback()
        if stored_path is not None:
            stored_path.unlink(missing_ok=True)
        return DocumentUploadItemResult(
            filename=filename,
            status=ProcessingStatus.FAILED,
            error_message=exc.message,
        )

    except ValueError as exc:
        db.rollback()
        if stored_path is not None:
            stored_path.unlink(missing_ok=True)
        return DocumentUploadItemResult(
            filename=filename,
            status=ProcessingStatus.FAILED,
            error_message=str(exc),
        )

    except Exception as exc:
        db.rollback()
        if stored_path is not None:
            stored_path.unlink(missing_ok=True)
        logger.exception("document_ingestion_unexpected_failure", exc_type=type(exc).__name__)
        return DocumentUploadItemResult(
            filename=filename,
            status=ProcessingStatus.FAILED,
            error_message="Document processing failed. Check the file format and server logs.",
        )


def list_documents_paginated(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    document_type: DocumentType | None = None,
    status: ProcessingStatus | None = None,
    search: str | None = None,
    include_archived: bool = False,
    sort_by: Literal["created_at", "filename", "authority_rank", "file_size_bytes"] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
) -> DocumentListResponse:
    """Return a paginated, filtered, and sorted document summary page."""
    doc_type_val = document_type.value if document_type is not None else None
    status_val = status.value if status is not None else None

    rows = list_documents(
        db,
        offset=offset,
        limit=limit,
        document_type=doc_type_val,
        status=status_val,
        search=search,
        include_archived=include_archived,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    total = count_documents(
        db,
        document_type=doc_type_val,
        status=status_val,
        search=search,
        include_archived=include_archived,
    )
    rel_counts_by_doc = _compute_document_relationship_counts(db, [row.document_id for row in rows])
    return DocumentListResponse(
        items=[_to_document_summary(row, rel_counts_by_doc.get(row.document_id)) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


def get_document_detail(db: Session, document_id: str) -> DocumentDetailResponse:
    """Retrieve complete details, versions, and ordered chunks for a single document."""
    doc = get_document_with_versions(db, document_id)
    if doc is None or doc.temporary_session_id is not None:
        raise NotFoundError(
            "Document not found.",
            details={"document_id": document_id},
        )
    chunks = get_document_chunks(db, document_id)
    rel_counts = _compute_document_relationship_counts(db, [document_id]).get(document_id)
    summary = _to_document_summary(doc, rel_counts)
    return DocumentDetailResponse(
        **summary.model_dump(),
        classification_evidence_span=doc.classification_evidence_span,
        metadata=_sanitize_public_metadata(doc.document_metadata),
        versions=[_to_version_schema(v) for v in doc.versions],
        chunks=[_to_chunk_schema(c) for c in chunks],
    )


def list_document_versions(db: Session, document_id: str) -> DocumentVersionListResponse:
    """Retrieve all versions associated with an existing document."""
    doc = get_document_by_id(db, document_id)
    if doc is None or doc.temporary_session_id is not None:
        raise NotFoundError(
            "Document not found.",
            details={"document_id": document_id},
        )
    versions = get_document_versions(db, document_id)
    return DocumentVersionListResponse(
        document_id=document_id,
        items=[_to_version_schema(v) for v in versions],
        total=len(versions),
    )


def list_document_chunks(
    db: Session,
    document_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
) -> DocumentChunkListResponse:
    """Retrieve paginated, ordered chunks associated with an existing document."""
    doc = get_document_by_id(db, document_id)
    if doc is None or doc.temporary_session_id is not None:
        raise NotFoundError(
            "Document not found.",
            details={"document_id": document_id},
        )
    chunks = get_document_chunks(db, document_id, offset=offset, limit=limit)
    total = count_document_chunks(db, document_id)
    items = [
        DocumentChunkItem(
            **_to_chunk_schema(chunk).model_dump(),
            chunk_index=offset + idx,
        )
        for idx, chunk in enumerate(chunks)
    ]
    return DocumentChunkListResponse(
        document_id=document_id,
        items=items,
        total=total,
        offset=offset,
        limit=limit,
    )


def set_document_archive_state(
    db: Session,
    document_id: str,
    *,
    archived: bool,
) -> DocumentSummary:
    """Soft-archive or restore a stored document without deleting audit/verification history."""
    doc = get_document_with_versions(db, document_id)
    if doc is None or doc.temporary_session_id is not None:
        raise NotFoundError("Document not found.", details={"document_id": document_id})
    doc.is_archived = archived
    doc.archived_at = utc_now() if archived else None
    db.commit()
    db.refresh(doc)
    return _to_document_summary(doc)


def resolve_document_download(
    db: Session,
    settings: Settings,
    document_id: str,
    *,
    allow_temporary_session_id: str | None = None,
) -> tuple[Path, str]:
    """Resolve the stored file path and sanitized download filename safely."""
    doc = get_document_by_id(db, document_id)
    if doc is None or (
        doc.temporary_session_id is not None
        and doc.temporary_session_id != allow_temporary_session_id
    ):
        raise NotFoundError("Document not found.", details={"document_id": document_id})
    stored_filename = (doc.document_metadata or {}).get("stored_filename")
    if not isinstance(stored_filename, str) or not stored_filename:
        raise NotFoundError(
            "Stored binary file reference missing for document.",
            details={"document_id": document_id},
        )
    storage = create_storage_backend(settings, kind="uploads")
    resolved_path = storage.resolve_local_path(stored_filename)
    return resolved_path, doc.filename
