import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitCompare, Network, ShieldAlert, Sparkles, UserCheck } from "lucide-react";
import { extractApiErrorMessage } from "@/lib/api";
import {
  dashboardApi,
  documentsApi,
  evidenceClaimsApi,
  relationshipsApi,
  reviewsWorkflowsApi,
  verificationReasoningApi,
} from "@/services/api";
import { useAuth } from "@/contexts/AuthContext";
import { useNotifications } from "@/contexts/NotificationContext";
import { formatDateTime } from "@/lib/utils";
import type { CrossDocumentClaimComparison, HumanReviewCaseItem } from "@/types/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Drawer,
  Input,
  Select,
  Textarea,
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

interface UnifiedConflictRow {
  id: string;
  source: "RELATIONSHIP" | "VERIFICATION" | "REVIEW" | "COMPARISON";
  claimA: string;
  claimB: string;
  docLabels: string[];
  conflictType: string;
  effectiveDate: string;
  authorityNote: string;
  resolutionStatus: string;
  documentId?: string | null;
  rationale: string;
  reviewCase?: HumanReviewCaseItem;
  comparison?: CrossDocumentClaimComparison;
}

export function ConflictsPage() {
  const queryClient = useQueryClient();
  const { hasRole } = useAuth();
  const { notify } = useNotifications();
  const canCompare = hasRole("ADMIN", "ANALYST", "REVIEWER");
  const canReview = hasRole("ADMIN", "REVIEWER");

  const [typeFilter, setTypeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [search, setSearch] = useState("");
  const [selectedRow, setSelectedRow] = useState<UnifiedConflictRow | null>(null);

  const [selectedClaimIds, setSelectedClaimIds] = useState<string[]>([]);
  const [asOfDate, setAsOfDate] = useState("");
  const [reviewExplanation, setReviewExplanation] = useState("");
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const docsQuery = useQuery({
    queryKey: ["conflict-docs-map"],
    queryFn: ({ signal }) => documentsApi.list({ limit: 100 }, signal),
  });

  const claimsQuery = useQuery({
    queryKey: ["conflict-claims-map"],
    queryFn: ({ signal }) => evidenceClaimsApi.listClaims({ limit: 100 }, signal),
  });

  const relsQuery = useQuery({
    queryKey: ["conflict-rels"],
    queryFn: ({ signal }) => relationshipsApi.list({ limit: 100 }, signal),
  });

  const verQuery = useQuery({
    queryKey: ["conflict-verifications"],
    queryFn: ({ signal }) => verificationReasoningApi.listVerifications({ limit: 100 }, signal),
  });

  const reviewsQuery = useQuery({
    queryKey: ["human-reviews"],
    queryFn: ({ signal }) => reviewsWorkflowsApi.listReviews({ limit: 100 }, signal),
  });

  const canonicalSummaryQuery = useQuery({
    queryKey: ["dashboard-summary"],
    queryFn: ({ signal }) => dashboardApi.getSummary(signal),
    retry: false,
  });

  const compareMutation = useMutation({
    mutationFn: () => evidenceClaimsApi.compareClaims(selectedClaimIds, asOfDate || null),
    onSuccess: () => setErrMsg(null),
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const reviewMutation = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "APPROVE" | "REJECT" | "UNRESOLVED" }) =>
      reviewsWorkflowsApi.submitReviewDecision(id, { decision, explanation: reviewExplanation }),
    onSuccess: () => {
      setReviewExplanation("");
      setSelectedRow(null);
      notify({ title: "Review overlay decision saved", tone: "success" });
      void queryClient.invalidateQueries({ queryKey: ["human-reviews"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const docMap = useMemo(() => {
    const m = new Map<string, { filename: string; rank: number; type: string; eff: string | null }>();
    (docsQuery.data?.items ?? []).forEach((d) =>
      m.set(d.document_id, {
        filename: d.filename,
        rank: d.authority_rank,
        type: d.document_type,
        eff: d.effective_date,
      })
    );
    return m;
  }, [docsQuery.data]);

  const claimMap = useMemo(() => {
    const m = new Map<string, (NonNullable<typeof claimsQuery.data>["items"][number])>();
    (claimsQuery.data?.items ?? []).forEach((c) => m.set(c.claim_id, c));
    return m;
  }, [claimsQuery.data]);

  const rows = useMemo(() => {
    const list: UnifiedConflictRow[] = [];

    (relsQuery.data?.items ?? []).forEach((rel) => {
      const ca = rel.source_claim_id ? claimMap.get(rel.source_claim_id) : undefined;
      const cb = rel.target_claim_id ? claimMap.get(rel.target_claim_id) : undefined;
      const srcDocId =
        rel.resolved_source_document_id ||
        rel.source_document_id ||
        (rel.metadata?.source_document_id as string | undefined) ||
        ca?.document_id ||
        null;
      const tgtDocId =
        rel.resolved_target_document_id ||
        rel.target_document_id ||
        (rel.metadata?.target_document_id as string | undefined) ||
        cb?.document_id ||
        null;
      const docA = srcDocId ? docMap.get(srcDocId) : undefined;
      const docB = tgtDocId ? docMap.get(tgtDocId) : undefined;
      list.push({
        id: rel.relationship_id,
        source: "RELATIONSHIP",
        claimA: ca
          ? `${ca.subject}: ${ca.object_value}`
          : String(rel.metadata?.source_filename || docA?.filename || rel.source_claim_id || "—"),
        claimB: cb
          ? `${cb.subject}: ${cb.object_value}`
          : String(rel.metadata?.target_filename || docB?.filename || rel.target_claim_id || "—"),
        docLabels: [docA?.filename, docB?.filename].filter((x): x is string => Boolean(x)),
        conflictType: rel.relationship_type,
        effectiveDate:
          rel.effective_date ||
          (rel.metadata?.effective_date as string | undefined) ||
          docA?.eff ||
          docB?.eff ||
          rel.created_at?.slice(0, 10) ||
          "—",
        authorityNote:
          docA && docB ? `Rank ${docA.rank} vs ${docB.rank}` : rel.relationship_basis,
        resolutionStatus: rel.relationship_type,
        documentId: srcDocId || tgtDocId,
        rationale:
          rel.reasoning_explanation ||
          (rel.metadata?.reasoning_explanation as string | undefined) ||
          rel.relationship_basis ||
          rel.evidence_reference,
      });
    });

    const NON_CONTRADICTION_REASONS = new Set([
      "NO_EVIDENCE",
      "AUTHORITY_UNKNOWN",
      "DATE_UNRESOLVED",
      "UNCOVERED_MATERIAL_CLAIM",
    ]);

    (verQuery.data?.items ?? [])
      .filter((v) => {
        if (v.decision === "CONTRADICTED") return true;
        if (v.decision !== "HUMAN_REVIEW_REQUIRED") return false;
        const primary = v.primary_abstention_reason || "";
        const reasons = v.reason_codes ?? [];
        const hasConflictReason =
          primary === "CONFLICTING_CLAIMS" || reasons.includes("CONFLICTING_CLAIMS");
        if (hasConflictReason) return true;
        if (NON_CONTRADICTION_REASONS.has(primary)) return false;
        if (reasons.length > 0 && reasons.every((r) => NON_CONTRADICTION_REASONS.has(r))) {
          return false;
        }
        return false;
      })
      .forEach((v) => {
        const docs = Array.from(
          new Set(v.document_links.map((d) => docMap.get(d.document_id)?.filename).filter(Boolean))
        ) as string[];
        list.push({
          id: v.verification_id,
          source: "VERIFICATION",
          claimA: v.query,
          claimB: `${v.claim_links.length} linked claim(s)`,
          docLabels: docs,
          conflictType: v.primary_abstention_reason || v.decision,
          effectiveDate: v.as_of_date || v.created_at.slice(0, 10),
          authorityNote: v.gate_summary?.authority_resolved ? "Authority resolved" : "Unresolved / Escalated",
          resolutionStatus: v.decision,
          documentId: v.document_links[0]?.document_id ?? null,
          rationale: v.explanation,
        });
      });

    (reviewsQuery.data?.items ?? [])
      .filter((rv) => {
        if ((rv.conflicting_claims ?? []).length > 0) return true;
        return (rv.reason_codes ?? []).some(
          (code) => code === "CONFLICTING_CLAIMS" || code === "CONTRADICTED"
        );
      })
      .forEach((rv) => {
      list.push({
        id: rv.review_id,
        source: "REVIEW",
        claimA: rv.query,
        claimB: `${rv.conflicting_claims.length} conflicting claim(s)`,
        docLabels: rv.document_references.map((d) => String(d.filename || d.document_id || "")).filter(Boolean),
        conflictType: rv.reason_codes[0] || rv.ai_recommendation,
        effectiveDate: rv.created_at.slice(0, 10),
        authorityNote: `AI: ${rv.ai_recommendation}`,
        resolutionStatus: rv.reviewer_decision ? `${rv.status} (${rv.reviewer_decision})` : rv.status,
        rationale: rv.reviewer_explanation || rv.reason_codes.join(", ") || "Pending human review",
        reviewCase: rv,
      });
    });

    (compareMutation.data?.comparisons ?? [])
      .filter((c) => !["EXACT_AGREEMENT", "SEMANTIC_AGREEMENT"].includes(c.comparison_type))
      .forEach((cmp) => {
        const docA = docMap.get(cmp.document_a_id);
        const docB = docMap.get(cmp.document_b_id);
        const ca = claimMap.get(cmp.claim_a_id);
        const cb = claimMap.get(cmp.claim_b_id);
        list.unshift({
          id: cmp.comparison_id,
          source: "COMPARISON",
          claimA: ca ? `${ca.subject}: ${ca.object_value}` : cmp.claim_a_id.slice(0, 8),
          claimB: cb ? `${cb.subject}: ${cb.object_value}` : cmp.claim_b_id.slice(0, 8),
          docLabels: [docA?.filename || cmp.document_a_id.slice(0, 8), docB?.filename || cmp.document_b_id.slice(0, 8)],
          conflictType: cmp.comparison_type,
          effectiveDate: cmp.as_of_date || "All dates",
          authorityNote: docA && docB ? `Rank ${docA.rank} vs ${docB.rank}` : "Pairwise check",
          resolutionStatus: cmp.eligibility.eligible_for_contradiction ? "DETECTED" : "UNRESOLVED",
          documentId: cmp.document_a_id,
          rationale: cmp.rationale,
          comparison: cmp,
        });
      });

    return list.filter((row) => {
      if (typeFilter && row.conflictType !== typeFilter) return false;
      if (statusFilter && !row.resolutionStatus.includes(statusFilter)) return false;
      if (search.trim()) {
        const q = search.trim().toLowerCase();
        const hay = `${row.id} ${row.claimA} ${row.claimB} ${row.docLabels.join(" ")} ${row.rationale}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [relsQuery.data, verQuery.data, reviewsQuery.data, compareMutation.data, claimMap, docMap, typeFilter, statusFilter, search]);

  const isLoading = relsQuery.isLoading || verQuery.isLoading || reviewsQuery.isLoading;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight">Conflict Detection &amp; Contradiction Registry</h1>
          <p className="text-xs sm:text-sm text-muted-foreground">
            Unified view of persisted CONTRADICTS relationships, verification conflicts, human review escalations, and live pairwise claim comparisons
          </p>
        </div>
        <Link to="/graph">
          <Button size="sm" variant="outline">
            <Network className="h-3.5 w-3.5" /> Open Conflict Graph
          </Button>
        </Link>
      </div>

      {canonicalSummaryQuery.data?.canonical_counts && (
        <div className="grid gap-3 grid-cols-2 md:grid-cols-5">
          <div className="rounded-lg border bg-card/60 px-3 py-2">
            <div className="text-[11px] text-muted-foreground">Detected Conflicts</div>
            <div className="text-lg font-bold text-[#EF4444]">
              {canonicalSummaryQuery.data.canonical_counts.detected_conflicts}
            </div>
          </div>
          <div className="rounded-lg border bg-card/60 px-3 py-2">
            <div className="text-[11px] text-muted-foreground">Verified Contradictions</div>
            <div className="text-lg font-bold">
              {canonicalSummaryQuery.data.canonical_counts.verified_contradictions}
            </div>
          </div>
          <div className="rounded-lg border bg-card/60 px-3 py-2">
            <div className="text-[11px] text-muted-foreground">Temporal Conflicts</div>
            <div className="text-lg font-bold text-[#F59E0B]">
              {canonicalSummaryQuery.data.canonical_counts.temporal_conflicts +
                canonicalSummaryQuery.data.canonical_counts.stale_information_count}
            </div>
          </div>
          <div className="rounded-lg border bg-card/60 px-3 py-2">
            <div className="text-[11px] text-muted-foreground">Unresolved / Escalated</div>
            <div className="text-lg font-bold text-[#F59E0B]">
              {canonicalSummaryQuery.data.canonical_counts.unresolved_cases}
            </div>
          </div>
          <div className="rounded-lg border bg-card/60 px-3 py-2">
            <div className="text-[11px] text-muted-foreground">Resolved Reviews</div>
            <div className="text-lg font-bold text-[#22C55E]">
              {canonicalSummaryQuery.data.canonical_counts.resolved_conflicts}
            </div>
          </div>
        </div>
      )}

      {/* Live Deterministic Comparison Launcher */}
      {canCompare && (
        <Card>
          <CardHeader>
            <CardTitle>Run On-Demand Pairwise Claim Comparison</CardTitle>
            <CardDescription>
              Select 2 or more persisted claims to inspect DIRECT_CONTRADICTION, PARTIAL_CONTRADICTION, or CONTEXTUAL_DIFFERENCE directly from backend
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <Input
                type="date"
                value={asOfDate}
                onChange={(e) => setAsOfDate(e.target.value)}
                className="w-44"
                aria-label="As-of date for comparison"
              />
              <Button
                disabled={selectedClaimIds.length < 2 || compareMutation.isPending}
                onClick={() => compareMutation.mutate()}
              >
                <GitCompare className="h-4 w-4" />
                {compareMutation.isPending
                  ? "Comparing..."
                  : `Compare ${selectedClaimIds.length} Selected Claim(s)`}
              </Button>
              {selectedClaimIds.length > 0 && (
                <Button variant="ghost" size="sm" onClick={() => setSelectedClaimIds([])}>
                  Clear Selection
                </Button>
              )}
            </div>
            <div className="flex flex-wrap gap-1.5 max-h-32 overflow-y-auto">
              {(claimsQuery.data?.items ?? []).slice(0, 30).map((c) => {
                const active = selectedClaimIds.includes(c.claim_id);
                return (
                  <button
                    key={c.claim_id}
                    type="button"
                    onClick={() =>
                      setSelectedClaimIds((prev) =>
                        prev.includes(c.claim_id) ? prev.filter((x) => x !== c.claim_id) : [...prev, c.claim_id]
                      )
                    }
                    className={`rounded border px-2 py-1 text-[11px] transition-colors ${
                      active ? "border-[#AB6CE8] bg-[#AB6CE8]/15 text-[#7E3AF2] dark:text-[#B299EB] font-medium" : "hover:bg-muted/40"
                    }`}
                  >
                    {c.subject}: {c.object_value}
                  </button>
                );
              })}
            </div>
          </CardContent>
        </Card>
      )}

      {errMsg && <ErrorBanner error={new Error(errMsg)} />}

      <Card>
        <CardHeader className="space-y-3">
          <CardTitle>Detected Conflicts &amp; Escalations ({rows.length})</CardTitle>
          <div className="grid gap-2 sm:grid-cols-3">
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search claim, document, conflict ID..."
            />
            <Select value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)} aria-label="Filter conflict category">
              <option value="">All Conflict &amp; Relationship Types</option>
              <option value="CONTRADICTS">CONTRADICTS</option>
              <option value="TEMPORALLY_CONFLICTS">TEMPORALLY_CONFLICTS</option>
              <option value="STALE_INFORMATION">STALE_INFORMATION</option>
              <option value="PARTIALLY_SUPERSEDES">PARTIALLY_SUPERSEDES</option>
              <option value="SUPERSEDES">SUPERSEDES</option>
              <option value="DUPLICATE_OF">DUPLICATE_OF</option>
              <option value="CONDITIONAL_EXCEPTION">CONDITIONAL_EXCEPTION</option>
              <option value="AGREES_WITH">AGREES_WITH</option>
              <option value="DIRECT_CONTRADICTION">DIRECT_CONTRADICTION</option>
              <option value="PARTIAL_CONTRADICTION">PARTIAL_CONTRADICTION</option>
              <option value="CONTEXTUAL_DIFFERENCE">CONTEXTUAL_DIFFERENCE</option>
              <option value="MULTI_AUTHORITY_CONFLICT">MULTI_AUTHORITY_CONFLICT</option>
              <option value="CRITICAL_CONFLICT_UNRESOLVED">CRITICAL_CONFLICT_UNRESOLVED</option>
            </Select>
            <Select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} aria-label="Filter resolution status">
              <option value="">All Resolution States</option>
              <option value="CONTRADICTED">CONTRADICTED</option>
              <option value="HUMAN_REVIEW_REQUIRED">HUMAN_REVIEW_REQUIRED</option>
              <option value="PENDING">PENDING</option>
              <option value="COMPLETED">COMPLETED</option>
              <option value="DETECTED">DETECTED</option>
            </Select>
          </div>
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <LoadingPanel />
          ) : !rows.length ? (
            <EmptyState
              title="No conflicts detected"
              description="Compare claims across conflicting documents or inspect existing review cases."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                    <th className="py-2.5 pr-3">Conflict ID</th>
                    <th className="py-2.5 px-3">Claim A / Query</th>
                    <th className="py-2.5 px-3">Claim B / Scope</th>
                    <th className="py-2.5 px-3">Documents</th>
                    <th className="py-2.5 px-3">Type</th>
                    <th className="py-2.5 px-3">Effective</th>
                    <th className="py-2.5 px-3">Authority</th>
                    <th className="py-2.5 pl-3 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {rows.map((row) => (
                    <tr
                      key={`${row.source}-${row.id}`}
                      onClick={() => setSelectedRow(row)}
                      className="cursor-pointer hover:bg-muted/35 transition-colors"
                    >
                      <td className="py-2.5 pr-3 font-mono text-[11px]">
                        <div>{row.id.slice(0, 8)}</div>
                        <div className="text-[10px] text-muted-foreground">{row.source}</div>
                      </td>
                      <td className="py-2.5 px-3 max-w-[200px] truncate font-medium">{row.claimA}</td>
                      <td className="py-2.5 px-3 max-w-[200px] truncate text-muted-foreground">{row.claimB}</td>
                      <td className="py-2.5 px-3 max-w-[180px] truncate">{row.docLabels.join(", ") || "—"}</td>
                      <td className="py-2.5 px-3">
                        <StatusBadge value={row.conflictType} />
                      </td>
                      <td className="py-2.5 px-3 font-mono whitespace-nowrap">{row.effectiveDate}</td>
                      <td className="py-2.5 px-3 text-muted-foreground">{row.authorityNote}</td>
                      <td className="py-2.5 pl-3 text-right">
                        <Badge variant="neutral">{row.resolutionStatus}</Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <Drawer
        open={Boolean(selectedRow)}
        onClose={() => setSelectedRow(null)}
        title="Conflict Inspection & Resolution"
        subtitle={selectedRow ? `${selectedRow.source} · ${selectedRow.id}` : ""}
        widthClass="max-w-2xl"
      >
        {selectedRow && (
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge value={selectedRow.conflictType} />
              <Badge variant="neutral">{selectedRow.resolutionStatus}</Badge>
              {selectedRow.documentId && (
                <Link
                  to={`/graph?doc=${selectedRow.documentId}`}
                  className="ml-auto inline-flex items-center gap-1 text-[#7E3AF2] dark:text-[#B299EB] hover:underline"
                >
                  <Network className="h-3.5 w-3.5" /> View Graph Subgraph
                </Link>
              )}
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-lg border p-3 space-y-1">
                <div className="text-muted-foreground">Claim A / Statement</div>
                <div className="font-semibold">{selectedRow.claimA}</div>
              </div>
              <div className="rounded-lg border p-3 space-y-1">
                <div className="text-muted-foreground">Claim B / Counterpart</div>
                <div className="font-semibold">{selectedRow.claimB}</div>
              </div>
            </div>

            <div className="rounded-lg border p-3 space-y-1">
              <div className="font-semibold">Resolution Rationale &amp; Evidence</div>
              <p className="text-muted-foreground leading-relaxed">{selectedRow.rationale}</p>
            </div>

            {selectedRow.comparison && (
              <div className="rounded-lg border p-3 space-y-1.5">
                <div className="font-semibold">Deterministic Comparison Eligibility</div>
                <div className="grid grid-cols-2 gap-1 font-mono text-[11px]">
                  <span>Provenance Valid: {String(selectedRow.comparison.eligibility.provenance_valid)}</span>
                  <span>Injection Free: {String(selectedRow.comparison.eligibility.injection_free)}</span>
                  <span>Subjects Match: {String(selectedRow.comparison.eligibility.subjects_compatible)}</span>
                  <span>Predicates Match: {String(selectedRow.comparison.eligibility.predicates_compatible)}</span>
                  <span>Units Compatible: {String(selectedRow.comparison.eligibility.units_compatible)}</span>
                  <span>Validity Overlap: {String(selectedRow.comparison.eligibility.validity_overlapping)}</span>
                </div>
              </div>
            )}

            {selectedRow.source === "VERIFICATION" && (
              <div>
                <Link to={`/ai-lab/explainability/${selectedRow.id}`}>
                  <Button size="sm" variant="secondary">
                    <Sparkles className="h-3.5 w-3.5" /> Explain Decision Trace →
                  </Button>
                </Link>
              </div>
            )}

            {selectedRow.reviewCase && (
              <div className="rounded-lg border p-4 space-y-3">
                <div className="font-semibold flex items-center gap-1.5">
                  <ShieldAlert className="h-4 w-4 text-[#F59E0B]" /> Human Review Overlay (AI Recommendation Immutable)
                </div>
                {selectedRow.reviewCase.status === "COMPLETED" ? (
                  <p className="text-muted-foreground">
                    Reviewed by <strong>{selectedRow.reviewCase.reviewed_by}</strong> on{" "}
                    {formatDateTime(selectedRow.reviewCase.reviewed_at)}: {selectedRow.reviewCase.reviewer_explanation}
                  </p>
                ) : canReview ? (
                  <div className="space-y-2.5">
                    <Textarea
                      value={reviewExplanation}
                      onChange={(e) => setReviewExplanation(e.target.value)}
                      placeholder="Mandatory reviewer justification..."
                    />
                    <div className="flex flex-wrap gap-2">
                      <Button
                        size="sm"
                        disabled={!reviewExplanation.trim() || reviewMutation.isPending}
                        onClick={() =>
                          reviewMutation.mutate({ id: selectedRow.reviewCase!.review_id, decision: "APPROVE" })
                        }
                      >
                        <UserCheck className="h-3.5 w-3.5" /> Approve
                      </Button>
                      <Button
                        size="sm"
                        variant="destructive"
                        disabled={!reviewExplanation.trim() || reviewMutation.isPending}
                        onClick={() =>
                          reviewMutation.mutate({ id: selectedRow.reviewCase!.review_id, decision: "REJECT" })
                        }
                      >
                        Reject
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={!reviewExplanation.trim() || reviewMutation.isPending}
                        onClick={() =>
                          reviewMutation.mutate({ id: selectedRow.reviewCase!.review_id, decision: "UNRESOLVED" })
                        }
                      >
                        Keep Unresolved
                      </Button>
                    </div>
                  </div>
                ) : (
                  <p className="text-muted-foreground">Pending reviewer or administrator decision.</p>
                )}
              </div>
            )}
          </div>
        )}
      </Drawer>
    </div>
  );
}
