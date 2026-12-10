import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeftRight,
  CheckCircle2,
  Cpu,
  FlaskConical,
  Layers,
  RotateCcw,
  ShieldCheck,
  UploadCloud,
} from "lucide-react";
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
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

export function ModelsRegistryPage() {
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { notify } = useNotifications();
  const isAdmin = user?.role === "ADMIN";
  const canEvaluate = user?.role === "ADMIN" || user?.role === "ANALYST";

  const [pendingModelId, setPendingModelId] = useState<string | null>(null);

  const modelsQuery = useQuery({
    queryKey: ["ai-lab-models"],
    queryFn: ({ signal }) => aiLabApi.listModels(signal),
  });

  const deployMutation = useMutation({
    mutationFn: (modelId: string) => {
      setPendingModelId(modelId);
      return aiLabApi.deployModel(modelId);
    },
    onSuccess: (entry) => {
      setPendingModelId(null);
      queryClient.invalidateQueries({ queryKey: ["ai-lab-models"] });
      notify({
        title: "Active model updated",
        message: `${entry.model_name} (${entry.model_version}) is now ACTIVE.`,
        tone: "success",
      });
    },
    onError: (err) => {
      setPendingModelId(null);
      notify({
        title: "Deployment blocked by safety gate",
        message: extractApiErrorMessage(err),
        tone: "error",
      });
    },
  });

  const rollbackMutation = useMutation({
    mutationFn: (modelId: string) => {
      setPendingModelId(modelId);
      return aiLabApi.rollbackModel(modelId);
    },
    onSuccess: (entry) => {
      setPendingModelId(null);
      queryClient.invalidateQueries({ queryKey: ["ai-lab-models"] });
      notify({
        title: "Rolled back to baseline Qwen3",
        message: `${entry.model_name} (${entry.model_version}) restored as active inference model.`,
        tone: "info",
      });
    },
    onError: (err) => {
      setPendingModelId(null);
      notify({ title: "Rollback failed", message: extractApiErrorMessage(err), tone: "error" });
    },
  });

  const evaluateMutation = useMutation({
    mutationFn: (modelId: string) => {
      setPendingModelId(modelId);
      return aiLabApi.evaluateModel(modelId, { candidate_model_id: modelId });
    },
    onSuccess: (evalRes) => {
      setPendingModelId(null);
      queryClient.invalidateQueries({ queryKey: ["ai-lab-models"] });
      queryClient.invalidateQueries({ queryKey: ["ai-lab-evaluations"] });
      notify({
        title: "Evaluation completed",
        message: `Evaluated ${evalRes.sample_count} held-out test records.`,
        tone: "success",
      });
    },
    onError: (err) => {
      setPendingModelId(null);
      notify({ title: "Evaluation failed", message: extractApiErrorMessage(err), tone: "error" });
    },
  });

  const items = modelsQuery.data?.items ?? [];
  const baseline = items.find((m) => m.is_pretrained_baseline);
  const candidates = items.filter((m) => !m.is_pretrained_baseline);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold tracking-tight">Model Registry & Controlled Deployment</h2>
          <p className="text-sm text-muted-foreground mt-1">
            Compare pre-trained Qwen3 baseline against fine-tuned adapters, verify held-out evaluation scores, and manage
            safe rollbacks.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link to="/ai-lab/training">
            <Button variant="outline" size="sm">
              <Cpu className="h-3.5 w-3.5" /> AI Training Studio
            </Button>
          </Link>
          <Link to="/ai-lab/evaluation">
            <Button variant="outline" size="sm">
              <FlaskConical className="h-3.5 w-3.5" /> Evaluation Lab
            </Button>
          </Link>
        </div>
      </div>

      {modelsQuery.isLoading && <LoadingPanel label="Loading registered AI models..." />}
      {modelsQuery.error && <ErrorBanner error={modelsQuery.error} onRetry={() => modelsQuery.refetch()} />}

      {/* Original Pre-trained Baseline Protection Card */}
      {baseline && (
        <Card className="border-[#4F8CFF]/40 bg-gradient-to-br from-card to-[#4F8CFF]/5">
          <CardHeader className="flex flex-wrap flex-row items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <CardTitle>{baseline.model_name}</CardTitle>
                <Badge variant="cyan">PRE-TRAINED BASELINE (INTACT)</Badge>
                <StatusBadge value={baseline.deployment_status} />
              </div>
              <CardDescription className="mt-1">
                Base Tag: <span className="font-mono">{baseline.base_model}</span> · Version:{" "}
                <span className="font-mono">{baseline.model_version}</span> · {baseline.notes}
              </CardDescription>
            </div>
            {baseline.deployment_status !== "ACTIVE" && isAdmin && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => deployMutation.mutate(baseline.model_id)}
                disabled={pendingModelId === baseline.model_id}
              >
                <RotateCcw className="h-3.5 w-3.5" /> Activate Pre-trained Baseline
              </Button>
            )}
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-4 text-xs">
            <div className="rounded-md border border-border bg-background/50 p-3">
              <div className="text-muted-foreground">Model Origin</div>
              <div className="font-semibold mt-0.5">Original Pre-trained Qwen3</div>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3">
              <div className="text-muted-foreground">Ollama Inference Tag</div>
              <div className="font-mono font-semibold mt-0.5">{baseline.ollama_model_tag || baseline.base_model}</div>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3">
              <div className="text-muted-foreground">Safety Policy</div>
              <div className="font-semibold mt-0.5 flex items-center gap-1 text-[#22C55E]">
                <ShieldCheck className="h-3.5 w-3.5" /> Never overwritten by fine-tuning
              </div>
            </div>
            <div className="rounded-md border border-border bg-background/50 p-3">
              <div className="text-muted-foreground">Promoted By</div>
              <div className="font-semibold mt-0.5">{baseline.promoted_by || "System Default"}</div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Fine-Tuned Candidate Adapters Table */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-[#8B5CF6]" />
            Fine-Tuned Model Versions ({candidates.length})
          </CardTitle>
          <CardDescription>
            Candidate adapters require a completed held-out test evaluation and merged Safetensors/GGUF Ollama export
            before an ADMIN can deploy them.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {candidates.length === 0 ? (
            <EmptyState
              title="No fine-tuned models registered yet"
              description="The original pre-trained Qwen3 8B model is currently serving TruthGuard. Complete a GPU training job (or import merged Cloud GPU weights) to register a fine-tuned candidate."
              action={
                <Link to="/ai-lab/training">
                  <Button size="sm">Open AI Training Studio</Button>
                </Link>
              }
            />
          ) : (
            <div className="overflow-x-auto rounded-md border border-border">
              <table className="w-full text-left text-xs">
                <thead className="bg-secondary/60 text-muted-foreground">
                  <tr>
                    <th className="p-3">Model / Version</th>
                    <th className="p-3">Method & Dataset</th>
                    <th className="p-3">Status</th>
                    <th className="p-3">Evaluation Score</th>
                    <th className="p-3">Artifact / Ollama</th>
                    <th className="p-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {candidates.map((m) => {
                    const acc = m.evaluation_metrics?.claim_classification_accuracy;
                    return (
                      <tr key={m.model_id}>
                        <td className="p-3">
                          <div className="font-semibold">{m.model_name}</div>
                          <div className="font-mono text-[11px] text-muted-foreground">
                            {m.model_version} · base {m.base_model}
                          </div>
                        </td>
                        <td className="p-3">
                          <Badge variant="violet">{m.training_method}</Badge>
                          <div className="text-[11px] text-muted-foreground mt-1">
                            Dataset: {m.dataset_version || m.dataset_id?.slice(0, 8) || "N/A"}
                          </div>
                        </td>
                        <td className="p-3 space-y-1">
                          <StatusBadge value={m.status} />
                          <div>
                            <Badge variant={m.deployment_status === "ACTIVE" ? "verified" : "neutral"}>
                              {m.deployment_status}
                            </Badge>
                          </div>
                        </td>
                        <td className="p-3 font-mono">
                          {typeof acc === "number" ? `${(acc * 100).toFixed(1)}% acc` : "Pending eval"}
                        </td>
                        <td className="p-3">
                          <div className="font-mono text-[11px]">{m.ollama_model_tag || "Not exported"}</div>
                          <div className="text-[11px] text-muted-foreground truncate max-w-[180px]">
                            {m.training_date ? formatDateTime(m.training_date) : formatDateTime(m.created_at)}
                          </div>
                        </td>
                        <td className="p-3 text-right">
                          <div className="flex flex-wrap justify-end gap-1.5">
                            {canEvaluate && (
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => evaluateMutation.mutate(m.model_id)}
                                disabled={pendingModelId === m.model_id}
                              >
                                <ArrowLeftRight className="h-3.5 w-3.5" /> Evaluate
                              </Button>
                            )}
                            {isAdmin && m.deployment_status !== "ACTIVE" && (
                              <Button
                                size="sm"
                                onClick={() => deployMutation.mutate(m.model_id)}
                                disabled={pendingModelId === m.model_id}
                              >
                                <UploadCloud className="h-3.5 w-3.5" /> Deploy
                              </Button>
                            )}
                            {isAdmin && m.deployment_status === "ACTIVE" && (
                              <Button
                                variant="secondary"
                                size="sm"
                                onClick={() => rollbackMutation.mutate(m.model_id)}
                                disabled={pendingModelId === m.model_id}
                              >
                                <RotateCcw className="h-3.5 w-3.5" /> Rollback to Baseline
                              </Button>
                            )}
                            {m.deployment_status === "ACTIVE" && (
                              <Badge variant="verified">
                                <CheckCircle2 className="h-3 w-3" /> Live
                              </Badge>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
