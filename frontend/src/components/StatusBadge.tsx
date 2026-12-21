import { cn } from "@/lib/utils";
import { AlertTriangle, CheckCircle2, Clock, HelpCircle, ShieldAlert, XCircle } from "lucide-react";

const TONE_MAP: Record<string, string> = {
  VERIFIED: "bg-[#03FF5A]/12 text-[#15803D] dark:text-[#03FF5A] border-[#03FF5A]/40",
  SUPPORTED: "bg-[#03FF5A]/12 text-[#15803D] dark:text-[#03FF5A] border-[#03FF5A]/40",
  COMPLETED: "bg-[#03FF5A]/12 text-[#15803D] dark:text-[#03FF5A] border-[#03FF5A]/40",
  APPROVE: "bg-[#03FF5A]/12 text-[#15803D] dark:text-[#03FF5A] border-[#03FF5A]/40",
  HIGH: "bg-[#67B8A1]/18 text-[#0F766E] dark:text-[#67B8A1] border-[#67B8A1]/40",
  EXACT_AGREEMENT: "bg-[#03FF5A]/12 text-[#15803D] dark:text-[#03FF5A] border-[#03FF5A]/40",
  SEMANTIC_AGREEMENT: "bg-[#67B8A1]/18 text-[#0F766E] dark:text-[#67B8A1] border-[#67B8A1]/40",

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
  AMENDMENT_AFFECTED: "bg-[#AB6CE8]/15 text-[#7E3AF2] dark:text-[#B299EB] border-[#AB6CE8]/40",
  TEMPORALLY_INVALID: "bg-[#EF4444]/15 text-[#B91C1C] dark:text-[#F87171] border-[#EF4444]/35",
  CONTEXTUAL_DIFFERENCE: "bg-[#67B8A1]/18 text-[#0F766E] dark:text-[#67B8A1] border-[#67B8A1]/40",

  ABSTAINED: "bg-[#B299EB]/12 text-[#5B4E80] dark:text-[#B299EB] border-[#B299EB]/35",
  AMBIGUOUS: "bg-[#B299EB]/12 text-[#5B4E80] dark:text-[#B299EB] border-[#B299EB]/35",
  INSUFFICIENT_EVIDENCE: "bg-[#B299EB]/12 text-[#5B4E80] dark:text-[#B299EB] border-[#B299EB]/35",
  UNRESOLVED: "bg-[#B299EB]/12 text-[#5B4E80] dark:text-[#B299EB] border-[#B299EB]/35",
  CANCELLED: "bg-[#B299EB]/12 text-[#5B4E80] dark:text-[#B299EB] border-[#B299EB]/35",

  PENDING: "bg-secondary text-muted-foreground border-border",
  QUEUED: "bg-secondary text-muted-foreground border-border",
  RUNNING: "bg-[#AB6CE8]/15 text-[#7E3AF2] dark:text-[#AB6CE8] border-[#AB6CE8]/35",
  PROCESSING: "bg-[#AB6CE8]/15 text-[#7E3AF2] dark:text-[#AB6CE8] border-[#AB6CE8]/35",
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
