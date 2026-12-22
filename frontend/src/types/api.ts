export type ExecutionMode = "live" | "deterministic";
export type UserRole = "ADMIN" | "ANALYST" | "REVIEWER" | "VIEWER";

export type DocumentType =
  | "ORIGINAL_POLICY"
  | "AMENDMENT"
  | "CONTRACT"
  | "EMPLOYEE_RECORD"
  | "REGULATORY"
  | "COMPLIANCE_REPORT"
  | "SUPPORTING_EVIDENCE"
  | "UNKNOWN";

export type VerificationDecision =
  | "VERIFIED"
  | "CONTRADICTED"
  | "PARTIALLY_SUPPORTED"
  | "UNRESOLVED"
  | "ABSTAINED"
  | "HUMAN_REVIEW_REQUIRED";

export type ReasoningClassification =
  | "SUPPORTED"
  | "CONTRADICTED"
  | "PARTIALLY_SUPPORTED"
  | "INSUFFICIENT_EVIDENCE"
  | "AMBIGUOUS"
  | "TEMPORALLY_INVALID"
  | "AMENDMENT_AFFECTED"
  | "REVIEW_REQUIRED";

export type WorkflowType =
  | "FULL_DOCUMENT_PIPELINE"
  | "VERIFICATION_PIPELINE"
  | "REASONING_PIPELINE"
  | "GRAPH_REBUILD";

export type WorkflowStatus =
  | "QUEUED"
  | "RUNNING"
  | "RETRYING"
  | "COMPLETED"
  | "FAILED"
  | "CANCELLED"
  | "TIMED_OUT";

export interface HealthResponse {
  status: string;
  app_name: string;
  version: string;
  environment: string;
  execution_mode: ExecutionMode;
  execution_mode_label: string;
  llm_model: string;
  embedding_model: string;
  embedding_status?: string;
  embedding_error?: string | null;
  vector_service_healthy?: boolean;
  timestamp: string;
}

export interface ReadinessResponse {
  ready: boolean;
  checks: Array<{
    name: string;
    healthy: boolean;
    detail: string;
  }>;
  timestamp: string;
}

export interface MetricsResponse {
  total_requests: number;
  error_5xx_responses: number;
  avg_latency_ms: number;
}

export interface PublicRuntimeSettingsResponse {
  app_name: string;
  environment: string;
  execution_mode: ExecutionMode;
  execution_mode_label: string;
  llm_model: string;
  embedding_model: string;
  storage_backend: string;
  max_upload_size_mb: number;
  classification_confidence_threshold: number;
  max_agent_iterations: number;
  workflow_max_workers: number;
  auth_required: boolean;
  rate_limit_enabled: boolean;
  retrieval_weights: Record<string, number>;
  llm_provider?: string;
  llm_connection_status?: string;
  llm_last_success_at?: string | null;
  llm_last_error?: string | null;
}

export interface UserSummary {
  user_id: string;
  email: string;
  username: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  failed_login_attempts: number;
  locked_until: string | null;
  last_login_at: string | null;
  created_at: string;
  updated_at: string;
  dashboard_persona?: "ADMIN" | "MANAGER" | "EMPLOYEE";
  effective_permissions?: string[];
  organization_id?: string | null;
  session_info?: Record<string, unknown>;
}

export interface RoleDashboardOverviewResponse {
  persona: "ADMIN" | "MANAGER" | "EMPLOYEE";
  role: UserRole;
  users?: {
    total: number;
    active: number;
    inactive: number;
    active_refresh_sessions: number;
    role_distribution: Record<string, number>;
    recent_logins: Array<{
      user_id: string;
      username: string;
      role: string;
      is_active: boolean;
      last_login_at: string | null;
    }>;
  };
  documents?: {
    total: number;
    total_claims: number;
    unresolved_conflicts: number;
  };
  human_review?: {
    pending: number;
    completed: number;
  };
  recent_audit_events?: Array<{
    event_id: string;
    entity_type: string;
    entity_id: string;
    action: string;
    actor: string;
    actor_role: string | null;
    payload: Record<string, unknown>;
    created_at: string;
  }>;
  recent_security_events?: Array<{
    event_id: string;
    entity_type: string;
    entity_id: string;
    action: string;
    actor: string;
    actor_role: string | null;
    payload: Record<string, unknown>;
    created_at: string;
  }>;
  authorized_documents?: Array<{
    document_id: string;
    filename: string;
    document_type: string;
    authority_rank: number;
    claim_count: number;
    status: string;
    created_at: string;
  }>;
  authorized_document_count?: number;
  temporary_sessions_count?: number;
}

export interface AuthTokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in_seconds: number;
  user: UserSummary;
}

export interface BootstrapStatusResponse {
  initialized: boolean;
  auth_required: boolean;
  public_registration_allowed: boolean;
}

export interface DocumentSummary {
  document_id: string;
  filename: string;
  file_format: string;
  file_size_bytes: number;
  sha256: string;
  document_type: DocumentType;
  classification_confidence: number;
  classification_method: string;
  authority_rank: number;
  status: string;
  effective_date: string | null;
  version_label: string;
  is_duplicate_of: string | null;
  error_message: string | null;
  chunk_count: number;
  claim_count: number;
  conflict_count?: number;
  agreement_count?: number;
  supersession_count?: number;
  duplicate_count?: number;
  temporal_conflict_count?: number;
  injection_flagged: boolean;
  is_archived: boolean;
  archived_at: string | null;
  created_at: string;
}

export interface ChunkSchema {
  chunk_id: string;
  document_id: string;
  version_id: string;
  filename: string;
  page_number: number;
  clause_id: string | null;
  char_start: number;
  char_end: number;
  text: string;
  injection_flagged: boolean;
  injection_patterns: string[];
}

export interface DocumentVersionItem {
  version_id: string;
  document_id: string;
  version_label: string;
  effective_date: string | null;
  supersedes_version_id: string | null;
  created_at: string;
}

export interface DocumentDetailResponse extends DocumentSummary {
  classification_evidence_span: string;
  metadata: Record<string, unknown>;
  versions: DocumentVersionItem[];
  chunks: ChunkSchema[];
}

export interface DocumentUploadResponse {
  uploaded_count: number;
  duplicate_count?: number;
  failed_count: number;
  items: Array<{
    filename: string;
    document_id: string | null;
    status: string;
    document_type: DocumentType | null;
    is_duplicate: boolean;
    workflow_id: string | null;
    embedding_status?: string | null;
    error_message: string | null;
  }>;
}

export interface EvidenceRecordItem {
  evidence_id: string;
  document_id: string;
  version_id: string;
  chunk_id: string;
  evidence_text: string;
  evidence_category: string;
  page_number: number;
  start_offset: number;
  end_offset: number;
  extraction_method: string;
  confidence_score: number | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ClaimExecutionMetrics {
  model_name: string;
  provider?: string | null;
  llm_latency_ms: number | null;
  claim_processing_time_ms: number | null;
  status: "SUCCESS" | "FAILED" | "TIMEOUT";
  retry_count: number;
}

export interface ClaimPerformanceSummary {
  total_claims: number;
  claims_with_llm_timing: number;
  avg_llm_latency_ms: number | null;
  min_llm_latency_ms: number | null;
  max_llm_latency_ms: number | null;
  wall_clock_duration_ms: number | null;
}

export interface ExtractedClaimItem {
  claim_id: string;
  document_id: string;
  document_version_id: string;
  evidence_id: string;
  subject: string;
  predicate: string;
  object_value: string;
  claim_text: string;
  claim_type: string;
  normalized_value: string | null;
  normalized_unit: string | null;
  normalized_date: string | null;
  confidence: number;
  extraction_method: string;
  metadata: Record<string, unknown>;
  execution_metrics?: ClaimExecutionMetrics | null;
  entities: Array<{
    entity_id: string;
    entity_type: string;
    original_name: string;
    normalized_name: string;
  }>;
  created_at: string;
  updated_at: string;
}

export interface ComparisonEligibilityChecks {
  provenance_valid: boolean;
  injection_free: boolean;
  subjects_compatible: boolean;
  predicates_compatible: boolean;
  units_compatible: boolean;
  validity_overlapping: boolean;
  eligible_for_contradiction: boolean;
  reasons: string[];
}

export interface CrossDocumentClaimComparison {
  comparison_id: string;
  claim_a_id: string;
  claim_b_id: string;
  evidence_a_id: string | null;
  evidence_b_id: string | null;
  document_a_id: string;
  document_b_id: string;
  version_a_id: string;
  version_b_id: string;
  comparison_type: string;
  is_duplicate_claim: boolean;
  normalized_subject: string;
  normalized_predicate: string;
  rationale: string;
  eligibility: ComparisonEligibilityChecks;
  as_of_date: string | null;
}

export interface ClaimCompareResponse {
  as_of_date: string | null;
  total_pairs: number;
  comparisons: CrossDocumentClaimComparison[];
}

export interface AmendmentRecordItem {
  amendment_id: string;
  amendment_document_id: string;
  amendment_filename: string;
  target_document_id: string | null;
  target_document_ref: string;
  target_clause: string | null;
  entity: string | null;
  attribute: string | null;
  original_value: unknown;
  new_value: unknown;
  unit: string | null;
  operation: string;
  scope: string;
  effective_date: string | null;
  expiry_date: string | null;
  source_reference: string;
  page_number: number;
  extraction_method: string;
  confidence: number;
  flags: string[];
}

export interface LineageStep {
  step_order: number;
  source_document_id: string;
  source_filename: string;
  clause_id: string | null;
  operation: string;
  effective_date: string | null;
  value: unknown;
  unit: string | null;
  applied: boolean;
  note: string;
}

export interface TemporalResolutionResult {
  entity: string;
  attribute: string;
  as_of_date: string;
  resolved: boolean;
  effective_value: unknown;
  unit: string | null;
  unaffected_clauses: string[];
  applied_amendments: AmendmentRecordItem[];
  flagged_amendments: AmendmentRecordItem[];
  lineage: LineageStep[];
  flags: string[];
  rationale: string;
}

export interface EffectiveClauseState {
  target_document_id: string;
  clause_id: string;
  entity: string;
  attribute: string;
  as_of_date: string;
  effective_value: unknown;
  unit: string | null;
  is_resolved: boolean;
  flags: string[];
  lineage: LineageStep[];
}

export interface TemporalValidityAssessment {
  claim_id: string;
  document_id: string;
  as_of_date: string;
  effective_from: string | null;
  effective_to: string | null;
  is_active: boolean;
  is_superseded: boolean;
  superseded_by_document_id: string | null;
  superseded_on_date: string | null;
  provenance_verified: boolean;
  abstention_reasons: string[];
  primary_abstention_reason: string | null;
  rationale: string;
}

export interface DocumentAmendmentLineageStep {
  step_order: number;
  source_kind: string;
  amendment_id: string | null;
  relationship_id: string | null;
  source_document_id: string;
  source_filename: string;
  target_document_id: string | null;
  target_filename: string | null;
  relationship_type: string;
  relationship_basis: string | null;
  operation: string | null;
  scope: string;
  target_clause: string | null;
  entity: string | null;
  attribute: string | null;
  original_value: unknown;
  new_value: unknown;
  unit: string | null;
  effective_date: string | null;
  expiry_date: string | null;
  resolution_status: string;
  is_authoritative: boolean;
  flags: string[];
  abstention_reasons: string[];
  evidence_reference: string;
  rationale: string;
}

export interface DocumentAmendmentLineageResponse {
  document_id: string;
  filename: string;
  document_effective_date: string | null;
  as_of_date: string | null;
  clause_id: string | null;
  total_steps: number;
  authoritative_count: number;
  unresolved_count: number;
  lineage_steps: DocumentAmendmentLineageStep[];
  unresolved_amendments: AmendmentRecordItem[];
  flags: string[];
  abstention_reasons: string[];
}

export interface DocumentRelationshipItem {
  relationship_id: string;
  source_document_id: string | null;
  source_version_id: string | null;
  source_claim_id: string | null;
  source_clause_id: string | null;
  target_document_id: string | null;
  target_version_id: string | null;
  target_claim_id: string | null;
  target_clause_id: string | null;
  evidence_id: string;
  evidence_reference: string;
  relationship_type: string;
  relationship_basis: string;
  confidence: number | null;
  metadata: Record<string, unknown>;
  resolved_source_document_id?: string | null;
  resolved_target_document_id?: string | null;
  effective_date?: string | null;
  reasoning_explanation?: string | null;
  created_at: string;
}

export interface GraphNodeItem {
  node_id: string;
  node_type: string;
  label: string;
  metadata: Record<string, unknown>;
}

export interface GraphEdgeItem {
  source_id: string;
  target_id: string;
  relationship_type: string;
  relationship_basis: string;
  evidence_reference: string;
  timestamp: string;
  confidence: number | null;
}

export interface GraphResponseSchema {
  node_count: number;
  edge_count: number;
  nodes: GraphNodeItem[];
  edges: GraphEdgeItem[];
  canonical_counts?: CanonicalIntelligenceCounts | null;
}

export interface GraphLineageEdgeItem {
  source_node_id: string;
  source_type: string | null;
  source_label: string | null;
  relationship_type: string;
  relationship_basis: string;
  evidence_reference: string;
  metadata: Record<string, unknown>;
}

export interface GraphLineageResponse {
  document_id: string;
  target_clause: string | null;
  lineage_edges: GraphLineageEdgeItem[];
  unresolved_amendments: AmendmentRecordItem[];
}

export interface VerificationRecordResponse {
  verification_id: string;
  query: string;
  as_of_date: string | null;
  execution_mode: ExecutionMode;
  status: string;
  decision: VerificationDecision;
  primary_abstention_reason: string | null;
  reason_codes: string[];
  review_required: boolean;
  injection_flagged: boolean;
  resolved_value: string | null;
  resolved_unit: string | null;
  explanation: string;
  gate_summary: Record<string, unknown>;
  iterations: number;
  document_links: Array<{ document_id: string; version_id: string | null; role: string }>;
  claim_links: Array<{ claim_id: string; evidence_id: string | null; role: string }>;
  evidence_links: Array<{
    evidence_id: string;
    document_id: string;
    amendment_id: string | null;
    provenance_valid: boolean;
    injection_flagged: boolean;
    role: string;
  }>;
  created_at: string;
  completed_at: string | null;
}

export interface ReasoningRecordResponse {
  reasoning_id: string;
  verification_id: string | null;
  primary_claim_id: string | null;
  query: string;
  reasoning_type: string;
  as_of_date: string | null;
  status: string;
  classification: ReasoningClassification | string;
  deterministic_decision: VerificationDecision;
  primary_abstention_reason: string | null;
  reason_codes: string[];
  review_required: boolean;
  abstained: boolean;
  injection_flagged: boolean;
  safety_override_applied: boolean;
  ai_confidence: number;
  execution_mode: ExecutionMode;
  execution_mode_label: string;
  model_name: string;
  prompt_version: string;
  token_budget_used: number;
  document_ids: string[];
  explanation: {
    evaluated_claim_or_query: string;
    reasoning_summary: string;
    supporting_evidence: Array<Record<string, unknown>>;
    contradicting_evidence: Array<Record<string, unknown>>;
    temporal_interpretation: string;
    authority_considerations: string;
    missing_information: string[];
    ambiguities_and_conflicts: string[];
    identified_limitations: string[];
    recommended_interpretation: string;
    confidence: {
      ai_confidence: number;
      confidence_band: string;
      calibration_note: string;
      uncertainty_factors: string[];
    };
    evidence_quality: Record<
      string,
      {
        dimension: string;
        level: "LOW" | "MEDIUM" | "HIGH";
        explanation: string;
      }
    >;
  };
  evidence_links: Array<Record<string, unknown>>;
  comparison_types: string[];
  created_at: string;
  updated_at: string;
}

export interface WorkflowStageItem {
  stage_id: string;
  workflow_id: string;
  stage_order: number;
  stage_name: string;
  status: string;
  attempt_count: number;
  duration_ms: number | null;
  output_summary: Record<string, unknown>;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface WorkflowEventItem {
  event_id: string;
  workflow_id: string;
  stage_name: string | null;
  level: string;
  message: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface WorkflowRunResponse {
  workflow_id: string;
  workflow_type: WorkflowType;
  status: WorkflowStatus;
  idempotency_key: string | null;
  trigger_source: string;
  created_by: string;
  document_id: string | null;
  verification_id: string | null;
  verification_decision?: string | null;
  reasoning_id: string | null;
  current_stage: string | null;
  progress_pct: number;
  attempt_count: number;
  max_retries: number;
  timeout_seconds: number;
  cancel_requested: boolean;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  stages?: WorkflowStageItem[];
  events?: WorkflowEventItem[];
  input_payload?: Record<string, unknown>;
  output_payload?: Record<string, unknown>;
}

export interface HumanReviewCaseItem {
  review_id: string;
  verification_id: string;
  query: string;
  conflicting_claims: Array<Record<string, unknown>>;
  evidence_passages: Array<Record<string, unknown>>;
  document_references: Array<Record<string, unknown>>;
  amendment_interpretation: Record<string, unknown>;
  reason_codes: string[];
  ai_recommendation: VerificationDecision;
  status: "PENDING" | "COMPLETED";
  reviewer_decision: "APPROVE" | "REJECT" | "UNRESOLVED" | null;
  reviewer_explanation: string | null;
  reviewed_by: string | null;
  created_at: string;
  reviewed_at: string | null;
  workflow_status?: "PENDING" | "IN_REVIEW" | "RESOLVED" | "REJECTED";
  assigned_reviewer_id?: string | null;
  assigned_reviewer_username?: string | null;
  decision_history?: Array<Record<string, unknown>>;
}

export interface CanonicalIntelligenceCounts {
  detected_conflicts: number;
  actual_contradictions: number;
  verified_contradictions: number;
  temporal_conflicts: number;
  stale_information_count: number;
  superseded_rules: number;
  duplicate_documents: number;
  conditional_exceptions: number;
  verified_agreements: number;
  unsupported_claims: number;
  unresolved_cases: number;
  resolved_conflicts: number;
  escalated_reviews: number;
}

export interface DashboardSummaryResponse {
  execution_mode: ExecutionMode;
  execution_mode_label: string;
  total_documents: number;
  archived_documents: number;
  injection_flagged_documents: number;
  total_evidence: number;
  total_claims: number;
  total_amendments: number;
  flagged_amendments: number;
  total_verifications: number;
  total_reasoning_runs: number;
  pending_reviews: number;
  completed_reviews: number;
  active_workflows: number;
  failed_workflows: number;
  canonical_counts?: CanonicalIntelligenceCounts;
  verification_breakdown: Array<{ label: string; count: number }>;
  document_type_breakdown: Array<{ label: string; count: number }>;
  workflow_status_breakdown: Array<{ label: string; count: number }>;
  recent_verifications: Array<{
    verification_id: string;
    query: string;
    decision: VerificationDecision;
    primary_abstention_reason: string | null;
    review_required: boolean;
    injection_flagged: boolean;
    created_at: string;
  }>;
  recent_workflows: Array<{
    workflow_id: string;
    workflow_type: string;
    status: WorkflowStatus;
    progress_pct: number;
    document_id: string | null;
    current_stage: string | null;
    created_at: string;
  }>;
}

export interface PersistenceIntegrityResponse {
  checked_at: string;
  backend_root: string;
  database_path: string | null;
  database_exists: boolean;
  alembic_version: string | null;
  upload_dir: string;
  chroma_dir: string;
  graph_path: string;
  ai_lab_dir: string;
  document_count: number;
  chunk_count: number;
  missing_upload_files: Array<Record<string, unknown>>;
  orphan_upload_files: Array<Record<string, unknown>>;
  graph_exists: boolean;
  graph_in_sync: boolean;
  graph_node_count: number;
  graph_document_node_count: number;
  missing_graph_document_ids: string[];
  chroma_file_count: number;
  chroma_indexed_chunks: number;
  missing_embedding_chunk_ids: string[];
  embedding_status?: string;
  embedding_error?: string | null;
  pending_embedding_documents?: number;
  accidental_root_db_path: string | null;
  warnings: string[];
  healthy: boolean;
}

export interface SearchHit {
  item_type: string;
  item_id: string;
  title: string;
  snippet: string;
  document_id: string | null;
  metadata?: Record<string, unknown>;
  created_at: string | null;
}

export interface GlobalSearchResponse {
  query: string;
  total: number;
  hits: SearchHit[];
}

export interface AuditEventItem {
  event_id: string;
  entity_type: string;
  entity_id: string;
  action: string;
  actor: string;
  actor_role: string;
  request_id: string | null;
  ip_address: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  offset: number;
  limit: number;
  performance_summary?: ClaimPerformanceSummary | null;
}

export interface TempSessionDocSummary {
  document_id: string;
  filename: string;
  document_type: string;
  authority_rank: number;
  effective_date: string | null;
  chunk_count: number;
  claim_count: number;
  injection_flagged: boolean;
  created_at: string;
}

export interface TempSessionConflictItem {
  relationship_id: string;
  relationship_type: string;
  source_document_id: string | null;
  source_filename: string | null;
  target_document_id: string | null;
  target_filename: string | null;
  effective_date: string | null;
  confidence: number | null;
  explanation: string;
}

export interface TempSessionResponse {
  session_id: string;
  title: string;
  status: string;
  owner_username: string;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
  documents: TempSessionDocSummary[];
  relationship_count: number;
  conflict_count: number;
  amendment_count: number;
}

export interface TempSessionListResponse {
  items: TempSessionResponse[];
  total: number;
}

export interface TempSessionUploadResponse {
  session: TempSessionResponse;
  uploaded_count: number;
  duplicate_count: number;
  failed_count: number;
  items: Array<{
    filename: string;
    document_id: string | null;
    status: string;
    document_type: string | null;
    is_duplicate: boolean;
    error_message: string | null;
  }>;
}

export interface TempSessionSourceEvidenceItem {
  evidence_id: string;
  document_id: string;
  filename: string;
  page_number: number | null;
  quote: string;
  stance: "SUPPORTS" | "CONTRADICTS" | "SUPERSEDED" | "CONTEXT";
  effective_date: string | null;
  authority_rank: number;
  evidence_group?:
    | "GOVERNING_RULE"
    | "APPLICABLE_AMENDMENTS"
    | "CONDITIONAL_EXCEPTIONS"
    | "CONFLICTING_EVIDENCE"
    | "SUPPORTING_CONTEXT"
    | null;
}

export interface TempSessionReasoningTraceStep {
  step_order: number;
  stage: string;
  status: "PASSED" | "FLAGGED" | "SKIPPED";
  summary: string;
}

export interface TempSessionAskResponse {
  session_id: string;
  question: string;
  as_of_date: string;
  temporal_mode: "CURRENT" | "HISTORICAL" | "FUTURE";
  answer: string;
  classification: string;
  confidence: number;
  abstention_reason: string | null;
  uncertainty_explanation: string;
  active_rule_summary: string | null;
  supporting_evidence: TempSessionSourceEvidenceItem[];
  contradicting_evidence: TempSessionSourceEvidenceItem[];
  detected_conflicts: TempSessionConflictItem[];
  reasoning_trace: TempSessionReasoningTraceStep[];
  llm_provider?: string | null;
  llm_model?: string | null;
  llm_status?: "LIVE_SYNTHESIS" | "FALLBACK_ERROR" | "DETERMINISTIC" | "SKIPPED";
  llm_error?: string | null;
  decision?: string | null;
  answer_completeness?: "VERIFIED" | "PARTIALLY_VERIFIED" | "UNRESOLVED" | "CONTRADICTED" | null;
  short_answer?: string | null;
  detailed_explanation?: string | null;
  structured_analysis?: {
    confirmed_attributes?: string[];
    satisfied_conditions?: string[];
    not_satisfied_conditions?: string[];
    unknown_attributes?: string[];
    general_rule?: string | null;
    potential_exception?: string | null;
    exception_status?: "APPLICABLE" | "NOT_APPLICABLE" | "UNRESOLVED" | null;
    exception_prerequisites?: Record<string, string>;
    answer_completeness?: "VERIFIED" | "PARTIALLY_VERIFIED" | "UNRESOLVED" | "CONTRADICTED" | null;
  } | null;
  response_time_ms?: number | null;
  selected_document_ids?: string[];
  related_claims?: RelatedClaimItem[];
  document_versions?: ChatDocumentVersionItem[];
  inline_graph?: GraphResponseSchema | null;
}

export interface LLMChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface DocumentAccessGrantRequest {
  user_id?: string | null;
  role?: "ADMIN" | "ANALYST" | "REVIEWER" | "VIEWER" | null;
  access_level: "READ" | "ANALYZE" | "MANAGE";
}

export interface DocumentAccessPolicyResponse {
  policy_id: string;
  document_id: string;
  filename?: string | null;
  user_id?: string | null;
  username?: string | null;
  user_email?: string | null;
  role?: string | null;
  access_level: string;
  granted_by?: string | null;
  created_at: string;
  revoked_at?: string | null;
}

export interface DocumentAccessListResponse {
  items: DocumentAccessPolicyResponse[];
  total: number;
}

export interface RelatedClaimItem {
  claim_id: string;
  document_id: string;
  filename: string;
  subject: string;
  predicate: string;
  object_value: string;
  claim_text: string;
  polarity?: string | null;
  effective_date?: string | null;
}

export interface ChatDocumentVersionItem {
  version_id: string;
  document_id: string;
  filename: string;
  version_label: string;
  effective_date?: string | null;
  supersedes_version_id?: string | null;
}

export interface LLMChatRequest {
  messages: LLMChatMessage[];
  system_prompt?: string | null;
  as_of_date?: string | null;
  session_id?: string | null;
  conversation_id?: string | null;
  selected_document_ids?: string[] | null;
}

export interface LLMChatResponse {
  reply: string;
  provider: string;
  model: string;
  execution_mode: string;
  execution_mode_label: string;
  is_deterministic: boolean;
  latency_ms: number;
  timestamp: string;
  mode_used?: "GENERAL_CHAT" | "POLICY_KB_GROUNDED" | "POLICY_KB_ABSTAINED";
  classification?: string | null;
  abstention_reason?: string | null;
  as_of_date?: string | null;
  citations?: TempSessionSourceEvidenceItem[];
  contradicting_evidence?: TempSessionSourceEvidenceItem[];
  detected_conflicts?: TempSessionConflictItem[];
  conversation_id?: string | null;
  message_id?: string | null;
  decision?: string | null;
  answer_completeness?: "VERIFIED" | "PARTIALLY_VERIFIED" | "UNRESOLVED" | "CONTRADICTED" | null;
  short_answer?: string | null;
  detailed_explanation?: string | null;
  structured_analysis?: {
    confirmed_attributes?: string[];
    satisfied_conditions?: string[];
    not_satisfied_conditions?: string[];
    unknown_attributes?: string[];
    general_rule?: string | null;
    potential_exception?: string | null;
    exception_status?: "APPLICABLE" | "NOT_APPLICABLE" | "UNRESOLVED" | null;
    exception_prerequisites?: Record<string, string>;
    answer_completeness?: "VERIFIED" | "PARTIALLY_VERIFIED" | "UNRESOLVED" | "CONTRADICTED" | null;
  } | null;
  response_time_ms?: number | null;
  selected_document_ids?: string[];
  related_claims?: RelatedClaimItem[];
  document_versions?: ChatDocumentVersionItem[];
  inline_graph?: GraphResponseSchema | null;
}

export interface ChatConversationCreateRequest {
  title?: string | null;
  temporary_session_id?: string | null;
}

export interface ChatMessageResponse {
  message_id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  reasoning_id?: string | null;
  verification_status?: string | null;
  abstention_reason?: string | null;
  citations: TempSessionSourceEvidenceItem[];
  response_time_ms?: number | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface ChatConversationSummary {
  conversation_id: string;
  title: string;
  temporary_session_id?: string | null;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ChatConversationDetailResponse extends ChatConversationSummary {
  messages: ChatMessageResponse[];
}

export interface ChatConversationListResponse {
  items: ChatConversationSummary[];
  total: number;
}

export interface LLMProviderStatusResponse {
  active_provider: string;
  configured_model: string;
  execution_mode: string;
  execution_mode_label: string;
  connection_status: "UNVERIFIED" | "CONNECTED" | "ERROR" | "DETERMINISTIC";
  api_key_configured: boolean;
  available_providers: string[];
  last_success_at: string | null;
  last_error_at: string | null;
  last_error_message: string | null;
  last_error_category: string | null;
  total_live_calls: number;
  total_live_errors: number;
}

export interface LLMConnectionTestResponse {
  connected: boolean;
  provider: string;
  model: string;
  execution_mode: string;
  connection_status: "UNVERIFIED" | "CONNECTED" | "ERROR" | "DETERMINISTIC";
  latency_ms: number;
  response_preview: string | null;
  error: string | null;
  checked_at: string;
}

export interface TempSessionCompareResponse {
  session_id: string;
  as_of_date: string | null;
  document_count: number;
  conflict_count: number;
  supersession_count: number;
  duplicate_count: number;
  agreement_count: number;
  relationships: TempSessionConflictItem[];
}

export interface TempSessionClearResponse {
  session_id: string;
  deleted_documents: number;
  deleted_files: number;
  message: string;
}
