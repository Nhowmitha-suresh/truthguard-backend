import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeftRight,
  Download,
  FlaskConical,
  Play,
  ShieldAlert,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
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
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

const METRIC_LABELS: Record<string, string> = {
  claim_extraction_f1: "Claim Extraction F1",
  claim_classification_accuracy: "Claim Classification Accuracy",
  conflict_detection_f1: "Contradiction Detection F1",
  amendment_interpretation_accuracy: "Amendment Accuracy",
  temporal_validity_accuracy: "Temporal Validity Accuracy",
  abstention_precision: "Abstention Precision",
  abstention_recall: "Abstention Recall",
  evidence_citation_validity: "Evidence Citation Validity",
  fabricated_citation_rate: "Fabricated Citation Rate (Lower Better)",
  json_format_accuracy: "JSON Structured Output Accuracy",
};

function formatMetricVal(val: number | null | undefined): string {
  if (val == null || Number.isNaN(val)) return "N/A";
  return `${(val * 100).toFixed(1)}%`;
}

export function ModelEvaluationPage() {
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { notify } = useNotifications();
  const canRun = user?.role === "ADMIN" || user?.role === "ANALYST";

  const [baselineId, setBaselineId] = useState("");
  const [candidateId, setCandidateId] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [notes, setNotes] = useState("Held-out Qwen3 baseline vs candidate evaluation");
  const [selectedEvalId, setSelectedEvalId] = useState("");

  const modelsQuery = useQuery({
    queryKey: ["ai-lab-models"],
    queryFn: ({ signal }) => aiLabApi.listModels(signal),
  });
  const datasetsQuery = useQuery({
    queryKey: ["ai-lab-datasets"],
    queryFn: ({ signal }) => aiLabApi.listDatasets(signal),
  });
  const evalsQuery = useQuery({
    queryKey: ["ai-lab-evaluations"],
    queryFn: ({ signal }) => aiLabApi.listEvaluations(signal),
  });

  const models = modelsQuery.data?.items ?? [];
  const datasets = datasetsQuery.data?.items ?? [];
  const evaluations = evalsQuery.data?.items ?? [];

  const activeEval = useMemo(() => {
    if (selectedEvalId) {
      return evaluations.find((e) => e.evaluation_id === selectedEvalId) ?? evaluations[0];
    }
    return evaluations[0];
  }, [evaluations, selectedEvalId]);

  const runMutation = useMutation({
    mutationFn: () =>
      aiLabApi.runEvaluation({
        baseline_model_id: baselineId || modelsQuery.data?.baseline_model_id || undefined,
        candidate_model_id: candidateId || undefined,
        dataset_id: datasetId || datasets[0]?.dataset_id || undefined,
        notes,
      }),
    onSuccess: (created) => {
      queryClient.invalidateQueries({ queryKey: ["ai-lab-evaluations"] });
      queryClient.invalidateQueries({ queryKey: ["ai-lab-models"] });
      setSelectedEvalId(created.evaluation_id);
      notify({
        title: "Model evaluation completed",
        message: `Evaluated ${created.sample_count} held-out test records in ${created.execution_mode} mode.`,
        tone: "success",
      });
    },
    onError: (err) =>
      notify({ title: "Evaluation failed", message: extractApiErrorMessage(err), tone: "error" }),
  });

  const comparisonChartData = useMemo(() => {
    if (!activeEval) return [];
    return Object.keys(METRIC_LABELS)
      .filter(
        (key) =>
          activeEval.metrics_baseline?.[key] != null || activeEval.metrics_candidate?.[key] != null
      )
      .map((key) => ({
        metric: METRIC_LABELS[key],
        Baseline: Number(((activeEval.metrics_baseline?.[key] ?? 0) * 100).toFixed(1)),
        Candidate:
          activeEval.metrics_candidate?.[key] != null
            ? Number(((activeEval.metrics_candidate[key] ?? 0) * 100).toFixed(1))
            : null,
      }));
  }, [activeEval]);

  const exportEvaluationJson = () => {
    if (!activeEval) return;
    const blob = new Blob([JSON.stringify(activeEval, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `truthguard_eval_${activeEval.evaluation_id.slice(0, 8)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold tracking-tight">Model Evaluation & Comparison Lab</h2>
          <p className="text-sm text-muted-foreground mt-1">
            Compare Pre-trained Qwen3 8B against fine-tuned adapters on held-out test datasets before promoting any
            weights.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link to="/ai-lab/models">
            <Button variant="outline" size="sm">
              Model Registry
            </Button>
          </Link>
          {activeEval && (
            <Button variant="secondary" size="sm" onClick={exportEvaluationJson}>
              <Download className="h-3.5 w-3.5" /> Export JSON Report
            </Button>
          )}
        </div>
      </div>

      {/* Run Evaluation Form */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <FlaskConical className="h-4 w-4 text-[#67B8A1]" />
            Run Held-Out Benchmark Comparison
          </CardTitle>
          <CardDescription>
            Evaluates only unseen held-out test records. Results honestly reflect deterministic vs live inference mode.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5 items-end">
          <div>
            <label className="text-[11px] font-medium text-muted-foreground">Baseline Model</label>
            <Select
              value={baselineId || modelsQuery.data?.baseline_model_id || ""}
              onChange={(e) => setBaselineId(e.target.value)}
            >
              {models.map((m) => (
                <option key={m.model_id} value={m.model_id}>
                  {m.model_name} ({m.model_version})
                </option>
              ))}
            </Select>
          </div>
          <div>
            <label className="text-[11px] font-medium text-muted-foreground">Fine-Tuned Candidate</label>
            <Select value={candidateId} onChange={(e) => setCandidateId(e.target.value)}>
              <option value="">Baseline Only (No Candidate)</option>
              {models
                .filter((m) => !m.is_pretrained_baseline)
                .map((m) => (
                  <option key={m.model_id} value={m.model_id}>
                    {m.model_name} ({m.model_version})
                  </option>
                ))}
            </Select>
          </div>
          <div>
            <label className="text-[11px] font-medium text-muted-foreground">Held-Out Test Dataset</label>
            <Select value={datasetId || datasets[0]?.dataset_id || ""} onChange={(e) => setDatasetId(e.target.value)}>
              {datasets.length === 0 ? (
                <option value="">Auto Synthetic Held-Out Split</option>
              ) : (
                datasets.map((d) => (
                  <option key={d.dataset_id} value={d.dataset_id}>
                    {d.name} ({d.test_count} test)
                  </option>
                ))
              )}
            </Select>
          </div>
          <div>
            <label className="text-[11px] font-medium text-muted-foreground">Evaluation Notes</label>
            <Input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
          <Button onClick={() => runMutation.mutate()} disabled={!canRun || runMutation.isPending}>
            <Play className="h-4 w-4" />
            {runMutation.isPending ? "Evaluating..." : "Run Held-Out Evaluation"}
          </Button>
        </CardContent>
      </Card>

      {evalsQuery.isLoading && <LoadingPanel label="Loading evaluation runs..." />}
      {evalsQuery.error && <ErrorBanner error={evalsQuery.error} onRetry={() => evalsQuery.refetch()} />}

      {!evalsQuery.isLoading && evaluations.length === 0 && (
        <EmptyState
          title="No model evaluations recorded yet"
          description="TruthGuard never fabricates pre-trained vs fine-tuned comparisons. Run a held-out evaluation above to measure real precision, abstention safety, and JSON accuracy."
        />
      )}

      {activeEval && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-card p-3.5 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge value={activeEval.status} />
              <Badge variant="blue">Mode: {activeEval.execution_mode}</Badge>
              <Badge variant="violet">{activeEval.sample_count} test samples</Badge>
              <span className="text-muted-foreground">{formatDateTime(activeEval.created_at)}</span>
            </div>
            {evaluations.length > 1 && (
              <Select
                aria-label="Select evaluation run"
                value={activeEval.evaluation_id}
                onChange={(e) => setSelectedEvalId(e.target.value)}
                className="w-64"
              >
                {evaluations.map((ev) => (
                  <option key={ev.evaluation_id} value={ev.evaluation_id}>
                    {formatDateTime(ev.created_at)} · {ev.sample_count} samples ({ev.execution_mode})
                  </option>
                ))}
              </Select>
            )}
          </div>

          <div className="grid gap-6 lg:grid-cols-12">
            {/* Recharts Metric Comparison */}
            <Card className="lg:col-span-7">
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <ArrowLeftRight className="h-4 w-4 text-[#AB6CE8]" />
                  Baseline vs Candidate Metrics (%)
                </CardTitle>
              </CardHeader>
              <CardContent>
                {comparisonChartData.length > 0 ? (
                  <div className="h-72 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={comparisonChartData} margin={{ top: 8, right: 12, left: 0, bottom: 28 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                        <XAxis
                          dataKey="metric"
                          tick={{ fontSize: 10, fill: "#94A3B8" }}
                          interval={0}
                          angle={-15}
                          textAnchor="end"
                        />
                        <YAxis domain={[0, 100]} unit="%" tick={{ fontSize: 10, fill: "#94A3B8" }} />
                        <RechartsTooltip
                          contentStyle={{ backgroundColor: "#191927", borderColor: "rgba(171, 108, 232, 0.35)", color: "#FBF7F6", fontSize: "12px" }}
                        />
                        <Legend verticalAlign="top" height={28} />
                        <Bar dataKey="Baseline" fill="#AB6CE8" radius={[4, 4, 0, 0]} />
                        {activeEval.candidate_model_id && (
                          <Bar dataKey="Candidate" fill="#22C55E" radius={[4, 4, 0, 0]} />
                        )}
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                ) : (
                  <p className="text-xs text-muted-foreground">No comparable numeric metrics recorded.</p>
                )}
              </CardContent>
            </Card>

            {/* Full 10-Metric Scorecard Table */}
            <Card className="lg:col-span-5">
              <CardHeader>
                <CardTitle>Detailed Benchmark Scorecard</CardTitle>
                <CardDescription>
                  Latency: Baseline {activeEval.latency_ms_baseline ?? "—"} ms
                  {activeEval.latency_ms_candidate != null
                    ? ` · Candidate ${activeEval.latency_ms_candidate} ms`
                    : ""}
                </CardDescription>
              </CardHeader>
              <CardContent>
                <table className="w-full text-xs">
                  <thead className="text-muted-foreground border-b border-border">
                    <tr>
                      <th className="py-2 text-left">Metric</th>
                      <th className="py-2 text-right">Baseline</th>
                      <th className="py-2 text-right">Candidate</th>
                      <th className="py-2 text-right">Delta</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {Object.entries(METRIC_LABELS).map(([key, label]) => {
                      const bVal = activeEval.metrics_baseline?.[key];
                      const cVal = activeEval.metrics_candidate?.[key];
                      const delta = activeEval.metric_deltas?.[key];
                      return (
                        <tr key={key}>
                          <td className="py-2">{label}</td>
                          <td className="py-2 text-right font-mono">{formatMetricVal(bVal)}</td>
                          <td className="py-2 text-right font-mono">{formatMetricVal(cVal)}</td>
                          <td
                            className={`py-2 text-right font-mono ${
                              typeof delta === "number" && delta > 0
                                ? "text-[#22C55E]"
                                : typeof delta === "number" && delta < 0
                                  ? "text-[#EF4444]"
                                  : "text-muted-foreground"
                            }`}
                          >
                            {delta == null ? "—" : `${delta > 0 ? "+" : ""}${(delta * 100).toFixed(1)}%`}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          </div>

          {/* Per-Category Breakdown & Failed Examples Inspector */}
          <div className="grid gap-6 lg:grid-cols-12">
            <Card className="lg:col-span-6">
              <CardHeader>
                <CardTitle>Accuracy Breakdown by Task Category</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="overflow-x-auto rounded border border-border">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-secondary/60 text-muted-foreground">
                      <tr>
                        <th className="p-2.5">Category</th>
                        <th className="p-2.5 text-right">Samples</th>
                        <th className="p-2.5 text-right">Baseline</th>
                        <th className="p-2.5 text-right">Candidate</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {activeEval.per_category.map((row) => (
                        <tr key={row.category}>
                          <td className="p-2.5 font-mono text-[#0F766E] dark:text-[#67B8A1]">{row.category}</td>
                          <td className="p-2.5 text-right">{row.sample_count}</td>
                          <td className="p-2.5 text-right font-mono">
                            {formatMetricVal(row.baseline_accuracy)}
                          </td>
                          <td className="p-2.5 text-right font-mono">
                            {formatMetricVal(row.candidate_accuracy)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </CardContent>
            </Card>

            <Card className="lg:col-span-6">
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <ShieldAlert className="h-4 w-4 text-[#F59E0B]" />
                  Missed / Requires-Live-Inference Cases ({activeEval.failed_examples.length})
                </CardTitle>
                <CardDescription>
                  Honest audit of test cases that failed offline rule baselines or need live Qwen3 GPU weights.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-2.5 text-xs max-h-72 overflow-y-auto">
                {activeEval.failed_examples.length === 0 ? (
                  <p className="text-muted-foreground">Zero failures in this evaluation batch.</p>
                ) : (
                  activeEval.failed_examples.map((ex, i) => (
                    <div key={i} className="rounded-md border border-border bg-secondary/30 p-2.5 space-y-1">
                      <div className="flex items-center justify-between">
                        <Badge variant="partial">{ex.category || "CASE"}</Badge>
                        <span className="font-mono text-[10px] text-muted-foreground">
                          Sample #{ex.sample_index ?? i + 1}
                        </span>
                      </div>
                      <div className="text-foreground line-clamp-2">{ex.prompt_preview}</div>
                      <div className="text-[11px] text-muted-foreground">{ex.reason}</div>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
