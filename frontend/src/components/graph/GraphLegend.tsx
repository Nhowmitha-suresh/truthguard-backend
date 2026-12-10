export function GraphLegend() {
  const nodeItems = [
    { label: "Document", color: "#4F8CFF" },
    { label: "Version", color: "#60A5FA" },
    { label: "Clause / Claim", color: "#22D3EE" },
    { label: "Amendment", color: "#8B5CF6" },
    { label: "Verified Conflict", color: "#EF4444" },
    { label: "Supporting Evidence", color: "#22C55E" },
    { label: "Entity", color: "#F59E0B" },
  ];

  const edgeItems = [
    { label: "CONTRADICTS", color: "#EF4444", style: "solid" },
    { label: "AMENDS", color: "#F59E0B", style: "solid" },
    { label: "SUPERSEDES", color: "#8B5CF6", style: "dashed" },
    { label: "SUPPORTS", color: "#22C55E", style: "solid" },
    { label: "DERIVED_FROM", color: "#22D3EE", style: "dashed" },
    { label: "CONTAINS", color: "#64748B", style: "solid" },
  ];

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border/80 bg-[#0D1424]/90 px-3 py-2 text-[11px]">
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-semibold text-slate-400 uppercase tracking-wider text-[10px]">
          Nodes:
        </span>
        {nodeItems.map((n) => (
          <span key={n.label} className="inline-flex items-center gap-1.5 text-slate-300">
            <span
              className="h-2.5 w-2.5 rounded-sm shrink-0"
              style={{ backgroundColor: n.color }}
            />
            {n.label}
          </span>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <span className="font-semibold text-slate-400 uppercase tracking-wider text-[10px]">
          Edges:
        </span>
        {edgeItems.map((e) => (
          <span key={e.label} className="inline-flex items-center gap-1.5 text-slate-300 font-mono text-[10px]">
            <span
              className="w-4 h-0 border-t-2 shrink-0"
              style={{
                borderColor: e.color,
                borderTopStyle: e.style === "dashed" ? "dashed" : "solid",
              }}
            />
            {e.label}
          </span>
        ))}
      </div>
    </div>
  );
}
