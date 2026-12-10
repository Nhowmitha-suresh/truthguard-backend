import { Calendar, ChevronLeft, ChevronRight, Clock, RotateCcw } from "lucide-react";
import type { ExplorerTimelineBounds } from "@/types/graphExplorer";
import { Button, Input } from "@/components/ui/primitives";

interface BitemporalTimelineBarProps {
  timeline: ExplorerTimelineBounds;
  validAt: string;
  transactionAt: string;
  onValidAtChange: (val: string) => void;
  onTransactionAtChange: (val: string) => void;
}

export function BitemporalTimelineBar({
  timeline,
  validAt,
  transactionAt,
  onValidAtChange,
  onTransactionAtChange,
}: BitemporalTimelineBarProps) {
  const validIdx = timeline.validDates.indexOf(validAt);
  const txnDateOnly = transactionAt ? transactionAt.slice(0, 10) : "";
  const txnIdx = timeline.transactionDates.indexOf(txnDateOnly);

  const stepValid = (delta: -1 | 1) => {
    if (!timeline.validDates.length) return;
    if (validIdx === -1) {
      onValidAtChange(
        delta > 0
          ? timeline.validDates[0]
          : timeline.validDates[timeline.validDates.length - 1]
      );
      return;
    }
    const nextIdx = Math.max(0, Math.min(timeline.validDates.length - 1, validIdx + delta));
    onValidAtChange(timeline.validDates[nextIdx]);
  };

  return (
    <div className="grid gap-3 md:grid-cols-2 rounded-xl border border-border/80 bg-[#0D1424]/95 p-3.5">
      {/* Valid-Time Axis */}
      <div className="rounded-lg border border-cyan-500/25 bg-[#121C30]/80 p-3 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-cyan-300">
            <Calendar className="h-3.5 w-3.5" />
            <span>Valid Time (Policy Applicability)</span>
          </div>
          <span className="font-mono text-[11px] text-slate-300">
            {validAt || "All effective periods"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Input
            type="date"
            value={validAt}
            onChange={(e) => onValidAtChange(e.target.value)}
            className="h-7 w-40 text-xs bg-[#0D1424]"
            aria-label="Valid-time snapshot date"
          />

          {timeline.validDates.length > 0 && (
            <div className="flex items-center gap-1 flex-1 min-w-[160px]">
              <Button
                size="sm"
                variant="ghost"
                className="h-7 w-7 px-0"
                onClick={() => stepValid(-1)}
                title="Previous valid date"
                aria-label="Previous valid date"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
              </Button>
              <input
                type="range"
                min={0}
                max={Math.max(0, timeline.validDates.length - 1)}
                value={validIdx >= 0 ? validIdx : Math.max(0, timeline.validDates.length - 1)}
                onChange={(e) =>
                  onValidAtChange(timeline.validDates[Number(e.target.value)] || "")
                }
                className="flex-1 accent-[#22D3EE]"
                aria-label="Valid-time scrubber"
              />
              <Button
                size="sm"
                variant="ghost"
                className="h-7 w-7 px-0"
                onClick={() => stepValid(1)}
                title="Next valid date"
                aria-label="Next valid date"
              >
                <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          )}

          {validAt && (
            <Button
              size="sm"
              variant="ghost"
              className="h-7 px-2 text-[11px]"
              onClick={() => onValidAtChange("")}
              aria-label="Clear valid time filter"
            >
              <RotateCcw className="h-3 w-3" /> All
            </Button>
          )}
        </div>

        <p className="text-[10px] text-slate-400">
          Filters policies, amendments, and claims effective on the selected date (`valid_at`).
          {timeline.validDates.length > 0
            ? ` Real bounds: ${timeline.validDates[0]} → ${timeline.validDates[timeline.validDates.length - 1]}.`
            : " No explicit effective dates detected yet."}
        </p>
      </div>

      {/* Transaction-Time Axis */}
      <div className="rounded-lg border border-violet-500/25 bg-[#121C30]/80 p-3 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-violet-300">
            <Clock className="h-3.5 w-3.5" />
            <span>Transaction Time (TruthGuard Recorded As-Of)</span>
          </div>
          <span className="font-mono text-[11px] text-slate-300">
            {transactionAt ? transactionAt.replace("T", " ") : "Latest recorded state"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Input
            type="datetime-local"
            value={transactionAt}
            onChange={(e) => onTransactionAtChange(e.target.value)}
            className="h-7 w-48 text-xs bg-[#0D1424]"
            aria-label="Transaction timestamp cutoff"
          />

          {timeline.transactionDates.length > 1 && (
            <input
              type="range"
              min={0}
              max={timeline.transactionDates.length - 1}
              value={txnIdx >= 0 ? txnIdx : timeline.transactionDates.length - 1}
              onChange={(e) => {
                const chosen = timeline.transactionDates[Number(e.target.value)];
                if (chosen) onTransactionAtChange(`${chosen}T23:59`);
              }}
              className="flex-1 min-w-[110px] accent-[#8B5CF6]"
              aria-label="Transaction-time scrubber"
            />
          )}

          {transactionAt && (
            <Button
              size="sm"
              variant="ghost"
              className="h-7 px-2 text-[11px]"
              onClick={() => onTransactionAtChange("")}
              aria-label="Clear transaction time filter"
            >
              <RotateCcw className="h-3 w-3" /> Latest
            </Button>
          )}
        </div>

        <p className="text-[10px] text-slate-400">
          Reconstructs what TruthGuard had ingested or verified by that timestamp (`transaction_at`).
          {timeline.transactionDates.length > 0
            ? ` Recorded days: ${timeline.transactionDates[0]} → ${timeline.transactionDates[timeline.transactionDates.length - 1]}.`
            : ""}
        </p>
      </div>
    </div>
  );
}
