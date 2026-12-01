"""Structured claim extraction, normalization, and entity linking service."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.database.models.claim import EntityRecord, ExtractedClaim
from app.database.models.evidence import EvidenceRecord
from app.exceptions import LLMClientError, NotFoundError
from app.llm.protocol import LLMClientProtocol
from app.logging_config import get_logger
from app.repositories.claims import (
    EntitySpec,
    compute_claim_sha256,
    count_claims,
    get_claim_by_id,
    get_claims_by_document,
    list_claims,
    save_claims_with_entities,
)
from app.repositories.documents import get_document_by_id
from app.repositories.evidence import count_evidence, get_evidence_by_document
from app.schemas.claims import (
    ClaimExtractionResponse,
    ClaimListResponse,
    EntityResponse,
    ExtractedClaimResponse,
)
from app.schemas.enums import ClaimType, EntityType, ExecutionMode, ExtractionMethod
from app.security.injection import detect_injection_patterns
from app.services.normalization import (
    normalize_date_expression,
    normalize_money_expression,
    normalize_name,
    normalize_percentage_expression,
    normalize_quantity_expression,
)

logger = get_logger(__name__)

_ENTITLEMENT_RE = re.compile(
    r"^(?P<subject>.+?)\s+(?:are|is)\s+entitled\s+to\s+(?P<object>.+?)\.?$",
    re.IGNORECASE,
)
_AMENDMENT_CHANGE_RE = re.compile(
    r"(?P<subject>(?:Clause|Section|Article)\s+[\w.-]+)\s+changes?\s+from\s+"
    r"(?P<old>.+?)\s+to\s+(?P<new>.+?)\.?$",
    re.IGNORECASE,
)
_AMENDMENT_ACTION_RE = re.compile(
    r"^(?P<subject>.+?)\s+hereby\s+(?P<predicate>amends?|replaces?|supersedes?)\s+"
    r"(?P<object>.+?)\.?$",
    re.IGNORECASE,
)
_EFFECTIVE_DATE_RE = re.compile(
    r"(?:effective\s+date\s*[:=-]?\s*|takes?\s+effect\s+on\s+|effective\s+(?:from|as\s+of|on)\s+)"
    r"(?P<date_expr>[^.;\n]+)",
    re.IGNORECASE,
)
_MODAL_RE = re.compile(
    r"^(?P<subject>.+?)\s+"
    r"(?P<modal>must\s+not|shall\s+not|may\s+not|shall\s+be\s+\w+|must|shall|may|"
    r"is\s+required\s+to|are\s+required\s+to)\s+(?P<object>.+?)\.?$",
    re.IGNORECASE,
)
_IS_ARE_RE = re.compile(
    r"^(?P<subject>[A-Za-z0-9 ,/'\"-]{3,120}?)\s+(?:is|are)\s+(?P<object>.+?)\.?$",
    re.IGNORECASE,
)

_DEPARTMENT_RE = re.compile(
    r"\b(?:Human\s+Resources|HR|Finance|Legal|Compliance|Payroll|Engineering|IT)\b"
    r"(?:\s+Department)?",
    re.IGNORECASE,
)
_ORG_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9&'-]+(?:\s+[A-Z][A-Za-z0-9&'-]+){0,3}\s+"
    r"(?:Inc\.|Corp\.|LLC|Ltd\.|Company|Authority|Ministry)|Vendor|Client|Employer)\b"
)
_POLICY_REF_RE = re.compile(
    r"\b(?:(?:HR|Company|Corporate)\s+Policy(?:\s+v\d+(?:\.\d+)*)?|"
    r"(?:Clause|Section|Article)\s+\d+(?:\.\d+)*)\b",
    re.IGNORECASE,
)
_CONTRACT_REF_RE = re.compile(
    r"\b(?:Agreement|Contract|Statement\s+of\s+Work|Master\s+Services\s+Agreement|NDA)\b",
    re.IGNORECASE,
)
_LOCATION_RE = re.compile(
    r"\b(?:located\s+in|jurisdiction\s+of|in\s+the\s+state\s+of)\s+"
    r"([A-Z][A-Za-z\s]{2,40}?)(?=[.,;\n]|$)"
)
_PERSON_ROLE_RE = re.compile(
    r"\b(?:Employees?|Contractors?|Managers?|Directors?|Staff|Executive\s+Officers?)\b",
    re.IGNORECASE,
)


@dataclass
class CandidateClaim:
    """In-memory candidate claim prior to repository persistence."""

    evidence_id: str
    document_id: str
    document_version_id: str
    subject: str
    predicate: str
    object_value: str
    claim_text: str
    claim_type: ClaimType
    normalized_value: str | None
    normalized_unit: str | None
    normalized_date: date | None
    confidence: float
    extraction_method: ExtractionMethod
    metadata: dict[str, Any] = field(default_factory=dict)
    entities: list[EntitySpec] = field(default_factory=list)


def identify_entities(text: str) -> list[EntitySpec]:
    """Identify typed entities conservatively from a claim/evidence string."""
    if not text or not text.strip():
        return []

    specs: list[EntitySpec] = []
    seen: set[tuple[str, str]] = set()

    def _add(entity_type: EntityType, original: str, meta: dict[str, Any] | None = None) -> None:
        cleaned = " ".join(original.strip().split())
        if not cleaned:
            return
        norm = normalize_name(cleaned)
        if not norm:
            return
        key = (entity_type.value, norm)
        if key in seen:
            return
        seen.add(key)
        specs.append(
            EntitySpec(
                entity_type=entity_type.value,
                original_name=cleaned[:255],
                normalized_name=norm[:255],
                metadata=meta or {},
            )
        )

    date_res = normalize_date_expression(text)
    if date_res is not None:
        _add(
            EntityType.DATE,
            date_res.original_text,
            {"iso_date": date_res.iso_string, "ambiguous": date_res.ambiguous},
        )

    money_res = normalize_money_expression(text)
    if money_res is not None:
        _add(
            EntityType.MONEY,
            money_res.original_text,
            {"amount": money_res.amount, "currency": money_res.currency},
        )

    qty_res = normalize_quantity_expression(text)
    if qty_res is not None:
        _add(
            EntityType.QUANTITY,
            qty_res.original_text,
            {"value": qty_res.value, "unit": qty_res.unit},
        )
    else:
        pct_res = normalize_percentage_expression(text)
        if pct_res is not None:
            _add(
                EntityType.QUANTITY,
                pct_res.original_text,
                {"value": pct_res.value, "unit": pct_res.unit},
            )

    for match in _DEPARTMENT_RE.finditer(text):
        _add(EntityType.DEPARTMENT, match.group(0))

    for match in _ORG_RE.finditer(text):
        _add(EntityType.ORGANIZATION, match.group(1))

    for match in _POLICY_REF_RE.finditer(text):
        _add(EntityType.POLICY, match.group(0))

    for match in _CONTRACT_REF_RE.finditer(text):
        _add(EntityType.CONTRACT, match.group(0))

    for match in _LOCATION_RE.finditer(text):
        _add(EntityType.LOCATION, match.group(1))

    for match in _PERSON_ROLE_RE.finditer(text):
        _add(EntityType.PERSON, match.group(0))

    return specs


def _enrich_normalization(
    text: str,
) -> tuple[str | None, str | None, date | None, dict[str, Any]]:
    """Extract normalized value, unit, date, and ambiguity flags without mutating original text."""
    meta: dict[str, Any] = {}
    norm_date: date | None = None
    norm_val: str | None = None
    norm_unit: str | None = None

    date_res = normalize_date_expression(text)
    if date_res is not None:
        norm_date = date_res.normalized_date
        if date_res.ambiguous:
            meta["ambiguous_date"] = True
            meta["raw_date_expression"] = date_res.original_text
        elif date_res.iso_string:
            norm_val = date_res.iso_string

    money_res = normalize_money_expression(text)
    if money_res is not None:
        norm_val = money_res.amount
        norm_unit = money_res.currency
        return norm_val, norm_unit, norm_date, meta

    pct_res = normalize_percentage_expression(text)
    if pct_res is not None:
        norm_val = pct_res.value
        norm_unit = pct_res.unit
        return norm_val, norm_unit, norm_date, meta

    qty_res = normalize_quantity_expression(text)
    if qty_res is not None:
        norm_val = qty_res.value
        norm_unit = qty_res.unit
        return norm_val, norm_unit, norm_date, meta

    return norm_val, norm_unit, norm_date, meta


def _extract_deterministic_candidates(evidence: EvidenceRecord) -> list[CandidateClaim]:
    """Deterministically decompose a single EvidenceRecord into structured claims."""
    text = evidence.evidence_text.strip()
    if not text:
        return []

    candidates: list[CandidateClaim] = []
    entities = identify_entities(text)

    amend_change = _AMENDMENT_CHANGE_RE.search(text)
    if amend_change:
        new_part = amend_change.group("new").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(new_part)
        norm_meta["original_value"] = amend_change.group("old").strip()
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=amend_change.group("subject").strip(),
                predicate="changes_to",
                object_value=new_part,
                claim_text=text,
                claim_type=ClaimType.AMENDMENT,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=norm_date,
                confidence=0.88,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=norm_meta,
                entities=entities,
            )
        )
        return candidates

    amend_action = _AMENDMENT_ACTION_RE.match(text)
    if amend_action:
        obj = amend_action.group("object").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(text)
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=amend_action.group("subject").strip(),
                predicate=amend_action.group("predicate").strip().lower(),
                object_value=obj,
                claim_text=text,
                claim_type=ClaimType.AMENDMENT,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=norm_date,
                confidence=0.85,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=norm_meta,
                entities=entities,
            )
        )
        return candidates

    eff_date = _EFFECTIVE_DATE_RE.search(text)
    if eff_date:
        raw_expr = eff_date.group("date_expr").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(raw_expr)
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject="Document",
                predicate="effective_date",
                object_value=raw_expr,
                claim_text=text,
                claim_type=ClaimType.DEADLINE,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=norm_date,
                confidence=0.85 if norm_date is not None else 0.55,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=norm_meta,
                entities=entities,
            )
        )
        return candidates

    entitlement = _ENTITLEMENT_RE.match(text)
    if entitlement:
        obj = entitlement.group("object").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(obj)
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=entitlement.group("subject").strip(),
                predicate="entitled_to",
                object_value=obj,
                claim_text=text,
                claim_type=ClaimType.ENTITLEMENT,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=norm_date,
                confidence=0.86,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=norm_meta,
                entities=entities,
            )
        )
        return candidates

    modal = _MODAL_RE.match(text)
    if modal:
        raw_modal = " ".join(modal.group("modal").lower().split())
        obj = modal.group("object").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(obj)
        if "not" in raw_modal:
            claim_type = ClaimType.RESTRICTION
            predicate = "must_not"
        elif raw_modal == "may":
            claim_type = ClaimType.PERMISSION
            predicate = "may"
        else:
            claim_type = ClaimType.OBLIGATION
            predicate = "must"
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=modal.group("subject").strip(),
                predicate=predicate,
                object_value=obj,
                claim_text=text,
                claim_type=claim_type,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=norm_date,
                confidence=0.82,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=norm_meta,
                entities=entities,
            )
        )
        return candidates

    is_are = _IS_ARE_RE.match(text)
    if is_are:
        obj = is_are.group("object").strip()
        norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(obj)
        money_res = normalize_money_expression(obj)
        pct_res = normalize_percentage_expression(obj)
        claim_type = (
            ClaimType.FINANCIAL
            if (money_res is not None or pct_res is not None)
            else ClaimType.POLICY_FACT
        )
        candidates.append(
            CandidateClaim(
                evidence_id=evidence.evidence_id,
                document_id=evidence.document_id,
                document_version_id=evidence.version_id,
                subject=is_are.group("subject").strip(),
                predicate="is",
                object_value=obj,
                claim_text=text,
                claim_type=claim_type,
                normalized_value=norm_val,
                normalized_unit=norm_unit,
                normalized_date=norm_date,
                confidence=0.75 if norm_val is not None else 0.65,
                extraction_method=ExtractionMethod.RULE_BASED,
                metadata=norm_meta,
                entities=entities,
            )
        )

    return candidates


def extract_claims_from_evidence(
    evidence: EvidenceRecord,
    *,
    llm_client: LLMClientProtocol | None = None,
    use_llm: bool = True,
) -> tuple[list[CandidateClaim], bool]:
    """Extract candidate claims from a single EvidenceRecord.

    Returns (candidates, ignored_due_to_injection).
    """
    text = (evidence.evidence_text or "").strip()
    if not text:
        return [], False

    if detect_injection_patterns(text):
        return [], True

    chunk_flagged = bool((evidence.evidence_metadata or {}).get("source_chunk_injection_flagged"))

    candidates = _extract_deterministic_candidates(evidence)

    if (
        use_llm
        and llm_client is not None
        and llm_client.mode == ExecutionMode.LIVE_LLM
        and not chunk_flagged
    ):
        try:
            resp = llm_client.propose_claims(
                text,
                {
                    "document_id": evidence.document_id,
                    "version_id": evidence.version_id,
                    "evidence_id": evidence.evidence_id,
                    "category": evidence.evidence_category,
                },
            )
            seen_texts = {
                (c.subject.lower(), c.predicate.lower(), c.claim_text) for c in candidates
            }
            for proposal in resp.proposals:
                supporting = proposal.supporting_text.strip()
                if (
                    not supporting
                    or supporting not in text
                    or detect_injection_patterns(supporting)
                ):
                    continue
                key = (
                    proposal.subject.strip().lower(),
                    proposal.predicate.strip().lower(),
                    supporting,
                )
                if key in seen_texts:
                    continue
                seen_texts.add(key)

                raw_obj = str(proposal.value)
                if proposal.unit:
                    raw_obj = f"{proposal.value} {proposal.unit}"
                norm_val, norm_unit, norm_date, norm_meta = _enrich_normalization(raw_obj)
                if norm_date is None and proposal.valid_from is not None:
                    norm_date = proposal.valid_from
                    if norm_val is None:
                        norm_val = proposal.valid_from.isoformat()

                candidates.append(
                    CandidateClaim(
                        evidence_id=evidence.evidence_id,
                        document_id=evidence.document_id,
                        document_version_id=evidence.version_id,
                        subject=proposal.subject.strip()[:255],
                        predicate=proposal.predicate.strip()[:120],
                        object_value=raw_obj,
                        claim_text=supporting,
                        claim_type=ClaimType.POLICY_FACT,
                        normalized_value=norm_val,
                        normalized_unit=norm_unit,
                        normalized_date=norm_date,
                        confidence=min(max(float(proposal.confidence), 0.0), 1.0),
                        extraction_method=ExtractionMethod.LLM_QWEN3,
                        metadata=norm_meta,
                        entities=identify_entities(supporting),
                    )
                )
        except (LLMClientError, ValueError, TypeError) as exc:
            logger.warning(
                "llm_claim_extraction_fallback",
                evidence_id=evidence.evidence_id,
                error=str(exc),
            )

    return candidates, False


def _to_entity_response(entity: EntityRecord) -> EntityResponse:
    return EntityResponse(
        entity_id=UUID(entity.entity_id),
        entity_type=entity.entity_type,
        original_name=entity.original_name,
        normalized_name=entity.normalized_name,
        metadata=dict(entity.entity_metadata or {}),
        created_at=entity.created_at,
        updated_at=entity.updated_at,
    )


def _to_claim_response(claim: ExtractedClaim) -> ExtractedClaimResponse:
    return ExtractedClaimResponse(
        claim_id=UUID(claim.claim_id),
        document_id=UUID(claim.document_id),
        document_version_id=UUID(claim.document_version_id),
        evidence_id=UUID(claim.evidence_id),
        subject=claim.subject,
        predicate=claim.predicate,
        object_value=claim.object_value,
        claim_text=claim.claim_text,
        claim_type=ClaimType(claim.claim_type),
        normalized_value=claim.normalized_value,
        normalized_unit=claim.normalized_unit,
        normalized_date=claim.normalized_date,
        confidence=claim.confidence,
        extraction_method=ExtractionMethod(claim.extraction_method),
        metadata=dict(claim.claim_metadata or {}),
        entities=[_to_entity_response(ent) for ent in (claim.entities or [])],
        created_at=claim.created_at,
        updated_at=claim.updated_at,
    )


def extract_and_persist_document_claims(
    db: Session,
    document_id: str,
    *,
    llm_client: LLMClientProtocol | None = None,
    use_llm: bool = True,
) -> ClaimExtractionResponse:
    """Load persisted evidence for a document, extract claims, normalize, and persist."""
    doc = get_document_by_id(db, document_id)
    if doc is None:
        raise NotFoundError("Document not found.", details={"document_id": document_id})

    total_ev = count_evidence(db, document_id=document_id)
    evidence_records: list[EvidenceRecord] = []
    offset = 0
    batch_size = 100
    while offset < total_ev:
        batch = get_evidence_by_document(db, document_id, offset=offset, limit=batch_size)
        if not batch:
            break
        evidence_records.extend(batch)
        offset += len(batch)

    ignored_injection = 0
    claims_to_save: list[tuple[ExtractedClaim, list[EntitySpec]]] = []

    for ev in evidence_records:
        if ev.document_id != document_id or not ev.version_id:
            continue
        candidates, was_ignored = extract_claims_from_evidence(
            ev,
            llm_client=llm_client,
            use_llm=use_llm,
        )
        if was_ignored:
            ignored_injection += 1
            continue
        for cand in candidates:
            orm_claim = ExtractedClaim(
                claim_id=str(uuid4()),
                document_id=cand.document_id,
                document_version_id=cand.document_version_id,
                evidence_id=cand.evidence_id,
                subject=cand.subject[:255],
                predicate=cand.predicate[:120],
                object_value=cand.object_value,
                claim_text=cand.claim_text,
                claim_sha256=compute_claim_sha256(
                    cand.evidence_id,
                    cand.subject,
                    cand.predicate,
                    cand.object_value,
                    cand.claim_text,
                ),
                claim_type=cand.claim_type.value,
                normalized_value=cand.normalized_value,
                normalized_unit=cand.normalized_unit,
                normalized_date=cand.normalized_date,
                confidence=cand.confidence,
                extraction_method=cand.extraction_method.value,
                claim_metadata=cand.metadata,
            )
            claims_to_save.append((orm_claim, cand.entities))

    saved_claims, skipped_duplicates = save_claims_with_entities(db, document_id, claims_to_save)
    return ClaimExtractionResponse(
        document_id=UUID(document_id),
        evidence_processed=len(evidence_records),
        ignored_injection_evidence=ignored_injection,
        extracted_count=len(claims_to_save),
        saved_count=len(saved_claims),
        skipped_duplicates=skipped_duplicates,
        items=[_to_claim_response(claim) for claim in saved_claims],
    )


def list_claims_paginated(
    db: Session,
    *,
    offset: int = 0,
    limit: int = 20,
    document_id: str | None = None,
    evidence_id: str | None = None,
    claim_type: ClaimType | None = None,
    entity: str | None = None,
) -> ClaimListResponse:
    """List paginated extracted claims with optional filtering."""
    claim_type_val = claim_type.value if claim_type is not None else None
    rows = list_claims(
        db,
        offset=offset,
        limit=limit,
        document_id=document_id,
        evidence_id=evidence_id,
        claim_type=claim_type_val,
        entity_name=entity,
    )
    total = count_claims(
        db,
        document_id=document_id,
        evidence_id=evidence_id,
        claim_type=claim_type_val,
        entity_name=entity,
    )
    return ClaimListResponse(
        items=[_to_claim_response(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


def get_claim_detail(db: Session, claim_id: str) -> ExtractedClaimResponse:
    """Retrieve a single extracted claim by ID or raise NotFoundError."""
    claim = get_claim_by_id(db, claim_id)
    if claim is None:
        raise NotFoundError("Claim not found.", details={"claim_id": claim_id})
    return _to_claim_response(claim)


def list_document_claims(
    db: Session,
    document_id: str,
    *,
    offset: int = 0,
    limit: int = 50,
    claim_type: ClaimType | None = None,
) -> ClaimListResponse:
    """Retrieve paginated claims belonging to a specific document."""
    doc = get_document_by_id(db, document_id)
    if doc is None:
        raise NotFoundError("Document not found.", details={"document_id": document_id})
    claim_type_val = claim_type.value if claim_type is not None else None
    rows = get_claims_by_document(
        db,
        document_id,
        offset=offset,
        limit=limit,
        claim_type=claim_type_val,
    )
    total = count_claims(
        db,
        document_id=document_id,
        claim_type=claim_type_val,
    )
    return ClaimListResponse(
        items=[_to_claim_response(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )
