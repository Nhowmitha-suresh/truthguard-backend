import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { GitCompare } from "lucide-react";
import { extractApiErrorMessage } from "@/lib/api";
import { evidenceClaimsApi } from "@/services/api";
import { useAuth } from "@/contexts/AuthContext";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Input } from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

export function CompareClaimsPage() {
  const { hasRole } = useAuth();
  const canCompare = hasRole("ADMIN", "ANALYST", "REVIEWER");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [asOfDate, setAsOfDate] = useState("");
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const claimsQuery = useQuery({
    queryKey: ["compare-claims-list"],
    queryFn: ({ signal }) => evidenceClaimsApi.listClaims({ limit: 50 }, signal),
  });

  const compareMutation = useMutation({
    mutationFn: () => evidenceClaimsApi.compareClaims(selectedIds, asOfDate || null),
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
    onSuccess: () => setErrMsg(null),
  });

  const toggleId = (id: string) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl sm:text-2xl font-bold tracking-tight">Cross-Document Claim Comparison</h1>
        <p className="text-xs sm:text-sm text-muted-foreground">
          Deterministic pairwise comparison checking provenance, unit equivalence, temporal overlap, and authority conflict
        </p>
      </div>

      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <CardTitle>Select Claims to Compare ({selectedIds.length} selected)</CardTitle>
            <CardDescription>Choose at least 2 extracted claims across documents</CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <Input
              type="date"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              className="w-44"
              aria-label="As-of date"
            />
            {canCompare && (
              <Button
                disabled={selectedIds.length < 2 || compareMutation.isPending}
                onClick={() => compareMutation.mutate()}
              >
                <GitCompare className="h-4 w-4" />
                {compareMutation.isPending ? "Comparing..." : "Run Deterministic Comparison"}
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent>
          {errMsg && <ErrorBanner error={new Error(errMsg)} />}

          {claimsQuery.isLoading ? (
            <LoadingPanel />
          ) : !claimsQuery.data?.items.length ? (
            <EmptyState title="No claims available" description="Extract claims from uploaded documents first." />
          ) : (
            <div className="space-y-2 max-h-96 overflow-y-auto pr-1">
              {claimsQuery.data.items.map((claim) => {
                const checked = selectedIds.includes(claim.claim_id);
                return (
                  <label
                    key={claim.claim_id}
                    className={`flex items-start gap-3 rounded-md border p-3 cursor-pointer text-xs transition-colors ${
                      checked ? "border-primary bg-primary/10" : "hover:bg-muted/40"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleId(claim.claim_id)}
                      className="mt-1"
                    />
                    <div className="flex-1 space-y-1">
                      <div className="font-semibold">
                        {claim.subject} · {claim.predicate} · {claim.object_value}
                      </div>
                      <div className="text-muted-foreground">{claim.claim_text}</div>
                      <div className="text-[11px] font-mono text-muted-foreground">
                        Norm: {claim.normalized_value ?? "—"} {claim.normalized_unit ?? ""} · Doc{" "}
                        {claim.document_id.slice(0, 8)}
                      </div>
                    </div>
                  </label>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {compareMutation.data && (
        <Card>
          <CardHeader>
            <CardTitle>Comparison Results ({compareMutation.data.total_pairs} pairwise checks)</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {compareMutation.data.comparisons.map((cmp) => (
              <div key={cmp.comparison_id} className="rounded-lg border p-4 space-y-2 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-semibold">
                    {cmp.normalized_subject} · {cmp.normalized_predicate}
                  </div>
                  <div className="flex items-center gap-2">
                    {cmp.eligibility.validity_overlapping && (
                      <span className="rounded bg-[#F59E0B]/15 px-2 py-0.5 text-[10px] font-semibold text-[#F59E0B]">
                        Temporal Overlap
                      </span>
                    )}
                    <StatusBadge value={cmp.comparison_type} />
                  </div>
                </div>
                <p className="text-muted-foreground">{cmp.rationale}</p>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
