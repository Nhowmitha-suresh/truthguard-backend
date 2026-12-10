import { BaseEdge, EdgeLabelRenderer, getBezierPath, type Edge, type EdgeProps } from "@xyflow/react";
import type { ExplorerEdgeData } from "@/types/graphExplorer";

export type ExplorerFlowEdge = Edge<ExplorerEdgeData>;

const EDGE_PALETTE: Record<
  string,
  { stroke: string; dash?: string; badgeBg: string }
> = {
  CONTRADICTS: {
    stroke: "#EF4444",
    badgeBg: "bg-rose-950/95 border-rose-500/70 text-rose-200",
  },
  AMENDS: {
    stroke: "#F59E0B",
    badgeBg: "bg-amber-950/95 border-amber-500/70 text-amber-200",
  },
  SUPERSEDES: {
    stroke: "#8B5CF6",
    dash: "6 4",
    badgeBg: "bg-violet-950/95 border-violet-500/70 text-violet-200",
  },
  SUPPORTS: {
    stroke: "#22C55E",
    badgeBg: "bg-emerald-950/95 border-emerald-500/70 text-emerald-200",
  },
  DERIVED_FROM: {
    stroke: "#22D3EE",
    dash: "4 3",
    badgeBg: "bg-cyan-950/95 border-cyan-500/60 text-cyan-200",
  },
  VALID_DURING: {
    stroke: "#14B8A6",
    dash: "3 3",
    badgeBg: "bg-teal-950/95 border-teal-500/60 text-teal-200",
  },
  CONTAINS: {
    stroke: "#475569",
    badgeBg: "bg-slate-900/90 border-slate-700 text-slate-300",
  },
  APPLIES_TO: {
    stroke: "#F59E0B",
    dash: "2 3",
    badgeBg: "bg-slate-900/90 border-amber-500/40 text-amber-200",
  },
  SAME_ENTITY_AS: {
    stroke: "#94A3B8",
    dash: "5 5",
    badgeBg: "bg-slate-900/90 border-slate-600 text-slate-300",
  },
  REFERENCES: {
    stroke: "#4F8CFF",
    badgeBg: "bg-slate-900/95 border-blue-500/60 text-blue-200",
  },
};

export function SemanticEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  data,
  selected,
  markerEnd,
}: EdgeProps<ExplorerFlowEdge>) {
  const [edgePath, labelX, labelY] = getBezierPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
  });

  const relType = data?.relationshipType ?? "REFERENCES";
  const palette = EDGE_PALETTE[relType] ?? EDGE_PALETTE.REFERENCES;
  const highlighted = Boolean(data?.isHighlighted || selected);
  const dimmed = Boolean(data?.isDimmed && !highlighted);

  const labelText = data?.isPartialSupersession
    ? `${relType} (PARTIAL)`
    : relType;

  return (
    <>
      <BaseEdge
        id={id}
        path={edgePath}
        markerEnd={markerEnd}
        style={{
          stroke: palette.stroke,
          strokeWidth: highlighted ? 2.8 : relType === "CONTRADICTS" ? 2.2 : 1.5,
          strokeDasharray: palette.dash,
          opacity: dimmed ? 0.18 : 0.95,
          transition: "opacity 180ms ease, stroke-width 180ms ease",
        }}
      />
      <EdgeLabelRenderer>
        <div
          style={{
            position: "absolute",
            transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
            pointerEvents: "all",
          }}
          className={`nodrag nopan rounded border px-1.5 py-0.5 text-[9px] font-semibold tracking-tight transition-opacity duration-150 ${palette.badgeBg} ${
            dimmed ? "opacity-20" : "opacity-95"
          }`}
        >
          <span>{labelText}</span>
          {typeof data?.confidence === "number" && (
            <span className="ml-1 opacity-80 font-mono">
              {Math.round(data.confidence * 100)}%
            </span>
          )}
        </div>
      </EdgeLabelRenderer>
    </>
  );
}
