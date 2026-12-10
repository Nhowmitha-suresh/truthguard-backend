export const TRAINING_CATEGORIES = [
  "CLAIM_EXTRACTION",
  "CLAIM_NORMALISATION",
  "AMENDMENT_DETECTION",
  "CONFLICT_CLASSIFICATION",
  "TEMPORAL_REASONING",
  "AUTHORITY_INTERPRETATION",
  "EVIDENCE_GROUNDED_ANSWERING",
  "ABSTENTION",
  "STRUCTURED_OUTPUT_GENERATION",
] as const;

export type TrainingCategory = (typeof TRAINING_CATEGORIES)[number];

export type ReadinessStatus = "READY" | "WARNING" | "NOT_READY";

export interface EnvironmentDiagnosticResponse {
  readiness_status: ReadinessStatus;
  summary: string;
  python_version: string;
  os_platform: string;
  cpu_count: number;
  system_ram_gb: number | null;
  cuda_available: boolean;
  gpu_name: string | null;
  gpu_memory_gb: number | null;
  torch_version: string | null;
  transformers_version: string | null;
  peft_available: boolean;
  trl_available: boolean;
  bitsandbytes_available: boolean;
  unsloth_available: boolean;
  datasets_available: boolean;
  accelerate_available: boolean;
  ollama_cli_available: boolean;
  ollama_reachable: boolean;
  ollama_models: string[];
  configured_base_url: string;
  configured_base_model: string;
  configured_execution_mode: string;
  missing_requirements: string[];
  install_guidance: string[];
  cloud_workflow_recommended: boolean;
}

export interface DatasetPreviewSample {
  line_number: number;
  category?: string | null;
  group_key?: string | null;
  split?: string | null;
  user_preview: string;
  assistant_preview: string;
  valid?: boolean;
  errors?: string[];
}

export interface DatasetResponse {
  dataset_id: string;
  name: string;
  version: string;
  description: string;
  source_type: string;
  org_data_approved: boolean;
  approved_by: string | null;
  validation_status: string;
  total_records: number;
  valid_records: number;
  invalid_records: number;
  duplicate_records: number;
  train_count: number;
  val_count: number;
  test_count: number;
  category_counts: Record<string, number>;
  split_manifest: Record<string, unknown>;
  validation_errors: Array<Record<string, unknown>>;
  preview_samples: Array<Record<string, unknown>>;
  created_by: string;
  created_at: string;
}

export interface DatasetListResponse {
  items: DatasetResponse[];
  total: number;
}

export interface DatasetValidationResult {
  validation_status: string;
  total_records: number;
  valid_records: number;
  invalid_records: number;
  duplicate_records: number;
  train_count: number;
  val_count: number;
  test_count: number;
  category_counts: Record<string, number>;
  split_manifest: Record<string, unknown>;
  validation_errors: Array<Record<string, unknown>>;
  preview_samples: Array<Record<string, unknown>>;
}

export interface TrainingHyperparameters {
  learning_rate: number;
  num_epochs: number;
  batch_size: number;
  gradient_accumulation_steps: number;
  max_seq_length: number;
  warmup_ratio: number;
  lora_rank: number;
  lora_alpha: number;
  lora_dropout: number;
  weight_decay: number;
  eval_steps: number;
  save_steps: number;
  seed: number;
}

export interface TrainingMetricPoint {
  epoch: number;
  step: number;
  training_loss: number | null;
  validation_loss: number | null;
  learning_rate: number | null;
  gpu_memory_mb: number | null;
  recorded_at: string;
}

export interface TrainingJobResponse {
  job_id: string;
  dataset_id: string;
  base_model: string;
  output_model_name: string;
  training_method: string;
  status: string;
  dry_run: boolean;
  hyperparameters: Record<string, unknown>;
  hardware_snapshot: Record<string, unknown>;
  current_epoch: number;
  total_epochs: number;
  current_step: number;
  total_steps: number;
  training_loss: number | null;
  validation_loss: number | null;
  learning_rate: number | null;
  gpu_memory_mb: number | null;
  elapsed_seconds: number;
  eta_seconds: number | null;
  logs: Array<{ ts?: string; level?: string; message?: string }>;
  checkpoint_dir: string | null;
  artifact_dir: string | null;
  error_message: string | null;
  created_by: string;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  metrics: TrainingMetricPoint[];
}

export interface TrainingJobListResponse {
  items: TrainingJobResponse[];
  total: number;
}

export interface CloudTrainingBundleResponse {
  job_id: string;
  filename: string;
  requirements: string[];
  script_content: string;
  hyperparameters: Record<string, unknown>;
}

export interface ModelRegistryEntryResponse {
  model_id: string;
  model_name: string;
  base_model: string;
  model_version: string;
  training_method: string;
  is_pretrained_baseline: boolean;
  dataset_id: string | null;
  dataset_version: string | null;
  artifact_id: string | null;
  artifact_location: string | null;
  ollama_model_tag: string | null;
  evaluation_metrics: Record<string, unknown>;
  status: string;
  deployment_status: string;
  notes: string;
  promoted_by: string | null;
  promoted_at: string | null;
  training_date: string | null;
  created_at: string;
}

export interface ModelRegistryListResponse {
  items: ModelRegistryEntryResponse[];
  active_model_id: string | null;
  baseline_model_id: string | null;
  total: number;
}

export interface ModelEvaluationResponse {
  evaluation_id: string;
  baseline_model_id: string;
  candidate_model_id: string | null;
  dataset_id: string | null;
  execution_mode: string;
  status: string;
  sample_count: number;
  metrics_baseline: Record<string, number | null>;
  metrics_candidate: Record<string, number | null>;
  metric_deltas: Record<string, number | null>;
  confusion_matrix: Record<string, Record<string, number>>;
  per_category: Array<{
    category: string;
    sample_count: number;
    baseline_accuracy?: number;
    candidate_accuracy?: number;
    delta?: number | null;
  }>;
  failed_examples: Array<{
    sample_index?: number;
    category?: string;
    prompt_preview?: string;
    expected_preview?: string;
    reason?: string;
  }>;
  latency_ms_baseline: number | null;
  latency_ms_candidate: number | null;
  token_usage: Record<string, unknown>;
  notes: string;
  created_by: string;
  created_at: string;
}

export interface ModelEvaluationListResponse {
  items: ModelEvaluationResponse[];
  total: number;
}

export type DecisionStepStatus = "PASSED" | "FAILED" | "WARNING" | "NOT_AVAILABLE";

export interface DecisionTraceStepResponse {
  step_id: string;
  step_order: number;
  stage_key: string;
  title: string;
  beginner_title: string;
  status: DecisionStepStatus;
  service_name: string;
  simple_explanation: string;
  technical_explanation: string;
  input_summary: Record<string, unknown>;
  output_summary: Record<string, unknown>;
  source_references: string[];
}

export interface DecisionTraceResponse {
  trace_id: string;
  execution_id: string;
  verification_id: string | null;
  reasoning_id: string | null;
  query: string;
  decision: string;
  verification_status: string;
  decision_summary: string;
  model_version_used: string;
  confidence_score: number | null;
  human_review_required: boolean;
  abstention_reason: string | null;
  retrieval_weights: Record<string, number>;
  retrieval_trace: Array<{
    evidence_id?: string;
    document_id?: string;
    document_title?: string;
    filename?: string;
    semantic_score?: number;
    keyword_score?: number;
    graph_proximity?: number;
    graph_score?: number;
    authority_score?: number;
    temporal_score?: number;
    combined_score?: number;
    final_score?: number;
    text_excerpt?: string;
    explanation?: string;
    rank?: number;
  }>;
  claims: Array<{
    claim_id?: string;
    document_id?: string;
    document_title?: string;
    subject?: string;
    predicate?: string;
    object_value?: string;
    normalized_value?: string | null;
    normalized_unit?: string | null;
    claim_text?: string;
    claim_type?: string;
    confidence?: number;
  }>;
  evidence: Array<{
    evidence_id?: string;
    document_id?: string;
    document_title?: string;
    filename?: string;
    stance?: string;
    category?: string;
    page_number?: number | null;
    clause_id?: string | null;
    evidence_text?: string;
    excerpt?: string;
    confidence?: number | null;
    provenance_valid?: boolean;
    injection_flagged?: boolean;
  }>;
  relationship_analysis: Array<{
    comparison_id?: string;
    claim_a_id?: string;
    claim_b_id?: string;
    left_claim_id?: string;
    right_claim_id?: string;
    normalized_subject?: string;
    normalized_predicate?: string;
    comparison_type?: string;
    rationale?: string;
    explanation?: string;
    left_text?: string;
    right_text?: string;
  }>;
  temporal_checks: Array<{
    document_id?: string;
    document_title?: string;
    filename?: string;
    effective_date?: string | null;
    valid_from?: string | null;
    valid_to?: string | null;
    transaction_recorded_at?: string | null;
    recorded_at?: string | null;
    applicable_on_date?: boolean;
    claim_id?: string;
    is_active?: boolean;
    is_superseded?: boolean;
    effective_from?: string | null;
    rationale?: string;
    status?: string;
    note?: string;
  }>;
  authority_checks: Array<{
    document_id?: string;
    document_title?: string;
    filename?: string;
    document_type?: string;
    authority_rank?: number;
    max_rank?: number;
    winner?: boolean;
    winner_doc_id?: string | null;
    winning_document_id?: string | null;
    pair?: string;
    outcome?: string;
    is_resolved?: boolean;
    rationale?: string;
    reason?: string;
  }>;
  llm_summary: string | null;
  verification_checks: Array<{
    check_name?: string;
    status?: string;
    simple_label?: string;
    reason?: string;
    detail?: string;
  }>;
  steps: DecisionTraceStepResponse[];
  created_at: string;
}

export interface ExecutionSummaryItem {
  execution_id: string;
  verification_id: string | null;
  reasoning_id: string | null;
  query: string;
  decision: string;
  verification_status: string;
  human_review_required: boolean;
  model_version_used: string;
  created_at: string;
}

export interface ExecutionSummaryListResponse {
  items: ExecutionSummaryItem[];
  total: number;
}
