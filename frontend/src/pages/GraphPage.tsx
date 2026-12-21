import { useCallback, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { RefreshCw, ShieldAlert } from "lucide-react";
import {
  documentsApi,
  graphApi,
  relationshipsApi,
  reviewsWorkflowsApi,
  temporalApi,
  verificationReasoningApi,
} from "@/services/api";
import {
  buildExplorerGraph,
  computeDeterministicNodePosition,
} from "@/services/api/graphExplorerAdapter";
import { useAuth } from "@/contexts/AuthContext";
import { useNotifications } from "@/contexts/NotificationContext";
import type { ExplorerFilterState, ExplorerNodeData } from "@/types/graphExplorer";
import { graphEdgeTypes, graphNodeTypes } from "@/components/graph/nodes/nodeRegistry";
import { GraphFilterBar } from "@/components/graph/GraphFilterBar";
import { BitemporalTimelineBar } from "@/components/graph/BitemporalTimelineBar";
import { GraphInspectorDrawer } from "@/components/graph/GraphInspectorDrawer";
import { GraphLegend } from "@/components/graph/GraphLegend";
import { Badge, Button, Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";

const EDGE_ARROW_COLORS: Record<string, string> = {
  CONTRADICTS: "#EF4444",
  TEMPORALLY_CONFLICTS: "#F97316",
  STALE_INFORMATION: "#F59E0B",
  AMENDS: "#F59E0B",
  SUPERSEDES: "#8B5CF6",
  PARTIALLY_SUPERSEDES: "#A855F7",
  DUPLICATE_OF: "#3B82F6",
  CONDITIONAL_EXCEPTION: "#EAB308",
  AGREES_WITH: "#22C55E",
  INSUFFICIENT_EVIDENCE: "#94A3B8",
  RELATED_SCOPE: "#06B6D4",
  SUPPORTS: "#22C55E",
  DERIVED_FROM: "#22D3EE",
  VALID_DURING: "#14B8A6",
  CONTAINS: "#475569",
  APPLIES_TO: "#F59E0B",
  SAME_ENTITY_AS: "#94A3B8",
  REFERENCES: "#4F8CFF",
};

export function GraphPage() {
  const queryClient = useQueryClient();
  const { hasRole } = useAuth();
  const { notify } = useNotifications();
  const [searchParams, setSearchParams] = useSearchParams();
  const canRebuild = hasRole("ADMIN", "ANALYST");

  const [filters, setFilters] = useState<ExplorerFilterState>({
    search: "",
    viewMode: "overview",
    nodeType: "",
    relationshipType: "",
    docScope: searchParams.get("doc") || "",
    validAt: "",
    transactionAt: "",
    groupByDocumentFamily: true,
    showEvidenceLayer: false,
    expandedGroupIds: [],
    expandedEvidenceIds: [],
    focusedNodeId: null,
    selectedNodeId: null,
    selectedEdgeId: null,
  });

  const updateFilters = useCallback(
    (patch: Partial<ExplorerFilterState>) => {
      setFilters((prev) => {
        const next = { ...prev, ...patch };
        if ("docScope" in patch) {
          setSearchParams(next.docScope ? { doc: next.docScope } : {});
        }
        return next;
      });
    },
    [setSearchParams]
  );

  const docsQuery = useQuery({
    queryKey: ["graph-docs-select"],
    queryFn: ({ signal }) => documentsApi.list({ limit: 100 }, signal),
  });

  const graphQuery = useQuery({
    queryKey: [
      "knowledge-graph",
      {
        docScope: filters.docScope,
        nodeType: filters.nodeType,
        relationshipType: filters.relationshipType,
        validAt: filters.validAt,
        transactionAt: filters.transactionAt,
      },
    ],
    queryFn: ({ signal }) =>
      filters.docScope
        ? graphApi.getDocumentSubgraph(filters.docScope, false, signal)
        : graphApi.getGraph(
            {
              node_type:
                filters.nodeType && filters.nodeType !== "CONFLICT"
                  ? filters.nodeType
                  : undefined,
              relationship_type: filters.relationshipType || undefined,
              valid_at: filters.validAt || undefined,
              transaction_at: filters.transactionAt
                ? new Date(filters.transactionAt).toISOString()
                : undefined,
            },
            signal
          ),
  });

  const amendmentsQuery = useQuery({
    queryKey: ["graph-amendments-aux"],
    queryFn: ({ signal }) => temporalApi.listAmendments({ limit: 100 }, signal),
    retry: false,
  });

  const relationshipsQuery = useQuery({
    queryKey: ["graph-relationships-aux"],
    queryFn: ({ signal }) => relationshipsApi.list({ limit: 100 }, signal),
    retry: false,
  });

  const verificationsQuery = useQuery({
    queryKey: ["graph-verifications-aux"],
    queryFn: ({ signal }) => verificationReasoningApi.listVerifications({ limit: 100 }, signal),
    retry: false,
  });

  const reviewsQuery = useQuery({
    queryKey: ["graph-reviews-aux"],
    queryFn: ({ signal }) => reviewsWorkflowsApi.listReviews({ limit: 100 }, signal),
    retry: false,
  });

  const rebuildMutation = useMutation({
    mutationFn: () => graphApi.rebuild(),
    onSuccess: (res) => {
      notify({
        title: "Temporal Conflict Graph rebuilt",
        message: `${res.node_count} nodes · ${res.edge_count} validated edges`,
        tone: "success",
      });
      void queryClient.invalidateQueries({ queryKey: ["knowledge-graph"] });
      void queryClient.invalidateQueries({ queryKey: ["graph-verifications-aux"] });
    },
  });

  const handleToggleGroup = useCallback((groupId: string) => {
    setFilters((prev) => {
      const exists = prev.expandedGroupIds.includes(groupId);
      return {
        ...prev,
        expandedGroupIds: exists
          ? prev.expandedGroupIds.filter((id) => id !== groupId)
          : [...prev.expandedGroupIds, groupId],
      };
    });
  }, []);

  const handleToggleNodeEvidence = useCallback((nodeId: string) => {
    setFilters((prev) => {
      const exists = prev.expandedEvidenceIds.includes(nodeId);
      return {
        ...prev,
        expandedEvidenceIds: exists
          ? prev.expandedEvidenceIds.filter((id) => id !== nodeId)
          : [...prev.expandedEvidenceIds, nodeId],
      };
    });
  }, []);

  const adapted = useMemo(() => {
    const emptyGraph = { node_count: 0, edge_count: 0, nodes: [], edges: [] };
    return buildExplorerGraph(
      {
        graph: graphQuery.data ?? emptyGraph,
        documents: docsQuery.data?.items ?? [],
        amendments: amendmentsQuery.data?.items ?? [],
        relationships: relationshipsQuery.data?.items ?? [],
        verifications: verificationsQuery.data?.items ?? [],
        reviews: reviewsQuery.data?.items ?? [],
      },
      filters
    );
  }, [
    graphQuery.data,
    docsQuery.data?.items,
    amendmentsQuery.data?.items,
    relationshipsQuery.data?.items,
    verificationsQuery.data?.items,
    reviewsQuery.data?.items,
    filters,
  ]);

  const { flowNodes, flowEdges, selectedNode, selectedEdge, connectedNeighbors } = useMemo(() => {
    const laneCounts = new Map<string, number>();

    const rNodes: Node[] = adapted.visibleNodes.map((node) => ({
      id: node.nodeId,
      type: node.explorerType === "DOCUMENT_GROUP" ? "documentGroupNode" : "entityNodeCard",
      position: computeDeterministicNodePosition(node, laneCounts),
      data: {
        ...node,
        onToggleGroup: handleToggleGroup,
      },
    }));

    const rEdges: Edge[] = adapted.visibleEdges.map((edge) => {
      const color = EDGE_ARROW_COLORS[edge.relationshipType] ?? "#64748B";
      return {
        id: edge.edgeId,
        type: "semanticEdge",
        source: edge.sourceId,
        target: edge.targetId,
        animated: edge.isAnimated,
        markerEnd: { type: MarkerType.ArrowClosed, color },
        data: edge,
      };
    });

    const nodeLookup = new Map<string, ExplorerNodeData>();
    adapted.allNodes.forEach((n) => nodeLookup.set(n.nodeId, n));

    const selNode = filters.selectedNodeId ? nodeLookup.get(filters.selectedNodeId) ?? null : null;
    const selEdge = filters.selectedEdgeId
      ? adapted.visibleEdges.find((e) => e.edgeId === filters.selectedEdgeId) ?? null
      : null;

    const neighbors: Array<{ node: ExplorerNodeData; rel: string; direction: "out" | "in" }> = [];
    if (selNode) {
      adapted.visibleEdges.forEach((e) => {
        if (e.sourceId === selNode.nodeId) {
          const t = nodeLookup.get(e.targetId);
          if (t) neighbors.push({ node: t, rel: e.relationshipType, direction: "out" });
        } else if (e.targetId === selNode.nodeId) {
          const s = nodeLookup.get(e.sourceId);
          if (s) neighbors.push({ node: s, rel: e.relationshipType, direction: "in" });
        }
      });
    }

    return {
      flowNodes: rNodes,
      flowEdges: rEdges,
      selectedNode: selNode,
      selectedEdge: selEdge,
      connectedNeighbors: neighbors,
    };
  }, [adapted, filters.selectedNodeId, filters.selectedEdgeId, handleToggleGroup]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight">
            Temporal Conflict Graph (TCG)
          </h1>
          <p className="text-xs sm:text-sm text-muted-foreground">
            Interactive evidence-backed NetworkX visualization over SQLite truth with bitemporal
            valid-time &amp; transaction-time controls
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="contradicted">
            {graphQuery.data?.canonical_counts?.detected_conflicts ??
              adapted.stats.verifiedConflictCount}{" "}
            Detected Conflicts
          </Badge>
          <Badge variant="partial">
            {graphQuery.data?.canonical_counts?.unresolved_cases ??
              adapted.stats.unresolvedConflictCount}{" "}
            Unresolved
          </Badge>
          <Badge variant="violet">
            {adapted.stats.amendmentCount} Amendments ·{" "}
            {graphQuery.data?.canonical_counts?.superseded_rules ??
              adapted.stats.supersededCount}{" "}
            Superseded
          </Badge>
          {canRebuild && (
            <Button
              size="sm"
              disabled={rebuildMutation.isPending}
              onClick={() => rebuildMutation.mutate()}
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${rebuildMutation.isPending ? "animate-spin" : ""}`}
              />
              {rebuildMutation.isPending ? "Rebuilding..." : "Rebuild From SQLite"}
            </Button>
          )}
        </div>
      </div>

      <GraphFilterBar
        filters={filters}
        documents={docsQuery.data?.items ?? []}
        groupCount={adapted.groups.length}
        expandedCount={filters.expandedGroupIds.length}
        onUpdate={updateFilters}
        onExpandAllGroups={() =>
          updateFilters({ expandedGroupIds: adapted.groups.map((g) => g.groupId) })
        }
        onCollapseAllGroups={() => updateFilters({ expandedGroupIds: [] })}
        onResetAll={() =>
          updateFilters({
            search: "",
            viewMode: "overview",
            nodeType: "",
            relationshipType: "",
            docScope: "",
            validAt: "",
            transactionAt: "",
            focusedNodeId: null,
            selectedNodeId: null,
            selectedEdgeId: null,
          })
        }
      />

      <BitemporalTimelineBar
        timeline={adapted.timeline}
        validAt={filters.validAt}
        transactionAt={filters.transactionAt}
        onValidAtChange={(val) => updateFilters({ validAt: val })}
        onTransactionAtChange={(val) => updateFilters({ transactionAt: val })}
      />

      <GraphLegend />

      {adapted.stats.truncatedForPerformance && (
        <div className="flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3.5 py-2 text-xs text-amber-200">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          <span>
            Progressive viewport cap active: displaying {adapted.stats.renderedNodeCount} nodes to
            keep interaction responsive. Keep document groups collapsed or use neighborhood focus /
            filters for large graphs.
          </span>
        </div>
      )}

      {graphQuery.isLoading ? (
        <LoadingPanel label="Querying SQLite-synchronized Temporal Conflict Graph..." />
      ) : graphQuery.error ? (
        <ErrorBanner error={graphQuery.error} onRetry={() => void graphQuery.refetch()} />
      ) : !flowNodes.length ? (
        <EmptyState
          title="No graph nodes match the selected view"
          description="Ingest documents or clear temporal, conflict, or node filters to inspect the Temporal Conflict Graph."
        />
      ) : (
        <div className="grid gap-4 lg:grid-cols-12">
          <Card className="lg:col-span-8 overflow-hidden border-border dark:border-[#AB6CE8]/28 bg-card">
            <CardHeader className="py-3 flex flex-row flex-wrap items-center justify-between gap-2 border-b border-border/70 bg-secondaryBg">
              <div>
                <CardTitle className="text-sm">Interactive Graph Canvas</CardTitle>
                <CardDescription className="text-xs">
                  Showing {adapted.stats.renderedNodeCount} of {adapted.stats.backendNodeCount} nodes ·{" "}
                  {adapted.stats.renderedEdgeCount} of {adapted.stats.backendEdgeCount} edges
                </CardDescription>
              </div>
              <div className="text-[11px] text-slate-400">
                {filters.groupByDocumentFamily && adapted.groups.length > 0 && !filters.docScope
                  ? `${adapted.groups.length} Document Family Group(s) · Click Expand to inspect internals`
                  : "Direct Node Canvas"}
              </div>
            </CardHeader>

            <div className="h-[580px] w-full">
              <ReactFlow
                nodes={flowNodes}
                edges={flowEdges}
                nodeTypes={graphNodeTypes}
                edgeTypes={graphEdgeTypes}
                fitView
                onNodeClick={(_evt, node) =>
                  updateFilters({ selectedNodeId: node.id, selectedEdgeId: null })
                }
                onEdgeClick={(_evt, edge) =>
                  updateFilters({ selectedEdgeId: edge.id, selectedNodeId: null })
                }
              >
                <Background color="rgba(148,163,184,0.12)" gap={20} />
                <Controls />
                <MiniMap
                  zoomable
                  pannable
                  nodeColor="#AB6CE8"
                  maskColor="rgba(10, 11, 20, 0.72)"
                  style={{
                    backgroundColor: "#151520",
                    border: "1px solid rgba(171, 108, 232, 0.28)",
                  }}
                />
              </ReactFlow>
            </div>
          </Card>

          <div className="lg:col-span-4">
            <GraphInspectorDrawer
              selectedNode={selectedNode}
              selectedEdge={selectedEdge}
              connectedNeighbors={connectedNeighbors}
              onSelectNode={(nodeId) =>
                updateFilters({ selectedNodeId: nodeId, selectedEdgeId: null })
              }
              onFocusNode={(nodeId) =>
                updateFilters({ focusedNodeId: nodeId, selectedNodeId: nodeId })
              }
              onToggleGroup={handleToggleGroup}
              onToggleNodeEvidence={handleToggleNodeEvidence}
              onClose={() => updateFilters({ selectedNodeId: null, selectedEdgeId: null })}
            />
          </div>
        </div>
      )}
    </div>
  );
}
