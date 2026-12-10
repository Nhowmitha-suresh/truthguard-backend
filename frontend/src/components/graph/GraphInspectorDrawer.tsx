import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  BookOpenCheck,
  Expand,
  FolderGit2,
  GitBranch,
  Scale,
  ShieldAlert,
  X,
} from "lucide-react";
import { evidenceClaimsApi, graphApi } from "@/services/api";
import { formatDateTime } from "@/lib/utils";
import type { ExplorerEdgeData, ExplorerNodeData } from "@/types/graphExplorer";
import { Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/primitives";
import { ErrorBanner } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

interface GraphInspectorDrawerProps {
  selectedNode: ExplorerNodeData | null;
  selectedEdge: ExplorerEdgeData | null;
  connectedNeighbors: Array<{
    node: ExplorerNodeData;
    rel: string;
    direction: "out" | "in";
  }>;
  onSelectNode: (nodeId: string) => void;
  onFocusNode: (nodeId: string) => void;
  onToggleGroup: (groupId: string) => void;
  onToggleNodeEvidence: (nodeId: string) => void;
  onClose: () => void;
}

export function GraphInspectorDrawer({
  selectedNode,
  selectedEdge,
  connectedNeighbors,
  onSelectNode,
  onFocusNode,
  onToggleGroup,
  onToggleNodeEvidence,
  onClose,
}: GraphInspectorDrawerProps) {
  const evidenceLookupId =
    selectedEdge?.evidenceId ||
    selectedNode?.evidenceId ||
    (Array.isArray(selectedNode?.metadata?.evidence_ids)
      ? (selectedNode.metadata.evidence_ids[0] as string | undefined)
      : undefined) ||
    null;

  const evidenceQuery = useQuery({
    queryKey: ["graph-inspector-evidence", evidenceLookupId],
    queryFn: ({ signal }) => evidenceClaimsApi.getEvidence(evidenceLookupId!, signal),
    enabled: Boolean(evidenceLookupId),
  });

  const lineageDocId = selectedNode?.documentId ?? null;
  const lineageQuery = useQuery({
    queryKey: ["graph-node-lineage-v2", lineageDocId, selectedNode?.clauseId],
    queryFn: ({ signal }) =>
      graphApi.getGraphLineage(lineageDocId!, selectedNode?.clauseId || undefined, signal),
    enabled: Boolean(
      lineageDocId &&
        selectedNode &&
        ["DOCUMENT", "DOCUMENT_VERSION", "CLAUSE", "AMENDMENT", "DOCUMENT_GROUP"].includes(
          selectedNode.explorerType
        )
    ),
  });

  return (
    <Card className="border-border/80 bg-[#0D1424]/95">
      <CardHeader className="border-b border-border/70 pb-3 flex flex-row items-start justify-between gap-2">
        <div>
          <CardTitle className="text-sm">
            {selectedEdge
              ? "Relationship Inspector"
              : selectedNode
                ? "Node Details Inspector"
                : "Graph Inspector"}
          </CardTitle>
          <CardDescription className="text-[11px]">
            {selectedNode || selectedEdge
              ? "Provenance, bitemporal bounds, amendment lineage & evidence"
              : "Click any node, document group, or relationship edge to inspect details"}
          </CardDescription>
        </div>
        {(selectedNode || selectedEdge) && (
          <Button size="sm" variant="ghost" className="h-7 w-7 px-0" onClick={onClose} aria-label="Clear selection">
            <X className="h-3.5 w-3.5" />
          </Button>
        )}
      </CardHeader>

      <CardContent className="p-4 space-y-4 text-xs max-h-[600px] overflow-y-auto">
        {selectedEdge ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <StatusBadge value={selectedEdge.relationshipType} />
              <Badge variant="neutral">{selectedEdge.relationshipBasis}</Badge>
            </div>

            {selectedEdge.isPartialSupersession && (
              <div className="rounded border border-violet-500/40 bg-violet-500/10 px-2.5 py-1.5 text-violet-200">
                Clause-level partial supersession (`scope=clause`). Other clauses remain active.
              </div>
            )}

            <div className="rounded-lg border border-border bg-[#121C30] p-3 space-y-1.5 font-mono text-[11px]">
              <div className="break-all">Source: {selectedEdge.sourceId}</div>
              <div className="break-all">Target: {selectedEdge.targetId}</div>
              <div>Recorded: {formatDateTime(selectedEdge.timestamp)}</div>
              {(selectedEdge.validFrom || selectedEdge.validTo) && (
                <div>
                  Effective Period: {selectedEdge.validFrom || "—"} → {selectedEdge.validTo || "Open"}
                </div>
              )}
              {selectedEdge.confidence !== null && (
                <div>Confidence: {Math.round(selectedEdge.confidence * 100)}%</div>
              )}
            </div>

            <div>
              <div className="font-semibold text-slate-300 mb-1">Evidence Reference</div>
              <p className="font-mono text-[11px] text-muted-foreground break-words">
                {selectedEdge.evidenceReference}
              </p>
            </div>

            {evidenceQuery.data && (
              <div className="rounded-lg border border-emerald-500/35 bg-emerald-500/10 p-3 space-y-1.5">
                <div className="flex items-center justify-between text-emerald-300 font-semibold">
                  <span className="inline-flex items-center gap-1">
                    <BookOpenCheck className="h-3.5 w-3.5" /> Verbatim Source Evidence
                  </span>
                  <span className="font-mono text-[10px]">
                    p.{evidenceQuery.data.page_number} ({evidenceQuery.data.start_offset}–{evidenceQuery.data.end_offset})
                  </span>
                </div>
                <blockquote className="text-slate-100 leading-relaxed">
                  “{evidenceQuery.data.evidence_text}”
                </blockquote>
              </div>
            )}
          </div>
        ) : selectedNode ? (
          <div className="space-y-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge variant="blue">{selectedNode.explorerType}</Badge>
                {selectedNode.conflictSeverity && (
                  <Badge
                    variant={
                      selectedNode.conflictSeverity === "VERIFIED_CONTRADICTION"
                        ? "contradicted"
                        : "partial"
                    }
                  >
                    {selectedNode.conflictSeverity.replace(/_/g, " ")}
                  </Badge>
                )}
                {selectedNode.isSuperseded && <Badge variant="partial">SUPERSEDED</Badge>}
                {selectedNode.isPartialSupersession && (
                  <Badge variant="violet">Partial Supersession</Badge>
                )}
              </div>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {selectedNode.explorerType === "DOCUMENT_GROUP" && selectedNode.groupId ? (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => onToggleGroup(selectedNode.groupId!)}
                >
                  <FolderGit2 className="h-3.5 w-3.5" />
                  Expand Document Family
                </Button>
              ) : (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => onFocusNode(selectedNode.nodeId)}
                >
                  <Expand className="h-3.5 w-3.5" /> Focus 2-Hop Neighborhood
                </Button>
              )}

              {selectedNode.hasEvidenceLinks && selectedNode.explorerType !== "EVIDENCE" && (
                <Button
                  size="sm"
                  variant={selectedNode.evidenceExpanded ? "default" : "outline"}
                  onClick={() => onToggleNodeEvidence(selectedNode.nodeId)}
                >
                  <BookOpenCheck className="h-3.5 w-3.5" />
                  {selectedNode.evidenceExpanded ? "Hide Node Evidence" : "Show Node Evidence"}
                </Button>
              )}
            </div>

            <div>
              <div className="font-semibold text-sm text-slate-100">{selectedNode.label}</div>
              <div className="font-mono text-[10px] text-muted-foreground break-all mt-0.5">
                ID: {selectedNode.nodeId}
              </div>
            </div>

            <div className="rounded-lg border border-border bg-[#121C30] p-3 space-y-1.5">
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">Status:</span>
                <span className="font-mono">{selectedNode.status || "—"}</span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">Document:</span>
                <span className="font-mono truncate max-w-[180px]">
                  {selectedNode.documentFilename || selectedNode.documentId || "—"}
                </span>
              </div>
              {selectedNode.versionLabel && (
                <div className="flex justify-between gap-2">
                  <span className="text-muted-foreground">Version:</span>
                  <span className="font-mono">{selectedNode.versionLabel}</span>
                </div>
              )}
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">Authority Rank:</span>
                <span className="font-mono">
                  {selectedNode.authorityRank !== null ? selectedNode.authorityRank : "—"}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">Valid Period:</span>
                <span className="font-mono">
                  {selectedNode.effectiveDate || "—"} → {selectedNode.expiryDate || "—"}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">Recorded (Txn):</span>
                <span className="font-mono">
                  {selectedNode.transactionDate ? formatDateTime(selectedNode.transactionDate) : "—"}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span className="text-muted-foreground">Source Ref:</span>
                <span className="font-mono truncate max-w-[180px]">
                  {selectedNode.sourceReference || "—"}
                </span>
              </div>
            </div>

            {/* Document Group Members List */}
            {selectedNode.groupCluster && (
              <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 space-y-1.5">
                <div className="font-semibold text-blue-300">
                  Grouped Documents ({selectedNode.groupCluster.memberCount})
                </div>
                <p className="text-[10px] text-slate-300">
                  Basis: {selectedNode.groupCluster.groupBasis}
                </p>
                <div className="space-y-1 pt-1">
                  {selectedNode.groupCluster.documentFilenames.map((name, idx) => (
                    <div
                      key={`${name}-${idx}`}
                      className="rounded border border-slate-700/80 bg-[#0D1424] px-2 py-1 text-[11px] truncate"
                    >
                      {name}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Amendment Flags Warning */}
            {selectedNode.amendmentFlags.length > 0 && (
              <div className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 space-y-1.5">
                <div className="font-semibold text-amber-300 flex items-center gap-1.5">
                  <AlertTriangle className="h-3.5 w-3.5" /> Unresolved Amendment Flags
                </div>
                <div className="flex flex-wrap gap-1">
                  {selectedNode.amendmentFlags.map((flag) => (
                    <Badge key={flag} variant="partial">
                      {flag}
                    </Badge>
                  ))}
                </div>
              </div>
            )}

            {/* Conflict Reasons & Explanation */}
            {selectedNode.explorerType === "CONFLICT" && (
              <div className="rounded-lg border border-rose-500/45 bg-rose-500/10 p-3 space-y-2">
                <div className="font-semibold text-rose-300 flex items-center gap-1.5">
                  <ShieldAlert className="h-3.5 w-3.5" /> Verification Conflict Details
                </div>
                {typeof selectedNode.metadata?.explanation === "string" && (
                  <p className="text-slate-200 leading-relaxed">
                    {selectedNode.metadata.explanation}
                  </p>
                )}
                {selectedNode.reasonCodes.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {selectedNode.reasonCodes.map((code) => (
                      <span
                        key={code}
                        className="rounded border border-rose-500/40 bg-[#0D1424] px-1.5 py-0.5 font-mono text-[10px]"
                      >
                        {code}
                      </span>
                    ))}
                  </div>
                )}
                <div className="flex flex-wrap gap-3 pt-1">
                  <Link to="/conflicts" className="text-cyan-300 hover:underline font-medium">
                    Open Conflict Center →
                  </Link>
                  {selectedNode.reviewId && (
                    <Link to="/reviews" className="text-amber-300 hover:underline font-medium">
                      Open Review Case →
                    </Link>
                  )}
                </div>
              </div>
            )}

            {/* On-Demand Evidence Passage */}
            {evidenceLookupId && (
              <div className="space-y-1.5">
                <div className="font-semibold text-emerald-300 flex items-center gap-1.5">
                  <BookOpenCheck className="h-3.5 w-3.5" /> Verbatim Source Evidence
                </div>
                {evidenceQuery.isLoading ? (
                  <div className="text-muted-foreground">Fetching full passage from SQLite...</div>
                ) : evidenceQuery.error ? (
                  <ErrorBanner error={evidenceQuery.error} />
                ) : evidenceQuery.data ? (
                  <div className="rounded-lg border border-emerald-500/35 bg-emerald-500/10 p-3 space-y-1.5">
                    <div className="flex justify-between font-mono text-[10px] text-emerald-300">
                      <span>{evidenceQuery.data.evidence_category}</span>
                      <span>
                        p.{evidenceQuery.data.page_number} · {evidenceQuery.data.start_offset}–
                        {evidenceQuery.data.end_offset}
                      </span>
                    </div>
                    <blockquote className="text-slate-100 leading-relaxed">
                      “{evidenceQuery.data.evidence_text}”
                    </blockquote>
                  </div>
                ) : null}
              </div>
            )}

            {/* Graph Amendment Lineage (FIXED backend GraphLineageResponse contract) */}
            {lineageQuery.data &&
              (lineageQuery.data.lineage_edges.length > 0 ||
                lineageQuery.data.unresolved_amendments.length > 0) && (
                <div className="rounded-lg border border-violet-500/35 bg-violet-500/10 p-3 space-y-2">
                  <div className="font-semibold text-violet-300 flex items-center gap-1.5">
                    <GitBranch className="h-3.5 w-3.5" /> Validated Graph Lineage (
                    {lineageQuery.data.lineage_edges.length})
                  </div>
                  {lineageQuery.data.lineage_edges.map((edge, idx) => (
                    <div
                      key={`${edge.source_node_id}-${idx}`}
                      className="rounded border border-violet-500/25 bg-[#0D1424]/80 p-2 space-y-1 text-[11px]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-100 truncate">
                          {edge.source_label || edge.source_node_id}
                        </span>
                        <StatusBadge value={edge.relationship_type} />
                      </div>
                      <div className="font-mono text-[10px] text-slate-400">
                        Effective: {String(edge.metadata?.valid_from || edge.metadata?.effective_date || "—")} ·{" "}
                        {edge.metadata?.partial_supersession ? "Partial (clause)" : "Full"}
                      </div>
                    </div>
                  ))}
                  {lineageQuery.data.unresolved_amendments.length > 0 && (
                    <div className="pt-1 space-y-1">
                      <div className="text-[10px] font-semibold text-amber-300 uppercase">
                        Unresolved Amendments ({lineageQuery.data.unresolved_amendments.length})
                      </div>
                      {lineageQuery.data.unresolved_amendments.map((am) => (
                        <div
                          key={am.amendment_id}
                          className="rounded border border-amber-500/40 bg-amber-500/10 p-1.5 text-[10px] text-amber-200"
                        >
                          {am.operation} · {am.target_clause || am.target_document_ref} · Flags:{" "}
                          {am.flags.join(", ") || "Pending"}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

            {/* Quick Links */}
            {selectedNode.documentId && (
              <div className="flex flex-wrap gap-3 pt-1">
                <Link
                  to={`/documents/${selectedNode.documentId}`}
                  className="inline-flex items-center gap-1 text-[#4F8CFF] hover:underline font-medium"
                >
                  <Scale className="h-3.5 w-3.5" /> Open Source Document Dossier →
                </Link>
              </div>
            )}

            {/* Connected Nodes */}
            <div className="space-y-1.5 pt-1">
              <div className="font-semibold text-slate-300">
                Connected Neighbors ({connectedNeighbors.length})
              </div>
              {connectedNeighbors.length === 0 ? (
                <p className="text-muted-foreground text-[11px]">
                  No visible neighbors in the current filter view.
                </p>
              ) : (
                <div className="space-y-1 max-h-44 overflow-y-auto pr-0.5">
                  {connectedNeighbors.slice(0, 18).map((item, idx) => (
                    <button
                      key={`${item.node.nodeId}-${idx}`}
                      type="button"
                      onClick={() => onSelectNode(item.node.nodeId)}
                      className="w-full text-left rounded border border-border/80 bg-[#121C30]/80 px-2.5 py-1.5 hover:border-cyan-400/60 hover:bg-[#19243A] flex items-center justify-between gap-2 transition-colors"
                    >
                      <span className="truncate text-slate-200">{item.node.label}</span>
                      <Badge variant="neutral">
                        {item.direction === "out" ? "→" : "←"} {item.rel}
                      </Badge>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="py-10 text-center space-y-2 text-muted-foreground">
            <p className="font-medium text-slate-300">No Node or Edge Selected</p>
            <p className="text-[11px] leading-relaxed">
              Click a collapsed document family to inspect or expand it, click a red Conflict node to trace
              contradicting claims and evidence, or scrub the bitemporal timeline above.
            </p>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
