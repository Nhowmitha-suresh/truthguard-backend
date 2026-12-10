"""Dataset profile sizing, scenario taxonomy, split ratios, and deterministic configuration."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class DatasetProfile(StrEnum):
    SMOKE = "smoke"
    STANDARD = "standard"
    STRESS = "stress"


class SplitName(StrEnum):
    DEV = "dev"
    VALIDATION = "validation"
    TEST = "test"


class ScenarioType(StrEnum):
    DIRECT_CONTRADICTION = "DIRECT_CONTRADICTION"
    NO_CONTRADICTION = "NO_CONTRADICTION"
    TEMPORAL_NON_CONFLICT = "TEMPORAL_NON_CONFLICT"
    TEMPORAL_CONFLICT = "TEMPORAL_CONFLICT"
    AMENDMENT_SUPERSESSION = "AMENDMENT_SUPERSESSION"
    RETROACTIVE_AMENDMENT = "RETROACTIVE_AMENDMENT"
    AUTHORITY_CONFLICT = "AUTHORITY_CONFLICT"
    PARTIAL_CONTRADICTION = "PARTIAL_CONTRADICTION"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"
    AMBIGUOUS_CLAIM = "AMBIGUOUS_CLAIM"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    OCR_CORRUPTION = "OCR_CORRUPTION"
    DUPLICATE_EVIDENCE = "DUPLICATE_EVIDENCE"
    CONFLICTING_DATES = "CONFLICTING_DATES"
    CONDITIONAL_PROVISIONS = "CONDITIONAL_PROVISIONS"
    PROMPT_INJECTION = "PROMPT_INJECTION"
    FALSE_CONTRADICTION = "FALSE_CONTRADICTION"
    RESOLVED_CONTRADICTION = "RESOLVED_CONTRADICTION"
    INCOMPLETE_AMENDMENT = "INCOMPLETE_AMENDMENT"
    COMPLEX_MULTI_DOC = "COMPLEX_MULTI_DOC"


class BenchmarkVerdict(StrEnum):
    """Canonical 8-class benchmark outcome aligned with ReasoningClassification."""

    SUPPORTED = "SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    AMBIGUOUS = "AMBIGUOUS"
    TEMPORALLY_INVALID = "TEMPORALLY_INVALID"
    AMENDMENT_AFFECTED = "AMENDMENT_AFFECTED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


# Explicit mapping from TruthGuard VerificationDecision -> compatible BenchmarkVerdict set
VERIFICATION_DECISION_MAP: dict[str, tuple[str, ...]] = {
    "VERIFIED": ("SUPPORTED",),
    "CONTRADICTED": ("CONTRADICTED",),
    "PARTIALLY_SUPPORTED": ("PARTIALLY_SUPPORTED",),
    "UNRESOLVED": ("AMBIGUOUS", "REVIEW_REQUIRED"),
    "ABSTAINED": (
        "INSUFFICIENT_EVIDENCE",
        "TEMPORALLY_INVALID",
        "AMBIGUOUS",
        "REVIEW_REQUIRED",
    ),
    "HUMAN_REVIEW_REQUIRED": ("REVIEW_REQUIRED", "AMENDMENT_AFFECTED", "AMBIGUOUS"),
}


@dataclass(frozen=True)
class ProfileSpec:
    name: DatasetProfile
    target_documents: int
    description: str
    # Multiplier controlling how many variations per scenario type are generated
    # (tuned so total doc counts stay tightly near 100 / 500 / 2000 across splits 60/20/20).
    cluster_cycles: int


PROFILE_SPECS: dict[DatasetProfile, ProfileSpec] = {
    DatasetProfile.SMOKE: ProfileSpec(
        name=DatasetProfile.SMOKE,
        target_documents=100,
        description="Fast end-to-end validation (~100 docs, ~38-45 cases across all 20 scenarios).",
        cluster_cycles=1,
    ),
    DatasetProfile.STANDARD: ProfileSpec(
        name=DatasetProfile.STANDARD,
        target_documents=500,
        description="Accuracy & TCG benchmark (~500 docs, ~190-210 cases across 60/20/20 splits).",
        cluster_cycles=5,
    ),
    DatasetProfile.STRESS: ProfileSpec(
        name=DatasetProfile.STRESS,
        target_documents=2000,
        description="Scalability, concurrency & throughput stress corpus (~2,000 docs, ~760+ cases).",
        cluster_cycles=20,
    ),
}

DEFAULT_BENCHMARK_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASETS_DIR = DEFAULT_BENCHMARK_ROOT / "datasets"
DEFAULT_RESULTS_DIR = DEFAULT_BENCHMARK_ROOT / "results"
DATASET_SCHEMA_VERSION = "1.0.0"

SPLIT_RATIOS: tuple[tuple[SplitName, float], ...] = (
    (SplitName.DEV, 0.60),
    (SplitName.VALIDATION, 0.20),
    (SplitName.TEST, 0.20),
)
