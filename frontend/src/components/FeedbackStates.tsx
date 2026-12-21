import React from "react";
import { AlertCircle, Cpu, FolderOpen, RefreshCw } from "lucide-react";
import { Button, Card, Skeleton } from "@/components/ui/primitives";
import { extractApiErrorMessage } from "@/lib/api";

export function ExecutionModeBadge({ label }: { label?: string }) {
  const isLive = label === "Live LLM";
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
        isLive
          ? "border-[#AB6CE8]/45 bg-[#AB6CE8]/15 text-[#7E3AF2] dark:text-[#B299EB]"
          : "border-[#67B8A1]/40 bg-[#67B8A1]/12 text-[#0F766E] dark:text-[#67B8A1]"
      }`}
    >
      <Cpu className="h-3.5 w-3.5" />
      {label || "Deterministic test mode"}
    </span>
  );
}

export function ErrorBanner({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry?: () => void;
}) {
  if (!error) return null;
  return (
    <Card className="border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive flex items-start justify-between gap-3">
      <div className="flex items-start gap-2.5">
        <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
        <span>{extractApiErrorMessage(error)}</span>
      </div>
      {onRetry && (
        <Button size="sm" variant="outline" onClick={onRetry} className="shrink-0">
          <RefreshCw className="h-3.5 w-3.5" />
          Retry
        </Button>
      )}
    </Card>
  );
}

export function EmptyState({
  title,
  description,
  action,
  icon,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
  icon?: React.ReactNode;
}) {
  return (
    <Card className="p-10 text-center flex flex-col items-center justify-center gap-3 border-dashed">
      <div className="rounded-full bg-muted p-3 text-muted-foreground">
        {icon ?? <FolderOpen className="h-6 w-6" />}
      </div>
      <div>
        <h4 className="font-semibold text-sm">{title}</h4>
        <p className="text-xs text-muted-foreground mt-1 max-w-md">{description}</p>
      </div>
      {action}
    </Card>
  );
}

export function LoadingPanel({ label = "Loading records..." }: { label?: string }) {
  return (
    <div className="space-y-3 py-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <Skeleton className="h-20" />
        <Skeleton className="h-20" />
        <Skeleton className="h-20" />
      </div>
      <Skeleton className="h-36 w-full" />
      <p className="text-xs text-muted-foreground">{label}</p>
    </div>
  );
}
