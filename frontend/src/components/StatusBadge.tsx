import { cn } from "@/lib/utils";
import { AlertTriangle, CheckCircle2, Clock, HelpCircle, ShieldAlert, XCircle } from "lucide-react";

const TONE_MAP: Record<string, string> = {
  VERIFIED: "bg-[#22C55E]/15 text-[#15803D] dark:text-[#4ADE80] border-[#22C55E]/35",
  SUPPORTED: "bg-[#22C55E]/15 text-[#15803D] dark:text-[#4ADE80] border-[#22C55E]/35",
  COMPLETED: "bg-[#22C55E]/15 text-[#15803D] dark:text-[#4ADE80] border-[#22C55E]/35",
  APPROVE: "bg-[#22C55E]/15 text-[#15803D] dark:text-[#4ADE80] border-[#22C55E]/35",
  HIGH: "bg-[#22C55E]/15 text-[#15803D] dark:text-[#4ADE80] border-[#22C55E]/35",
  EXACT_AGREEMENT: "bg-[#22C55E]/15 text-[#15803D] dark:text-[#4ADE80] border-[#22C55E]/35",
  SEMANTIC_AGREEMENT: "bg-[#22C55E]/15 text-[#15803D] dark:text-[#4ADE80] border-[#22C55E]/35",

  CONTRADICTED: "bg-[#EF4444]/15 text-[#B91C1C] dark:text-[#F87171] border-[#EF4444]/35",
  DIRECT_CONTRADICTION: "bg-[#EF4444]/15 text-[#B91C1C] dark:text-[#F87171] border-[#EF4444]/35",
  FAILED: "bg-[#EF4444]/15 text-[#B91C1C] dark:text-[#F87171] border-[#EF4444]/35",
  REJECT: "bg-[#EF4444]/15 text-[#B91C1C] dark:text-[#F87171] border-[#EF4444]/35",
  LOW: "bg-[#EF4444]/15 text-[#B91C1C] dark:text-[#F87171] border-[#EF4444]/35",
  TIMED_OUT: "bg-[#EF4444]/15 text-[#B91C1C] dark:text-[#F87171] border-[#EF4444]/35",

  PARTIALLY_SUPPORTED: "bg-[#F59E0B]/15 text-[#B45309] dark:text-[#FBBF24] border-[#F59E0B]/35",
  PARTIAL_CONTRADICTION: "bg-[#F59E0B]/15 text-[#B45309] dark:text-[#FBBF24] border-[#F59E0B]/35",
  HUMAN_REVIEW_REQUIRED: "bg-[#F59E0B]/15 text-[#B45309] dark:text-[#FBBF24] border-[#F59E0B]/35",
  REVIEW_REQUIRED: "bg-[#F59E0B]/15 text-[#B45309] dark:text-[#FBBF24] border-[#F59E0B]/35",
  MEDIUM: "bg-[#F59E0B]/15 text-[#B45309] dark:text-[#FBBF24] border-[#F59E0B]/35",
  AMENDMENT_AFFECTED: "bg-[#8B5CF6]/15 text-[#6D28D9] dark:text-[#A78BFA] border-[#8B5CF6]/35",
  TEMPORALLY_INVALID: "bg-[#EF4444]/15 text-[#B91C1C] dark:text-[#F87171] border-[#EF4444]/35",
  CONTEXTUAL_DIFFERENCE: "bg-[#22D3EE]/15 text-[#0E7490] dark:text-[#22D3EE] border-[#22D3EE]/35",

  ABSTAINED: "bg-[#94A3B8]/15 text-[#475569] dark:text-[#CBD5E1] border-[#94A3B8]/35",
  AMBIGUOUS: "bg-[#94A3B8]/15 text-[#475569] dark:text-[#CBD5E1] border-[#94A3B8]/35",
  INSUFFICIENT_EVIDENCE: "bg-[#94A3B8]/15 text-[#475569] dark:text-[#CBD5E1] border-[#94A3B8]/35",
  UNRESOLVED: "bg-[#94A3B8]/15 text-[#475569] dark:text-[#CBD5E1] border-[#94A3B8]/35",
  CANCELLED: "bg-[#94A3B8]/15 text-[#475569] dark:text-[#CBD5E1] border-[#94A3B8]/35",

  PENDING: "bg-[#64748B]/15 text-[#475569] dark:text-[#94A3B8] border-[#64748B]/35",
  QUEUED: "bg-[#64748B]/15 text-[#475569] dark:text-[#94A3B8] border-[#64748B]/35",
  RUNNING: "bg-[#4F8CFF]/15 text-[#1D4ED8] dark:text-[#60A5FA] border-[#4F8CFF]/35",
  PROCESSING: "bg-[#4F8CFF]/15 text-[#1D4ED8] dark:text-[#60A5FA] border-[#4F8CFF]/35",
};

export function StatusBadge({
  value,
  className,
}: {
  value: string;
  className?: string;
}) {
  const tone = TONE_MAP[value] || "bg-secondary text-secondary-foreground border-border";

  const renderIcon = () => {
    if (["VERIFIED", "COMPLETED", "APPROVE", "SUPPORTED", "EXACT_AGREEMENT", "SEMANTIC_AGREEMENT"].includes(value)) {
      return <CheckCircle2 className="h-3 w-3 shrink-0" />;
    }
    if (["CONTRADICTED", "DIRECT_CONTRADICTION", "FAILED", "REJECT", "TIMED_OUT", "TEMPORALLY_INVALID"].includes(value)) {
      return <XCircle className="h-3 w-3 shrink-0" />;
    }
    if (["PARTIALLY_SUPPORTED", "PARTIAL_CONTRADICTION", "HUMAN_REVIEW_REQUIRED", "REVIEW_REQUIRED", "AMENDMENT_AFFECTED"].includes(value)) {
      return <ShieldAlert className="h-3 w-3 shrink-0" />;
    }
    if (["RUNNING", "PENDING", "QUEUED", "RETRYING", "PROCESSING"].includes(value)) {
      return <Clock className="h-3 w-3 shrink-0" />;
    }
    if (value.includes("FLAG") || value.includes("INJECTION")) {
      return <AlertTriangle className="h-3 w-3 shrink-0" />;
    }
    return <HelpCircle className="h-3 w-3 shrink-0" />;
  };

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold tracking-wide whitespace-nowrap",
        tone,
        className
      )}
    >
      {renderIcon()}
      <span>{value}</span>
    </span>
  );
}
