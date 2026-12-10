import { useMemo } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { CheckCircle2, AlertTriangle, HelpCircle, XCircle } from "lucide-react";
import type { DecisionStepStatus, DecisionTraceStepResponse } from "@/types/aiLab";

interface StageNodeData extends Record<string, unknown> {
  step: DecisionTraceStepResponse;
  beginnerMode: boolean;
  selected: boolean;
}

const STATUS_STYLES: Record<DecisionStepStatus, { border: string; bg: string; badge: string }> = {
  PASSED: {
    border: "border-[#22C55E]/70",
    bg: "bg-[#0D1424]",
    badge: "text-[#22C55E]",
  },
  FAILED: {
    border: "border-[#EF4444]/80",
    bg: "bg-[#EF4444]/10",
    badge: "text-[#EF4444]",
  },
  WARNING: {
    border: "border-[#F59E0B]/80",
    bg: "bg-[#F59E0B]/10",
    badge: "text-[#F59E0B]",
  },
  NOT_AVAILABLE: {
    border: "border-[#64748B]/60",
    bg: "bg-card/80",
    badge: "text-[#94A3B8]",
  },
};

function StageNodeCard({ data }: NodeProps<Node<StageNodeData>>) {
  const { step, beginnerMode, selected } = data;
  const style = STATUS_STYLES[step.status] ?? STATUS_STYLES.NOT_AVAILABLE;

  const Icon =
    step.status === "PASSED"
      ? CheckCircle2
      : step.status === "FAILED"
        ? XCircle
        : step.status === "WARNING"
          ? AlertTriangle
          : HelpCircle;

  return (
    <div
      className={`w-56 rounded-lg border-2 p-3 shadow-md transition-all cursor-pointer ${style.bg} ${style.border} ${
        selected ? "ring-2 ring-[#22D3EE] shadow-[#22D3EE]/20" : "hover:border-[#4F8CFF]"
      }`}
    >
      <Handle type="target" position={Position.Left} className="!bg-[#4F8CFF] !w-2 !h-2" />
      <Handle type="source" position={Position.Right} className="!bg-[#22D3EE] !w-2 !h-2" />
      <div className="flex items-center justify-between gap-2 text-[10px] font-mono text-muted-foreground">
        <span>STEP {step.step_order}</span>
        <span className={`inline-flex items-center gap-1 font-semibold ${style.badge}`}>
          <Icon className="h-3 w-3" /> {step.status}
        </span>
      </div>
      <div className="mt-1 text-xs font-semibold text-foreground line-clamp-2">
        {beginnerMode ? step.beginner_title : step.title}
      </div>
      <div className="mt-1 text-[10px] font-mono text-[#22D3EE] truncate">
        {beginnerMode ? step.stage_key.replaceAll("_", " ") : step.service_name}
      </div>
    </div>
  );
}

const NODE_TYPES = {
  decisionStage: StageNodeCard,
};

export function DecisionFlowGraph({
  steps,
  selectedStepKey,
  onSelectStep,
  beginnerMode,
}: {
  steps: DecisionTraceStepResponse[];
  selectedStepKey: string;
  onSelectStep: (stepKey: string) => void;
  beginnerMode: boolean;
}) {
  const { nodes, edges } = useMemo(() => {
    const sorted = [...steps].sort((a, b) => a.step_order - b.step_order);
    const cols = 4;
    const xSpacing = 270;
    const ySpacing = 145;

    const flowNodes: Node<StageNodeData>[] = sorted.map((step, idx) => {
      const row = Math.floor(idx / cols);
      const colRaw = idx % cols;
      // Snake layout so flow arrows stay short and clean
      const col = row % 2 === 1 ? cols - 1 - colRaw : colRaw;
      return {
        id: step.stage_key,
        type: "decisionStage",
        position: { x: col * xSpacing + 20, y: row * ySpacing + 20 },
        data: {
          step,
          beginnerMode,
          selected: step.stage_key === selectedStepKey,
        },
      };
    });

    const flowEdges: Edge[] = [];
    for (let i = 0; i < sorted.length - 1; i++) {
      const src = sorted[i];
      const dst = sorted[i + 1];
      const edgeColor =
        dst.status === "FAILED"
          ? "#EF4444"
          : dst.status === "WARNING"
            ? "#F59E0B"
            : dst.status === "PASSED"
              ? "#22D3EE"
              : "#64748B";
      flowEdges.push({
        id: `${src.stage_key}->${dst.stage_key}`,
        source: src.stage_key,
        target: dst.stage_key,
        animated: dst.status === "WARNING" || dst.status === "FAILED",
        style: { stroke: edgeColor, strokeWidth: 2 },
        markerEnd: { type: MarkerType.ArrowClosed, color: edgeColor },
      });
    }

    return { nodes: flowNodes, edges: flowEdges };
  }, [steps, selectedStepKey, beginnerMode]);

  return (
    <div className="h-[480px] w-full rounded-lg border border-border bg-[#080D19] overflow-hidden">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={NODE_TYPES}
        onNodeClick={(_, node) => onSelectStep(node.id)}
        fitView
        fitViewOptions={{ padding: 0.16 }}
        minZoom={0.4}
        maxZoom={1.6}
      >
        <Background color="#1E293B" gap={20} />
        <Controls className="!bg-card !border-border !text-foreground" />
        <MiniMap
          nodeColor={(n) => {
            const st = (n.data as StageNodeData | undefined)?.step?.status;
            if (st === "PASSED") return "#22C55E";
            if (st === "FAILED") return "#EF4444";
            if (st === "WARNING") return "#F59E0B";
            return "#64748B";
          }}
          maskColor="rgba(8, 13, 25, 0.78)"
          className="!bg-card !border-border"
        />
      </ReactFlow>
    </div>
  );
}
