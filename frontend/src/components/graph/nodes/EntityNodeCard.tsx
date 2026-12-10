import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import {
  AlertOctagon,
  BookOpenCheck,
  FileCode2,
  FileText,
  GitCommitHorizontal,
  GitPullRequestArrow,
  MessageSquareQuote,
  Tag,
} from "lucide-react";
import type { ExplorerNodeData, ExplorerNodeType } from "@/types/graphExplorer";

export type EntityFlowNode = Node<ExplorerNodeData>;

interface TypeVisualStyle {
  title: string;
  accentHex: string;
  badgeBg: string;
  borderIdle: string;
  icon: React.ComponentType<{ className?: string }>;
}

const NODE_STYLES: Record<Exclude<ExplorerNodeType, "DOCUMENT_GROUP">, TypeVisualStyle> = {
  DOCUMENT: {
    title: "DOCUMENT",
    accentHex: "#4F8CFF",
    badgeBg: "bg-[#4F8CFF]/20 text-blue-300 border-[#4F8CFF]/40",
    borderIdle: "border-[#4F8CFF]/55",
    icon: FileText,
  },
  DOCUMENT_VERSION: {
    title: "VERSION",
    accentHex: "#60A5FA",
    badgeBg: "bg-sky-500/20 text-sky-300 border-sky-400/40",
    borderIdle: "border-sky-400/50 border-dashed",
    icon: GitCommitHorizontal,
  },
  CLAUSE: {
    title: "CLAUSE",
    accentHex: "#22D3EE",
    badgeBg: "bg-cyan-500/20 text-cyan-300 border-cyan-400/40",
    borderIdle: "border-cyan-500/50",
    icon: FileCode2,
  },
  CLAIM: {
    title: "CLAIM",
    accentHex: "#22D3EE",
    badgeBg: "bg-[#22D3EE]/15 text-cyan-200 border-[#22D3EE]/45",
    borderIdle: "border-[#22D3EE]/60",
    icon: MessageSquareQuote,
  },
  EVIDENCE: {
    title: "EVIDENCE",
    accentHex: "#22C55E",
    badgeBg: "bg-emerald-500/20 text-emerald-300 border-emerald-500/45",
    borderIdle: "border-emerald-500/60",
    icon: BookOpenCheck,
  },
  AMENDMENT: {
    title: "AMENDMENT",
    accentHex: "#8B5CF6",
    badgeBg: "bg-[#8B5CF6]/20 text-violet-200 border-[#8B5CF6]/50",
    borderIdle: "border-[#8B5CF6]/70",
    icon: GitPullRequestArrow,
  },
  CONFLICT: {
    title: "CONFLICT",
    accentHex: "#EF4444",
    badgeBg: "bg-rose-500/20 text-rose-200 border-rose-500/60",
    borderIdle: "border-rose-500/80",
    icon: AlertOctagon,
  },
  ENTITY: {
    title: "ENTITY",
    accentHex: "#F59E0B",
    badgeBg: "bg-amber-500/15 text-amber-200 border-amber-400/45",
    borderIdle: "border-amber-400/55",
    icon: Tag,
  },
};

export function EntityNodeCard({ data, selected }: NodeProps<EntityFlowNode>) {
  const styleKey =
    data.explorerType === "DOCUMENT_GROUP" ? "DOCUMENT" : data.explorerType;
  const spec = NODE_STYLES[styleKey];
  const Icon = spec.icon;

  const isContradicted =
    data.conflictSeverity === "VERIFIED_CONTRADICTION" ||
    data.verificationDecision === "CONTRADICTED";
  const isUnresolvedConflict =
    data.conflictSeverity === "UNRESOLVED_CONFLICT" ||
    data.conflictSeverity === "POTENTIAL_CONFLICT" ||
    data.amendmentFlags.length > 0;

  let activeBorder = spec.borderIdle;
  if (data.explorerType === "CONFLICT") {
    activeBorder = isContradicted
      ? "border-[#EF4444] shadow-[0_0_18px_rgba(239,68,68,0.28)]"
      : "border-[#F59E0B] shadow-[0_0_16px_rgba(245,158,11,0.22)]";
  } else if (data.isSelected || selected) {
    activeBorder = "border-[#22D3EE] shadow-[0_0_16px_rgba(34,211,238,0.28)]";
  }

  return (
    <div
      className={`w-[244px] rounded-lg border-2 bg-[#121C30]/95 backdrop-blur-sm p-2.5 text-slate-100 transition-all duration-200 ${activeBorder} ${
        data.isDimmed ? "opacity-30" : "opacity-100"
      } ${data.isSuperseded ? "ring-1 ring-amber-500/40 bg-[#121C30]/75" : ""}`}
    >
      <Handle
        type="target"
        position={Position.Top}
        className="!w-2 !h-2 !border-0"
        style={{ background: spec.accentHex }}
      />

      <div className="flex items-center justify-between gap-1.5 mb-1.5">
        <span
          className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[9px] font-bold tracking-wider ${spec.badgeBg}`}
        >
          <Icon className="h-2.5 w-2.5" />
          {data.explorerType === "CONFLICT" && data.conflictSeverity
            ? data.conflictSeverity.replace(/_/g, " ")
            : spec.title}
        </span>

        <div className="flex items-center gap-1">
          {data.isSuperseded && (
            <span className="rounded bg-amber-500/20 border border-amber-500/50 px-1 py-0.5 text-[9px] font-semibold text-amber-300">
              SUPERSEDED
            </span>
          )}
          {data.isPartialSupersession && (
            <span className="rounded bg-violet-500/20 border border-violet-400/50 px-1 py-0.5 text-[9px] font-medium text-violet-200">
              PARTIAL
            </span>
          )}
          {isUnresolvedConflict && data.explorerType === "AMENDMENT" && (
            <span className="rounded bg-amber-500/25 border border-amber-400/60 px-1 py-0.5 text-[9px] font-semibold text-amber-200">
              {data.amendmentFlags.length} FLAG
            </span>
          )}
        </div>
      </div>

      <div
        className={`text-[11px] font-semibold leading-snug line-clamp-2 ${
          data.isSuperseded ? "text-slate-400 line-through decoration-amber-500/60" : "text-slate-100"
        }`}
        title={data.label}
      >
        {data.label}
      </div>

      <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[10px] text-slate-400 font-mono">
        <span className="truncate max-w-[135px]">
          {data.effectiveDate
            ? `Valid ${data.effectiveDate}`
            : data.authorityRank !== null
              ? `Rank ${data.authorityRank}`
              : data.documentFilename || "—"}
        </span>
        {data.status && (
          <span
            className={`truncate max-w-[95px] rounded px-1 py-0.5 text-[9px] ${
              isContradicted
                ? "bg-rose-500/20 text-rose-300"
                : data.status === "VERIFIED"
                  ? "bg-emerald-500/20 text-emerald-300"
                  : "bg-slate-800 text-slate-300"
            }`}
          >
            {data.status}
          </span>
        )}
      </div>

      <Handle
        type="source"
        position={Position.Bottom}
        className="!w-2 !h-2 !border-0"
        style={{ background: spec.accentHex }}
      />
    </div>
  );
}
