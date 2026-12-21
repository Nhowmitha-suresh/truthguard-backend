import { apiClient } from "@/lib/api";
import type {
  CloudTrainingBundleResponse,
  DatasetListResponse,
  DatasetResponse,
  DatasetValidationResult,
  DecisionTraceResponse,
  EnvironmentDiagnosticResponse,
  ExecutionSummaryListResponse,
  ModelEvaluationListResponse,
  ModelEvaluationResponse,
  ModelRegistryEntryResponse,
  ModelRegistryListResponse,
  TrainingHyperparameters,
  TrainingJobListResponse,
  TrainingJobResponse,
} from "@/types/aiLab";

export const aiLabApi = {
  getEnvironment: async (signal?: AbortSignal) =>
    (await apiClient.get<EnvironmentDiagnosticResponse>("/api/v1/ai-lab/environment", { signal })).data,

  listDatasets: async (signal?: AbortSignal) =>
    (await apiClient.get<DatasetListResponse>("/api/v1/ai-lab/datasets", { signal })).data,

  createSyntheticDataset: async (payload: {
    name?: string;
    version?: string;
    samples_per_category?: number;
    seed?: number;
  }) =>
    (await apiClient.post<DatasetResponse>("/api/v1/ai-lab/datasets/synthetic-sample", payload)).data,

  createBenchmarkCorpusDataset: async (payload: {
    profile?: "smoke" | "standard";
    name?: string;
    version?: string;
    max_per_category?: number;
    include_complex_travel?: boolean;
    seed?: number;
  }) =>
    (await apiClient.post<DatasetResponse>("/api/v1/ai-lab/datasets/benchmark-corpus", payload))
      .data,

  uploadDataset: async (formData: FormData) =>
    (
      await apiClient.post<DatasetResponse>("/api/v1/ai-lab/datasets", formData, {
        headers: { "Content-Type": "multipart/form-data" },
      })
    ).data,

  validateDataset: async (payload: {
    dataset_id?: string;
    jsonl_content?: string;
    name?: string;
    org_data_approved?: boolean;
  }) =>
    (await apiClient.post<DatasetValidationResult>("/api/v1/ai-lab/datasets/validate", payload)).data,

  listTrainingJobs: async (signal?: AbortSignal) =>
    (await apiClient.get<TrainingJobListResponse>("/api/v1/ai-lab/training/jobs", { signal })).data,

  createTrainingJob: async (payload: {
    dataset_id: string;
    base_model?: string;
    output_model_name: string;
    training_method: "QLoRA" | "LoRA";
    dry_run: boolean;
    hyperparameters?: Partial<TrainingHyperparameters>;
  }) =>
    (await apiClient.post<TrainingJobResponse>("/api/v1/ai-lab/training/jobs", payload)).data,

  getTrainingJob: async (jobId: string, signal?: AbortSignal) =>
    (await apiClient.get<TrainingJobResponse>(`/api/v1/ai-lab/training/jobs/${jobId}`, { signal })).data,

  cancelTrainingJob: async (jobId: string) =>
    (await apiClient.post<TrainingJobResponse>(`/api/v1/ai-lab/training/jobs/${jobId}/cancel`)).data,

  getCloudBundle: async (jobId: string, signal?: AbortSignal) =>
    (
      await apiClient.get<CloudTrainingBundleResponse>(
        `/api/v1/ai-lab/training/jobs/${jobId}/cloud-bundle`,
        { signal }
      )
    ).data,

  listModels: async (signal?: AbortSignal) =>
    (await apiClient.get<ModelRegistryListResponse>("/api/v1/ai-lab/models", { signal })).data,

  getModel: async (modelId: string, signal?: AbortSignal) =>
    (await apiClient.get<ModelRegistryEntryResponse>(`/api/v1/ai-lab/models/${modelId}`, { signal })).data,

  evaluateModel: async (
    modelId: string,
    payload?: { baseline_model_id?: string; candidate_model_id?: string; dataset_id?: string; notes?: string }
  ) =>
    (await apiClient.post<ModelEvaluationResponse>(`/api/v1/ai-lab/models/${modelId}/evaluate`, payload ?? {})).data,

  deployModel: async (modelId: string) =>
    (await apiClient.post<ModelRegistryEntryResponse>(`/api/v1/ai-lab/models/${modelId}/deploy`)).data,

  rollbackModel: async (modelId: string) =>
    (await apiClient.post<ModelRegistryEntryResponse>(`/api/v1/ai-lab/models/${modelId}/rollback`)).data,

  listEvaluations: async (signal?: AbortSignal) =>
    (await apiClient.get<ModelEvaluationListResponse>("/api/v1/ai-lab/evaluations", { signal })).data,

  runEvaluation: async (payload: {
    baseline_model_id?: string;
    candidate_model_id?: string;
    dataset_id?: string;
    notes?: string;
  }) =>
    (await apiClient.post<ModelEvaluationResponse>("/api/v1/ai-lab/evaluations", payload)).data,

  listExplanations: async (signal?: AbortSignal) =>
    (await apiClient.get<ExecutionSummaryListResponse>("/api/v1/ai-lab/explanations", { signal })).data,

  getDecisionTrace: async (executionId: string, signal?: AbortSignal) =>
    (await apiClient.get<DecisionTraceResponse>(`/api/v1/ai-lab/explanations/${executionId}/trace`, { signal })).data,
};
