import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Maximize2, Network } from "lucide-react";
import type { GraphNodeItem, GraphResponseSchema } from "@/types/api";
import { Badge } from "@/components/ui/primitives";

interface InlineKnowledgeGraphProps {
  graph?: GraphResponseSchema | null;
  selectedDocumentIds?: string[];
}

const NODE_COLORS: Record<string, { border: string; bg: string; text: string }> = {
  DOCUMENT: { border: "#AB6CE8", bg: "rgba(171,108,232,0.16)", text: "#FBF7F6" },
  DOCUMENT_VERSION: { border: "#B299EB", bg: "rgba(178,153,235,0.14)", text: "#FBF7F6" },
  CLAIM: { border: "#03FF5A", bg: "rgba(3,255,90,0.12)", text: "#FBF7F6" },
  EVIDENCE: { border: "#67B8A1", bg: "rgba(103,184,161,0.14)", text: "#FBF7F6" },
  CONFLICT: { border: "#F59E0B", bg: "rgba(245,158,11,0.16)", text: "#FDE68A" },
  AMENDMENT: { border: "#38BDF8", bg: "rgba(56,189,248,0.14)", text: "#E0F2FE" },
};

function edgeColor(rel: string): string {
  const up = rel.toUpperCase();
  if (up.includes("CONTRADICT") || up.includes("CONFLICT")) return "#EF4444";
  if (up.includes("SUPERSEDE") || up.includes("AMEND")) return "#F59E0B";
  if (up.includes("SUPPORT")) return "#03FF5A";
  return "#8E92B2";
}

export function InlineKnowledgeGraph({
  graph,
  selectedDocumentIds = [],
}: InlineKnowledgeGraphProps) {
  const [selectedNode, setSelectedNode] = useState<GraphNodeItem | null>(null);

  const { nodes, edges } = useMemo(() => {
    const rawNodes = (graph?.nodes ?? []).slice(0, 36);
    const nodeIds = new Set(rawNodes.map((n) => n.node_id));
    const buckets = new Map<string, number>();

    const flowNodes: Node[] = rawNodes.map((n) => {
      const colOrder = [
        "DOCUMENT",
        "DOCUMENT_VERSION",
        "AMENDMENT",
        "CLAIM",
        "EVIDENCE",
        "CONFLICT",
      ];
      const colIdx = Math.max(0, colOrder.indexOf(n.node_type));
      const rowIdx = buckets.get(n.node_type) ?? 0;
      buckets.set(n.node_type, rowIdx + 1);
      const palette = NODE_COLORS[n.node_type] ?? {
        border: "#67B8A1",
        bg: "rgba(26,26,40,0.9)",
        text: "#FBF7F6",
      };
      return {
        id: n.node_id,
        position: { x: colIdx * 210, y: rowIdx * 84 },
        data: { label: `${n.node_type}: ${n.label}` },
        style: {
          background: palette.bg,
          border: `1px solid ${palette.border}`,
          color: palette.text,
          borderRadius: 8,
          fontSize: 11,
          padding: "6px 10px",
          width: 185,
        },
      };
    });

    const flowEdges: Edge[] = (graph?.edges ?? [])
      .filter((e) => nodeIds.has(e.source_id) && nodeIds.has(e.target_id))
      .slice(0, 60)
      .map((e, idx) => {
        const color = edgeColor(e.relationship_type);
        return {
          id: `${e.source_id}-${e.relationship_type}-${e.target_id}-${idx}`,
          source: e.source_id,
          target: e.target_id,
          label: e.relationship_type,
          animated: e.relationship_type.toUpperCase().includes("CONTRADICT"),
          style: { stroke: color, strokeWidth: 1.5 },
          labelStyle: { fill: "#CBD5E1", fontSize: 9 },
          markerEnd: { type: MarkerType.ArrowClosed, color },
        };
      });

    return { nodes: flowNodes, edges: flowEdges };
  }, [graph]);

  const expandTo =
    selectedDocumentIds.length === 1
      ? `/graph?document_id=${encodeURIComponent(selectedDocumentIds[0])}`
      : "/graph";

  if (!graph || nodes.length === 0) {
    return (
      <div className="rounded-lg border border-border/60 bg-muted/20 p-3 text-[11px] text-muted-foreground flex items-center justify-between gap-2">
        <span>No graph relationships found for the selected documents yet.</span>
        <Link
          to={expandTo}
          className="inline-flex items-center gap-1 text-[#B299EB] hover:text-[#03FF5A] font-medium shrink-0"
        >
          <Maximize2 className="h-3 w-3" />
          Open Graph Explorer
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-2 rounded-lg border border-[#AB6CE8]/30 bg-[#0A0B14]/70 p-2.5">
      <div className="flex items-center justify-between gap-2 text-[11px]">
        <div className="flex items-center gap-1.5 font-semibold text-[#B299EB]">
          <Network className="h-3.5 w-3.5" />
          <span>Knowledge Graph ({nodes.length} nodes · {edges.length} edges)</span>
        </div>
        <Link
          to={expandTo}
          className="inline-flex items-center gap-1 rounded border border-[#AB6CE8]/40 px-2 py-0.5 text-[11px] font-medium text-[#B299EB] hover:border-[#03FF5A]/60 hover:text-[#03FF5A] transition-colors"
        >
          <Maximize2 className="h-3 w-3" />
          Expand Graph
        </Link>
      </div>

      <div className="h-60 w-full rounded border border-border/60 bg-[#0A0B14]">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          fitView
          nodesDraggable={false}
          onNodeClick={(_evt, node) => {
            const match = (graph?.nodes ?? []).find((n) => n.node_id === node.id) ?? null;
            setSelectedNode(match);
          }}
        >
          <Background color="#25263B" gap={16} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>

      {selectedNode && (
        <div className="rounded border border-[#67B8A1]/40 bg-card/80 px-2.5 py-1.5 text-[11px] flex flex-wrap items-center justify-between gap-2">
          <div className="space-y-0.5">
            <div className="flex items-center gap-1.5">
              <Badge variant="neutral" className="text-[10px]">
                {selectedNode.node_type}
              </Badge>
              <span className="font-semibold text-foreground">{selectedNode.label}</span>
            </div>
            {typeof selectedNode.metadata?.document_id === "string" && (
              <div className="text-[10px] text-muted-foreground font-mono">
                Document: {selectedNode.metadata.document_id}
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={() => setSelectedNode(null)}
            className="text-[10px] text-muted-foreground hover:text-foreground"
          >
            Dismiss
          </button>
        </div>
      )}
    </div>
  );
}
