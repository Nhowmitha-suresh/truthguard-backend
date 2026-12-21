import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Download, GitCompare, Network, Play, ShieldAlert } from "lucide-react";
import { extractApiErrorMessage } from "@/lib/api";
import {
  documentsApi,
  evidenceClaimsApi,
  graphApi,
  relationshipsApi,
  reportsApi,
  reviewsWorkflowsApi,
  temporalApi,
} from "@/services/api";
import { useAuth } from "@/contexts/AuthContext";
import { useNotifications } from "@/contexts/NotificationContext";
import { formatBytes, formatDateTime } from "@/lib/utils";
import type { ClaimCompareResponse } from "@/types/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Modal,
  Select,
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

type Tab = "overview" | "claims" | "amendments" | "related" | "evidence" | "history";

export function DocumentDetailPage() {
  const { documentId } = useParams<{ documentId: string }>();
  const queryClient = useQueryClient();
  const { hasRole } = useAuth();
  const { notify } = useNotifications();
  const canMutate = hasRole("ADMIN", "ANALYST");

  const [tab, setTab] = useState<Tab>("overview");
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [compareOpen, setCompareOpen] = useState(false);
  const [compareDocId, setCompareDocId] = useState("");
  const [compareResult, setCompareResult] = useState<ClaimCompareResponse | null>(null);

  const detailQuery = useQuery({
    queryKey: ["document-detail", documentId],
    queryFn: ({ signal }) => documentsApi.getDetail(documentId!, signal),
    enabled: Boolean(documentId),
  });

  const allDocsQuery = useQuery({
    queryKey: ["all-docs-for-compare"],
    queryFn: ({ signal }) => documentsApi.list({ limit: 50 }, signal),
    enabled: compareOpen,
  });

  const evQuery = useQuery({
    queryKey: ["doc-evidence", documentId],
    queryFn: ({ signal }) => evidenceClaimsApi.listEvidence({ document_id: documentId, limit: 100 }, signal),
    enabled: Boolean(documentId),
  });

  const claimsQuery = useQuery({
    queryKey: ["doc-claims", documentId],
    queryFn: ({ signal }) => evidenceClaimsApi.listClaims({ document_id: documentId, limit: 100 }, signal),
    enabled: Boolean(documentId),
  });

  const amendmentsSourceQuery = useQuery({
    queryKey: ["doc-amendments-source", documentId],
    queryFn: ({ signal }) => temporalApi.listAmendments({ amendment_document_id: documentId, limit: 100 }, signal),
    enabled: Boolean(documentId),
  });

  const lineageQuery = useQuery({
    queryKey: ["doc-lineage", documentId],
    queryFn: ({ signal }) => temporalApi.getDocumentLineage(documentId!, undefined, signal),
    enabled: Boolean(documentId),
  });

  const relationshipsQuery = useQuery({
    queryKey: ["doc-relationships", documentId],
    queryFn: ({ signal }) => relationshipsApi.list({ document_id: documentId, limit: 100 }, signal),
    enabled: Boolean(documentId),
  });

  const subgraphQuery = useQuery({
    queryKey: ["doc-subgraph", documentId],
    queryFn: ({ signal }) => graphApi.getDocumentSubgraph(documentId!, false, signal),
    enabled: Boolean(documentId),
  });

  const workflowsQuery = useQuery({
    queryKey: ["doc-workflows", documentId],
    queryFn: ({ signal }) => reviewsWorkflowsApi.listWorkflows({ limit: 100 }, signal),
    enabled: Boolean(documentId),
  });

  const docWorkflows = useMemo(
    () => (workflowsQuery.data?.items ?? []).filter((w) => w.document_id === documentId),
    [workflowsQuery.data, documentId]
  );

  const runPipelineMutation = useMutation({
    mutationFn: () => documentsApi.processWorkflow(documentId!, false),
    onSuccess: () => {
      setErrMsg(null);
      notify({
        title: "Document pipeline completed",
        message: "Evidence, claims, amendments, graph sync, and AI reasoning updated.",
        tone: "success",
      });
      void queryClient.invalidateQueries({ queryKey: ["document-detail", documentId] });
      void queryClient.invalidateQueries({ queryKey: ["doc-evidence", documentId] });
      void queryClient.invalidateQueries({ queryKey: ["doc-claims", documentId] });
      void queryClient.invalidateQueries({ queryKey: ["doc-amendments-source", documentId] });
      void queryClient.invalidateQueries({ queryKey: ["doc-lineage", documentId] });
      void queryClient.invalidateQueries({ queryKey: ["doc-relationships", documentId] });
      void queryClient.invalidateQueries({ queryKey: ["doc-workflows", documentId] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const compareMutation = useMutation({
    mutationFn: async () => {
      const targetClaims = await evidenceClaimsApi.listClaims({ document_id: compareDocId, limit: 25 });
      const baseClaims = (claimsQuery.data?.items ?? []).slice(0, 25);
      const ids = [...baseClaims.map((c) => c.claim_id), ...targetClaims.items.map((c) => c.claim_id)].slice(0, 50);
      if (ids.length < 2) {
        throw new Error("Both documents must have extracted claims before comparison.");
      }
      return evidenceClaimsApi.compareClaims(ids);
    },
    onSuccess: (res) => {
      setCompareResult(res);
      setErrMsg(null);
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  if (detailQuery.isLoading) return <LoadingPanel label="Loading document intelligence dossier..." />;
  if (detailQuery.error) return <ErrorBanner error={detailQuery.error} onRetry={() => void detailQuery.refetch()} />;
  const doc = detailQuery.data;
  if (!doc) return null;

  const tabs: Array<{ key: Tab; label: string }> = [
    { key: "overview", label: "Overview" },
    { key: "claims", label: `Extracted Claims (${claimsQuery.data?.total ?? doc.claim_count})` },
    { key: "amendments", label: `Amendments (${lineageQuery.data?.total_steps ?? amendmentsSourceQuery.data?.total ?? 0})` },
    { key: "related", label: `Related Documents (${relationshipsQuery.data?.total ?? 0})` },
    { key: "evidence", label: `Evidence (${evQuery.data?.total ?? 0})` },
    { key: "history", label: `Processing History (${docWorkflows.length})` },
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1 min-w-0">
          <Link to="/documents" className="inline-flex items-center gap-1 text-xs text-[#7E3AF2] dark:text-[#B299EB] hover:underline">
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Documents
          </Link>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-xl sm:text-2xl font-bold tracking-tight truncate">{doc.filename}</h1>
            <StatusBadge value={doc.status} />
            <Badge variant="blue">{doc.document_type}</Badge>
          </div>
          <p className="text-xs text-muted-foreground font-mono">
            ID: {doc.document_id} · Authority Rank {doc.authority_rank} · Version {doc.version_label} · {formatBytes(doc.file_size_bytes)} · Effective: {doc.effective_date || "Unresolved"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => setCompareOpen(true)}>
            <GitCompare className="h-4 w-4" /> Compare Document
          </Button>
          <Link to={`/graph?doc=${doc.document_id}`}>
            <Button variant="outline" size="sm">
              <Network className="h-4 w-4" /> Subgraph
            </Button>
          </Link>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void reportsApi.downloadReport("documents", doc.document_id, "pdf")}
          >
            <Download className="h-4 w-4" /> PDF Dossier
          </Button>
          {canMutate && (
            <Button
              size="sm"
              disabled={runPipelineMutation.isPending}
              onClick={() => runPipelineMutation.mutate()}
            >
              <Play className="h-4 w-4" />
              {runPipelineMutation.isPending ? "Running Pipeline..." : "Run Pipeline"}
            </Button>
          )}
        </div>
      </div>

      {doc.injection_flagged && (
        <Card className="border-[#EF4444]/40 bg-[#EF4444]/10 p-3.5 text-xs flex items-center gap-3 text-[#F87171]">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          <span>Prompt-injection markers detected in this document. Untrusted spans are fenced and cannot substantiate VERIFIED verdicts.</span>
        </Card>
      )}

      {errMsg && <ErrorBanner error={new Error(errMsg)} />}

      <div className="flex flex-wrap gap-1.5 border-b pb-2">
        {tabs.map((item) => (
          <Button
            key={item.key}
            size="sm"
            variant={tab === item.key ? "default" : "ghost"}
            onClick={() => setTab(item.key)}
          >
            {item.label}
          </Button>
        ))}
      </div>

      {tab === "overview" && (
        <div className="grid gap-5 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Document Metadata &amp; Classification</CardTitle>
              <CardDescription>Persisted ingestion provenance and extracted attributes</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-md border p-3 space-y-1">
                  <div className="text-muted-foreground">Classification</div>
                  <div className="font-semibold">{doc.document_type} ({Math.round(doc.classification_confidence * 100)}% · {doc.classification_method})</div>
                  {doc.classification_evidence_span && (
                    <div className="text-[11px] text-muted-foreground italic">“{doc.classification_evidence_span}”</div>
                  )}
                </div>
                <div className="rounded-md border p-3 space-y-1">
                  <div className="text-muted-foreground">SHA-256 Digest</div>
                  <div className="font-mono text-[11px] break-all">{doc.sha256}</div>
                </div>
              </div>

              <div className="rounded-md border p-3">
                <div className="font-semibold mb-2">Version History ({doc.versions.length})</div>
                <div className="space-y-1.5">
                  {doc.versions.map((ver) => (
                    <div key={ver.version_id} className="flex flex-wrap items-center justify-between text-[11px] border-b border-border/50 pb-1 last:border-none">
                      <span className="font-mono font-medium">{ver.version_label} ({ver.version_id.slice(0, 8)})</span>
                      <span className="text-muted-foreground">
                        Effective: {ver.effective_date || "—"} · Created {formatDateTime(ver.created_at)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {Object.keys(doc.metadata || {}).length > 0 && (
                <div className="rounded-md border p-3">
                  <div className="font-semibold mb-1.5">Extracted Metadata</div>
                  <pre className="font-mono text-[11px] whitespace-pre-wrap text-muted-foreground">
                    {JSON.stringify(doc.metadata, null, 2)}
                  </pre>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Document Preview Chunks</CardTitle>
              <CardDescription>{doc.chunk_count} indexed chunk(s)</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2.5 max-h-[520px] overflow-y-auto">
              {doc.chunks.slice(0, 12).map((ch) => (
                <div key={ch.chunk_id} className="rounded border p-2.5 text-xs space-y-1">
                  <div className="flex justify-between text-[10px] text-muted-foreground">
                    <span>Page {ch.page_number} · {ch.clause_id || "No clause"}</span>
                    <span>{ch.char_start}–{ch.char_end}</span>
                  </div>
                  <p className="leading-relaxed whitespace-pre-wrap">{ch.text}</p>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      )}

      {tab === "claims" && (
        <div className="space-y-3">
          {!claimsQuery.data?.items.length ? (
            <EmptyState title="No extracted claims" description="Run document extraction to normalize structured assertions." />
          ) : (
            claimsQuery.data.items.map((claim) => (
              <Card key={claim.claim_id}>
                <CardContent className="p-4 space-y-2 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-sm">
                      {claim.subject} · <span className="text-[#7E3AF2] dark:text-[#B299EB]">{claim.predicate}</span> · {claim.object_value}
                    </span>
                    <div className="flex items-center gap-2">
                      <Badge variant="cyan">{claim.claim_type}</Badge>
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {Math.round(claim.confidence * 100)}%
                      </span>
                    </div>
                  </div>
                  <p className="text-muted-foreground italic">“{claim.claim_text}”</p>
                  <div className="flex flex-wrap gap-3 text-[11px] text-muted-foreground">
                    <span>Normalized Value: {claim.normalized_value ?? "—"} {claim.normalized_unit ?? ""}</span>
                    <span>Normalized Date: {claim.normalized_date ?? "—"}</span>
                    <span>Claim ID: <code className="font-mono">{claim.claim_id.slice(0, 8)}</code></span>
                  </div>
                </CardContent>
              </Card>
            ))
          )}
        </div>
      )}

      {tab === "amendments" && (
        <div className="space-y-4">
          {lineageQuery.data && (() => {
            const lineage = lineageQuery.data;
            const steps = lineage.lineage_steps ?? [];
            return (
              <Card>
                <CardHeader>
                  <CardTitle>Chronological Document Lineage ({lineage.total_steps ?? steps.length})</CardTitle>
                  <CardDescription>
                    Effective: {lineage.document_effective_date || "Unresolved"} · Authoritative: {lineage.authoritative_count ?? 0} · Unresolved: {lineage.unresolved_count ?? 0}
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-2.5 text-xs">
                  {!steps.length ? (
                    <p className="text-muted-foreground">No amendment or supersession lineage linked to this document.</p>
                  ) : (
                    steps.map((step, idx) => (
                      <div key={`${step.step_order}-${step.amendment_id || step.relationship_id || idx}-${step.source_document_id}-${step.target_clause || ""}`} className="rounded border p-3 space-y-1">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-semibold">
                            #{step.step_order + 1} · {step.source_filename} ({step.operation || step.relationship_type || step.source_kind})
                          </span>
                          <div className="flex flex-wrap gap-1.5">
                            <StatusBadge value={step.is_authoritative ? "VERIFIED" : "ABSTAINED"} />
                            <Badge variant="neutral">{step.resolution_status}</Badge>
                            {(step.flags ?? []).map((f) => (
                              <Badge key={f} variant="partial">{f}</Badge>
                            ))}
                            {step.effective_date && <Badge variant="violet">{step.effective_date}</Badge>}
                          </div>
                        </div>
                        <p className="text-muted-foreground">
                          Clause: {step.target_clause || "Full document"} · Old: {String(step.original_value ?? "—")} → New: {String(step.new_value ?? "—")} {step.unit || ""}
                        </p>
                        <p className="text-[11px] text-muted-foreground italic">{step.evidence_reference}</p>
                      </div>
                    ))
                  )}
                </CardContent>
              </Card>
            );
          })()}
        </div>
      )}

      {tab === "related" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Validated Document Relationships ({relationshipsQuery.data?.total ?? 0})</CardTitle>
              <CardDescription>Persisted legal edges anchored to verified evidence</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2.5 text-xs">
              {!relationshipsQuery.data?.items.length ? (
                <p className="text-muted-foreground">No direct DocumentRelationship records found.</p>
              ) : (
                relationshipsQuery.data.items.map((rel) => (
                  <div key={rel.relationship_id} className="rounded border p-3 space-y-1">
                    <div className="flex items-center justify-between">
                      <StatusBadge value={rel.relationship_type} />
                      <span className="font-mono text-[11px] text-muted-foreground">{rel.relationship_basis}</span>
                    </div>
                    <p className="text-muted-foreground">{rel.evidence_reference}</p>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Graph Neighborhood Summary</CardTitle>
              <CardDescription>
                {subgraphQuery.data?.node_count ?? 0} nodes · {subgraphQuery.data?.edge_count ?? 0} edges
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 text-xs max-h-80 overflow-y-auto">
              {(subgraphQuery.data?.edges ?? []).slice(0, 20).map((e, idx) => (
                <div key={`${e.source_id}-${e.target_id}-${idx}`} className="rounded border p-2 flex items-center justify-between gap-2">
                  <span className="font-mono text-[11px] truncate">
                    {e.source_id.slice(0, 14)} → {e.target_id.slice(0, 14)}
                  </span>
                  <Badge variant="cyan">{e.relationship_type}</Badge>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      )}

      {tab === "evidence" && (
        <div className="space-y-3">
          {!evQuery.data?.items.length ? (
            <EmptyState title="No extracted evidence" description="Run extraction pipeline to persist traceable evidence records." />
          ) : (
            evQuery.data.items.map((ev) => (
              <Card key={ev.evidence_id}>
                <CardContent className="p-4 space-y-1.5 text-xs">
                  <div className="flex flex-wrap justify-between gap-2">
                    <Badge variant="blue">{ev.evidence_category}</Badge>
                    <span className="text-muted-foreground font-mono">
                      Page {ev.page_number} · Offsets {ev.start_offset}–{ev.end_offset}
                    </span>
                  </div>
                  <p className="leading-relaxed">{ev.evidence_text}</p>
                </CardContent>
              </Card>
            ))
          )}
        </div>
      )}

      {tab === "history" && (
        <div className="space-y-3">
          {!docWorkflows.length ? (
            <EmptyState title="No workflow history" description="Trigger a document pipeline run to track stage execution." />
          ) : (
            docWorkflows.map((wf) => (
              <Card key={wf.workflow_id}>
                <CardContent className="p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
                  <div>
                    <div className="font-semibold">{wf.workflow_type} · {wf.workflow_id.slice(0, 8)}</div>
                    <div className="text-muted-foreground">
                      Stage: {wf.current_stage || "Completed"} · Progress {wf.progress_pct}% · Created {formatDateTime(wf.created_at)}
                    </div>
                  </div>
                  <StatusBadge value={wf.status} />
                </CardContent>
              </Card>
            ))
          )}
        </div>
      )}

      <Modal
        open={compareOpen}
        onClose={() => setCompareOpen(false)}
        title={`Compare ${doc.filename} Against Another Document`}
        description="Deterministic pairwise comparison via POST /api/v1/claims/compare"
        maxWidthClass="max-w-2xl"
      >
        <div className="space-y-4">
          <div className="flex gap-2">
            <Select
              value={compareDocId}
              onChange={(e) => setCompareDocId(e.target.value)}
              aria-label="Target document to compare"
            >
              <option value="">Select target document...</option>
              {(allDocsQuery.data?.items ?? [])
                .filter((d) => d.document_id !== doc.document_id)
                .map((d) => (
                  <option key={d.document_id} value={d.document_id}>
                    {d.filename} ({d.document_type} · {d.claim_count} claims)
                  </option>
                ))}
            </Select>
            <Button
              disabled={!compareDocId || compareMutation.isPending}
              onClick={() => compareMutation.mutate()}
            >
              {compareMutation.isPending ? "Comparing..." : "Compare"}
            </Button>
          </div>

          {compareResult && (
            <div className="space-y-2.5 text-xs">
              <div className="text-muted-foreground font-medium">
                Evaluated {compareResult.total_pairs} pairwise claim comparison(s)
              </div>
              {compareResult.comparisons.slice(0, 15).map((cmp) => (
                <div key={cmp.comparison_id} className="rounded border p-3 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold">{cmp.normalized_subject} · {cmp.normalized_predicate}</span>
                    <StatusBadge value={cmp.comparison_type} />
                  </div>
                  <p className="text-muted-foreground">{cmp.rationale}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </Modal>
    </div>
  );
}
