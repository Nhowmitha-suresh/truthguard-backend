import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { ShieldAlert, UserCheck } from "lucide-react";
import { apiClient, extractApiErrorMessage } from "@/lib/api";
import { reviewsWorkflowsApi } from "@/services/api";
import { useAuth } from "@/contexts/AuthContext";
import { formatDateTime } from "@/lib/utils";
import type { HumanReviewCaseItem, PaginatedResponse, UserSummary } from "@/types/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Select,
  Textarea,
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

const decisionSchema = z.object({
  decision: z.enum(["APPROVE", "REJECT", "UNRESOLVED"]),
  explanation: z
    .string()
    .trim()
    .min(5, "A meaningful explanation (at least 5 characters) is mandatory"),
});

type DecisionForm = z.infer<typeof decisionSchema>;

export function HumanReviewPage() {
  const queryClient = useQueryClient();
  const { hasRole } = useAuth();
  const isAdmin = hasRole("ADMIN");
  const canDecide = hasRole("ADMIN", "REVIEWER");

  const [statusFilter, setStatusFilter] = useState<"PENDING" | "COMPLETED" | "">("PENDING");
  const [selected, setSelected] = useState<HumanReviewCaseItem | null>(null);
  const [assigneeId, setAssigneeId] = useState("");
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const reviewsQuery = useQuery({
    queryKey: ["human-reviews", statusFilter],
    enabled: canDecide,
    queryFn: async () => {
      const params: Record<string, string | number> = { limit: 30 };
      if (statusFilter) params.status = statusFilter;
      const res = await apiClient.get<PaginatedResponse<HumanReviewCaseItem>>("/api/v1/reviews", {
        params,
      });
      return res.data;
    },
  });

  const reviewersQuery = useQuery({
    queryKey: ["admin-reviewers"],
    enabled: isAdmin,
    queryFn: async () =>
      (await apiClient.get<PaginatedResponse<UserSummary>>("/api/v1/users?limit=100")).data,
  });

  const assignMutation = useMutation({
    mutationFn: () => reviewsWorkflowsApi.assignReview(active!.review_id, assigneeId),
    onSuccess: (updated) => {
      setSelected(updated);
      setErrMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["human-reviews"] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const active = selected || reviewsQuery.data?.items[0] || null;

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<DecisionForm>({
    resolver: zodResolver(decisionSchema),
    defaultValues: { decision: "APPROVE", explanation: "" },
  });

  const decideMutation = useMutation({
    mutationFn: async (values: DecisionForm) => {
      const res = await apiClient.post<HumanReviewCaseItem>(
        `/api/v1/reviews/${active!.review_id}/decision`,
        values
      );
      return res.data;
    },
    onSuccess: (updated) => {
      setSelected(updated);
      setErrMsg(null);
      reset();
      void queryClient.invalidateQueries({ queryKey: ["human-reviews"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Human Review &amp; Oversight Queue</h1>
          <p className="text-sm text-muted-foreground">
            Overlay reviewer decisions while keeping original deterministic AI outputs permanently auditable
          </p>
        </div>

        <Select
          value={statusFilter}
          onChange={(e) => {
            setSelected(null);
            setStatusFilter(e.target.value as "PENDING" | "COMPLETED" | "");
          }}
          className="w-44"
          aria-label="Filter reviews"
        >
          <option value="PENDING">Pending Review</option>
          <option value="COMPLETED">Completed</option>
          <option value="">All Cases</option>
        </Select>
      </div>

      {!canDecide ? (
        <Card>
          <CardContent className="p-6 flex items-center gap-3 text-xs text-amber-200">
            <ShieldAlert className="h-5 w-5 text-amber-400 shrink-0" />
            <span>
              You do not have permission to view or adjudicate internal Human Review cases. Only ADMIN and REVIEWER roles can access this queue.
            </span>
          </CardContent>
        </Card>
      ) : reviewsQuery.isLoading ? (
        <LoadingPanel />
      ) : reviewsQuery.error ? (
        <ErrorBanner error={reviewsQuery.error} />
      ) : !active ? (
        <EmptyState
          title="No human review cases matching filter"
          description="Cases appear automatically when verification triggers HUMAN_REVIEW_REQUIRED, injection warnings, or authority conflicts."
        />
      ) : (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="space-y-2">
            {reviewsQuery.data?.items.map((item) => (
              <button
                key={item.review_id}
                onClick={() => setSelected(item)}
                className={`w-full text-left rounded-lg border p-3 text-xs space-y-1.5 ${
                  active.review_id === item.review_id
                    ? "border-primary bg-primary/5"
                    : "bg-card hover:bg-muted/40"
                }`}
              >
                <div className="font-semibold line-clamp-2">{item.query}</div>
                <div className="flex items-center justify-between gap-2">
                  <StatusBadge value={item.ai_recommendation} />
                  <Badge variant="neutral" className="text-[10px]">
                    {item.workflow_status ?? item.status}
                  </Badge>
                </div>
                {item.assigned_reviewer_username && (
                  <div className="text-[10px] text-[#67B8A1]">
                    Assigned: {item.assigned_reviewer_username}
                  </div>
                )}
              </button>
            ))}
          </div>

          <Card className="lg:col-span-2">
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <CardTitle>{active.query}</CardTitle>
                  <CardDescription>
                    Case {active.review_id} • Created {formatDateTime(active.created_at)}
                  </CardDescription>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge value={active.ai_recommendation} />
                  <Badge variant="neutral">
                    {active.workflow_status ?? active.status}
                  </Badge>
                </div>
              </div>
              {active.assigned_reviewer_username && (
                <p className="text-xs text-[#67B8A1] pt-1">
                  Assigned reviewer: <strong>{active.assigned_reviewer_username}</strong>
                </p>
              )}
            </CardHeader>
            <CardContent className="space-y-5 text-sm">
              {isAdmin && active.status !== "COMPLETED" && (
                <div className="rounded-lg border border-border/70 bg-muted/20 p-3 flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-medium text-muted-foreground">Assign Reviewer:</span>
                  <Select
                    aria-label="Assign Reviewer"
                    value={assigneeId}
                    onChange={(e) => setAssigneeId(e.target.value)}
                    className="w-56 h-8 text-xs"
                  >
                    <option value="">Select ADMIN or REVIEWER...</option>
                    {(reviewersQuery.data?.items ?? [])
                      .filter((u) => u.is_active && (u.role === "ADMIN" || u.role === "REVIEWER"))
                      .map((u) => (
                        <option key={u.user_id} value={u.user_id}>
                          {u.username} ({u.role})
                        </option>
                      ))}
                  </Select>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={!assigneeId || assignMutation.isPending}
                    onClick={() => assignMutation.mutate()}
                  >
                    Assign
                  </Button>
                </div>
              )}

              {active.reason_codes.length > 0 && (
                <div className="rounded border border-amber-500/40 bg-amber-500/10 p-3 text-xs">
                  <strong>Escalation Triggers:</strong> {active.reason_codes.join(" • ")}
                </div>
              )}

              {active.document_references.length > 0 && (
                <div>
                  <h4 className="font-semibold text-xs uppercase tracking-wider text-muted-foreground mb-2">
                    Source Documents ({active.document_references.length})
                  </h4>
                  <div className="flex flex-wrap gap-2">
                    {active.document_references.map((doc, idx) => (
                      <Link
                        key={idx}
                        to={`/documents/${String(doc.document_id)}`}
                        className="rounded border border-[#AB6CE8]/35 bg-[#AB6CE8]/10 px-2.5 py-1 text-xs text-foreground hover:border-[#03FF5A]"
                      >
                        {String(doc.filename || doc.document_id)}
                      </Link>
                    ))}
                  </div>
                </div>
              )}

              {active.conflicting_claims.length > 0 && (
                <div>
                  <h4 className="font-semibold text-xs uppercase tracking-wider text-muted-foreground mb-2">
                    Conflicting Claims ({active.conflicting_claims.length})
                  </h4>
                  <div className="space-y-1.5 max-h-36 overflow-y-auto">
                    {active.conflicting_claims.map((cl, idx) => (
                      <div key={idx} className="rounded border p-2 text-xs">
                        {String(cl.claim_text || cl.claim_id || JSON.stringify(cl))}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div>
                <h4 className="font-semibold text-xs uppercase tracking-wider text-muted-foreground mb-2">
                  Referenced Evidence Passages ({active.evidence_passages.length})
                </h4>
                <div className="space-y-2 max-h-48 overflow-y-auto">
                  {active.evidence_passages.map((ev, i) => (
                    <div key={i} className="rounded border p-2.5 text-xs space-y-1">
                      <div className="flex justify-between text-muted-foreground">
                        <span>Role: {String(ev.role || "evidence")}</span>
                        {Boolean(ev.injection_flagged) && (
                          <span className="text-rose-600 font-semibold">Injection Quarantined</span>
                        )}
                      </div>
                      <p>{String(ev.evidence_text || ev.evidence_id)}</p>
                    </div>
                  ))}
                </div>
              </div>

              {active.status === "COMPLETED" ? (
                <div className="rounded-md border bg-muted/30 p-4 space-y-1.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold">
                      Reviewer Decision Overlay ({active.reviewed_by})
                    </span>
                    <StatusBadge value={active.reviewer_decision || "UNRESOLVED"} />
                  </div>
                  <p className="text-sm">{active.reviewer_explanation}</p>
                  <p className="text-muted-foreground">Reviewed {formatDateTime(active.reviewed_at)}</p>
                </div>
              ) : null}

              {active.decision_history && active.decision_history.length > 0 && (
                <div className="space-y-1.5">
                  <h4 className="font-semibold text-xs uppercase tracking-wider text-muted-foreground">
                    Decision &amp; Assignment History
                  </h4>
                  <div className="divide-y rounded-lg border text-xs">
                    {active.decision_history.map((h, i) => (
                      <div key={i} className="p-2.5 space-y-0.5">
                        <div className="flex items-center justify-between">
                          <span className="font-semibold">
                            {String(h.action || "UPDATE")} · {String(h.actor || "system")}
                          </span>
                          <span className="text-muted-foreground">
                            {h.timestamp ? formatDateTime(String(h.timestamp)) : ""}
                          </span>
                        </div>
                        {Boolean(h.assigned_to) && (
                          <div className="text-muted-foreground">
                            Assigned to: {String(h.assigned_to)}
                          </div>
                        )}
                        {Boolean(h.explanation) && (
                          <div className="text-muted-foreground">{String(h.explanation)}</div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {active.status === "COMPLETED" ? null : canDecide ? (
                <form
                  onSubmit={handleSubmit((vals) => decideMutation.mutate(vals))}
                  className="space-y-3 border-t pt-4"
                >
                  <h4 className="font-semibold text-xs uppercase tracking-wider text-muted-foreground">
                    Submit Reviewer Overlay Decision
                  </h4>
                  {errMsg && <ErrorBanner error={new Error(errMsg)} />}

                  <div className="space-y-1">
                    <label className="text-xs font-medium" htmlFor="review-decision">
                      Decision
                    </label>
                    <Select id="review-decision" {...register("decision")}>
                      <option value="APPROVE">APPROVE (Confirm AI / Policy Resolution)</option>
                      <option value="REJECT">REJECT (Hold / Disapprove Claim)</option>
                      <option value="UNRESOLVED">UNRESOLVED (Escalate Further)</option>
                    </Select>
                  </div>

                  <div className="space-y-1">
                    <label className="text-xs font-medium" htmlFor="review-explanation">
                      Mandatory Reviewer Explanation
                    </label>
                    <Textarea
                      id="review-explanation"
                      placeholder="Document rationale grounded in cited clauses and temporal authority..."
                      {...register("explanation")}
                    />
                    {errors.explanation && (
                      <p className="text-xs text-destructive">{errors.explanation.message}</p>
                    )}
                  </div>

                  <Button type="submit" disabled={isSubmitting || decideMutation.isPending}>
                    <UserCheck className="h-4 w-4" />
                    {decideMutation.isPending ? "Saving Overlay..." : "Submit Decision Overlay"}
                  </Button>
                </form>
              ) : (
                <p className="text-xs text-muted-foreground">
                  Only REVIEWER or ADMIN roles may submit formal overlay decisions.
                </p>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
