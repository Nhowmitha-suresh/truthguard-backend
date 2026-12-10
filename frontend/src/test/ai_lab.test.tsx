import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { NotificationProvider } from "@/contexts/NotificationContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { apiClient } from "@/lib/api";
import { TrainingStudioPage } from "@/pages/TrainingStudioPage";
import { ModelsRegistryPage } from "@/pages/ModelsRegistryPage";
import { ExplainabilityPage } from "@/pages/ExplainabilityPage";
import { ModelEvaluationPage } from "@/pages/ModelEvaluationPage";

function renderAiLabRoute(route: string, element: React.ReactNode, routePattern?: string) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <NotificationProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={[route]}>
              <Routes>
                <Route path={routePattern || route} element={element} />
              </Routes>
            </MemoryRouter>
          </AuthProvider>
        </NotificationProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

function mockAuthenticatedAiLabApis() {
  const now = new Date().toISOString();
  vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
    if (url === "/api/v1/auth/bootstrap-status") {
      return {
        data: { initialized: true, auth_required: true, public_registration_allowed: true },
      } as never;
    }
    if (url === "/api/v1/auth/me") {
      return {
        data: {
          user_id: "u-admin",
          email: "admin@truthguard.local",
          username: "admin",
          full_name: "TruthGuard Admin",
          role: "ADMIN",
          is_active: true,
          failed_login_attempts: 0,
          locked_until: null,
          last_login_at: null,
          created_at: now,
          updated_at: now,
        },
      } as never;
    }
    if (url === "/health") {
      return { data: { status: "ok", execution_mode: "deterministic" } } as never;
    }
    if (url === "/api/v1/health/ready") {
      return { data: { ready: true, database: "ok" } } as never;
    }
    if (url === "/api/v1/settings") {
      return {
        data: {
          app_name: "TruthGuard",
          execution_mode: "deterministic",
          execution_mode_label: "Deterministic test mode",
        },
      } as never;
    }
    if (url === "/api/v1/dashboard/summary") {
      return { data: { active_workflows: 0 } } as never;
    }
    if (url === "/api/v1/ai-lab/environment") {
      return {
        data: {
          readiness_status: "NOT_READY",
          summary: "CPU-only host detected: Qwen3 8B fine-tuning requires a CUDA GPU.",
          python_version: "3.11.9",
          os_platform: "Windows-11",
          cpu_count: 8,
          system_ram_gb: 16.0,
          cuda_available: false,
          gpu_name: null,
          gpu_memory_gb: null,
          torch_version: "2.5.0",
          transformers_version: "4.46.0",
          peft_available: false,
          trl_available: false,
          bitsandbytes_available: false,
          unsloth_available: false,
          datasets_available: false,
          accelerate_available: false,
          ollama_cli_available: false,
          ollama_reachable: false,
          ollama_models: [],
          configured_base_url: "http://localhost:11434/v1",
          configured_base_model: "qwen3:8b",
          configured_execution_mode: "deterministic",
          missing_requirements: ["No CUDA GPU detected.", "Install peft and trl."],
          install_guidance: ["pip install peft trl bitsandbytes datasets accelerate"],
          cloud_workflow_recommended: true,
        },
      } as never;
    }
    if (url === "/api/v1/ai-lab/datasets") {
      return {
        data: {
          items: [
            {
              dataset_id: "ds-1",
              name: "TruthGuard Synthetic Starter Corpus",
              version: "v1.0",
              description: "Synthetic corpus",
              source_type: "SYNTHETIC",
              org_data_approved: false,
              approved_by: null,
              validation_status: "VALID",
              total_records: 27,
              valid_records: 27,
              invalid_records: 0,
              duplicate_records: 0,
              train_count: 19,
              val_count: 4,
              test_count: 4,
              category_counts: {
                CLAIM_EXTRACTION: 3,
                CONFLICT_CLASSIFICATION: 3,
                ABSTENTION: 3,
              },
              split_manifest: {},
              validation_errors: [],
              preview_samples: [
                {
                  category: "CONFLICT_CLASSIFICATION",
                  user_preview: "Compare policy A vs B",
                  assistant_preview: '{"relationship":"CONTRADICTION"}',
                },
              ],
              created_by: "admin",
              created_at: now,
            },
          ],
          total: 1,
        },
      } as never;
    }
    if (url === "/api/v1/ai-lab/training/jobs") {
      return {
        data: {
          items: [
            {
              job_id: "job-dry-1",
              dataset_id: "ds-1",
              base_model: "qwen3:8b",
              output_model_name: "truthguard-qwen3-dryrun",
              training_method: "QLoRA",
              status: "COMPLETED",
              dry_run: true,
              hyperparameters: { num_epochs: 3, lora_rank: 16 },
              hardware_snapshot: { cuda_available: false },
              current_epoch: 0,
              total_epochs: 3,
              current_step: 0,
              total_steps: 9,
              training_loss: null,
              validation_loss: null,
              learning_rate: null,
              gpu_memory_mb: null,
              elapsed_seconds: 0.2,
              eta_seconds: null,
              logs: [{ ts: now, level: "INFO", message: "Dry-run validated cleanly." }],
              checkpoint_dir: null,
              artifact_dir: null,
              error_message: null,
              created_by: "admin",
              started_at: now,
              completed_at: now,
              created_at: now,
              updated_at: now,
              metrics: [],
            },
          ],
          total: 1,
        },
      } as never;
    }
    if (url === "/api/v1/ai-lab/models") {
      return {
        data: {
          active_model_id: "base-qwen3",
          baseline_model_id: "base-qwen3",
          total: 1,
          items: [
            {
              model_id: "base-qwen3",
              model_name: "Qwen3 8B Pre-trained Baseline",
              base_model: "qwen3:8b",
              model_version: "pretrained",
              training_method: "NONE",
              is_pretrained_baseline: true,
              dataset_id: null,
              dataset_version: null,
              artifact_id: null,
              artifact_location: null,
              ollama_model_tag: "qwen3:8b",
              evaluation_metrics: {},
              status: "PRETRAINED",
              deployment_status: "ACTIVE",
              notes: "Original unmodified pre-trained Qwen3 8B.",
              promoted_by: "system",
              promoted_at: now,
              training_date: null,
              created_at: now,
            },
          ],
        },
      } as never;
    }
    if (url === "/api/v1/ai-lab/evaluations") {
      return { data: { items: [], total: 0 } } as never;
    }
    if (url === "/api/v1/ai-lab/explanations") {
      return {
        data: {
          total: 1,
          items: [
            {
              execution_id: "exec-1",
              verification_id: "exec-1",
              reasoning_id: null,
              query: "How many days of annual leave do employees receive?",
              decision: "CONTRADICTED",
              verification_status: "COMPLETED",
              human_review_required: true,
              model_version_used: "Qwen3 8B Pre-trained Baseline (pretrained · deterministic)",
              created_at: now,
            },
          ],
        },
      } as never;
    }
    if (url === "/api/v1/ai-lab/explanations/exec-1/trace") {
      return {
        data: {
          trace_id: "tr-1",
          execution_id: "exec-1",
          verification_id: "exec-1",
          reasoning_id: null,
          query: "How many days of annual leave do employees receive?",
          decision: "CONTRADICTED",
          verification_status: "COMPLETED",
          decision_summary: "Policy A states 20 days while Policy B states 15 days.",
          model_version_used: "Qwen3 8B Pre-trained Baseline (pretrained · deterministic)",
          confidence_score: 0.91,
          human_review_required: true,
          abstention_reason: "NONE",
          retrieval_weights: {
            semantic: 0.4,
            keyword: 0.2,
            graph: 0.15,
            authority: 0.15,
            temporal: 0.1,
          },
          retrieval_trace: [
            {
              evidence_id: "ev-1",
              document_id: "doc-1",
              filename: "hr_policy_a.txt",
              semantic_score: 0.88,
              keyword_score: 0.72,
              graph_score: 0.6,
              authority_score: 0.85,
              temporal_score: 1.0,
              final_score: 0.83,
              text_excerpt: "Full-time staff receive 20 days of annual leave.",
              rank: 1,
            },
          ],
          claims: [
            {
              claim_id: "c-1",
              document_id: "doc-1",
              subject: "full-time staff",
              predicate: "annual_leave_days",
              object_value: "20 days",
              claim_text: "Full-time staff receive 20 days of annual leave.",
              confidence: 0.92,
            },
          ],
          evidence: [
            {
              evidence_id: "ev-1",
              document_id: "doc-1",
              filename: "hr_policy_a.txt",
              category: "SUPPORTING",
              page_number: 1,
              excerpt: "Full-time staff receive 20 days of annual leave.",
              confidence: 0.92,
              provenance_valid: true,
              injection_flagged: false,
            },
            {
              evidence_id: "ev-2",
              document_id: "doc-2",
              filename: "handbook_b.txt",
              category: "CONTRADICTING",
              page_number: 3,
              excerpt: "Annual leave is capped at 15 days.",
              confidence: 0.89,
              provenance_valid: true,
              injection_flagged: false,
            },
          ],
          relationship_analysis: [
            {
              left_claim_id: "c-1",
              right_claim_id: "c-2",
              comparison_type: "DIRECT_CONTRADICTION",
              explanation: "20 days directly contradicts 15 days.",
              left_text: "20 annual leave days",
              right_text: "15 annual leave days",
            },
          ],
          temporal_checks: [
            {
              document_id: "doc-1",
              filename: "hr_policy_a.txt",
              effective_date: "2025-01-01",
              valid_from: "2025-01-01",
              valid_to: null,
              status: "CURRENTLY_APPLICABLE",
              note: "Policy currently in effect.",
            },
          ],
          authority_checks: [
            {
              document_id: "doc-1",
              filename: "hr_policy_a.txt",
              document_type: "COMPANY_POLICY",
              authority_rank: 4,
              winner: true,
              reason: "Highest organizational authority.",
            },
          ],
          llm_summary: "Detected 20 days vs 15 days conflict.",
          verification_checks: [
            {
              check_name: "PROVENANCE_GATE",
              simple_label: "All quotes verified in source PDFs",
              status: "PASSED",
              detail: "SHA-256 offsets verified.",
            },
          ],
          steps: [
            {
              step_id: "s1",
              step_order: 1,
              stage_key: "USER_QUERY",
              title: "User Query Intake",
              beginner_title: "Question Received",
              status: "PASSED",
              service_name: "api/verification",
              simple_explanation: "TruthGuard received your question cleanly.",
              technical_explanation: "Validated VerificationEvaluateRequest payload.",
              input_summary: { query: "How many days of annual leave?" },
              output_summary: { status: "ACCEPTED" },
              source_references: [],
            },
            {
              step_id: "s13",
              step_order: 13,
              stage_key: "HUMAN_REVIEW",
              title: "Human Review Routing",
              beginner_title: "Sent to Human Reviewer",
              status: "WARNING",
              service_name: "services/human_review.py",
              simple_explanation: "A human specialist should confirm this policy conflict.",
              technical_explanation: "HumanReviewCase created with priority HIGH.",
              input_summary: { decision: "CONTRADICTED" },
              output_summary: { review_required: true },
              source_references: [],
            },
          ],
          created_at: now,
        },
      } as never;
    }
    return { data: {} } as never;
  });
}

describe("TruthGuard AI Training & Explainability Lab", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders AI Training Studio with honest NOT_READY GPU status and dataset stats", async () => {
    mockAuthenticatedAiLabApis();
    renderAiLabRoute("/ai-lab/training", <TrainingStudioPage />);

    await waitFor(
      () => {
        expect(screen.getByRole("heading", { name: /AI Training Studio/i })).toBeInTheDocument();
        expect(screen.getByText(/NOT_READY/i)).toBeInTheDocument();
      },
      { timeout: 5000 }
    );

    expect(screen.getAllByText(/No CUDA GPU detected/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Learn the Fine-Tuning Process/i)).toBeInTheDocument();
    expect(screen.getByText(/Dry-run validated cleanly/i)).toBeInTheDocument();
  });

  it("renders Explainable AI Lab with Beginner vs Technical toggle, evidence & stage inspector", async () => {
    mockAuthenticatedAiLabApis();
    renderAiLabRoute(
      "/ai-lab/explainability/exec-1",
      <ExplainabilityPage />,
      "/ai-lab/explainability/:executionId"
    );

    await waitFor(
      () => {
        expect(screen.getByText(/TruthGuard received your question cleanly/i)).toBeInTheDocument();
      },
      { timeout: 5000 }
    );

    expect(screen.getAllByText(/hr_policy_a\.txt/i).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "Technical Mode" }));
    await waitFor(() => {
      expect(screen.getByText(/Validated VerificationEvaluateRequest payload/i)).toBeInTheDocument();
    });
  });

  it("renders Model Registry distinguishing pre-trained baseline from fine-tuned candidates", async () => {
    mockAuthenticatedAiLabApis();
    renderAiLabRoute("/ai-lab/models", <ModelsRegistryPage />);

    await waitFor(
      () => {
        expect(screen.getByText(/PRE-TRAINED BASELINE \(INTACT\)/i)).toBeInTheDocument();
      },
      { timeout: 5000 }
    );

    expect(screen.getByText(/No fine-tuned models registered yet/i)).toBeInTheDocument();
  });

  it("renders Model Evaluation Lab honest empty state before first benchmark run", async () => {
    mockAuthenticatedAiLabApis();
    renderAiLabRoute("/ai-lab/evaluation", <ModelEvaluationPage />);

    await waitFor(
      () => {
        expect(screen.getByText(/No model evaluations recorded yet/i)).toBeInTheDocument();
      },
      { timeout: 5000 }
    );
  });
});
