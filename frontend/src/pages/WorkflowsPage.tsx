import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RotateCcw, Square } from "lucide-react";
import { apiClient, extractApiErrorMessage } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { formatDateTime } from "@/lib/utils";
import type { PaginatedResponse, WorkflowRunResponse } from "@/types/api";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Select } from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

export function WorkflowsPage() {
  const queryClient = useQueryClient();
  const { hasRole } = useAuth();
  const canControl = hasRole("ADMIN", "ANALYST");
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const listQuery = useQuery({
    queryKey: ["workflows", statusFilter],
    queryFn: async () => {
      const params: Record<string, string | number> = { limit: 30 };
      if (statusFilter) params.status = statusFilter;
      const res = await apiClient.get<PaginatedResponse<WorkflowRunResponse>>("/api/v1/workflows", {
        params,
      });
      return res.data;
    },
    refetchInterval: 4000,
  });

  const activeId = selectedId || listQuery.data?.items[0]?.workflow_id || null;

  const detailQuery = useQuery({
    queryKey: ["workflow-detail", activeId],
    queryFn: async () => {
      const res = await apiClient.get<WorkflowRunResponse>(`/api/v1/workflows/${activeId}`);
      return res.data;
    },
    enabled: Boolean(activeId),
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st && ["QUEUED", "RUNNING", "RETRYING"].includes(st) ? 2000 : false;
    },
  });

  const cancelMutation = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.post(`/api/v1/workflows/${id}/cancel`, {});
    },
    onSuccess: () => {
      setErrMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["workflows"] });
      void queryClient.invalidateQueries({ queryKey: ["workflow-detail", activeId] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const retryMutation = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.post(`/api/v1/workflows/${id}/retry`, {});
    },
    onSuccess: () => {
      setErrMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["workflows"] });
      void queryClient.invalidateQueries({ queryKey: ["workflow-detail", activeId] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Workflow Execution Monitor</h1>
          <p className="text-sm text-muted-foreground">
            Durable multi-stage pipelines with automatic retries, startup recovery, and event logs
          </p>
        </div>
        <Select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="w-48"
          aria-label="Filter workflows by status"
        >
          <option value="">All Statuses</option>
          <option value="QUEUED">QUEUED</option>
          <option value="RUNNING">RUNNING</option>
          <option value="COMPLETED">COMPLETED</option>
          <option value="FAILED">FAILED</option>
          <option value="CANCELLED">CANCELLED</option>
          <option value="TIMED_OUT">TIMED_OUT</option>
        </Select>
      </div>

      {errMsg && <ErrorBanner error={new Error(errMsg)} />}

      {listQuery.isLoading ? (
        <LoadingPanel />
      ) : listQuery.error ? (
        <ErrorBanner error={listQuery.error} />
      ) : !listQuery.data?.items.length ? (
        <EmptyState
          title="No workflow executions found"
          description="Upload a document with auto-process enabled or trigger analysis from Document Details."
        />
      ) : (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="space-y-2">
            {listQuery.data.items.map((wf) => (
              <button
                key={wf.workflow_id}
                onClick={() => setSelectedId(wf.workflow_id)}
                className={`w-full text-left rounded-lg border p-3 text-xs space-y-2 transition-colors ${
                  activeId === wf.workflow_id
                    ? "border-primary bg-primary/5"
                    : "bg-card hover:bg-muted/40"
                }`}
              >
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <span className="font-semibold">{wf.workflow_type}</span>
                  <div className="flex items-center gap-1.5">
                    <StatusBadge value={wf.status} />
                    {wf.verification_decision && (
                      <StatusBadge value={wf.verification_decision} />
                    )}
                  </div>
                </div>
                <div className="w-full h-1.5 rounded-full bg-muted overflow-hidden">
                  <div
                    className="h-full bg-primary transition-all"
                    style={{ width: `${wf.progress_pct}%` }}
                  />
                </div>
                <div className="text-[11px] text-muted-foreground flex justify-between">
                  <span>{wf.current_stage || "Idle"}</span>
                  <span>{formatDateTime(wf.created_at)}</span>
                </div>
              </button>
            ))}
          </div>

          <Card className="lg:col-span-2">
            {detailQuery.data ? (
              <>
                <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
                  <div>
                    <CardTitle>{detailQuery.data.workflow_type}</CardTitle>
                    <CardDescription>
                      ID: {detailQuery.data.workflow_id} • Attempt #{detailQuery.data.attempt_count}
                    </CardDescription>
                  </div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <StatusBadge value={detailQuery.data.status} />
                    {detailQuery.data.verification_decision && (
                      <StatusBadge value={detailQuery.data.verification_decision} />
                    )}
                    {canControl &&
                      ["QUEUED", "RUNNING", "RETRYING"].includes(detailQuery.data.status) && (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => cancelMutation.mutate(detailQuery.data!.workflow_id)}
                        >
                          <Square className="h-3.5 w-3.5" /> Cancel
                        </Button>
                      )}
                    {canControl &&
                      ["FAILED", "CANCELLED", "TIMED_OUT"].includes(detailQuery.data.status) && (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => retryMutation.mutate(detailQuery.data!.workflow_id)}
                        >
                          <RotateCcw className="h-3.5 w-3.5" /> Retry
                        </Button>
                      )}
                  </div>
                </CardHeader>
                <CardContent className="space-y-5">
                  {detailQuery.data.status === "COMPLETED" &&
                    detailQuery.data.verification_decision &&
                    detailQuery.data.verification_decision !== "VERIFIED" && (
                      <div className="rounded-lg border border-[#F59E0B]/40 bg-[#F59E0B]/10 px-3.5 py-2.5 text-xs text-[#B45309] dark:text-[#FBBF24]">
                        Pipeline stages completed, but the underlying verification outcome is{" "}
                        <strong>{detailQuery.data.verification_decision}</strong> — not approved/verified.
                      </div>
                    )}
                  {detailQuery.data.error_message && (
                    <ErrorBanner error={new Error(detailQuery.data.error_message)} />
                  )}

                  <div className="space-y-2">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Pipeline Stages
                    </h4>
                    <div className="space-y-2">
                      {detailQuery.data.stages?.map((st) => (
                        <div
                          key={st.stage_id}
                          className="flex items-center justify-between rounded border p-2.5 text-xs"
                        >
                          <div>
                            <span className="font-mono font-semibold">
                              {st.stage_order}. {st.stage_name}
                            </span>
                            {st.error_message && (
                              <p className="text-rose-600 mt-0.5">{st.error_message}</p>
                            )}
                          </div>
                          <div className="flex items-center gap-3">
                            {st.duration_ms !== null && (
                              <span className="text-muted-foreground">{st.duration_ms} ms</span>
                            )}
                            <StatusBadge value={st.status} />
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="space-y-2">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Execution Log
                    </h4>
                    <div className="max-h-56 overflow-y-auto rounded border bg-muted/30 p-3 space-y-1.5 font-mono text-[11px]">
                      {detailQuery.data.events?.map((ev) => (
                        <div key={ev.event_id}>
                          <span className="text-muted-foreground">
                            [{formatDateTime(ev.created_at)}]
                          </span>{" "}
                          <span className="font-semibold">[{ev.level}]</span>{" "}
                          {ev.stage_name ? `[${ev.stage_name}] ` : ""}
                          {ev.message}
                        </div>
                      ))}
                    </div>
                  </div>
                </CardContent>
              </>
            ) : (
              <LoadingPanel />
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
