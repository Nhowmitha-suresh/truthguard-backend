import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { UserCheck } from "lucide-react";
import { apiClient, extractApiErrorMessage } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { formatDateTime } from "@/lib/utils";
import type { HumanReviewCaseItem, PaginatedResponse } from "@/types/api";
import {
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
  const canDecide = hasRole("ADMIN", "REVIEWER");

  const [statusFilter, setStatusFilter] = useState<"PENDING" | "COMPLETED" | "">("PENDING");
  const [selected, setSelected] = useState<HumanReviewCaseItem | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const reviewsQuery = useQuery({
    queryKey: ["human-reviews", statusFilter],
    queryFn: async () => {
      const params: Record<string, string | number> = { limit: 30 };
      if (statusFilter) params.status = statusFilter;
      const res = await apiClient.get<PaginatedResponse<HumanReviewCaseItem>>("/api/v1/reviews", {
        params,
      });
      return res.data;
    },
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

      {reviewsQuery.isLoading ? (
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
                <div className="flex items-center justify-between">
                  <StatusBadge value={item.ai_recommendation} />
                  <StatusBadge value={item.status} />
                </div>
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
                  <StatusBadge value={active.status} />
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-5 text-sm">
              {active.reason_codes.length > 0 && (
                <div className="rounded border border-amber-500/40 bg-amber-500/10 p-3 text-xs">
                  <strong>Escalation Triggers:</strong> {active.reason_codes.join(" • ")}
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
              ) : canDecide ? (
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
