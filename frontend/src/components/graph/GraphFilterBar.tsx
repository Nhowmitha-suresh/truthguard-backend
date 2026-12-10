import {
  AlertTriangle,
  Eye,
  EyeOff,
  FolderGit2,
  GitBranch,
  Layers,
  Minimize2,
  Network,
  Search,
  Shrink,
} from "lucide-react";
import type { DocumentSummary } from "@/types/api";
import type { ExplorerFilterState, ExplorerViewMode } from "@/types/graphExplorer";
import { Button, Input, Select } from "@/components/ui/primitives";

interface GraphFilterBarProps {
  filters: ExplorerFilterState;
  documents: DocumentSummary[];
  groupCount: number;
  expandedCount: number;
  onUpdate: (patch: Partial<ExplorerFilterState>) => void;
  onExpandAllGroups: () => void;
  onCollapseAllGroups: () => void;
  onResetAll: () => void;
}

const VIEW_MODES: Array<{
  id: ExplorerViewMode;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: "overview", label: "Grouped Overview", icon: FolderGit2 },
  { id: "conflicts", label: "Conflicts Only", icon: AlertTriangle },
  { id: "amendments", label: "Amendment History", icon: GitBranch },
  { id: "all", label: "All Graph Nodes", icon: Layers },
];

export function GraphFilterBar({
  filters,
  documents,
  groupCount,
  expandedCount,
  onUpdate,
  onExpandAllGroups,
  onCollapseAllGroups,
  onResetAll,
}: GraphFilterBarProps) {
  return (
    <div className="rounded-xl border border-border/80 bg-[#0D1424]/95 p-3.5 space-y-3">
      {/* View Mode Pills & Progressive Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {VIEW_MODES.map((m) => {
            const Icon = m.icon;
            const active = filters.viewMode === m.id;
            return (
              <button
                key={m.id}
                type="button"
                onClick={() => onUpdate({ viewMode: m.id })}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? m.id === "conflicts"
                      ? "border-rose-500/70 bg-rose-500/15 text-rose-300"
                      : m.id === "amendments"
                        ? "border-violet-500/70 bg-violet-500/15 text-violet-200"
                        : "border-[#22D3EE]/70 bg-[#22D3EE]/15 text-cyan-200"
                    : "border-border bg-[#121C30] text-slate-300 hover:border-slate-500 hover:text-white"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {m.label}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <Button
            size="sm"
            variant={filters.showEvidenceLayer ? "default" : "outline"}
            onClick={() => onUpdate({ showEvidenceLayer: !filters.showEvidenceLayer })}
            title="Toggle loading all Evidence nodes on the canvas (loaded on-demand by default for performance)"
          >
            {filters.showEvidenceLayer ? (
              <>
                <Eye className="h-3.5 w-3.5" /> Evidence Visible
              </>
            ) : (
              <>
                <EyeOff className="h-3.5 w-3.5" /> Evidence On-Demand
              </>
            )}
          </Button>

          {groupCount > 0 && filters.viewMode !== "all" && !filters.docScope && (
            <>
              <Button
                size="sm"
                variant="outline"
                onClick={() =>
                  expandedCount > 0 ? onCollapseAllGroups() : onExpandAllGroups()
                }
              >
                {expandedCount > 0 ? (
                  <>
                    <Minimize2 className="h-3.5 w-3.5" /> Collapse Groups ({expandedCount})
                  </>
                ) : (
                  <>
                    <Network className="h-3.5 w-3.5" /> Expand Groups ({groupCount})
                  </>
                )}
              </Button>
            </>
          )}

          {filters.focusedNodeId && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => onUpdate({ focusedNodeId: null })}
            >
              <Shrink className="h-3.5 w-3.5" /> Clear Neighborhood Focus
            </Button>
          )}
        </div>
      </div>

      {/* Attribute Filters */}
      <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
        <div className="relative lg:col-span-2">
          <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-muted-foreground" />
          <Input
            value={filters.search}
            onChange={(e) => onUpdate({ search: e.target.value })}
            placeholder="Search nodes, claims, filenames, clauses..."
            className="pl-8 bg-[#121C30]"
            aria-label="Search graph nodes"
          />
        </div>

        <Select
          value={filters.docScope}
          onChange={(e) =>
            onUpdate({
              docScope: e.target.value,
              focusedNodeId: null,
              selectedNodeId: null,
            })
          }
          aria-label="Filter by document subgraph"
        >
          <option value="">All Corpus Subgraphs</option>
          {documents.map((d) => (
            <option key={d.document_id} value={d.document_id}>
              Subgraph: {d.filename}
            </option>
          ))}
        </Select>

        <Select
          value={filters.nodeType}
          onChange={(e) => onUpdate({ nodeType: e.target.value })}
          aria-label="Filter by node type"
        >
          <option value="">All Node Types</option>
          <option value="DOCUMENT">DOCUMENT</option>
          <option value="VERSION">DOCUMENT_VERSION</option>
          <option value="CLAUSE">CLAUSE</option>
          <option value="CLAIM">CLAIM</option>
          <option value="AMENDMENT">AMENDMENT</option>
          <option value="CONFLICT">CONFLICT</option>
          <option value="EVIDENCE">EVIDENCE</option>
          <option value="ENTITY">ENTITY</option>
        </Select>

        <div className="flex gap-1.5">
          <Select
            value={filters.relationshipType}
            onChange={(e) => onUpdate({ relationshipType: e.target.value })}
            aria-label="Filter by relationship type"
          >
            <option value="">All Relationships</option>
            <option value="CONTRADICTS">CONTRADICTS</option>
            <option value="AMENDS">AMENDS</option>
            <option value="SUPERSEDES">SUPERSEDES</option>
            <option value="SUPPORTS">SUPPORTS</option>
            <option value="DERIVED_FROM">DERIVED_FROM</option>
            <option value="CONTAINS">CONTAINS</option>
            <option value="APPLIES_TO">APPLIES_TO</option>
            <option value="SAME_ENTITY_AS">SAME_ENTITY_AS</option>
            <option value="VALID_DURING">VALID_DURING</option>
          </Select>
          {(filters.search ||
            filters.nodeType ||
            filters.relationshipType ||
            filters.docScope ||
            filters.validAt ||
            filters.transactionAt ||
            filters.focusedNodeId) && (
            <Button size="sm" variant="ghost" onClick={onResetAll} title="Reset all filters">
              Reset
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
