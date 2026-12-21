import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  Cloud,
  Cpu,
  Database,
  Download,
  FileCheck2,
  Layers,
  Play,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Square,
  Terminal,
  Upload,
  XCircle,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Link } from "react-router-dom";
import { aiLabApi } from "@/services/api/aiLab";
import { extractApiErrorMessage } from "@/lib/api";
import { formatDateTime } from "@/lib/utils";
import { useAuth } from "@/contexts/AuthContext";
import { useNotifications } from "@/contexts/NotificationContext";
import type {
  DatasetResponse,
  TrainingHyperparameters,
  TrainingJobResponse,
} from "@/types/aiLab";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Select,
  Textarea,
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

interface PipelineStageDoc {
  id: string;
  title: string;
  simpleTitle: string;
  simpleSummary: string;
  technicalSummary: string;
  inputLabel: string;
  outputLabel: string;
}

const FINE_TUNING_PIPELINE: PipelineStageDoc[] = [
  {
    id: "pretrained",
    title: "PRE-TRAINED QWEN3",
    simpleTitle: "1. Starting General AI (Qwen3 8B)",
    simpleSummary:
      "Qwen3 8B already understands general English and reasoning from public text, but has never seen TruthGuard's strict legal rules or abstention formats.",
    technicalSummary:
      "Base weights loaded from Qwen3-8B (frozen 4-bit NF4 quantized base in QLoRA or Ollama inference tag qwen3:8b).",
    inputLabel: "General language pre-training weights",
    outputLabel: "Unadapted baseline Qwen3 8B model",
  },
  {
    id: "dataset",
    title: "TRUTHGUARD TRAINING DATASET",
    simpleTitle: "2. Curated Policy Examples",
    simpleSummary:
      "Clean Q&A examples teaching TruthGuard how to spot contradictions, obey effective dates, cite evidence spans, and say 'I don't know' when proof is missing.",
    technicalSummary:
      "Validated Qwen3 chat JSONL split deterministically by scenario group into train/val/test without benchmark test leakage.",
    inputLabel: "9-category Qwen3 JSONL scenarios (validated & deduplicated)",
    outputLabel: "Leakage-free train.jsonl, val.jsonl, test.jsonl splits",
  },
  {
    id: "qlora",
    title: "QLoRA / LoRA ADAPTER TRAINING",
    simpleTitle: "3. Lightweight Skill Teaching (QLoRA)",
    simpleSummary:
      "Instead of rewriting all 8 billion numbers in the AI's brain (which needs massive servers), QLoRA freezes the base AI and trains tiny 'sticky-note' adapters (~1-2% size).",
    technicalSummary:
      "4-bit BitsAndBytes NF4 base quantization + PEFT LoRA low-rank matrices (r, alpha) trained via TRL SFTTrainer with gradient accumulation.",
    inputLabel: "Frozen Qwen3 base + train/val splits + LoRA hyperparameters",
    outputLabel: "Trained LoRA adapter checkpoints & loss telemetry",
  },
  {
    id: "finetuned",
    title: "FINE-TUNED MODEL",
    simpleTitle: "4. TruthGuard Specialist Adapter",
    simpleSummary:
      "A TruthGuard-tuned adapter now exists separately from the original Qwen3 model—so the original baseline stays untouched.",
    technicalSummary:
      "LoRA adapter weights saved with SHA-256 checksum; optionally merged with base weights into Safetensors or GGUF.",
    inputLabel: "Checkpoint weights + tokenizer config",
    outputLabel: "Versioned specialist model artifact",
  },
  {
    id: "evaluation",
    title: "MODEL EVALUATION",
    simpleTitle: "5. Head-to-Head Report Card",
    simpleSummary:
      "We test the newly trained AI side-by-side against the original Qwen3 on brand-new unseen test cases before trusting it.",
    technicalSummary:
      "Held-out test split execution measuring claim F1, contradiction recall, abstention precision, citation validity, and JSON schema accuracy.",
    inputLabel: "Held-out test split + Baseline vs Candidate models",
    outputLabel: "Measured benchmark deltas & confusion matrix",
  },
  {
    id: "registry",
    title: "MODEL REGISTRY",
    simpleTitle: "6. Version Locker & Safety Gate",
    simpleSummary:
      "Every model version is cataloged with what dataset trained it and its test score. Unverified models cannot be promoted.",
    technicalSummary:
      "SQLite ModelRegistryEntry linked to ModelArtifact checksum, TrainingDataset version, and ModelEvaluation audit row.",
    inputLabel: "Evaluated candidate model & SHA-256 artifact",
    outputLabel: "Auditable registry entry ready for review",
  },
  {
    id: "deployment",
    title: "DEPLOYMENT",
    simpleTitle: "7. Admin-Controlled Switch (with Rollback)",
    simpleSummary:
      "An Administrator can switch TruthGuard to the proven fine-tuned model—or click one button to roll back to original Qwen3 immediately.",
    technicalSummary:
      "Merged model exported to Ollama via validated Modelfile and promoted by ADMIN RBAC; pre-trained baseline remains preserved in STANDBY.",
    inputLabel: "ADMIN approval + validated GGUF/Safetensors Ollama export",
    outputLabel: "Active Ollama tag serving inference",
  },
  {
    id: "inference",
    title: "TRUTHGUARD INFERENCE",
    simpleTitle: "8. Evidence-Grounded Reasoning",
    simpleSummary:
      "During real policy checks, the active model still cannot invent citations or override deterministic TruthGuard safety gates.",
    technicalSummary:
      "Hybrid RAG + Authority + Temporal + Abstention Gate wraps LLM inference; full 13-stage DecisionTrace logged per execution.",
    inputLabel: "User query + retrieved verified evidence + deterministic safety constraints",
    outputLabel: "Explainable verification decision & Decision Trace",
  },
];

const DEFAULT_HYPERPARAMS: TrainingHyperparameters = {
  learning_rate: 0.0002,
  num_epochs: 3,
  batch_size: 2,
  gradient_accumulation_steps: 8,
  max_seq_length: 2048,
  warmup_ratio: 0.05,
  lora_rank: 16,
  lora_alpha: 32,
  lora_dropout: 0.05,
  weight_decay: 0.01,
  eval_steps: 25,
  save_steps: 50,
  seed: 42,
};

const HYPERPARAM_HELP: Record<keyof TrainingHyperparameters, string> = {
  learning_rate: "How big each adjustment step is during learning (2e-4 is standard for QLoRA).",
  num_epochs: "How many complete passes the AI makes over the training dataset.",
  batch_size: "How many examples are studied at once. Keep small (1-4) to save GPU memory.",
  gradient_accumulation_steps: "Combines small batches before updating weights to simulate larger batches cleanly.",
  max_seq_length: "Maximum word/token length per example. Longer texts need more VRAM.",
  warmup_ratio: "Gently ramps up learning speed at the beginning to keep training stable.",
  lora_rank: "Size of LoRA adapter 'sticky notes' (16 is balanced; higher learns more detail).",
  lora_alpha: "Strength multiplier applied to LoRA adapter updates (typically 2x rank).",
  lora_dropout: "Randomly drops a tiny fraction of connections to prevent memorizing exact wording.",
  weight_decay: "Small regularization penalty preventing overly extreme weights.",
  eval_steps: "How often validation loss is checked during training.",
  save_steps: "How often recovery checkpoints are written to disk.",
  seed: "Fixed number ensuring repeatable dataset splits and reproducible training runs.",
};

export function TrainingStudioPage() {
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { notify } = useNotifications();
  const canMutate = user?.role === "ADMIN" || user?.role === "ANALYST";

  const [selectedStageId, setSelectedStageId] = useState<string>("pretrained");
  const [simpleExplainMode, setSimpleExplainMode] = useState(true);

  const [selectedDatasetId, setSelectedDatasetId] = useState<string>("");
  const [uploadName, setUploadName] = useState("Custom Compliance Corpus");
  const [uploadVersion, setUploadVersion] = useState("v1.0");
  const [orgApproved, setOrgApproved] = useState(false);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [inlineJsonl, setInlineJsonl] = useState("");
  const [inlineValidation, setInlineValidation] = useState<Record<string, unknown> | null>(null);

  const [baseModelInput, setBaseModelInput] = useState("qwen3:8b");
  const [outputModelName, setOutputModelName] = useState("truthguard-qwen3-specialist");
  const [trainingMethod, setTrainingMethod] = useState<"QLoRA" | "LoRA">("QLoRA");
  const [hyperparams, setHyperparams] = useState<TrainingHyperparameters>(DEFAULT_HYPERPARAMS);
  const [selectedJobId, setSelectedJobId] = useState<string>("");
  const [liveJobState, setLiveJobState] = useState<TrainingJobResponse | null>(null);
  const [cloudBundleText, setCloudBundleText] = useState<{
    filename: string;
    script_content: string;
    requirements: string[];
  } | null>(null);

  const envQuery = useQuery({
    queryKey: ["ai-lab-environment"],
    queryFn: ({ signal }) => aiLabApi.getEnvironment(signal),
  });

  const datasetsQuery = useQuery({
    queryKey: ["ai-lab-datasets"],
    queryFn: ({ signal }) => aiLabApi.listDatasets(signal),
  });

  const jobsQuery = useQuery({
    queryKey: ["ai-lab-jobs"],
    queryFn: ({ signal }) => aiLabApi.listTrainingJobs(signal),
  });

  const modelsQuery = useQuery({
    queryKey: ["ai-lab-models"],
    queryFn: ({ signal }) => aiLabApi.listModels(signal),
  });

  const evalsQuery = useQuery({
    queryKey: ["ai-lab-evaluations"],
    queryFn: ({ signal }) => aiLabApi.listEvaluations(signal),
  });

  const datasets = datasetsQuery.data?.items ?? [];
  const jobs = jobsQuery.data?.items ?? [];
  const models = modelsQuery.data?.items ?? [];
  const evaluations = evalsQuery.data?.items ?? [];

  const activeDataset: DatasetResponse | undefined = useMemo(() => {
    if (selectedDatasetId) {
      return datasets.find((d) => d.dataset_id === selectedDatasetId) ?? datasets[0];
    }
    return datasets[0];
  }, [datasets, selectedDatasetId]);

  const activeJob: TrainingJobResponse | undefined = useMemo(() => {
    const base = selectedJobId
      ? jobs.find((j) => j.job_id === selectedJobId) ?? jobs[0]
      : jobs[0];
    if (liveJobState && base && liveJobState.job_id === base.job_id) {
      return liveJobState;
    }
    return base;
  }, [jobs, selectedJobId, liveJobState]);

  // Real SSE telemetry subscription when a job is active/queued
  useEffect(() => {
    if (!activeJob || !["QUEUED", "VALIDATING", "RUNNING"].includes(activeJob.status)) {
      return;
    }
    const base = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
    const stream = new EventSource(
      `${base}/api/v1/ai-lab/training/jobs/${activeJob.job_id}/events`,
      { withCredentials: true }
    );
    stream.onmessage = (event) => {
      try {
        const parsed = JSON.parse(event.data) as TrainingJobResponse;
        setLiveJobState(parsed);
        if (["COMPLETED", "FAILED", "CANCELLED"].includes(parsed.status)) {
          queryClient.invalidateQueries({ queryKey: ["ai-lab-jobs"] });
          queryClient.invalidateQueries({ queryKey: ["ai-lab-models"] });
          stream.close();
        }
      } catch {
        // ignore malformed SSE tick
      }
    };
    stream.onerror = () => stream.close();
    return () => stream.close();
  }, [activeJob?.job_id, activeJob?.status, queryClient]);

  const createSyntheticMutation = useMutation({
    mutationFn: () =>
      aiLabApi.createSyntheticDataset({
        name: "TruthGuard Synthetic Starter Corpus",
        version: `v1.${datasets.length + 1}`,
        samples_per_category: 3,
        seed: 42 + datasets.length,
      }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["ai-lab-datasets"] });
      setSelectedDatasetId(created.dataset_id);
      notify({
        title: "Synthetic dataset ready",
        message: `${created.valid_records} valid records generated across 9 categories.`,
        tone: "success",
      });
    },
    onError: (err) =>
      notify({ title: "Dataset generation failed", message: extractApiErrorMessage(err), tone: "error" }),
  });

  const createBenchmarkCorpusMutation = useMutation({
    mutationFn: () =>
      aiLabApi.createBenchmarkCorpusDataset({
        profile: "standard",
        name: "TruthGuard Curated Benchmark Corpus",
        version: `v2.${datasets.length + 1}`,
        max_per_category: 40,
        include_complex_travel: true,
        seed: 42 + datasets.length,
      }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["ai-lab-datasets"] });
      setSelectedDatasetId(created.dataset_id);
      notify({
        title: "Curated benchmark corpus built",
        message: `${created.valid_records} leakage-audited records ready (train=${created.train_count}, val=${created.val_count}, test=${created.test_count}).`,
        tone: "success",
      });
    },
    onError: (err) =>
      notify({ title: "Benchmark corpus build failed", message: extractApiErrorMessage(err), tone: "error" }),
  });

  const uploadDatasetMutation = useMutation({
    mutationFn: async () => {
      if (!uploadFile) {
        throw new Error("Select a .jsonl file first.");
      }
      const fd = new FormData();
      fd.append("file", uploadFile);
      fd.append("name", uploadName);
      fd.append("version", uploadVersion);
      fd.append("description", "Uploaded Qwen3 chat JSONL dataset.");
      fd.append("source_type", orgApproved ? "ORG_APPROVED" : "UPLOADED_JSONL");
      fd.append("org_data_approved", String(orgApproved));
      return aiLabApi.uploadDataset(fd);
    },
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["ai-lab-datasets"] });
      setSelectedDatasetId(created.dataset_id);
      setUploadFile(null);
      notify({
        title: "Dataset uploaded & validated",
        message: `${created.valid_records} valid / ${created.invalid_records} invalid / ${created.duplicate_records} duplicate.`,
        tone: created.validation_status === "VALID" ? "success" : "warning",
      });
    },
    onError: (err) =>
      notify({ title: "Upload rejected", message: extractApiErrorMessage(err), tone: "error" }),
  });

  const validateInlineMutation = useMutation({
    mutationFn: () =>
      aiLabApi.validateDataset({
        jsonl_content: inlineJsonl,
        org_data_approved: orgApproved,
      }),
    onSuccess: (data) => setInlineValidation(data as unknown as Record<string, unknown>),
    onError: (err) =>
      notify({ title: "Validation error", message: extractApiErrorMessage(err), tone: "error" }),
  });

  const startTrainingMutation = useMutation({
    mutationFn: (dryRun: boolean) => {
      if (!activeDataset) {
        throw new Error("Create or select a validated training dataset first.");
      }
      return aiLabApi.createTrainingJob({
        dataset_id: activeDataset.dataset_id,
        base_model: baseModelInput,
        output_model_name: outputModelName,
        training_method: trainingMethod,
        dry_run: dryRun,
        hyperparameters: hyperparams,
      });
    },
    onSuccess: (job) => {
      queryClient.invalidateQueries({ queryKey: ["ai-lab-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["ai-lab-models"] });
      setSelectedJobId(job.job_id);
      setLiveJobState(job);
      notify({
        title: job.dry_run ? "Dry-run validation finished" : `Training job ${job.status}`,
        message:
          job.error_message ||
          (job.dry_run
            ? "Pipeline configuration & splits validated cleanly. No weights modified."
            : `Job ${job.job_id.slice(0, 8)} status: ${job.status}`),
        tone: job.status === "FAILED" ? "error" : "success",
      });
    },
    onError: (err) =>
      notify({ title: "Could not launch job", message: extractApiErrorMessage(err), tone: "error" }),
  });

  const cancelJobMutation = useMutation({
    mutationFn: (jobId: string) => aiLabApi.cancelTrainingJob(jobId),
    onSuccess: (job) => {
      queryClient.invalidateQueries({ queryKey: ["ai-lab-jobs"] });
      setLiveJobState(job);
      notify({ title: "Training job cancelled", tone: "info" });
    },
  });

  const cloudBundleMutation = useMutation({
    mutationFn: (jobId: string) => aiLabApi.getCloudBundle(jobId),
    onSuccess: (bundle) => {
      setCloudBundleText(bundle);
      notify({
        title: "Cloud QLoRA script generated",
        message: `Ready to download ${bundle.filename} for Google Colab / AWS / RunPod.`,
        tone: "success",
      });
    },
    onError: (err) =>
      notify({ title: "Cloud export failed", message: extractApiErrorMessage(err), tone: "error" }),
  });

  const downloadCloudScript = () => {
    if (!cloudBundleText) return;
    const blob = new Blob([cloudBundleText.script_content], { type: "text/x-python" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = cloudBundleText.filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  // Overview derived values — never label Pre-trained Qwen3 as Fine-tuned
  const activeModel = models.find((m) => m.deployment_status === "ACTIVE");
  const fineTunedCount = models.filter((m) => !m.is_pretrained_baseline).length;
  const activeRunningJob = jobs.find((j) => ["QUEUED", "VALIDATING", "RUNNING"].includes(j.status));
  const latestJob = jobs[0];
  const latestEval = evaluations[0];

  const derivedModelStatus = activeRunningJob
    ? "Training"
    : fineTunedCount > 0 && activeModel && !activeModel.is_pretrained_baseline
      ? "Fine-tuned"
      : envQuery.data?.configured_base_model
        ? "Pre-trained"
        : "Not configured";

  const categoryChartData = useMemo(() => {
    if (!activeDataset) return [];
    return Object.entries(activeDataset.category_counts || {}).map(([name, count]) => ({
      category: name.replaceAll("_", " "),
      examples: count,
    }));
  }, [activeDataset]);

  const lossChartData = useMemo(() => {
    if (!activeJob?.metrics?.length) return [];
    return activeJob.metrics.map((m) => ({
      step: m.step,
      trainLoss: m.training_loss,
      valLoss: m.validation_loss,
    }));
  }, [activeJob]);

  const selectedStage =
    FINE_TUNING_PIPELINE.find((s) => s.id === selectedStageId) ?? FINE_TUNING_PIPELINE[0];

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-xl font-bold tracking-tight">AI Training Studio</h2>
            <Badge variant={derivedModelStatus === "Fine-tuned" ? "verified" : "blue"}>
              {derivedModelStatus}
            </Badge>
          </div>
          <p className="text-sm text-muted-foreground mt-1">
            Train, evaluate and manage specialised AI models for document verification.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link to="/ai-lab/models">
            <Button variant="outline" size="sm">
              <Layers className="h-3.5 w-3.5" /> Model Registry
            </Button>
          </Link>
          <Link to="/ai-lab/evaluation">
            <Button variant="outline" size="sm">
              <FileCheck2 className="h-3.5 w-3.5" /> Evaluation Lab
            </Button>
          </Link>
          <Link to="/ai-lab/explainability">
            <Button variant="secondary" size="sm">
              <Sparkles className="h-3.5 w-3.5" /> Explainability Explorer
            </Button>
          </Link>
        </div>
      </div>

      {/* A.1 Training Overview Dashboard */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardContent className="p-4">
            <div className="text-xs text-muted-foreground">Current Base Model</div>
            <div className="text-base font-semibold mt-1">
              {envQuery.data?.configured_base_model ?? "qwen3:8b"}
            </div>
            <div className="mt-1 flex items-center gap-1.5 text-[11px] text-muted-foreground">
              <span>Status:</span>
              <Badge variant={derivedModelStatus === "Fine-tuned" ? "verified" : "cyan"}>
                {derivedModelStatus}
              </Badge>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="p-4">
            <div className="text-xs text-muted-foreground">Active Inference Model</div>
            <div className="text-base font-semibold mt-1 truncate">
              {activeModel ? activeModel.model_name : "Qwen3 8B (Pre-trained Baseline)"}
            </div>
            <div className="mt-1 text-[11px] text-muted-foreground">
              {activeModel?.is_pretrained_baseline !== false
                ? "Original pre-trained baseline — not fine-tuned"
                : `Fine-tuned ${activeModel.training_method} · ${activeModel.model_version}`}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="p-4">
            <div className="text-xs text-muted-foreground">Dataset & Method</div>
            <div className="text-base font-semibold mt-1">
              {activeDataset ? `${activeDataset.valid_records} samples` : "0 datasets"}
            </div>
            <div className="mt-1 text-[11px] text-muted-foreground">
              Method: {trainingMethod} · {datasets.length} validated set(s)
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="p-4">
            <div className="text-xs text-muted-foreground">Latest Evaluation & Run</div>
            <div className="text-base font-semibold mt-1">
              {latestEval?.metrics_candidate?.claim_classification_accuracy != null
                ? `${Math.round(Number(latestEval.metrics_candidate.claim_classification_accuracy) * 100)}% test score`
                : "Not evaluated yet"}
            </div>
            <div className="mt-1 text-[11px] text-muted-foreground">
              Last job: {latestJob ? `${latestJob.status} (${latestJob.dry_run ? "Dry Run" : "Train"})` : "None run"}
            </div>
          </CardContent>
        </Card>
      </div>

      {/* A.2 Interactive "Learn the Fine-Tuning Process" Visual Stepper */}
      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 pb-2">
          <div>
            <CardTitle className="flex items-center gap-2">
              <BookOpen className="h-4 w-4 text-[#AB6CE8]" />
              Learn the Fine-Tuning Process
            </CardTitle>
            <CardDescription>
              Click any stage below to see how TruthGuard turns raw examples into a tested specialist model.
            </CardDescription>
          </div>
          <div className="flex items-center gap-1 rounded-md border border-border p-1 bg-background/60">
            <button
              type="button"
              onClick={() => setSimpleExplainMode(true)}
              className={`px-2.5 py-1 text-xs rounded font-medium transition-colors ${
                simpleExplainMode ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Beginner Friendly
            </button>
            <button
              type="button"
              onClick={() => setSimpleExplainMode(false)}
              className={`px-2.5 py-1 text-xs rounded font-medium transition-colors ${
                !simpleExplainMode ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Technical ML
            </button>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            {FINE_TUNING_PIPELINE.map((stage, idx) => {
              const selected = stage.id === selectedStage.id;
              return (
                <div key={stage.id} className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setSelectedStageId(stage.id)}
                    className={`rounded-md border px-3 py-2 text-left text-xs transition-all ${
                      selected
                        ? "border-[#AB6CE8] bg-[#AB6CE8]/15 text-foreground shadow-sm"
                        : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    <div className="font-mono text-[10px] text-[#7E3AF2] dark:text-[#B299EB]">STAGE {idx + 1}</div>
                    <div className="font-semibold mt-0.5">
                      {simpleExplainMode ? stage.simpleTitle.replace(/^\d+\.\s*/, "") : stage.title}
                    </div>
                  </button>
                  {idx < FINE_TUNING_PIPELINE.length - 1 && (
                    <span className="text-muted-foreground text-xs select-none">→</span>
                  )}
                </div>
              );
            })}
          </div>

          <div className="rounded-lg border border-border bg-background/60 p-4 grid gap-4 md:grid-cols-3">
            <div className="md:col-span-2 space-y-2">
              <div className="text-sm font-semibold text-[#7E3AF2] dark:text-[#B299EB]">
                {simpleExplainMode ? selectedStage.simpleTitle : selectedStage.title}
              </div>
              <p className="text-xs sm:text-sm leading-relaxed text-foreground">
                {simpleExplainMode ? selectedStage.simpleSummary : selectedStage.technicalSummary}
              </p>
            </div>
            <div className="space-y-2 border-t md:border-t-0 md:border-l border-border pt-3 md:pt-0 md:pl-4 text-xs">
              <div>
                <span className="text-muted-foreground font-medium">Input:</span>
                <div className="text-foreground mt-0.5">{selectedStage.inputLabel}</div>
              </div>
              <div>
                <span className="text-muted-foreground font-medium">Output:</span>
                <div className="text-foreground mt-0.5">{selectedStage.outputLabel}</div>
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* A.3 Hardware and Environment Detection */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2">
              <Cpu className="h-4 w-4 text-[#03FF5A]" />
              Hardware & Environment Readiness Diagnostic
            </CardTitle>
            <CardDescription>
              Real-time check of Python, CUDA GPU, memory, ML packages, and Ollama availability on this host.
            </CardDescription>
          </div>
          <Button variant="outline" size="sm" onClick={() => envQuery.refetch()} disabled={envQuery.isFetching}>
            <RefreshCw className={`h-3.5 w-3.5 ${envQuery.isFetching ? "animate-spin" : ""}`} />
            Re-check
          </Button>
        </CardHeader>
        <CardContent className="space-y-4">
          {envQuery.isLoading && <LoadingPanel label="Inspecting host hardware & ML runtime..." />}
          {envQuery.error && <ErrorBanner error={envQuery.error} onRetry={() => envQuery.refetch()} />}
          {envQuery.data && (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-background/60 p-3.5">
                <div className="flex items-start gap-3">
                  {envQuery.data.readiness_status === "READY" ? (
                    <CheckCircle2 className="h-5 w-5 text-[#22C55E] shrink-0 mt-0.5" />
                  ) : envQuery.data.readiness_status === "WARNING" ? (
                    <AlertTriangle className="h-5 w-5 text-[#F59E0B] shrink-0 mt-0.5" />
                  ) : (
                    <XCircle className="h-5 w-5 text-[#EF4444] shrink-0 mt-0.5" />
                  )}
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold">Environment Status:</span>
                      <Badge
                        variant={
                          envQuery.data.readiness_status === "READY"
                            ? "verified"
                            : envQuery.data.readiness_status === "WARNING"
                              ? "partial"
                              : "contradicted"
                        }
                      >
                        {envQuery.data.readiness_status}
                      </Badge>
                    </div>
                    <p className="text-xs text-muted-foreground mt-1">{envQuery.data.summary}</p>
                  </div>
                </div>
                {envQuery.data.cloud_workflow_recommended && (
                  <Badge variant="violet">
                    <Cloud className="h-3 w-3" /> Cloud GPU Script Export Recommended
                  </Badge>
                )}
              </div>

              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
                <div className="rounded-md border border-border p-3 bg-secondary/30">
                  <div className="text-muted-foreground">Python / OS</div>
                  <div className="font-mono font-semibold mt-1">
                    Python {envQuery.data.python_version} ({envQuery.data.os_platform})
                  </div>
                </div>
                <div className="rounded-md border border-border p-3 bg-secondary/30">
                  <div className="text-muted-foreground">GPU / CUDA</div>
                  <div className="font-mono font-semibold mt-1">
                    {envQuery.data.cuda_available
                      ? `${envQuery.data.gpu_name ?? "NVIDIA GPU"} (${envQuery.data.gpu_memory_gb ?? "?"} GB)`
                      : "No CUDA GPU detected"}
                  </div>
                </div>
                <div className="rounded-md border border-border p-3 bg-secondary/30">
                  <div className="text-muted-foreground">CPU / System RAM</div>
                  <div className="font-mono font-semibold mt-1">
                    {envQuery.data.cpu_count} cores ·{" "}
                    {envQuery.data.system_ram_gb != null ? `${envQuery.data.system_ram_gb} GB RAM` : "N/A"}
                  </div>
                </div>
                <div className="rounded-md border border-border p-3 bg-secondary/30">
                  <div className="text-muted-foreground">Ollama Inference Endpoint</div>
                  <div className="font-mono font-semibold mt-1 truncate">
                    {envQuery.data.ollama_reachable
                      ? `Online (${envQuery.data.ollama_models.length} models)`
                      : `Offline (${envQuery.data.configured_base_url})`}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap gap-2 text-xs">
                {[
                  { name: `PyTorch ${envQuery.data.torch_version ?? "missing"}`, ok: Boolean(envQuery.data.torch_version) },
                  {
                    name: `Transformers ${envQuery.data.transformers_version ?? "missing"}`,
                    ok: Boolean(envQuery.data.transformers_version),
                  },
                  { name: "PEFT (LoRA)", ok: envQuery.data.peft_available },
                  { name: "TRL (SFTTrainer)", ok: envQuery.data.trl_available },
                  { name: "BitsAndBytes (4-bit)", ok: envQuery.data.bitsandbytes_available },
                  { name: "Unsloth", ok: envQuery.data.unsloth_available },
                  { name: "Ollama CLI", ok: envQuery.data.ollama_cli_available },
                ].map((pkg) => (
                  <Badge key={pkg.name} variant={pkg.ok ? "verified" : "neutral"}>
                    {pkg.ok ? "✓" : "✕"} {pkg.name}
                  </Badge>
                ))}
              </div>

              {(envQuery.data.missing_requirements.length > 0 || envQuery.data.install_guidance.length > 0) && (
                <div className="rounded-md border border-[#F59E0B]/30 bg-[#F59E0B]/10 p-3 text-xs space-y-1.5">
                  <div className="font-semibold text-[#F59E0B]">
                    What needs attention before local GPU training:
                  </div>
                  <ul className="list-disc pl-4 space-y-1 text-muted-foreground">
                    {envQuery.data.missing_requirements.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                    {envQuery.data.install_guidance.map((tip) => (
                      <li key={tip} className="font-mono text-[11px] text-foreground">
                        {tip}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      {/* A.4 & A.5 Dataset Management */}
      <div className="grid gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-5">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Database className="h-4 w-4 text-[#67B8A1]" />
              Training Dataset Manager
            </CardTitle>
            <CardDescription>
              Create deterministic synthetic Qwen3 examples or upload validated chat JSONL files. Benchmark test
              cases are automatically blocked from training.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex flex-wrap gap-2">
              <Button
                onClick={() => createSyntheticMutation.mutate()}
                disabled={!canMutate || createSyntheticMutation.isPending}
                size="sm"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {createSyntheticMutation.isPending ? "Generating..." : "Generate Synthetic Starter Corpus"}
              </Button>
              <Button
                variant="outline"
                onClick={() => createBenchmarkCorpusMutation.mutate()}
                disabled={!canMutate || createBenchmarkCorpusMutation.isPending}
                size="sm"
              >
                <Database className="h-3.5 w-3.5" />
                {createBenchmarkCorpusMutation.isPending
                  ? "Building Corpus..."
                  : "Build Curated Benchmark Corpus"}
              </Button>
            </div>

            <div className="border-t border-border pt-4 space-y-3">
              <div className="text-xs font-semibold">Upload Custom JSONL Dataset</div>
              <div className="grid gap-2 sm:grid-cols-2">
                <Input
                  aria-label="Dataset name"
                  value={uploadName}
                  onChange={(e) => setUploadName(e.target.value)}
                  placeholder="Dataset name"
                />
                <Input
                  aria-label="Dataset version"
                  value={uploadVersion}
                  onChange={(e) => setUploadVersion(e.target.value)}
                  placeholder="Version (e.g. v1.0)"
                />
              </div>
              <input
                type="file"
                accept=".jsonl,.json,.txt"
                onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)}
                className="block w-full text-xs text-muted-foreground file:mr-3 file:rounded-md file:border file:border-border file:bg-secondary file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-foreground hover:file:bg-accent"
              />
              <label className="flex items-start gap-2 text-xs text-muted-foreground cursor-pointer">
                <input
                  type="checkbox"
                  checked={orgApproved}
                  onChange={(e) => setOrgApproved(e.target.checked)}
                  className="mt-0.5 rounded border-border"
                />
                <span>
                  I confirm explicit approval to train on non-synthetic organisational records (never auto-enabled for
                  confidential uploads).
                </span>
              </label>
              <Button
                variant="outline"
                size="sm"
                onClick={() => uploadDatasetMutation.mutate()}
                disabled={!canMutate || !uploadFile || uploadDatasetMutation.isPending}
              >
                <Upload className="h-3.5 w-3.5" />
                {uploadDatasetMutation.isPending ? "Uploading & Validating..." : "Upload & Validate JSONL"}
              </Button>
            </div>

            <div className="border-t border-border pt-4 space-y-2">
              <div className="text-xs font-semibold">Quick JSONL Record Validator</div>
              <Textarea
                rows={3}
                value={inlineJsonl}
                onChange={(e) => setInlineJsonl(e.target.value)}
                placeholder='Paste JSONL lines with {"messages":[...]} to check duplicates, schema & leakage...'
                className="font-mono text-[11px]"
              />
              <Button
                variant="ghost"
                size="sm"
                onClick={() => validateInlineMutation.mutate()}
                disabled={!canMutate || !inlineJsonl.trim() || validateInlineMutation.isPending}
              >
                Validate JSONL Snippet
              </Button>
              {inlineValidation && (
                <div className="rounded-md border border-border bg-background/60 p-2.5 text-xs">
                  Status: <strong>{String(inlineValidation.validation_status)}</strong> · Valid:{" "}
                  {String(inlineValidation.valid_records)} · Invalid: {String(inlineValidation.invalid_records)} ·
                  Duplicates: {String(inlineValidation.duplicate_records)}
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        <Card className="lg:col-span-7">
          <CardHeader className="flex flex-row items-center justify-between gap-3">
            <div>
              <CardTitle>Dataset Breakdown & Split Integrity</CardTitle>
              <CardDescription>
                {activeDataset
                  ? `${activeDataset.name} (${activeDataset.version}) — grouped split prevents near-duplicate leakage`
                  : "Select or generate a dataset to inspect split statistics"}
              </CardDescription>
            </div>
            {datasets.length > 0 && (
              <Select
                aria-label="Select active dataset"
                value={activeDataset?.dataset_id ?? ""}
                onChange={(e) => setSelectedDatasetId(e.target.value)}
                className="w-56"
              >
                {datasets.map((d) => (
                  <option key={d.dataset_id} value={d.dataset_id}>
                    {d.name} ({d.version})
                  </option>
                ))}
              </Select>
            )}
          </CardHeader>
          <CardContent className="space-y-4">
            {datasetsQuery.isLoading && <LoadingPanel label="Loading training datasets..." />}
            {!datasetsQuery.isLoading && !activeDataset && (
              <EmptyState
                title="No training datasets yet"
                description="Generate the 9-category synthetic starter dataset to inspect Qwen3 chat formatting, leakage checks, and split metrics."
              />
            )}
            {activeDataset && (
              <>
                <div className="grid grid-cols-3 sm:grid-cols-6 gap-2 text-center text-xs">
                  <div className="rounded-md border border-border p-2 bg-secondary/30">
                    <div className="text-muted-foreground">Total</div>
                    <div className="text-sm font-bold mt-0.5">{activeDataset.total_records}</div>
                  </div>
                  <div className="rounded-md border border-border p-2 bg-[#22C55E]/10">
                    <div className="text-muted-foreground">Train</div>
                    <div className="text-sm font-bold text-[#22C55E] mt-0.5">{activeDataset.train_count}</div>
                  </div>
                  <div className="rounded-md border border-border p-2 bg-[#AB6CE8]/10">
                    <div className="text-muted-foreground">Validation</div>
                    <div className="text-sm font-bold text-[#7E3AF2] dark:text-[#B299EB] mt-0.5">{activeDataset.val_count}</div>
                  </div>
                  <div className="rounded-md border border-border p-2 bg-[#67B8A1]/12">
                    <div className="text-muted-foreground">Test Holdout</div>
                    <div className="text-sm font-bold text-[#0F766E] dark:text-[#67B8A1] mt-0.5">{activeDataset.test_count}</div>
                  </div>
                  <div className="rounded-md border border-border p-2 bg-[#F59E0B]/10">
                    <div className="text-muted-foreground">Duplicates</div>
                    <div className="text-sm font-bold text-[#F59E0B] mt-0.5">
                      {activeDataset.duplicate_records}
                    </div>
                  </div>
                  <div className="rounded-md border border-border p-2 bg-[#EF4444]/10">
                    <div className="text-muted-foreground">Invalid</div>
                    <div className="text-sm font-bold text-[#EF4444] mt-0.5">{activeDataset.invalid_records}</div>
                  </div>
                </div>

                {Boolean(activeDataset.split_manifest?.leakage_audit) && (() => {
                  const audit = activeDataset.split_manifest.leakage_audit as Record<string, unknown>;
                  const isClean = Boolean(audit.leakage_clean);
                  return (
                    <div
                      className={`rounded-md border p-2.5 text-xs flex flex-wrap items-center justify-between gap-2 ${
                        isClean
                          ? "border-[#22C55E]/30 bg-[#22C55E]/10"
                          : "border-[#EF4444]/30 bg-[#EF4444]/10"
                      }`}
                    >
                      <div className="flex items-center gap-2">
                        <Badge variant={isClean ? "verified" : "contradicted"}>
                          {isClean ? "Leakage Audit: CLEAN" : "Leakage Violation Detected"}
                        </Badge>
                        <span className="text-muted-foreground">
                          Guarded {String(audit.guarded_test_docs ?? 0)} held-out test docs ·{" "}
                          {String(audit.guarded_test_families ?? 0)} test families
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-muted-foreground">
                        violations blocked: {String(audit.leakage_violations_blocked ?? 0)}
                      </span>
                    </div>
                  );
                })()}

                <div className="h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={categoryChartData} margin={{ top: 8, right: 12, left: 0, bottom: 20 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                      <XAxis dataKey="category" tick={{ fontSize: 9, fill: "#94A3B8" }} interval={0} angle={-18} textAnchor="end" />
                      <YAxis allowDecimals={false} tick={{ fontSize: 10, fill: "#94A3B8" }} />
                      <RechartsTooltip
                        contentStyle={{
                          backgroundColor: "#191927",
                          borderColor: "rgba(171, 108, 232, 0.35)",
                          color: "#FBF7F6",
                          fontSize: "12px",
                        }}
                      />
                      <Bar dataKey="examples" fill="#AB6CE8" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>

                {activeDataset.preview_samples.length > 0 && (
                  <div className="space-y-2">
                    <div className="text-xs font-semibold">Sample Chat Records Preview</div>
                    <div className="max-h-48 overflow-y-auto rounded-md border border-border">
                      <table className="w-full text-left text-[11px]">
                        <thead className="bg-secondary/60 text-muted-foreground sticky top-0">
                          <tr>
                            <th className="p-2">Category</th>
                            <th className="p-2">User Prompt</th>
                            <th className="p-2">Assistant Target</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {activeDataset.preview_samples.slice(0, 6).map((sample, idx) => (
                            <tr key={idx}>
                              <td className="p-2 font-mono text-[#0F766E] dark:text-[#67B8A1] whitespace-nowrap">
                                {String(sample.category ?? "N/A")}
                              </td>
                              <td className="p-2 max-w-xs truncate">{String(sample.user_preview ?? "")}</td>
                              <td className="p-2 font-mono max-w-xs truncate">
                                {String(sample.assistant_preview ?? "")}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </>
            )}
          </CardContent>
        </Card>
      </div>

      {/* A.6 & A.7 Training Configuration + Cloud Export */}
      <div className="grid gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-6">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-[#AB6CE8]" />
              QLoRA / LoRA Training Configuration
            </CardTitle>
            <CardDescription>
              Run a fast Dry-Run Validation first to confirm dataset splits and VRAM sizing before executing training.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Base Model</label>
                <Input value={baseModelInput} onChange={(e) => setBaseModelInput(e.target.value)} />
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Output Model Name</label>
                <Input value={outputModelName} onChange={(e) => setOutputModelName(e.target.value)} />
              </div>
              <div>
                <label className="text-[11px] font-medium text-muted-foreground">Adapter Method</label>
                <Select
                  value={trainingMethod}
                  onChange={(e) => setTrainingMethod(e.target.value as "QLoRA" | "LoRA")}
                >
                  <option value="QLoRA">QLoRA (4-bit memory safe)</option>
                  <option value="LoRA">LoRA (16-bit full precision)</option>
                </Select>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-3 text-xs">
              <div>
                <label className="font-medium text-muted-foreground" title={HYPERPARAM_HELP.learning_rate}>
                  Learning Rate
                </label>
                <Input
                  type="number"
                  step="0.00005"
                  value={hyperparams.learning_rate}
                  onChange={(e) =>
                    setHyperparams((h) => ({ ...h, learning_rate: Number(e.target.value) || 0.0002 }))
                  }
                />
              </div>
              <div>
                <label className="font-medium text-muted-foreground" title={HYPERPARAM_HELP.num_epochs}>
                  Epochs
                </label>
                <Input
                  type="number"
                  min={1}
                  max={20}
                  value={hyperparams.num_epochs}
                  onChange={(e) => setHyperparams((h) => ({ ...h, num_epochs: Number(e.target.value) || 3 }))}
                />
              </div>
              <div>
                <label className="font-medium text-muted-foreground" title={HYPERPARAM_HELP.batch_size}>
                  Batch Size
                </label>
                <Input
                  type="number"
                  min={1}
                  max={64}
                  value={hyperparams.batch_size}
                  onChange={(e) => setHyperparams((h) => ({ ...h, batch_size: Number(e.target.value) || 2 }))}
                />
              </div>
              <div>
                <label className="font-medium text-muted-foreground" title={HYPERPARAM_HELP.lora_rank}>
                  LoRA Rank (r)
                </label>
                <Input
                  type="number"
                  min={4}
                  max={256}
                  value={hyperparams.lora_rank}
                  onChange={(e) => setHyperparams((h) => ({ ...h, lora_rank: Number(e.target.value) || 16 }))}
                />
              </div>
              <div>
                <label className="font-medium text-muted-foreground" title={HYPERPARAM_HELP.lora_alpha}>
                  LoRA Alpha
                </label>
                <Input
                  type="number"
                  min={4}
                  max={512}
                  value={hyperparams.lora_alpha}
                  onChange={(e) => setHyperparams((h) => ({ ...h, lora_alpha: Number(e.target.value) || 32 }))}
                />
              </div>
              <div>
                <label className="font-medium text-muted-foreground" title={HYPERPARAM_HELP.max_seq_length}>
                  Max Seq Length
                </label>
                <Input
                  type="number"
                  min={256}
                  max={32768}
                  value={hyperparams.max_seq_length}
                  onChange={(e) =>
                    setHyperparams((h) => ({ ...h, max_seq_length: Number(e.target.value) || 2048 }))
                  }
                />
              </div>
            </div>

            {envQuery.data && !envQuery.data.cuda_available && (
              <div className="rounded-md border border-[#EF4444]/35 bg-[#EF4444]/10 p-3 text-xs flex items-start gap-2.5">
                <ShieldAlert className="h-4 w-4 text-[#EF4444] shrink-0 mt-0.5" />
                <div>
                  <span className="font-semibold text-[#EF4444]">No local CUDA GPU detected:</span> Live Qwen3 8B
                  fine-tuning cannot run practically on CPU and will fail closed. Use{" "}
                  <strong>Dry-Run Validation</strong> or export the <strong>Cloud GPU QLoRA Script</strong>.
                </div>
              </div>
            )}

            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                onClick={() => startTrainingMutation.mutate(true)}
                disabled={!canMutate || !activeDataset || startTrainingMutation.isPending}
              >
                <FileCheck2 className="h-4 w-4" />
                Run Dry-Run Validation
              </Button>
              <Button
                onClick={() => startTrainingMutation.mutate(false)}
                disabled={!canMutate || !activeDataset || startTrainingMutation.isPending}
              >
                <Play className="h-4 w-4" />
                Start {trainingMethod} Training
              </Button>
              {activeJob && (
                <Button
                  variant="secondary"
                  onClick={() => cloudBundleMutation.mutate(activeJob.job_id)}
                  disabled={cloudBundleMutation.isPending}
                >
                  <Cloud className="h-4 w-4" />
                  Export Cloud GPU Script
                </Button>
              )}
            </div>
          </CardContent>
        </Card>

        {/* A.8 Real-Time Training Monitor */}
        <Card className="lg:col-span-6">
          <CardHeader className="flex flex-row items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-[#22C55E]" />
                Training Monitor & Live Telemetry
              </CardTitle>
              <CardDescription>
                Real step-by-step progress, loss metrics, and execution logs from isolated training workers.
              </CardDescription>
            </div>
            {activeJob && ["QUEUED", "VALIDATING", "RUNNING"].includes(activeJob.status) && canMutate && (
              <Button
                variant="destructive"
                size="sm"
                onClick={() => cancelJobMutation.mutate(activeJob.job_id)}
              >
                <Square className="h-3.5 w-3.5" /> Cancel
              </Button>
            )}
          </CardHeader>
          <CardContent className="space-y-4">
            {jobs.length === 0 ? (
              <EmptyState
                title="No training jobs started"
                description="Run a Dry-Run Validation or start a GPU training job to observe real telemetry and export cloud scripts."
              />
            ) : (
              activeJob && (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border bg-secondary/40 p-3 text-xs">
                    <div>
                      <span className="font-mono text-muted-foreground">Job {activeJob.job_id.slice(0, 8)}</span>
                      <div className="font-semibold mt-0.5">
                        {activeJob.output_model_name} ({activeJob.dry_run ? "Dry Run" : activeJob.training_method})
                      </div>
                    </div>
                    <StatusBadge value={activeJob.status} />
                  </div>

                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                    <div className="rounded border border-border p-2">
                      <div className="text-muted-foreground">Epoch / Step</div>
                      <div className="font-mono font-semibold mt-0.5">
                        {activeJob.current_epoch}/{activeJob.total_epochs} · {activeJob.current_step}/
                        {activeJob.total_steps}
                      </div>
                    </div>
                    <div className="rounded border border-border p-2">
                      <div className="text-muted-foreground">Train Loss</div>
                      <div className="font-mono font-semibold mt-0.5">
                        {activeJob.training_loss != null ? activeJob.training_loss.toFixed(4) : "—"}
                      </div>
                    </div>
                    <div className="rounded border border-border p-2">
                      <div className="text-muted-foreground">Val Loss</div>
                      <div className="font-mono font-semibold mt-0.5">
                        {activeJob.validation_loss != null ? activeJob.validation_loss.toFixed(4) : "—"}
                      </div>
                    </div>
                    <div className="rounded border border-border p-2">
                      <div className="text-muted-foreground">Elapsed</div>
                      <div className="font-mono font-semibold mt-0.5">{activeJob.elapsed_seconds.toFixed(1)}s</div>
                    </div>
                  </div>

                  {activeJob.error_message && (
                    <div className="rounded-md border border-destructive/40 bg-destructive/10 p-2.5 text-xs text-destructive">
                      {activeJob.error_message}
                    </div>
                  )}

                  {lossChartData.length > 0 && (
                    <div className="h-44 w-full">
                      <ResponsiveContainer width="100%" height="100%">
                        <LineChart data={lossChartData}>
                          <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                          <XAxis dataKey="step" tick={{ fontSize: 10, fill: "#94A3B8" }} />
                          <YAxis tick={{ fontSize: 10, fill: "#94A3B8" }} />
                          <RechartsTooltip
                            contentStyle={{ backgroundColor: "#191927", borderColor: "rgba(171, 108, 232, 0.35)", color: "#FBF7F6", fontSize: "12px" }}
                          />
                          <Legend />
                          <Line type="monotone" dataKey="trainLoss" name="Train Loss" stroke="#AB6CE8" dot={false} />
                          <Line type="monotone" dataKey="valLoss" name="Val Loss" stroke="#22C55E" dot={false} />
                        </LineChart>
                      </ResponsiveContainer>
                    </div>
                  )}

                  <div className="rounded-md border border-[#AB6CE8]/25 bg-[#0A0B14] p-2.5 max-h-40 overflow-y-auto font-mono text-[11px] space-y-1 text-[#FBF7F6]">
                    {activeJob.logs.map((entry, idx) => (
                      <div key={idx} className="text-slate-300">
                        <span className="text-slate-500">[{entry.level ?? "INFO"}]</span> {entry.message}
                      </div>
                    ))}
                  </div>

                  {jobs.length > 1 && (
                    <div className="flex flex-wrap gap-1.5 text-xs">
                      {jobs.slice(0, 6).map((j) => (
                        <button
                          key={j.job_id}
                          type="button"
                          onClick={() => setSelectedJobId(j.job_id)}
                          className={`rounded border px-2 py-1 text-[11px] ${
                            j.job_id === activeJob.job_id
                              ? "border-primary bg-primary/15 text-foreground"
                              : "border-border text-muted-foreground hover:text-foreground"
                          }`}
                        >
                          {j.output_model_name} · {j.status} ({formatDateTime(j.created_at)})
                        </button>
                      ))}
                    </div>
                  )}
                </>
              )
            )}
          </CardContent>
        </Card>
      </div>

      {/* Cloud QLoRA Script Export Modal / Drawer Card */}
      {cloudBundleText && (
        <Card className="border-[#AB6CE8]/35">
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle className="flex items-center gap-2 text-[#A78BFA]">
                <Cloud className="h-4 w-4" />
                Cloud GPU QLoRA Training Bundle ({cloudBundleText.filename})
              </CardTitle>
              <CardDescription>
                Dependencies: {cloudBundleText.requirements.join(", ")} — Ready for Google Colab / AWS / RunPod A100/L4.
              </CardDescription>
            </div>
            <Button size="sm" onClick={downloadCloudScript}>
              <Download className="h-3.5 w-3.5" /> Download .py Script
            </Button>
          </CardHeader>
          <CardContent>
            <pre className="max-h-60 overflow-auto rounded-md border border-[#AB6CE8]/25 bg-[#0A0B14] p-3 text-[11px] text-[#FBF7F6]">
              {cloudBundleText.script_content}
            </pre>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
