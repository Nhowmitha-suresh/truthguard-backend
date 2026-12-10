import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Brain, Download, Sparkles } from "lucide-react";
import { apiClient, extractApiErrorMessage } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { reportsApi } from "@/services/api";
import { formatDateTime } from "@/lib/utils";
import type { DocumentSummary, PaginatedResponse, ReasoningRecordResponse } from "@/types/api";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Input } from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, ExecutionModeBadge, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

export function ReasoningPage() {
  const queryClient = useQueryClient();
  const { hasRole } = useAuth();
  const canRun = hasRole("ADMIN", "ANALYST");

  const [queryText, setQueryText] = useState("");
  const [selectedDocs, setSelectedDocs] = useState<string[]>([]);
  const [selectedRecord, setSelectedRecord] = useState<ReasoningRecordResponse | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const docsQuery = useQuery({
    queryKey: ["reasoning-docs"],
    queryFn: async () => {
      const res = await apiClient.get<PaginatedResponse<DocumentSummary>>("/api/v1/documents?limit=50");
      return res.data;
    },
  });

  const historyQuery = useQuery({
    queryKey: ["reasoning-history"],
    queryFn: async () => {
      const res = await apiClient.get<PaginatedResponse<ReasoningRecordResponse>>(
        "/api/v1/reasoning?limit=25"
      );
      return res.data;
    },
  });

  const runMutation = useMutation({
    mutationFn: async () => {
      const res = await apiClient.post<ReasoningRecordResponse>("/api/v1/reasoning/run", {
        query: queryText.trim(),
        document_ids: selectedDocs,
      });
      return res.data;
    },
    onSuccess: (data) => {
      setSelectedRecord(data);
      setErrMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["reasoning-history"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const active = selectedRecord || historyQuery.data?.items[0] || null;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">AI Reasoning &amp; Explainability Studio</h1>
        <p className="text-sm text-muted-foreground">
          Grounded synthesis bounded strictly by deterministic citations, injection isolation, and abstention rules
        </p>
      </div>

      {canRun && (
        <Card>
          <CardHeader>
            <CardTitle>Run Safety-Constrained AI Reasoning</CardTitle>
            <CardDescription>
              Untrusted passages are fenced and the LLM cannot override deterministic abstention decisions
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <Input
              value={queryText}
              onChange={(e) => setQueryText(e.target.value)}
              placeholder="Ask an analytical question across selected documents..."
            />
            <div className="flex flex-wrap gap-2">
              {docsQuery.data?.items.map((doc) => {
                const on = selectedDocs.includes(doc.document_id);
                return (
                  <button
                    type="button"
                    key={doc.document_id}
                    onClick={() =>
                      setSelectedDocs((prev) =>
                        prev.includes(doc.document_id)
                          ? prev.filter((x) => x !== doc.document_id)
                          : [...prev, doc.document_id]
                      )
                    }
                    className={`rounded border px-2.5 py-1 text-xs font-medium ${
                      on ? "border-primary bg-primary/10 text-primary" : "hover:bg-muted"
                    }`}
                  >
                    {doc.filename}
                  </button>
                );
              })}
            </div>
            <Button
              disabled={queryText.trim().length < 3 || selectedDocs.length === 0 || runMutation.isPending}
              onClick={() => runMutation.mutate()}
            >
              <Brain className="h-4 w-4" />
              {runMutation.isPending ? "Reasoning..." : "Generate Grounded Reasoning"}
            </Button>
            {errMsg && <ErrorBanner error={new Error(errMsg)} />}
          </CardContent>
        </Card>
      )}

      {historyQuery.isLoading ? (
        <LoadingPanel />
      ) : historyQuery.error ? (
        <ErrorBanner error={historyQuery.error} />
      ) : !active ? (
        <EmptyState
          title="No AI reasoning records yet"
          description="Select one or more documents and run AI reasoning above."
        />
      ) : (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="space-y-2">
            <h2 className="text-sm font-semibold text-muted-foreground">Reasoning Runs</h2>
            {historyQuery.data?.items.map((item) => (
              <button
                key={item.reasoning_id}
                onClick={() => setSelectedRecord(item)}
                className={`w-full text-left rounded-lg border p-3 text-xs space-y-1 transition-colors ${
                  active.reasoning_id === item.reasoning_id
                    ? "border-primary bg-primary/5"
                    : "bg-card hover:bg-muted/40"
                }`}
              >
                <div className="font-semibold line-clamp-2">{item.query}</div>
                <div className="flex items-center justify-between pt-1">
                  <StatusBadge value={item.deterministic_decision} />
                  <span className="text-[11px] text-muted-foreground">
                    {formatDateTime(item.created_at)}
                  </span>
                </div>
              </button>
            ))}
          </div>

          <Card className="lg:col-span-2">
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
              <div className="space-y-1">
                <CardTitle>{active.query}</CardTitle>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <StatusBadge value={active.classification} />
                  <StatusBadge value={active.deterministic_decision} />
                  <ExecutionModeBadge label={active.execution_mode_label} />
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <Link to={`/ai-lab/explainability/${active.reasoning_id}`}>
                  <Button size="sm" variant="secondary">
                    <Sparkles className="h-3.5 w-3.5" /> Explain Decision →
                  </Button>
                </Link>
                {(["pdf", "csv", "json"] as const).map((fmt) => (
                  <Button
                    key={fmt}
                    size="sm"
                    variant="outline"
                    onClick={() => void reportsApi.downloadReport("reasoning", active.reasoning_id, fmt)}
                  >
                    <Download className="h-3.5 w-3.5" /> Export {fmt.toUpperCase()}
                  </Button>
                ))}
              </div>
            </CardHeader>
            <CardContent className="space-y-5 text-sm">
              {active.safety_override_applied && (
                <div className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200">
                  Safety override enforced: deterministic verification rules constrained the final classification.
                </div>
              )}

              <div>
                <h4 className="font-semibold text-xs uppercase tracking-wider text-muted-foreground mb-1">
                  Grounded Summary
                </h4>
                <p>{active.explanation.reasoning_summary}</p>
              </div>

              <div>
                <h4 className="font-semibold text-xs uppercase tracking-wider text-muted-foreground mb-1">
                  Recommended Interpretation
                </h4>
                <p className="text-muted-foreground">{active.explanation.recommended_interpretation}</p>
              </div>

              <div>
                <h4 className="font-semibold text-xs uppercase tracking-wider text-muted-foreground mb-2">
                  7-Dimension Evidence Quality Assessment
                </h4>
                <div className="grid gap-2 sm:grid-cols-2">
                  {Object.values(active.explanation.evidence_quality || {}).map((dim) => (
                    <div key={dim.dimension} className="rounded border p-2.5 text-xs space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold">{dim.dimension}</span>
                        <StatusBadge value={dim.level} />
                      </div>
                      <p className="text-muted-foreground">{dim.explanation}</p>
                    </div>
                  ))}
                </div>
              </div>

              <div className="rounded border bg-muted/30 p-3 text-xs space-y-1">
                <div className="font-semibold">
                  AI Support Signal: {active.explanation.confidence.confidence_band} (
                  {active.ai_confidence.toFixed(2)})
                </div>
                <p className="text-muted-foreground">
                  {active.explanation.confidence.calibration_note}
                </p>
              </div>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
