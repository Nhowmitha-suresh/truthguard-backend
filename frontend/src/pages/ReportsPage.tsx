import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Brain, Download, FileText, Search, ShieldCheck } from "lucide-react";
import { extractApiErrorMessage } from "@/lib/api";
import { useNotifications } from "@/contexts/NotificationContext";
import { formatDateTime } from "@/lib/utils";
import { documentsApi, reportsApi, verificationReasoningApi } from "@/services/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

type ReportTab = "verification" | "reasoning" | "documents";

export function ReportsPage() {
  const { notify } = useNotifications();
  const [tab, setTab] = useState<ReportTab>("verification");
  const [search, setSearch] = useState("");
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);

  const verificationsQuery = useQuery({
    queryKey: ["reports-verifications"],
    queryFn: ({ signal }) => verificationReasoningApi.listVerifications({ limit: 50 }, signal),
  });

  const reasoningQuery = useQuery({
    queryKey: ["reports-reasoning"],
    queryFn: ({ signal }) => verificationReasoningApi.listReasoning({ limit: 50 }, signal),
  });

  const docsQuery = useQuery({
    queryKey: ["reports-documents"],
    queryFn: ({ signal }) => documentsApi.list({ limit: 50 }, signal),
  });

  const handleDownload = async (
    kind: "verification" | "reasoning" | "documents",
    id: string,
    format: "pdf" | "json" | "csv"
  ) => {
    const key = `${kind}:${id}:${format}`;
    setDownloadingKey(key);
    try {
      const filename = await reportsApi.downloadReport(kind, id, format);
      notify({
        title: "Report exported",
        message: `Saved ${filename}`,
        tone: "success",
      });
    } catch (err) {
      notify({
        title: "Report download failed",
        message: extractApiErrorMessage(err),
        tone: "error",
      });
    } finally {
      setDownloadingKey(null);
    }
  };

  const q = search.trim().toLowerCase();

  const filteredVerifications = useMemo(
    () =>
      (verificationsQuery.data?.items ?? []).filter(
        (v) =>
          !q ||
          v.query.toLowerCase().includes(q) ||
          v.decision.toLowerCase().includes(q) ||
          v.verification_id.toLowerCase().includes(q)
      ),
    [q, verificationsQuery.data?.items]
  );

  const filteredReasoning = useMemo(
    () =>
      (reasoningQuery.data?.items ?? []).filter(
        (r) =>
          !q ||
          r.query.toLowerCase().includes(q) ||
          String(r.classification).toLowerCase().includes(q) ||
          r.reasoning_id.toLowerCase().includes(q)
      ),
    [q, reasoningQuery.data?.items]
  );

  const filteredDocs = useMemo(
    () =>
      (docsQuery.data?.items ?? []).filter(
        (d) =>
          !q ||
          d.filename.toLowerCase().includes(q) ||
          d.document_type.toLowerCase().includes(q) ||
          d.document_id.toLowerCase().includes(q)
      ),
    [q, docsQuery.data?.items]
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Reports &amp; Audit Export Center</h1>
          <p className="text-sm text-muted-foreground">
            Export compliance-grade PDF, JSON, and CSV dossiers generated directly from persisted verification,
            AI reasoning, and document records
          </p>
        </div>
        <Badge variant="blue">Authenticated Export Stream</Badge>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setTab("verification")}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
              tab === "verification"
                ? "border-primary bg-primary/15 text-primary"
                : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
            }`}
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            Verification Reports ({verificationsQuery.data?.total ?? 0})
          </button>
          <button
            type="button"
            onClick={() => setTab("reasoning")}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
              tab === "reasoning"
                ? "border-primary bg-primary/15 text-primary"
                : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
            }`}
          >
            <Brain className="h-3.5 w-3.5" />
            AI Reasoning Reports ({reasoningQuery.data?.total ?? 0})
          </button>
          <button
            type="button"
            onClick={() => setTab("documents")}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
              tab === "documents"
                ? "border-primary bg-primary/15 text-primary"
                : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
            }`}
          >
            <FileText className="h-3.5 w-3.5" />
            Document Dossiers ({docsQuery.data?.total ?? 0})
          </button>
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by query, filename, ID..."
            className="pl-9 h-9 text-xs"
          />
        </div>
      </div>

      {tab === "verification" && (
        <Card>
          <CardHeader>
            <CardTitle>Verification Audit Reports</CardTitle>
            <CardDescription>Supports PDF, JSON, and CSV format exports</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {verificationsQuery.isLoading ? (
              <LoadingPanel />
            ) : verificationsQuery.error ? (
              <ErrorBanner error={verificationsQuery.error} />
            ) : !filteredVerifications.length ? (
              <EmptyState
                title="No verification records available"
                description="Run a verification evaluation first to generate downloadable reports."
              />
            ) : (
              filteredVerifications.map((rec) => (
                <div
                  key={rec.verification_id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-secondary/30 p-3.5 text-xs"
                >
                  <div className="space-y-1 min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge value={rec.decision} />
                      <span className="font-semibold truncate">{rec.query}</span>
                    </div>
                    <div className="text-muted-foreground font-mono text-[11px]">
                      {rec.verification_id} • {formatDateTime(rec.created_at)} •{" "}
                      {rec.evidence_links.length} evidence links
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {(["pdf", "csv", "json"] as const).map((fmt) => (
                      <Button
                        key={fmt}
                        size="sm"
                        variant="outline"
                        disabled={downloadingKey === `verification:${rec.verification_id}:${fmt}`}
                        onClick={() => handleDownload("verification", rec.verification_id, fmt)}
                      >
                        <Download className="h-3.5 w-3.5" />
                        {fmt.toUpperCase()}
                      </Button>
                    ))}
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      )}

      {tab === "reasoning" && (
        <Card>
          <CardHeader>
            <CardTitle>AI Reasoning &amp; Explainability Reports</CardTitle>
            <CardDescription>Supports PDF, JSON, and CSV format exports</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {reasoningQuery.isLoading ? (
              <LoadingPanel />
            ) : reasoningQuery.error ? (
              <ErrorBanner error={reasoningQuery.error} />
            ) : !filteredReasoning.length ? (
              <EmptyState
                title="No AI reasoning records available"
                description="Execute a grounded AI reasoning run to export full structured explanations."
              />
            ) : (
              filteredReasoning.map((rec) => (
                <div
                  key={rec.reasoning_id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-secondary/30 p-3.5 text-xs"
                >
                  <div className="space-y-1 min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge value={rec.classification} />
                      <StatusBadge value={rec.deterministic_decision} />
                      <span className="font-semibold truncate">{rec.query}</span>
                    </div>
                    <div className="text-muted-foreground font-mono text-[11px]">
                      {rec.reasoning_id} • {formatDateTime(rec.created_at)} • confidence{" "}
                      {Math.round(rec.ai_confidence * 100)}%
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {(["pdf", "csv", "json"] as const).map((fmt) => (
                      <Button
                        key={fmt}
                        size="sm"
                        variant="outline"
                        disabled={downloadingKey === `reasoning:${rec.reasoning_id}:${fmt}`}
                        onClick={() => handleDownload("reasoning", rec.reasoning_id, fmt)}
                      >
                        <Download className="h-3.5 w-3.5" />
                        {fmt.toUpperCase()}
                      </Button>
                    ))}
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      )}

      {tab === "documents" && (
        <Card>
          <CardHeader>
            <CardTitle>Document Compliance Dossiers</CardTitle>
            <CardDescription>
              Supports PDF and JSON exports per backend report schema
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {docsQuery.isLoading ? (
              <LoadingPanel />
            ) : docsQuery.error ? (
              <ErrorBanner error={docsQuery.error} />
            ) : !filteredDocs.length ? (
              <EmptyState
                title="No documents available"
                description="Upload policy or contract documents first."
              />
            ) : (
              filteredDocs.map((doc) => (
                <div
                  key={doc.document_id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-secondary/30 p-3.5 text-xs"
                >
                  <div className="space-y-1 min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge value={doc.document_type} />
                      <span className="font-semibold truncate">{doc.filename}</span>
                      {doc.injection_flagged && <Badge variant="contradicted">Injection</Badge>}
                    </div>
                    <div className="text-muted-foreground font-mono text-[11px]">
                      {doc.document_id} • authority rank {doc.authority_rank} • {doc.claim_count}{" "}
                      claims
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {(["pdf", "json"] as const).map((fmt) => (
                      <Button
                        key={fmt}
                        size="sm"
                        variant="outline"
                        disabled={downloadingKey === `documents:${doc.document_id}:${fmt}`}
                        onClick={() => handleDownload("documents", doc.document_id, fmt)}
                      >
                        <Download className="h-3.5 w-3.5" />
                        {fmt.toUpperCase()}
                      </Button>
                    ))}
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
