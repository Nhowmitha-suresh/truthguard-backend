import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, Clock, ExternalLink, FileSearch, GitCompare, ShieldCheck } from "lucide-react";
import { documentsApi, evidenceClaimsApi, temporalApi } from "@/services/api";
import { useDebounce } from "@/hooks/useDebounce";
import type { ExtractedClaimItem } from "@/types/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  Drawer,
  Input,
  Select,
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

function formatSeconds(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) {
    return "Unavailable";
  }
  return `${(ms / 1000).toFixed(2)} seconds`;
}

function getExecutionStatusBadge(status?: string | null): {
  label: string;
  variant: "verified" | "contradicted" | "partial" | "neutral";
} {
  if (status === "SUCCESS") return { label: "Completed", variant: "verified" };
  if (status === "TIMEOUT") return { label: "Timed Out", variant: "partial" };
  if (status === "FAILED") return { label: "Failed", variant: "contradicted" };
  return { label: "Unavailable", variant: "neutral" };
}

function HighlightedSnippet({ fullText, needle }: { fullText: string; needle: string }) {
  const cleanNeedle = needle.trim();
  if (!cleanNeedle) return <span>{fullText}</span>;
  const idx = fullText.toLowerCase().indexOf(cleanNeedle.toLowerCase());
  if (idx < 0) return <span>{fullText}</span>;
  const before = fullText.slice(0, idx);
  const hit = fullText.slice(idx, idx + cleanNeedle.length);
  const after = fullText.slice(idx + cleanNeedle.length);
  return (
    <span>
      {before}
      <mark className="rounded bg-[#AB6CE8]/25 px-1 py-0.5 text-foreground font-medium">
        {hit}
      </mark>
      {after}
    </span>
  );
}

export function EvidenceClaimsPage() {
  const [tab, setTab] = useState<"claims" | "evidence">("claims");
  const [searchInput, setSearchInput] = useState("");
  const debouncedSearch = useDebounce(searchInput, 200);
  const [entityFilter, setEntityFilter] = useState("");
  const [claimType, setClaimType] = useState("");
  const [predicateFilter, setPredicateFilter] = useState("");
  const [subjectFilter, setSubjectFilter] = useState("");
  const [docFilter, setDocFilter] = useState("");
  const [dateFilter, setDateFilter] = useState("");
  const [evCategory, setEvCategory] = useState("");
  const [selectedClaim, setSelectedClaim] = useState<ExtractedClaimItem | null>(null);
  const [showPerformance, setShowPerformance] = useState(false);
  const [validityDate, setValidityDate] = useState(new Date().toISOString().slice(0, 10));

  const docsQuery = useQuery({
    queryKey: ["claims-docs-lookup"],
    queryFn: ({ signal }) => documentsApi.list({ limit: 100 }, signal),
  });

  const docNameMap = useMemo(() => {
    const map = new Map<string, string>();
    (docsQuery.data?.items ?? []).forEach((d) => map.set(d.document_id, d.filename));
    return map;
  }, [docsQuery.data]);

  const claimsQuery = useQuery({
    queryKey: ["claims", { entityFilter, claimType, docFilter }],
    queryFn: ({ signal }) =>
      evidenceClaimsApi.listClaims(
        {
          limit: 100,
          entity: entityFilter.trim() || undefined,
          claim_type: claimType || undefined,
          document_id: docFilter || undefined,
        },
        signal
      ),
  });

  const evidenceQuery = useQuery({
    queryKey: ["evidence", { evCategory, docFilter }],
    queryFn: ({ signal }) =>
      evidenceClaimsApi.listEvidence(
        {
          limit: 100,
          category: evCategory || undefined,
          document_id: docFilter || undefined,
        },
        signal
      ),
  });

  const selectedEvidenceQuery = useQuery({
    queryKey: ["claim-drawer-evidence", selectedClaim?.evidence_id],
    queryFn: ({ signal }) => evidenceClaimsApi.getEvidence(selectedClaim!.evidence_id, signal),
    enabled: Boolean(selectedClaim?.evidence_id),
  });

  const claimValidityQuery = useQuery({
    queryKey: ["claim-validity", selectedClaim?.claim_id, validityDate],
    queryFn: ({ signal }) =>
      temporalApi.evaluateClaimValidity(selectedClaim!.claim_id, validityDate, signal),
    enabled: Boolean(selectedClaim?.claim_id && validityDate),
  });

  const uniquePredicates = useMemo(() => {
    const set = new Set<string>();
    (claimsQuery.data?.items ?? []).forEach((c) => set.add(c.predicate));
    return Array.from(set).sort();
  }, [claimsQuery.data]);

  const filteredClaims = useMemo(() => {
    const items = claimsQuery.data?.items ?? [];
    return items.filter((c) => {
      if (predicateFilter && c.predicate !== predicateFilter) return false;
      if (subjectFilter.trim() && !c.subject.toLowerCase().includes(subjectFilter.trim().toLowerCase())) {
        return false;
      }
      if (dateFilter) {
        const eff = String(c.metadata?.effective_from || c.metadata?.valid_from || c.normalized_date || "");
        if (!eff.startsWith(dateFilter)) return false;
      }
      if (debouncedSearch.trim()) {
        const q = debouncedSearch.trim().toLowerCase();
        const hit =
          c.claim_text.toLowerCase().includes(q) ||
          c.subject.toLowerCase().includes(q) ||
          c.object_value.toLowerCase().includes(q);
        if (!hit) return false;
      }
      return true;
    });
  }, [claimsQuery.data, predicateFilter, subjectFilter, dateFilter, debouncedSearch]);

  const relatedClaims = useMemo(() => {
    if (!selectedClaim) return [];
    const items = claimsQuery.data?.items ?? [];
    const selEntities = new Set(selectedClaim.entities.map((e) => e.normalized_name));
    return items
      .filter((c) => c.claim_id !== selectedClaim.claim_id)
      .filter(
        (c) =>
          c.document_id === selectedClaim.document_id ||
          c.entities.some((e) => selEntities.has(e.normalized_name))
      )
      .slice(0, 6);
  }, [selectedClaim, claimsQuery.data]);

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl sm:text-2xl font-bold tracking-tight">Claim Extraction &amp; Evidence Grounding</h1>
        <p className="text-xs sm:text-sm text-muted-foreground">
          Inspect normalized claims alongside verbatim source passages, actor scopes, temporal metadata, and provenance confidence
        </p>
      </div>

      <Card>
        <CardContent className="p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-3">
            <div className="flex gap-2">
              <Button
                size="sm"
                variant={tab === "claims" ? "default" : "ghost"}
                onClick={() => setTab("claims")}
              >
                Claims ({filteredClaims.length})
              </Button>
              <Button
                size="sm"
                variant={tab === "evidence" ? "default" : "ghost"}
                onClick={() => setTab("evidence")}
              >
                Evidence Passages ({evidenceQuery.data?.total ?? 0})
              </Button>
            </div>
            <Link to="/compare">
              <Button size="sm" variant="outline">
                <GitCompare className="h-3.5 w-3.5" /> Cross-Document Compare
              </Button>
            </Link>
          </div>

          {tab === "claims" ? (
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-6">
              <Input
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Search claim text / value..."
              />
              <Input
                value={subjectFilter}
                onChange={(e) => setSubjectFilter(e.target.value)}
                placeholder="Filter by subject..."
              />
              <Select
                value={predicateFilter}
                onChange={(e) => setPredicateFilter(e.target.value)}
                aria-label="Filter claims by predicate"
              >
                <option value="">All Predicates</option>
                {uniquePredicates.map((p) => (
                  <option key={p} value={p}>{p}</option>
                ))}
              </Select>
              <Select
                value={claimType}
                onChange={(e) => setClaimType(e.target.value)}
                aria-label="Filter claims by type"
              >
                <option value="">All Claim Types</option>
                <option value="ENTITLEMENT">ENTITLEMENT</option>
                <option value="OBLIGATION">OBLIGATION</option>
                <option value="PERMISSION">PERMISSION</option>
                <option value="RESTRICTION">RESTRICTION</option>
                <option value="FINANCIAL">FINANCIAL</option>
                <option value="DEADLINE">DEADLINE</option>
                <option value="AMENDMENT">AMENDMENT</option>
                <option value="POLICY_FACT">POLICY_FACT</option>
              </Select>
              <Select
                value={docFilter}
                onChange={(e) => setDocFilter(e.target.value)}
                aria-label="Filter claims by document"
              >
                <option value="">All Documents</option>
                {(docsQuery.data?.items ?? []).map((d) => (
                  <option key={d.document_id} value={d.document_id}>{d.filename}</option>
                ))}
              </Select>
              <div className="flex gap-2">
                <Input
                  value={entityFilter}
                  onChange={(e) => setEntityFilter(e.target.value)}
                  placeholder="Entity..."
                />
                <Input
                  type="date"
                  value={dateFilter}
                  onChange={(e) => setDateFilter(e.target.value)}
                  title="Filter by effective/normalized date"
                  aria-label="Filter by date"
                />
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap gap-2">
              <Select
                value={docFilter}
                onChange={(e) => setDocFilter(e.target.value)}
                className="w-60"
                aria-label="Filter evidence by document"
              >
                <option value="">All Documents</option>
                {(docsQuery.data?.items ?? []).map((d) => (
                  <option key={d.document_id} value={d.document_id}>{d.filename}</option>
                ))}
              </Select>
              <Select
                value={evCategory}
                onChange={(e) => setEvCategory(e.target.value)}
                className="w-56"
                aria-label="Filter evidence by category"
              >
                <option value="">All Categories</option>
                <option value="POLICY_STATEMENT">POLICY_STATEMENT</option>
                <option value="CONTRACTUAL_OBLIGATION">CONTRACTUAL_OBLIGATION</option>
                <option value="EMPLOYEE_INFORMATION">EMPLOYEE_INFORMATION</option>
                <option value="COMPLIANCE_REQUIREMENT">COMPLIANCE_REQUIREMENT</option>
                <option value="FINANCIAL_STATEMENT">FINANCIAL_STATEMENT</option>
                <option value="EXCEPTION_EXCLUSION">EXCEPTION_EXCLUSION</option>
                <option value="AMENDMENT">AMENDMENT</option>
                <option value="EFFECTIVE_DATE">EFFECTIVE_DATE</option>
              </Select>
            </div>
          )}
        </CardContent>
      </Card>

      {tab === "claims" ? (
        claimsQuery.isLoading ? (
          <LoadingPanel />
        ) : claimsQuery.error ? (
          <ErrorBanner error={claimsQuery.error} onRetry={() => void claimsQuery.refetch()} />
        ) : !filteredClaims.length ? (
          <EmptyState
            title="No claims match filters"
            description="Upload documents and run claim extraction, or clear active filters."
          />
        ) : (
          <div className="space-y-4">
            {/* Collapsible Performance & Latency Monitor */}
            <Card className="border-border/70">
              <CardContent className="p-3">
                <button
                  type="button"
                  onClick={() => setShowPerformance((v) => !v)}
                  className="flex w-full items-center justify-between text-xs font-medium text-foreground hover:text-[#B299EB] transition-colors"
                >
                  <span className="flex items-center gap-2">
                    <Clock className="h-3.5 w-3.5 text-[#67B8A1]" />
                    <span>Performance &amp; Latency</span>
                    <span className="text-[11px] text-muted-foreground font-normal">
                      ({filteredClaims.length} claim{filteredClaims.length === 1 ? "" : "s"})
                    </span>
                  </span>
                  {showPerformance ? (
                    <ChevronUp className="h-4 w-4 text-muted-foreground" />
                  ) : (
                    <ChevronDown className="h-4 w-4 text-muted-foreground" />
                  )}
                </button>

                {showPerformance && (() => {
                  const summary = claimsQuery.data?.performance_summary;
                  const llmTimes = filteredClaims
                    .map((c) => c.execution_metrics?.llm_latency_ms)
                    .filter((v): v is number => typeof v === "number");
                  const avgMs =
                    llmTimes.length > 0
                      ? llmTimes.reduce((acc, v) => acc + v, 0) / llmTimes.length
                      : summary?.avg_llm_latency_ms ?? null;
                  const minMs = llmTimes.length > 0 ? Math.min(...llmTimes) : summary?.min_llm_latency_ms ?? null;
                  const maxMs = llmTimes.length > 0 ? Math.max(...llmTimes) : summary?.max_llm_latency_ms ?? null;

                  return (
                    <div className="mt-3 space-y-3 border-t border-border/60 pt-3 text-xs">
                      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                        <div className="rounded-lg border bg-muted/20 p-2">
                          <div className="text-[10px] uppercase tracking-wider text-muted-foreground">
                            Claims Processed
                          </div>
                          <div className="font-semibold mt-0.5">{filteredClaims.length}</div>
                        </div>
                        <div className="rounded-lg border bg-muted/20 p-2">
                          <div className="text-[10px] uppercase tracking-wider text-muted-foreground">
                            Avg LLM Latency
                          </div>
                          <div className="font-semibold font-mono mt-0.5">
                            {formatSeconds(avgMs)}
                          </div>
                        </div>
                        <div className="rounded-lg border bg-muted/20 p-2">
                          <div className="text-[10px] uppercase tracking-wider text-muted-foreground">
                            Fastest Execution
                          </div>
                          <div className="font-semibold font-mono mt-0.5">
                            {formatSeconds(minMs)}
                          </div>
                        </div>
                        <div className="rounded-lg border bg-muted/20 p-2">
                          <div className="text-[10px] uppercase tracking-wider text-muted-foreground">
                            Slowest Execution
                          </div>
                          <div className="font-semibold font-mono mt-0.5">
                            {formatSeconds(maxMs)}
                          </div>
                        </div>
                      </div>

                      <div className="max-h-60 overflow-y-auto space-y-1.5">
                        {filteredClaims.map((claim, idx) => {
                          const em = claim.execution_metrics;
                          const badge = getExecutionStatusBadge(em?.status);
                          return (
                            <div
                              key={claim.claim_id}
                              onClick={() => setSelectedClaim(claim)}
                              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border bg-card/50 px-3 py-2 cursor-pointer hover:bg-muted/30 transition-colors"
                            >
                              <div className="min-w-[180px]">
                                <span className="font-semibold text-foreground">
                                  Claim {String(idx + 1).padStart(2, "0")}
                                </span>{" "}
                                <span className="font-mono text-[11px] text-muted-foreground">
                                  ({claim.claim_id.slice(0, 8)}) · {claim.subject}
                                </span>
                              </div>
                              <div className="flex flex-wrap items-center gap-3 text-[11px]">
                                <span className="text-muted-foreground">
                                  Model:{" "}
                                  <span className="text-foreground font-medium">
                                    {em?.model_name || "Unavailable"}
                                  </span>
                                </span>
                                <span className="text-muted-foreground">
                                  LLM Latency:{" "}
                                  <span className="font-mono text-foreground">
                                    {formatSeconds(em?.llm_latency_ms)}
                                  </span>
                                </span>
                                <span className="text-muted-foreground">
                                  Total Processing:{" "}
                                  <span className="font-mono text-foreground">
                                    {formatSeconds(em?.claim_processing_time_ms)}
                                  </span>
                                </span>
                                {(em?.retry_count ?? 0) > 0 && (
                                  <span className="text-amber-300 font-mono">
                                    Retries: {em!.retry_count}
                                  </span>
                                )}
                                <Badge variant={badge.variant}>{badge.label}</Badge>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })()}
              </CardContent>
            </Card>

            <Card>
              <CardContent className="p-0">
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                      <th className="py-3 px-4">Claim</th>
                      <th className="py-3 px-3">Predicate / Object</th>
                      <th className="py-3 px-3">Actors / Entities</th>
                      <th className="py-3 px-3">Effective / Expiry</th>
                      <th className="py-3 px-3">Source Document</th>
                      <th className="py-3 px-3">Confidence</th>
                      <th className="py-3 px-4 text-right">Method</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/70">
                    {filteredClaims.map((claim) => {
                      const effDate = String(
                        claim.metadata?.valid_from ||
                          claim.metadata?.effective_from ||
                          claim.normalized_date ||
                          "—"
                      );
                      const expDate = String(
                        claim.metadata?.valid_to ||
                          claim.metadata?.effective_to ||
                          claim.metadata?.expiry_date ||
                          "—"
                      );
                      return (
                        <tr
                          key={claim.claim_id}
                          onClick={() => setSelectedClaim(claim)}
                          className="cursor-pointer hover:bg-muted/35 transition-colors"
                        >
                          <td className="py-3 px-4 max-w-[260px]">
                            <div className="font-semibold text-foreground truncate">{claim.subject}</div>
                            <div className="text-[11px] text-muted-foreground truncate mt-0.5">
                              “{claim.claim_text}”
                            </div>
                            <div className="font-mono text-[10px] text-muted-foreground mt-0.5">
                              {claim.claim_id.slice(0, 8)} · {claim.claim_type}
                            </div>
                          </td>
                          <td className="py-3 px-3 max-w-[220px]">
                            <Badge variant="blue">{claim.predicate}</Badge>
                            <div className="mt-1 font-medium text-foreground truncate">
                              {claim.object_value}
                            </div>
                            {claim.normalized_value && (
                              <div className="text-[10px] text-[#0F766E] dark:text-[#67B8A1] font-mono">
                                Norm: {claim.normalized_value} {claim.normalized_unit || ""}
                              </div>
                            )}
                          </td>
                          <td className="py-3 px-3 max-w-[180px]">
                            <div className="flex flex-wrap gap-1">
                              {claim.entities.length === 0 ? (
                                <span className="text-muted-foreground">—</span>
                              ) : (
                                claim.entities.slice(0, 3).map((e) => (
                                  <span key={e.entity_id} className="rounded bg-secondary px-1.5 py-0.5 text-[10px]">
                                    {e.original_name}
                                  </span>
                                ))
                              )}
                            </div>
                          </td>
                          <td className="py-3 px-3 whitespace-nowrap font-mono text-[11px]">
                            <div>From: {effDate}</div>
                            <div className="text-muted-foreground">To: {expDate}</div>
                          </td>
                          <td className="py-3 px-3 max-w-[180px]">
                            <Link
                              to={`/documents/${claim.document_id}`}
                              onClick={(e) => e.stopPropagation()}
                              className="text-[#7E3AF2] dark:text-[#B299EB] hover:underline truncate block"
                            >
                              {docNameMap.get(claim.document_id) || `${claim.document_id.slice(0, 8)}...`}
                            </Link>
                          </td>
                          <td className="py-3 px-3 tabular-nums">
                            <div className="flex items-center gap-1.5">
                              <div className="w-12 h-1.5 rounded-full bg-muted overflow-hidden">
                                <div
                                  className="h-full bg-[#03FF5A]"
                                  style={{ width: `${Math.round(claim.confidence * 100)}%` }}
                                />
                              </div>
                              <span>{Math.round(claim.confidence * 100)}%</span>
                            </div>
                          </td>
                          <td className="py-3 px-4 text-right">
                            <Badge variant="neutral">{claim.extraction_method}</Badge>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
          </div>
        )
      ) : evidenceQuery.isLoading ? (
        <LoadingPanel />
      ) : evidenceQuery.error ? (
        <ErrorBanner error={evidenceQuery.error} />
      ) : !evidenceQuery.data?.items.length ? (
        <EmptyState title="No evidence passages" description="Extract evidence from uploaded documents first." />
      ) : (
        <div className="space-y-3">
          {evidenceQuery.data.items.map((ev) => (
            <Card key={ev.evidence_id}>
              <CardContent className="p-4 space-y-2 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Badge variant="cyan">{ev.evidence_category}</Badge>
                  <span className="text-muted-foreground font-mono">
                    {docNameMap.get(ev.document_id) || ev.document_id.slice(0, 8)} · Page {ev.page_number} · {ev.start_offset}–{ev.end_offset}
                  </span>
                </div>
                <p className="leading-relaxed">{ev.evidence_text}</p>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Claim Detail Drawer */}
      <Drawer
        open={Boolean(selectedClaim)}
        onClose={() => setSelectedClaim(null)}
        title={selectedClaim ? `${selectedClaim.subject} · ${selectedClaim.predicate}` : ""}
        subtitle={selectedClaim ? `Claim ${selectedClaim.claim_id}` : ""}
        widthClass="max-w-2xl"
      >
        {selectedClaim && (
          <div className="space-y-5 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="cyan">{selectedClaim.claim_type}</Badge>
              <Badge variant="blue">{selectedClaim.extraction_method}</Badge>
              <Badge variant="verified">Confidence {Math.round(selectedClaim.confidence * 100)}%</Badge>
              <Link
                to={`/documents/${selectedClaim.document_id}`}
                className="ml-auto inline-flex items-center gap-1 text-[#7E3AF2] dark:text-[#B299EB] hover:underline"
              >
                Open Source Document <ExternalLink className="h-3 w-3" />
              </Link>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-lg border p-3 space-y-1">
                <div className="text-muted-foreground">Extracted Claim</div>
                <div className="font-semibold text-sm">{selectedClaim.object_value}</div>
                <div className="text-[11px] font-mono text-[#0F766E] dark:text-[#67B8A1]">
                  Normalized: {selectedClaim.normalized_value ?? "—"} {selectedClaim.normalized_unit ?? ""} {selectedClaim.normalized_date ?? ""}
                </div>
              </div>
              <div className="rounded-lg border p-3 space-y-1">
                <div className="text-muted-foreground">Metadata &amp; Clause Context</div>
                <pre className="font-mono text-[11px] whitespace-pre-wrap text-muted-foreground">
                  {JSON.stringify(selectedClaim.metadata, null, 2)}
                </pre>
              </div>
            </div>

            {/* Per-Claim Execution Timing */}
            <div className="rounded-lg border p-3 space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-semibold flex items-center gap-1.5 text-foreground">
                  <Clock className="h-3.5 w-3.5 text-[#67B8A1]" /> Execution &amp; Latency
                </span>
                <Badge variant={getExecutionStatusBadge(selectedClaim.execution_metrics?.status).variant}>
                  {getExecutionStatusBadge(selectedClaim.execution_metrics?.status).label}
                </Badge>
              </div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 text-[11px]">
                <div>
                  <span className="text-muted-foreground block">Model</span>
                  <span className="font-medium">
                    {selectedClaim.execution_metrics?.model_name || "Unavailable"}
                  </span>
                </div>
                <div>
                  <span className="text-muted-foreground block">LLM Latency</span>
                  <span className="font-mono">
                    {formatSeconds(selectedClaim.execution_metrics?.llm_latency_ms)}
                  </span>
                </div>
                <div>
                  <span className="text-muted-foreground block">Total Processing Time</span>
                  <span className="font-mono">
                    {formatSeconds(selectedClaim.execution_metrics?.claim_processing_time_ms)}
                  </span>
                </div>
              </div>
            </div>

            {/* Source Evidence Highlight */}
            <div className="rounded-lg border border-[#AB6CE8]/35 bg-secondary/40 p-4 space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-semibold flex items-center gap-1.5 text-[#7E3AF2] dark:text-[#B299EB]">
                  <FileSearch className="h-4 w-4" /> Verbatim Evidence Provenance
                </span>
                {selectedEvidenceQuery.data && (
                  <span className="font-mono text-[11px] text-muted-foreground">
                    Page {selectedEvidenceQuery.data.page_number} · Offsets {selectedEvidenceQuery.data.start_offset}–{selectedEvidenceQuery.data.end_offset}
                  </span>
                )}
              </div>
              {selectedEvidenceQuery.isLoading ? (
                <p className="text-muted-foreground">Loading source evidence passage...</p>
              ) : selectedEvidenceQuery.data ? (
                <p className="text-sm leading-relaxed">
                  <HighlightedSnippet
                    fullText={selectedEvidenceQuery.data.evidence_text}
                    needle={selectedClaim.claim_text}
                  />
                </p>
              ) : (
                <p className="text-muted-foreground italic">“{selectedClaim.claim_text}”</p>
              )}
            </div>

            {/* Temporal Validity Evaluation */}
            <div className="rounded-lg border p-3.5 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold flex items-center gap-1.5">
                  <ShieldCheck className="h-4 w-4 text-[#03FF5A]" /> Temporal Validity Check
                </span>
                <Input
                  type="date"
                  value={validityDate}
                  onChange={(e) => setValidityDate(e.target.value)}
                  className="w-40 h-7 text-xs"
                  aria-label="Evaluate claim validity date"
                />
              </div>
              {claimValidityQuery.data && (
                <div className="space-y-1.5">
                  <div className="flex flex-wrap gap-2">
                    <StatusBadge value={claimValidityQuery.data.is_active ? "VERIFIED" : "TEMPORALLY_INVALID"} />
                    {claimValidityQuery.data.is_superseded && (
                      <Badge variant="violet">SUPERSEDED</Badge>
                    )}
                    {claimValidityQuery.data.abstention_reasons.map((r) => (
                      <Badge key={r} variant="partial">{r}</Badge>
                    ))}
                  </div>
                  <p className="text-muted-foreground">{claimValidityQuery.data.rationale}</p>
                </div>
              )}
            </div>

            {/* Related Claims */}
            <div className="space-y-2">
              <div className="font-semibold">Related Claims ({relatedClaims.length})</div>
              {relatedClaims.length === 0 ? (
                <p className="text-muted-foreground">No related claims found in loaded set.</p>
              ) : (
                <div className="space-y-1.5">
                  {relatedClaims.map((rc) => (
                    <button
                      key={rc.claim_id}
                      type="button"
                      onClick={() => setSelectedClaim(rc)}
                      className="w-full text-left rounded border p-2.5 hover:border-primary/40 transition-colors"
                    >
                      <div className="font-medium">
                        {rc.subject} · {rc.predicate} · {rc.object_value}
                      </div>
                      <div className="text-[11px] text-muted-foreground truncate">{rc.claim_text}</div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
}
