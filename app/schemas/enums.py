"""Canonical enums and deterministic contract constants for TruthGuard."""

from __future__ import annotations

from enum import StrEnum


class ExecutionMode(StrEnum):
    """Execution mode for model-assisted tasks."""

    LIVE_LLM = "live"
    DETERMINISTIC = "deterministic"

    @property
    def display_label(self) -> str:
        """Human-facing label required in API responses and UI."""
        if self is ExecutionMode.LIVE_LLM:
            return "Live LLM"
        return "Deterministic test mode"


class ExtractionMethod(StrEnum):
    """Method used to extract a claim, classification, or amendment."""

    RULE_BASED = "rule_based"
    LLM_QWEN3 = "llm_qwen3"


class DocumentFormat(StrEnum):
    """Supported upload file formats."""

    PDF = "pdf"
    DOCX = "docx"
    TXT = "txt"


class DocumentType(StrEnum):
    """Supported document classifications."""

    ORIGINAL_POLICY = "ORIGINAL_POLICY"
    AMENDMENT = "AMENDMENT"
    CONTRACT = "CONTRACT"
    EMPLOYEE_RECORD = "EMPLOYEE_RECORD"
    REGULATORY = "REGULATORY"
    COMPLIANCE_REPORT = "COMPLIANCE_REPORT"
    SUPPORTING_EVIDENCE = "SUPPORTING_EVIDENCE"
    UNKNOWN = "UNKNOWN"


DOCUMENT_AUTHORITY_RANK: dict[DocumentType, int] = {
    DocumentType.REGULATORY: 70,
    DocumentType.AMENDMENT: 60,
    DocumentType.ORIGINAL_POLICY: 50,
    DocumentType.CONTRACT: 40,
    DocumentType.COMPLIANCE_REPORT: 30,
    DocumentType.EMPLOYEE_RECORD: 20,
    DocumentType.SUPPORTING_EVIDENCE: 10,
    DocumentType.UNKNOWN: 0,
}


class ProcessingStatus(StrEnum):
    """Document ingestion or verification job status."""

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class VerificationDecision(StrEnum):
    """Final verification outcomes supported by TruthGuard."""

    VERIFIED = "VERIFIED"
    CONTRADICTED = "CONTRADICTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    UNRESOLVED = "UNRESOLVED"
    ABSTAINED = "ABSTAINED"
    HUMAN_REVIEW_REQUIRED = "HUMAN_REVIEW_REQUIRED"


class ComparisonType(StrEnum):
    """Structured claim comparison classifications."""

    EXACT_AGREEMENT = "EXACT_AGREEMENT"
    SEMANTIC_AGREEMENT = "SEMANTIC_AGREEMENT"
    DIRECT_CONTRADICTION = "DIRECT_CONTRADICTION"
    PARTIAL_CONTRADICTION = "PARTIAL_CONTRADICTION"
    MISSING_INFORMATION = "MISSING_INFORMATION"
    CONTEXTUAL_DIFFERENCE = "CONTEXTUAL_DIFFERENCE"
    UNRESOLVED_AMBIGUITY = "UNRESOLVED_AMBIGUITY"


class AmendmentOperation(StrEnum):
    """Supported amendment operations."""

    ADD = "ADD"
    MODIFY = "MODIFY"
    REPLACE = "REPLACE"
    DELETE = "DELETE"
    SUPERSEDE = "SUPERSEDE"
    CLARIFY = "CLARIFY"


class AmendmentFlag(StrEnum):
    """Deterministic flags raised during amendment parsing and scope resolution."""

    TARGET_UNRESOLVED = "TARGET_UNRESOLVED"
    SCOPE_VAGUE = "SCOPE_VAGUE"
    DATE_MISSING = "DATE_MISSING"
    AUTHORITY_UNLINKED = "AUTHORITY_UNLINKED"
    CONFLICTING_SAME_DATE = "CONFLICTING_SAME_DATE"


class GraphNodeType(StrEnum):
    """NetworkX knowledge graph node types."""

    DOCUMENT = "DOCUMENT"
    VERSION = "VERSION"
    AMENDMENT = "AMENDMENT"
    CLAUSE = "CLAUSE"
    CLAIM = "CLAIM"
    ENTITY = "ENTITY"
    EVIDENCE = "EVIDENCE"
    VERIFICATION_RESULT = "VERIFICATION_RESULT"


class GraphEdgeType(StrEnum):
    """NetworkX knowledge graph edge types."""

    CONTAINS = "CONTAINS"
    REFERENCES = "REFERENCES"
    AMENDS = "AMENDS"
    SUPERSEDES = "SUPERSEDES"
    PARTIALLY_SUPERSEDES = "PARTIALLY_SUPERSEDES"
    SUPPORTS = "SUPPORTS"
    AGREES_WITH = "AGREES_WITH"
    CONTRADICTS = "CONTRADICTS"
    DUPLICATE_OF = "DUPLICATE_OF"
    TEMPORALLY_CONFLICTS = "TEMPORALLY_CONFLICTS"
    STALE_INFORMATION = "STALE_INFORMATION"
    CONDITIONAL_EXCEPTION = "CONDITIONAL_EXCEPTION"
    RELATED_SCOPE = "RELATED_SCOPE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    DERIVED_FROM = "DERIVED_FROM"
    APPLIES_TO = "APPLIES_TO"
    SAME_ENTITY_AS = "SAME_ENTITY_AS"
    VALID_DURING = "VALID_DURING"


class RelationshipBasis(StrEnum):
    """Traceable basis required for every edge in the knowledge graph."""

    EXPLICIT_REFERENCE = "explicit_reference"
    VALIDATED_EVIDENCE = "validated_evidence"
    ENTITY_MATCH = "entity_match"


class CriticVerdict(StrEnum):
    """Routing decision produced by the Critic / Adversarial Agent."""

    ACCEPT = "ACCEPT"
    RE_RETRIEVE = "RE_RETRIEVE"
    ESCALATE = "ESCALATE"


class AbstentionReasonCode(StrEnum):
    """Deterministic hard-abstention and human-review reason codes."""

    NO_EVIDENCE = "NO_EVIDENCE"
    INVALID_CITATION = "INVALID_CITATION"
    UNCOVERED_MATERIAL_CLAIM = "UNCOVERED_MATERIAL_CLAIM"
    LINEAGE_UNKNOWN = "LINEAGE_UNKNOWN"
    AUTHORITY_UNKNOWN = "AUTHORITY_UNKNOWN"
    DATE_UNRESOLVED = "DATE_UNRESOLVED"
    UNSUPPORTED_INFERENCE = "UNSUPPORTED_INFERENCE"
    CRITICAL_CONFLICT_UNRESOLVED = "CRITICAL_CONFLICT_UNRESOLVED"
    AMENDMENT_SCOPE_AMBIGUOUS = "AMENDMENT_SCOPE_AMBIGUOUS"
    MULTI_AUTHORITY_CONFLICT = "MULTI_AUTHORITY_CONFLICT"
    INCOMPLETE_REFERENCE = "INCOMPLETE_REFERENCE"
    LOW_EXTRACTION_QUALITY = "LOW_EXTRACTION_QUALITY"
    INJECTION_SUSPECTED = "INJECTION_SUSPECTED"
    MAX_ITERATIONS_REACHED = "MAX_ITERATIONS_REACHED"


ABSTENTION_PRECEDENCE: tuple[AbstentionReasonCode, ...] = (
    AbstentionReasonCode.NO_EVIDENCE,
    AbstentionReasonCode.INVALID_CITATION,
    AbstentionReasonCode.UNCOVERED_MATERIAL_CLAIM,
    AbstentionReasonCode.INJECTION_SUSPECTED,
    AbstentionReasonCode.MAX_ITERATIONS_REACHED,
    AbstentionReasonCode.CRITICAL_CONFLICT_UNRESOLVED,
    AbstentionReasonCode.MULTI_AUTHORITY_CONFLICT,
    AbstentionReasonCode.AUTHORITY_UNKNOWN,
    AbstentionReasonCode.AMENDMENT_SCOPE_AMBIGUOUS,
    AbstentionReasonCode.DATE_UNRESOLVED,
    AbstentionReasonCode.LINEAGE_UNKNOWN,
    AbstentionReasonCode.INCOMPLETE_REFERENCE,
    AbstentionReasonCode.UNSUPPORTED_INFERENCE,
    AbstentionReasonCode.LOW_EXTRACTION_QUALITY,
)


class QualityLevel(StrEnum):
    """Qualitative evidence dimension grading."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class HumanReviewDecision(StrEnum):
    """Decision options for human review overlay."""

    APPROVE = "APPROVE"
    REJECT = "REJECT"
    UNRESOLVED = "UNRESOLVED"


class ReviewStatus(StrEnum):
    """Status of a human review case."""

    PENDING = "PENDING"
    COMPLETED = "COMPLETED"


class EvidenceCategory(StrEnum):
    """Structured evidence categories extracted from document chunks."""

    POLICY_STATEMENT = "POLICY_STATEMENT"
    CONTRACTUAL_OBLIGATION = "CONTRACTUAL_OBLIGATION"
    EMPLOYEE_INFORMATION = "EMPLOYEE_INFORMATION"
    COMPLIANCE_REQUIREMENT = "COMPLIANCE_REQUIREMENT"
    FINANCIAL_STATEMENT = "FINANCIAL_STATEMENT"
    SUPPORTING_EVIDENCE = "SUPPORTING_EVIDENCE"
    EXCEPTION_EXCLUSION = "EXCEPTION_EXCLUSION"
    AMENDMENT = "AMENDMENT"
    EFFECTIVE_DATE = "EFFECTIVE_DATE"


class ClaimType(StrEnum):
    """Structured claim categories extracted from evidence records."""

    ENTITLEMENT = "ENTITLEMENT"
    OBLIGATION = "OBLIGATION"
    PERMISSION = "PERMISSION"
    RESTRICTION = "RESTRICTION"
    FINANCIAL = "FINANCIAL"
    DEADLINE = "DEADLINE"
    AMENDMENT = "AMENDMENT"
    POLICY_FACT = "POLICY_FACT"


class EntityType(StrEnum):
    """Supported named and typed entity categories."""

    PERSON = "PERSON"
    ORGANIZATION = "ORGANIZATION"
    DEPARTMENT = "DEPARTMENT"
    LOCATION = "LOCATION"
    DATE = "DATE"
    MONEY = "MONEY"
    QUANTITY = "QUANTITY"
    POLICY = "POLICY"
    CONTRACT = "CONTRACT"


class WorkflowType(StrEnum):
    """Supported durable background workflow pipeline types."""

    FULL_DOCUMENT_PIPELINE = "FULL_DOCUMENT_PIPELINE"
    VERIFICATION_PIPELINE = "VERIFICATION_PIPELINE"
    REASONING_PIPELINE = "REASONING_PIPELINE"
    GRAPH_REBUILD = "GRAPH_REBUILD"


class WorkflowStatus(StrEnum):
    """Lifecycle states for durable persisted workflow runs."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    RETRYING = "RETRYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMED_OUT = "TIMED_OUT"


class WorkflowStageName(StrEnum):
    """Canonical stage names tracked inside workflow runs."""

    INGESTION = "INGESTION"
    EVIDENCE_EXTRACTION = "EVIDENCE_EXTRACTION"
    CLAIM_EXTRACTION = "CLAIM_EXTRACTION"
    AMENDMENT_RESOLUTION = "AMENDMENT_RESOLUTION"
    GRAPH_SYNC = "GRAPH_SYNC"
    VERIFICATION_GATE = "VERIFICATION_GATE"
    AI_REASONING = "AI_REASONING"
    HUMAN_REVIEW_ENQUEUE = "HUMAN_REVIEW_ENQUEUE"


class WorkflowStageStatus(StrEnum):
    """Execution states for individual workflow stages."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    RETRYING = "RETRYING"
    CANCELLED = "CANCELLED"


class UserRole(StrEnum):
    """Role-based access control roles for TruthGuard users."""

    ADMIN = "ADMIN"
    ANALYST = "ANALYST"
    REVIEWER = "REVIEWER"
    VIEWER = "VIEWER"


class ReportFormat(StrEnum):
    """Supported report export formats."""

    PDF = "pdf"
    JSON = "json"
    CSV = "csv"


class EmbeddingServiceState(StrEnum):
    """Explicit readiness states for the optional vector embedding service."""

    READY = "READY"
    INITIALIZING = "INITIALIZING"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"

