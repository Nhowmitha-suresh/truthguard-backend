"""Synthetic starter dataset generator and persistent dataset management for AI Lab."""

from __future__ import annotations

import json
import random
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models.ai_lab import TrainingDataset
from app.exceptions import NotFoundError, ValidationError
from app.schemas.ai_lab import (
    TRAINING_CATEGORIES,
    DatasetListResponse,
    DatasetResponse,
)
from training.dataset_validator import validate_and_split_jsonl

_SYSTEM_PROMPT = (
    "You are TruthGuard, a document verification assistant. Use supplied evidence, "
    "identify uncertainty, respect dates and authority scope, and never invent citations."
)


def generate_synthetic_starter_jsonl(*, samples_per_category: int = 3, seed: int = 42) -> str:
    """Create deterministic synthetic Qwen3 chat JSONL records across all 9 categories."""
    rng = random.Random(seed)
    orgs = ["Northstar Logistics", "Helios Grid Ltd", "Verdant BioSystems", "Cobalt Clearinghouse"]
    policies = [
        "Remote Work Policy",
        "Procurement SLA",
        "Data Retention Directive",
        "Travel Expense Policy",
    ]

    lines: list[str] = []
    for cat in TRAINING_CATEGORIES:
        for idx in range(samples_per_category):
            org = orgs[(idx + rng.randint(0, 3)) % len(orgs)]
            pol = policies[(idx + rng.randint(0, 3)) % len(policies)]
            val_a = 15 + idx * 5
            val_b = val_a + 10
            group_id = f"syn-{cat.lower()}-{idx + 1}"

            if cat == "CLAIM_EXTRACTION":
                user = (
                    f"[{org} - {pol}] Full-time staff receive {val_a} calendar days of "
                    "annual leave effective 2025-01-01."
                )
                assistant = json.dumps(
                    {
                        "claims": [
                            {
                                "subject": "full-time staff",
                                "predicate": "receive_annual_leave",
                                "value": str(val_a),
                                "unit": "calendar_days",
                                "effective_date": "2025-01-01",
                            }
                        ]
                    }
                )
            elif cat == "CLAIM_NORMALISATION":
                user = f"Normalize obligation for {org}: Payment settles in {val_a} business days."
                assistant = json.dumps(
                    {
                        "normalized_subject": "payment_settlement",
                        "normalized_value": str(val_a),
                        "normalized_unit": "business_days",
                    }
                )
            elif cat == "AMENDMENT_DETECTION":
                user = (
                    f"Amendment notice for {pol} ({org}): Section 4.1 notice period replaced "
                    f"with {val_b} days effective 2025-07-01."
                )
                assistant = json.dumps(
                    {
                        "operation": "REPLACE",
                        "target_clause": "Section 4.1",
                        "new_value": f"{val_b} days",
                        "effective_date": "2025-07-01",
                    }
                )
            elif cat == "CONFLICT_CLASSIFICATION":
                user = (
                    f"{pol} A ({org}) allows remote work for {val_a % 4 + 1} days per week. "
                    f"{pol} B allows {(val_a % 4) + 2} days/week for 2025 permanent staff. Compare."
                )
                assistant = json.dumps(
                    {
                        "relationship": "CONTRADICTION",
                        "claim_a": f"{val_a % 4 + 1} days per week",
                        "claim_b": f"{(val_a % 4) + 2} days per week",
                        "requires_authority_check": True,
                        "requires_temporal_check": True,
                        "requires_evidence": True,
                    }
                )
            elif cat == "TEMPORAL_REASONING":
                user = (
                    f"Original {pol} ({org}): {val_a} days (2024-01-01..2024-12-31). "
                    f"Revised: {val_b} days from 2025-01-01. Active rule on 2024-09-15?"
                )
                assistant = (
                    f"On 2024-09-15, the original rule of {val_a} days applies. "
                    "The revised 2025 policy had not reached its valid-from effective date."
                )
            elif cat == "AUTHORITY_INTERPRETATION":
                user = (
                    f"{org} Regulatory Directive (rank 70, 2025-01-01) specifies {val_a} days; "
                    f"Internal FAQ (rank 10) says {val_b} days. Assess precedence."
                )
                assistant = (
                    "The Regulatory Directive carries higher authority (70 vs 10) and explicit "
                    "effective scope; internal FAQs do not override binding regulatory rules."
                )
            elif cat == "EVIDENCE_GROUNDED_ANSWERING":
                user = (
                    f"Evidence [{org} Contract p.2]: Retention is {val_a} months post-termination. "
                    "Question: What is the post-termination retention?"
                )
                assistant = (
                    f"Based on [{org} Contract p.2], post-termination retention is {val_a} months."
                )
            elif cat == "ABSTENTION":
                user = (
                    f"{org} draft {pol} (ref #{val_a}) states retention may vary by region without "
                    "effective date or supporting clause. Can TruthGuard verify a fixed duration?"
                )
                assistant = json.dumps(
                    {
                        "abstain": True,
                        "abstention_reason": "DATE_UNRESOLVED",
                        "requires_human_review": True,
                        "explanation": (
                            "Missing effective date and clause evidence; abstaining cleanly."
                        ),
                    }
                )
            else:
                user = (
                    f"Produce strict JSON summary for {org} {pol}: SLA threshold is {val_a} hours, "
                    "provenance valid."
                )
                assistant = json.dumps(
                    {
                        "entity": org,
                        "policy": pol,
                        "threshold": val_a,
                        "unit": "hours",
                        "provenance_verified": True,
                    }
                )

            payload = {
                "category": cat,
                "group_id": group_id,
                "source": "synthetic",
                "messages": [
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user},
                    {"role": "assistant", "content": assistant},
                ],
            }
            lines.append(json.dumps(payload, ensure_ascii=False))
    return "\n".join(lines) + "\n"


def _to_dataset_response(row: TrainingDataset) -> DatasetResponse:
    return DatasetResponse(
        dataset_id=row.dataset_id,
        name=row.name,
        version=row.version,
        description=row.description,
        source_type=row.source_type,
        org_data_approved=row.org_data_approved,
        approved_by=row.approved_by,
        validation_status=row.validation_status,
        total_records=row.total_records,
        valid_records=row.valid_records,
        invalid_records=row.invalid_records,
        duplicate_records=row.duplicate_records,
        train_count=row.train_count,
        val_count=row.val_count,
        test_count=row.test_count,
        category_counts=dict(row.category_counts or {}),
        split_manifest=dict(row.split_manifest or {}),
        validation_errors=list(row.validation_errors or []),
        preview_samples=list(row.preview_samples or []),
        created_by=row.created_by,
        created_at=row.created_at,
    )


def save_validated_dataset(
    db: Session,
    settings: Settings,
    *,
    name: str,
    version: str,
    description: str,
    jsonl_content: str,
    source_type: str,
    org_data_approved: bool,
    actor: str,
    seed: int = 42,
) -> DatasetResponse:
    """Validate JSONL dataset, write split JSONL artifacts to AI_LAB_DIR, and persist metadata."""
    if not jsonl_content.strip():
        raise ValidationError("Dataset JSONL content must not be empty.")
    if source_type == "ORG_APPROVED" and not org_data_approved:
        raise ValidationError(
            "Organisational datasets require explicit user consent "
            "(org_data_approved=true) before saving."
        )

    res = validate_and_split_jsonl(jsonl_content, org_data_approved=org_data_approved, seed=seed)
    dataset_id = str(uuid4())
    ds_dir = Path(settings.AI_LAB_DIR) / "datasets" / dataset_id
    ds_dir.mkdir(parents=True, exist_ok=True)

    raw_path = ds_dir / "source.jsonl"
    raw_path.write_text(jsonl_content, encoding="utf-8")

    for split_name, rows in (
        ("train.jsonl", res.train_records),
        ("val.jsonl", res.val_records),
        ("test.jsonl", res.test_records),
    ):
        (ds_dir / split_name).write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""),
            encoding="utf-8",
        )

    row = TrainingDataset(
        dataset_id=dataset_id,
        name=name,
        version=version,
        description=description,
        source_type=source_type,
        org_data_approved=org_data_approved,
        approved_by=actor if org_data_approved else None,
        file_path=str(raw_path),
        file_sha256=res.file_sha256,
        validation_status=res.validation_status,
        total_records=res.total_records,
        valid_records=res.valid_records,
        invalid_records=res.invalid_records,
        duplicate_records=res.duplicate_records,
        train_count=len(res.train_records),
        val_count=len(res.val_records),
        test_count=len(res.test_records),
        category_counts=res.category_counts,
        split_manifest=res.split_manifest,
        validation_errors=res.validation_errors,
        preview_samples=res.preview_samples,
        created_by=actor,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_dataset_response(row)


def list_datasets(db: Session) -> DatasetListResponse:
    rows = list(
        db.scalars(select(TrainingDataset).order_by(TrainingDataset.created_at.desc())).all()
    )
    return DatasetListResponse(items=[_to_dataset_response(r) for r in rows], total=len(rows))


def get_dataset_or_404(db: Session, dataset_id: str) -> TrainingDataset:
    row = db.get(TrainingDataset, dataset_id)
    if row is None:
        raise NotFoundError("Training dataset not found.", details={"dataset_id": dataset_id})
    return row
