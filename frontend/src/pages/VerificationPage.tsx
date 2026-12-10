import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Brain,
  ChevronDown,
  ChevronUp,
  Clock,
  Download,
  FileSearch,
  Filter,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { extractApiErrorMessage } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { useNotifications } from "@/contexts/NotificationContext";
import {
  documentsApi,
  evidenceClaimsApi,
  reportsApi,
  verificationReasoningApi,
} from "@/services/api";
import { formatDateTime } from "@/lib/utils";
import type {
  EvidenceRecordItem,
  ReasoningRecordResponse,
  VerificationRecordResponse,
} from "@/types/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Select,
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, ExecutionModeBadge, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

const SUGGESTED_QUERIES = [
  "Employees receive 20 annual leave days per year.",
  "Termination notice period is 60 days across active contracts.",
  "Remote work stipend covers $1,500 annually for full-time staff.",
  "Data retention policy requires deletion after 365 days.",
];

function EvidenceCitationCard({
  evidenceId,
  documentId,
  provenanceValid,
  injectionFlagged,
  role,
}: {
  evidenceId: string;
  documentId: string;
  provenanceValid: boolean;
  injectionFlagged: boolean;
  role: string;
}) {
  const [expanded, setExpanded] = useState(false);

  const evidenceQuery = useQuery<EvidenceRecordItem>({
    queryKey: ["evidence-item", evidenceId],
    queryFn: ({ signal }) => evidenceClaimsApi.getEvidence(evidenceId, signal),
    enabled: expanded,
  });

  return (
    <div className="rounded-lg border border-border bg-secondary/40 p-3 space-y-2 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="blue">{role}</Badge>
          <span className="font-mono text-[11px] text-muted-foreground">
            {evidenceId.slice(0, 12)}...
          </span>
          <span className="font-mono text-[11px] text-muted-foreground">
            • doc {documentId.slice(0, 8)}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <Badge variant={provenanceValid ? "verified" : "contradicted"}>
            {provenanceValid ? "Provenance OK" : "Provenance Invalid"}
          </Badge>
          {injectionFlagged && <Badge variant="contradicted">Injection Flagged</Badge>}
          <Button
            size="sm"
            variant="ghost"
            className="h-6 px-2 text-[11px]"
            onClick={() => setExpanded((v) => !v)}
          >
            <FileSearch className="h-3 w-3" />
            {expanded ? "Hide Passage" : "Inspect Quote"}
            {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </Button>
        </div>
      </div>

      {expanded && (
        <div className="border-t border-border/70 pt-2">
          {evidenceQuery.isLoading ? (
            <p className="text-muted-foreground">Loading verbatim evidence span...</p>
          ) : evidenceQuery.error ? (
            <ErrorBanner error={evidenceQuery.error} />
          ) : evidenceQuery.data ? (
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                <span>Page {evidenceQuery.data.page_number}</span>
                <span>•</span>
                <span className="font-mono">
                  Offsets {evidenceQuery.data.start_offset}–{evidenceQuery.data.end_offset}
                </span>
                <span>•</span>
                <span>{evidenceQuery.data.evidence_category}</span>
                <span>•</span>
                <span>{evidenceQuery.data.extraction_method}</span>
              </div>
              <blockquote className="rounded border border-primary/20 bg-primary/5 p-2.5 text-xs text-foreground leading-relaxed">
                “{evidenceQuery.data.evidence_text}”
              </blockquote>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}

export function VerificationPage() {
  const queryClient = useQueryClient();
  const { hasRole } = useAuth();
  const { notify } = useNotifications();
  const canRun = hasRole("ADMIN", "ANALYST");

  const [queryText, setQueryText] = useState("");
  const [asOfDate, setAsOfDate] = useState("");
  const [selectedDocs, setSelectedDocs] = useState<string[]>([]);
  const [decisionFilter, setDecisionFilter] = useState<string>("");
  const [searchHistory, setSearchHistory] = useState("");
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);

  const [latestVerification, setLatestVerification] =
    useState<VerificationRecordResponse | null>(null);
  const [latestReasoning, setLatestReasoning] = useState<ReasoningRecordResponse | null>(null);
  const [selectedHistoryItem, setSelectedHistoryItem] =
    useState<VerificationRecordResponse | null>(null);

  const docsQuery = useQuery({
    queryKey: ["ver-docs"],
    queryFn: ({ signal }) => documentsApi.list({ limit: 50, include_archived: false }, signal),
  });

  const historyQuery = useQuery({
    queryKey: ["verification-history", decisionFilter],
    queryFn: ({ signal }) =>
      verificationReasoningApi.listVerifications(
        { limit: 40, decision: decisionFilter || undefined },
        signal
      ),
  });

  const reasoningHistoryQuery = useQuery({
    queryKey: ["verification-reasoning-history"],
    queryFn: ({ signal }) => verificationReasoningApi.listReasoning({ limit: 25 }, signal),
  });

  const runMutation = useMutation({
    mutationFn: async (withReasoning: boolean) => {
      const verification = await verificationReasoningApi.runVerification({
        query: queryText.trim(),
        document_ids: selectedDocs,
        as_of_date: asOfDate || null,
      });
      let reasoning: ReasoningRecordResponse | null = null;
      if (withReasoning && selectedDocs.length > 0) {
        reasoning = await verificationReasoningApi.runReasoning({
          query: queryText.trim(),
          document_ids: selectedDocs,
          as_of_date: asOfDate || null,
          reasoning_type:
            selectedDocs.length > 1 ? "MULTI_DOCUMENT_REASONING" : "DOCUMENT_REASONING",
        });
      }
      return { verification, reasoning };
    },
    onSuccess: ({ verification, reasoning }) => {
      setErrMsg(null);
      setLatestVerification(verification);
      setSelectedHistoryItem(verification);
      if (reasoning) setLatestReasoning(reasoning);
      void queryClient.invalidateQueries({ queryKey: ["verification-history"] });
      void queryClient.invalidateQueries({ queryKey: ["verification-reasoning-history"] });
      void queryClient.invalidateQueries({ queryKey: ["human-reviews"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
      notify({
        title: `Verification ${verification.decision}`,
        message: verification.primary_abstention_reason
          ? `Reason code: ${verification.primary_abstention_reason}`
          : "Evaluation persisted with provenance links.",
        tone:
          verification.decision === "VERIFIED"
            ? "success"
            : verification.decision === "CONTRADICTED"
              ? "error"
              : "warning",
      });
    },
    onError: (err) => {
      const msg = extractApiErrorMessage(err);
      setErrMsg(msg);
      notify({ title: "Verification failed", message: msg, tone: "error" });
    },
  });

  const toggleDoc = (id: string) => {
    setSelectedDocs((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const handleDownload = async (
    kind: "verification" | "reasoning",
    id: string,
    format: "pdf" | "csv" | "json"
  ) => {
    const key = `${kind}:${id}:${format}`;
    setDownloadingKey(key);
    try {
      const filename = await reportsApi.downloadReport(kind, id, format);
      notify({
        title: "Report exported",
        message: `Downloaded ${filename}`,
        tone: "success",
      });
    } catch (err) {
      notify({
        title: "Export failed",
        message: extractApiErrorMessage(err),
        tone: "error",
      });
    } finally {
      setDownloadingKey(null);
    }
  };

  const activeVerification =
    selectedHistoryItem ?? latestVerification ?? historyQuery.data?.items[0] ?? null;

  const matchedReasoning = useMemo(() => {
    if (!activeVerification) return latestReasoning;
    if (latestReasoning && latestReasoning.verification_id === activeVerification.verification_id) {
      return latestReasoning;
    }
    return (
      reasoningHistoryQuery.data?.items.find(
        (r) => r.verification_id === activeVerification.verification_id
      ) ?? null
    );
  }, [activeVerification, latestReasoning, reasoningHistoryQuery.data?.items]);

  const filteredHistory = useMemo(() => {
    const items = historyQuery.data?.items ?? [];
    if (!searchHistory.trim()) return items;
    const q = searchHistory.toLowerCase();
    return items.filter(
      (item) =>
        item.query.toLowerCase().includes(q) ||
        item.decision.toLowerCase().includes(q) ||
        item.reason_codes.some((r) => r.toLowerCase().includes(q))
    );
  }, [historyQuery.data?.items, searchHistory]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Deterministic Verification Gate</h1>
          <p className="text-sm text-muted-foreground">
            Execute fail-closed verification across provenance, authority hierarchy, temporal rules,
            and safety-constrained AI reasoning
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant="violet">14-Rule Abstention Gate</Badge>
          <Badge variant="blue">Fail-Closed</Badge>
        </div>
      </div>

      {canRun && (
        <Card>
          <CardHeader>
            <CardTitle>Run Verification Evaluation</CardTitle>
            <CardDescription>
              Ordered 14-rule ABSTENTION_PRECEDENCE guarantees unresolved conflicts or prompt
              injections never return VERIFIED
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-3 md:grid-cols-4">
              <Input
                value={queryText}
                onChange={(e) => setQueryText(e.target.value)}
                placeholder="Proposition or compliance question (min 3 chars)..."
                className="md:col-span-3"
              />
              <Input
                type="date"
                value={asOfDate}
                onChange={(e) => setAsOfDate(e.target.value)}
                aria-label="As-of date"
              />
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] font-medium text-muted-foreground mr-1">
                Quick prompts:
              </span>
              {SUGGESTED_QUERIES.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => setQueryText(prompt)}
                  className="rounded-full border border-border bg-secondary/60 px-2.5 py-0.5 text-[11px] text-muted-foreground hover:border-primary/40 hover:text-foreground transition-colors"
                >
                  {prompt}
                </button>
              ))}
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-muted-foreground">
                  Target Documents ({selectedDocs.length} selected)
                </span>
                {selectedDocs.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setSelectedDocs([])}
                    className="text-primary hover:underline"
                  >
                    Clear selection
                  </button>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                {docsQuery.data?.items.map((doc) => {
                  const active = selectedDocs.includes(doc.document_id);
                  return (
                    <button
                      type="button"
                      key={doc.document_id}
                      onClick={() => toggleDoc(doc.document_id)}
                      className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${
                        active
                          ? "border-primary bg-primary/15 text-primary"
                          : "border-border bg-secondary/40 text-foreground hover:bg-accent"
                      }`}
                    >
                      {doc.filename}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <Button
                disabled={queryText.trim().length < 3 || runMutation.isPending}
                onClick={() => runMutation.mutate(false)}
              >
                <ShieldCheck className="h-4 w-4" />
                {runMutation.isPending ? "Evaluating..." : "Execute Verification"}
              </Button>
              <Button
                variant="outline"
                disabled={
                  queryText.trim().length < 3 || selectedDocs.length === 0 || runMutation.isPending
                }
                onClick={() => runMutation.mutate(true)}
              >
                <Sparkles className="h-4 w-4" />
                Execute Gate + AI Reasoning
              </Button>
            </div>

            {errMsg && <ErrorBanner error={new Error(errMsg)} />}

            {latestVerification && (
              <div className="rounded-lg border border-border bg-secondary/40 p-4 space-y-2.5 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold">Latest Result</span>
                    {latestVerification.injection_flagged && (
                      <Badge variant="contradicted">Prompt Injection Blocked</Badge>
                    )}
                    {latestVerification.review_required && (
                      <Badge variant="partial">Human Review Queued</Badge>
                    )}
                  </div>
                  <StatusBadge value={latestVerification.decision} />
                </div>
                <p className="text-xs text-muted-foreground">{latestVerification.explanation}</p>
                {latestVerification.reason_codes.length > 0 && (
                  <p className="text-xs font-mono text-amber-600 dark:text-amber-300">
                    Abstention Codes: {latestVerification.reason_codes.join(" -> ")}
                  </p>
                )}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-lg font-semibold">Immutable Verification History</h2>
            <span className="text-xs text-muted-foreground">
              {historyQuery.data?.total ?? 0} total
            </span>
          </div>

          <div className="grid gap-2 sm:grid-cols-2">
            <div className="relative">
              <Filter className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
              <Input
                value={searchHistory}
                onChange={(e) => setSearchHistory(e.target.value)}
                placeholder="Search query or code..."
                className="pl-8 h-8 text-xs"
              />
            </div>
            <Select
              value={decisionFilter}
              onChange={(e) => setDecisionFilter(e.target.value)}
              className="h-8 text-xs"
              aria-label="Filter decision"
            >
              <option value="">All Decisions</option>
              <option value="VERIFIED">VERIFIED</option>
              <option value="CONTRADICTED">CONTRADICTED</option>
              <option value="PARTIALLY_SUPPORTED">PARTIALLY_SUPPORTED</option>
              <option value="ABSTAINED">ABSTAINED</option>
              <option value="HUMAN_REVIEW_REQUIRED">HUMAN_REVIEW_REQUIRED</option>
              <option value="UNRESOLVED">UNRESOLVED</option>
            </Select>
          </div>

          {historyQuery.isLoading ? (
            <LoadingPanel />
          ) : historyQuery.error ? (
            <ErrorBanner error={historyQuery.error} />
          ) : !filteredHistory.length ? (
            <EmptyState
              title="No verification runs yet"
              description="Run a verification evaluation above or process a document workflow."
            />
          ) : (
            <div className="space-y-2.5 max-h-[680px] overflow-y-auto pr-1">
              {filteredHistory.map((rec) => {
                const isSelected = activeVerification?.verification_id === rec.verification_id;
                return (
                  <Card
                    key={rec.verification_id}
                    className={`cursor-pointer transition-colors ${
                      isSelected ? "border-primary bg-primary/5" : "hover:bg-accent/30"
                    }`}
                    onClick={() => setSelectedHistoryItem(rec)}
                  >
                    <CardContent className="p-3.5 space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <div className="font-semibold text-xs leading-snug line-clamp-2 flex-1">
                          {rec.query}
                        </div>
                        <StatusBadge value={rec.decision} />
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
                        <span>
                          {formatDateTime(rec.created_at)} • {rec.evidence_links.length} evidence
                        </span>
                        {rec.review_required && (
                          <span className="text-amber-500 font-medium">Review Escalated</span>
                        )}
                      </div>
                      <div
                        className="flex flex-wrap items-center gap-1.5 pt-1"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {(["pdf", "csv", "json"] as const).map((fmt) => (
                          <Button
                            key={fmt}
                            size="sm"
                            variant="outline"
                            className="h-6 px-2 text-[11px] uppercase"
                            disabled={downloadingKey === `verification:${rec.verification_id}:${fmt}`}
                            onClick={() => handleDownload("verification", rec.verification_id, fmt)}
                          >
                            <Download className="h-3 w-3" />
                            {fmt}
                          </Button>
                        ))}
                      </div>
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          )}
        </div>

        <div className="lg:col-span-7">
          {!activeVerification ? (
            <EmptyState
              title="Select a verification run"
              description="Click any verification evaluation to inspect abstention transparency, evidence passages, temporal notes, and paired AI reasoning."
            />
          ) : (
            <Card>
              <CardHeader className="space-y-3 border-b border-border/70">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1 flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge value={activeVerification.decision} />
                      <ExecutionModeBadge
                        label={
                          activeVerification.execution_mode === "live"
                            ? "Live AI Mode"
                            : "Deterministic Rules"
                        }
                      />
                      {activeVerification.injection_flagged && (
                        <Badge variant="contradicted">
                          <ShieldAlert className="h-3 w-3 mr-1" />
                          Injection Isolated
                        </Badge>
                      )}
                      {activeVerification.review_required && (
                        <Badge variant="partial">Human Review Required</Badge>
                      )}
                    </div>
                    <CardTitle className="text-base pt-1">{activeVerification.query}</CardTitle>
                    <CardDescription className="text-xs font-mono">
                      ID: {activeVerification.verification_id} • {formatDateTime(activeVerification.created_at)}
                      {activeVerification.as_of_date
                        ? ` • as_of=${activeVerification.as_of_date}`
                        : ""}
                    </CardDescription>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Link to={`/ai-lab/explainability/${activeVerification.verification_id}`}>
                      <Button size="sm" variant="secondary">
                        <Sparkles className="h-3.5 w-3.5" /> Explain Decision →
                      </Button>
                    </Link>
                    {(["pdf", "csv", "json"] as const).map((fmt) => (
                      <Button
                        key={fmt}
                        size="sm"
                        variant="outline"
                        disabled={
                          downloadingKey ===
                          `verification:${activeVerification.verification_id}:${fmt}`
                        }
                        onClick={() =>
                          handleDownload("verification", activeVerification.verification_id, fmt)
                        }
                      >
                        <Download className="h-3.5 w-3.5" />
                        {fmt.toUpperCase()}
                      </Button>
                    ))}
                  </div>
                </div>
              </CardHeader>

              <CardContent className="p-5 space-y-5 text-sm">
                <div className="space-y-1.5">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Gate Explanation &amp; Effective Value
                  </h4>
                  <p className="text-xs leading-relaxed text-foreground">
                    {activeVerification.explanation}
                  </p>
                  {activeVerification.resolved_value && (
                    <div className="inline-flex items-center gap-2 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-xs">
                      <span className="text-muted-foreground">Resolved Value:</span>
                      <span className="font-mono font-semibold text-emerald-400">
                        {activeVerification.resolved_value}{" "}
                        {activeVerification.resolved_unit ?? ""}
                      </span>
                    </div>
                  )}
                </div>

                {(activeVerification.reason_codes.length > 0 ||
                  activeVerification.primary_abstention_reason) && (
                  <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 p-3.5 space-y-1.5">
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-500">
                      <AlertTriangle className="h-4 w-4" />
                      Abstention &amp; Safety Precedence Trace
                    </div>
                    {activeVerification.primary_abstention_reason && (
                      <p className="text-xs text-foreground">
                        Primary Reason:{" "}
                        <span className="font-mono font-semibold">
                          {activeVerification.primary_abstention_reason}
                        </span>
                      </p>
                    )}
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {activeVerification.reason_codes.map((code) => (
                        <span
                          key={code}
                          className="rounded border border-amber-500/40 bg-background/60 px-2 py-0.5 font-mono text-[11px]"
                        >
                          {code}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                      Provenance-Backed Evidence Links ({activeVerification.evidence_links.length})
                    </h4>
                    <span className="text-[11px] text-muted-foreground">
                      Click “Inspect Quote” to fetch verbatim source text
                    </span>
                  </div>
                  {!activeVerification.evidence_links.length ? (
                    <p className="text-xs text-muted-foreground">
                      No direct evidence links attached to this verification record.
                    </p>
                  ) : (
                    <div className="space-y-2">
                      {activeVerification.evidence_links.map((ev) => (
                        <EvidenceCitationCard
                          key={`${ev.evidence_id}:${ev.role}`}
                          evidenceId={ev.evidence_id}
                          documentId={ev.document_id}
                          provenanceValid={ev.provenance_valid}
                          injectionFlagged={ev.injection_flagged}
                          role={ev.role}
                        />
                      ))}
                    </div>
                  )}
                </div>

                {matchedReasoning && (
                  <div className="rounded-lg border border-primary/25 bg-primary/5 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold">
                        <Brain className="h-4 w-4 text-primary" />
                        Paired AI Reasoning Summary
                      </div>
                      <div className="flex items-center gap-2">
                        <StatusBadge value={matchedReasoning.classification} />
                        <Badge variant="blue">
                          Confidence: {Math.round(matchedReasoning.ai_confidence * 100)}%
                        </Badge>
                      </div>
                    </div>
                    <p className="text-xs text-foreground">
                      {matchedReasoning.explanation.reasoning_summary}
                    </p>
                    <div className="grid gap-3 sm:grid-cols-2 text-xs">
                      <div className="rounded border border-border/70 bg-background/50 p-2.5 space-y-1">
                        <div className="flex items-center gap-1 font-semibold text-muted-foreground">
                          <Clock className="h-3.5 w-3.5" /> Temporal Interpretation
                        </div>
                        <p className="text-foreground/90">
                          {matchedReasoning.explanation.temporal_interpretation}
                        </p>
                      </div>
                      <div className="rounded border border-border/70 bg-background/50 p-2.5 space-y-1">
                        <div className="flex items-center gap-1 font-semibold text-muted-foreground">
                          <Scale className="h-3.5 w-3.5" /> Authority Hierarchy
                        </div>
                        <p className="text-foreground/90">
                          {matchedReasoning.explanation.authority_considerations}
                        </p>
                      </div>
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
