import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  FolderGit2,
  GitBranch,
  History,
  Layers,
} from "lucide-react";
import type { ExplorerNodeData } from "@/types/graphExplorer";

export type ExplorerFlowNode = Node<ExplorerNodeData>;

export function DocumentGroupNode({ data, selected }: NodeProps<ExplorerFlowNode>) {
  const cluster = data.groupCluster;
  const hasVerifiedConflict = (cluster?.verifiedConflictCount ?? 0) > 0;
  const hasUnresolved =
    (cluster?.unresolvedConflictCount ?? 0) > 0 || (cluster?.unresolvedFlagCount ?? 0) > 0;
  const hasSuperseded = (cluster?.supersededCount ?? 0) > 0;

  const borderClass = hasVerifiedConflict
    ? "border-[#EF4444]/80 shadow-[0_0_20px_rgba(239,68,68,0.18)]"
    : hasUnresolved
      ? "border-[#F59E0B]/70 shadow-[0_0_16px_rgba(245,158,11,0.12)]"
      : data.isSelected || selected
        ? "border-[#22D3EE] shadow-[0_0_18px_rgba(34,211,238,0.22)]"
        : "border-[#4F8CFF]/50 hover:border-[#22D3EE]/80";

  const handleToggle = (e: React.MouseEvent) => {
    e.stopPropagation();
    const fn = data.onToggleGroup as ((groupId: string) => void) | undefined;
    if (fn && data.groupId) fn(data.groupId);
  };

  return (
    <div
      className={`w-[268px] rounded-xl border-2 bg-[#121C30]/95 backdrop-blur-sm p-3 text-slate-100 transition-all duration-200 ${borderClass} ${
        data.isDimmed ? "opacity-30" : "opacity-100"
      }`}
    >
      <Handle type="target" position={Position.Top} className="!bg-[#4F8CFF] !w-2 !h-2 !border-0" />

      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-[#4F8CFF]/20 text-[#4F8CFF]">
            <FolderGit2 className="h-3.5 w-3.5" />
          </div>
          <div className="min-w-0">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[#22D3EE]">
              Document Family ({cluster?.memberCount ?? 1})
            </div>
            <div className="text-xs font-semibold text-slate-100 truncate" title={data.label}>
              {data.label}
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={handleToggle}
          title={data.isExpanded ? "Collapse group" : "Expand document family"}
          className="inline-flex items-center gap-0.5 rounded border border-slate-700 bg-[#19243A] px-1.5 py-0.5 text-[10px] font-medium text-cyan-300 hover:border-cyan-400/60 hover:bg-cyan-500/10 transition-colors shrink-0"
        >
          {data.isExpanded ? (
            <>
              <ChevronDown className="h-3 w-3" /> Hide
            </>
          ) : (
            <>
              <ChevronRight className="h-3 w-3" /> Expand
            </>
          )}
        </button>
      </div>

      {cluster && (
        <div className="mt-2.5 space-y-1.5">
          <div className="flex flex-wrap gap-1 text-[10px]">
            <span className="inline-flex items-center gap-1 rounded bg-slate-800/90 px-1.5 py-0.5 text-slate-300">
              <Layers className="h-2.5 w-2.5 text-sky-400" />
              {cluster.versionCount} ver
            </span>
            {cluster.amendmentCount > 0 && (
              <span className="inline-flex items-center gap-1 rounded bg-[#8B5CF6]/20 border border-[#8B5CF6]/40 px-1.5 py-0.5 text-violet-200">
                <GitBranch className="h-2.5 w-2.5" />
                {cluster.amendmentCount} amend
              </span>
            )}
            {hasSuperseded && (
              <span className="inline-flex items-center gap-1 rounded bg-amber-500/15 border border-amber-500/40 px-1.5 py-0.5 text-amber-300">
                <History className="h-2.5 w-2.5" />
                {cluster.supersededCount} superseded
              </span>
            )}
            {hasVerifiedConflict && (
              <span className="inline-flex items-center gap-1 rounded bg-rose-500/20 border border-rose-500/50 px-1.5 py-0.5 text-rose-300 font-semibold">
                <AlertTriangle className="h-2.5 w-2.5" />
                {cluster.verifiedConflictCount} conflict
              </span>
            )}
            {cluster.unresolvedConflictCount > 0 && (
              <span className="inline-flex items-center gap-1 rounded bg-amber-500/20 border border-amber-500/50 px-1.5 py-0.5 text-amber-200">
                {cluster.unresolvedConflictCount} unresolved
              </span>
            )}
          </div>

          <div className="rounded border border-slate-800 bg-[#0D1424]/80 px-2 py-1 text-[10px] text-slate-400 line-clamp-2">
            Basis: {cluster.groupBasis}
            <span className="block text-[9px] text-slate-500 mt-0.5">
              Explicit links only — grouping does not imply agreement.
            </span>
          </div>
        </div>
      )}

      <Handle type="source" position={Position.Bottom} className="!bg-[#22D3EE] !w-2 !h-2 !border-0" />
    </div>
  );
}
