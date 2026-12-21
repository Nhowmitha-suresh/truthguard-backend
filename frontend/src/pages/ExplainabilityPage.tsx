import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  Brain,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileSearch,
  GitBranch,
  HelpCircle,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import { aiLabApi } from "@/services/api/aiLab";
import { formatDateTime } from "@/lib/utils";
import type { DecisionTraceStepResponse } from "@/types/aiLab";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Select,
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";
import { DecisionFlowGraph } from "@/components/explainability/DecisionFlowGraph";

const RETRIEVAL_LABELS_BEGINNER = [
  { key: "semantic", label: "How closely the meaning matches", weight: 0.4, color: "#AB6CE8" },
  { key: "keyword", label: "Exact words & clause match (BM25)", weight: 0.2, color: "#67B8A1" },
  { key: "graph", label: "Document link distance in Knowledge Graph", weight: 0.15, color: "#B299EB" },
  { key: "authority", label: "Source document authority rank", weight: 0.15, color: "#03FF5A" },
  { key: "temporal", label: "How current & valid the date is", weight: 0.1, color: "#F59E0B" },
];

export function ExplainabilityPage() {
  const { executionId: routeExecutionId } = useParams<{ executionId?: string }>();
  const navigate = useNavigate();

  const [beginnerMode, setBeginnerMode] = useState(true);
  const [selectedExecutionId, setSelectedExecutionId] = useState<string>(routeExecutionId || "");
  const [selectedStageKey, setSelectedStageKey] = useState<string>("USER_QUERY");

  useEffect(() => {
    if (routeExecutionId) {
      setSelectedExecutionId(routeExecutionId);
    }
  }, [routeExecutionId]);

  const listQuery = useQuery({
    queryKey: ["ai-lab-explanations"],
    queryFn: ({ signal }) => aiLabApi.listExplanations(signal),
  });

  const executions = listQuery.data?.items ?? [];
  const activeExecutionId = selectedExecutionId || executions[0]?.execution_id || "";

  const traceQuery = useQuery({
    queryKey: ["ai-lab-trace", activeExecutionId],
    queryFn: ({ signal }) => aiLabApi.getDecisionTrace(activeExecutionId, signal),
    enabled: Boolean(activeExecutionId),
  });

  const trace = traceQuery.data;

  const selectedStep: DecisionTraceStepResponse | undefined = useMemo(() => {
    if (!trace?.steps?.length) return undefined;
    return trace.steps.find((s) => s.stage_key === selectedStageKey) ?? trace.steps[0];
  }, [trace, selectedStageKey]);

  const evidenceBuckets = useMemo(() => {
    const items = trace?.evidence ?? [];
    const getStance = (e: (typeof items)[number]) => e.stance || e.category || "CONTEXTUAL";
    return {
      SUPPORTING: items.filter((e) => getStance(e) === "SUPPORTING"),
      CONTRADICTING: items.filter((e) => getStance(e) === "CONTRADICTING"),
      CONTEXTUAL: items.filter((e) => {
        const st = getStance(e);
        return st !== "SUPPORTING" && st !== "CONTRADICTING" && st !== "INJECTED_REJECTED" && !e.injection_flagged;
      }),
      REJECTED_OR_FLAGGED: items.filter(
        (e) =>
          getStance(e) === "INJECTED_REJECTED" ||
          Boolean(e.injection_flagged) ||
          e.provenance_valid === false
      ),
    };
  }, [trace]);

  const retrievalChartData = useMemo(() => {
    if (!trace?.retrieval_trace?.length) return [];
    return trace.retrieval_trace.slice(0, 6).map((item, idx) => {
      const label = item.document_title || item.filename;
      return {
        name: label ? `${label.slice(0, 18)} #${idx + 1}` : `Evidence #${idx + 1}`,
        Semantic: Number(((item.semantic_score ?? 0) * 100).toFixed(1)),
        Keyword: Number(((item.keyword_score ?? 0) * 100).toFixed(1)),
        Graph: Number((((item.graph_proximity ?? item.graph_score) ?? 0) * 100).toFixed(1)),
        Authority: Number(((item.authority_score ?? 0) * 100).toFixed(1)),
        Temporal: Number(((item.temporal_score ?? 0) * 100).toFixed(1)),
      };
    });
  }, [trace]);

  const handleSelectExecution = (execId: string) => {
    setSelectedExecutionId(execId);
    setSelectedStageKey("USER_QUERY");
    navigate(`/ai-lab/explainability/${execId}`);
  };

  return (
    <div className="space-y-6">
      {/* Header + Beginner vs Technical Mode Toggle */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold tracking-tight">Why Did TruthGuard Make This Decision?</h2>
          <p className="text-sm text-muted-foreground mt-1">
            Follow every step from your question to final proof—evidence scores, policy dates, authority precedence,
            and safety checks.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {executions.length > 0 && (
            <Select
              aria-label="Select verification execution"
              value={activeExecutionId}
              onChange={(e) => handleSelectExecution(e.target.value)}
              className="w-72"
            >
              {executions.map((ex) => (
                <option key={ex.execution_id} value={ex.execution_id}>
                  [{ex.decision}] {ex.query.slice(0, 48)}
                </option>
              ))}
            </Select>
          )}

          <div
            role="group"
            aria-label="Explanation complexity mode"
            className="flex items-center rounded-md border border-border p-1 bg-card"
          >
            <button
              type="button"
              onClick={() => setBeginnerMode(true)}
              className={`px-3 py-1 text-xs rounded font-medium transition-colors ${
                beginnerMode ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Beginner Mode
            </button>
            <button
              type="button"
              onClick={() => setBeginnerMode(false)}
              className={`px-3 py-1 text-xs rounded font-medium transition-colors ${
                !beginnerMode ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Technical Mode
            </button>
          </div>
        </div>
      </div>

      {listQuery.isLoading && <LoadingPanel label="Loading verification runs & AI decision traces..." />}
      {listQuery.error && <ErrorBanner error={listQuery.error} onRetry={() => listQuery.refetch()} />}

      {!listQuery.isLoading && executions.length === 0 && (
        <EmptyState
          title="No verification or AI reasoning runs recorded yet"
          description="Upload documents and run a Claim Verification or AI Reasoning check first. Every decision will automatically appear here with its full 13-stage explainability trace."
          action={
            <Link to="/verification">
              <Button size="sm">Go to AI Verification</Button>
            </Link>
          }
        />
      )}

      {traceQuery.isLoading && activeExecutionId && (
        <LoadingPanel label="Constructing 13-stage explainable decision trace..." />
      )}
      {traceQuery.error && <ErrorBanner error={traceQuery.error} onRetry={() => traceQuery.refetch()} />}

      {trace && (
        <>
          {/* B.2 Execution Summary Cards */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Card>
              <CardContent className="p-4">
                <div className="text-xs text-muted-foreground">Final Decision & Outcome</div>
                <div className="mt-1.5 flex items-center gap-2">
                  <StatusBadge value={trace.decision} />
                  {trace.human_review_required && <Badge variant="partial">Human Review Needed</Badge>}
                </div>
                <p className="text-[11px] text-muted-foreground mt-2 line-clamp-2">{trace.query}</p>
              </CardContent>
            </Card>

            <Card>
              <CardContent className="p-4">
                <div className="text-xs text-muted-foreground">Active Model & Execution Mode</div>
                <div className="text-sm font-semibold mt-1 truncate">{trace.model_version_used}</div>
                <div className="text-[11px] text-muted-foreground mt-1">
                  Verification Status: <span className="font-mono">{trace.verification_status}</span>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardContent className="p-4">
                <div className="text-xs text-muted-foreground">
                  {beginnerMode ? "Decision Safety & Confidence" : "Separated Scores (Gate vs Model)"}
                </div>
                <div className="text-sm font-semibold mt-1">
                  {trace.confidence_score != null
                    ? `${Math.round(trace.confidence_score * 100)}% calibrated grounding`
                    : "Deterministic verification only"}
                </div>
                <div className="text-[11px] text-muted-foreground mt-1">
                  {trace.retrieval_trace.length > 0
                    ? `Top retrieval match: ${Math.round(
                        ((trace.retrieval_trace[0].combined_score ?? trace.retrieval_trace[0].final_score) ?? 0) * 100
                      )}%`
                    : "No retrieval passages ranked"}
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardContent className="p-4">
                <div className="text-xs text-muted-foreground">Abstention / Safety Trigger</div>
                <div className="text-sm font-semibold mt-1">
                  {trace.abstention_reason && trace.abstention_reason !== "NONE"
                    ? trace.abstention_reason
                    : "No abstention triggered"}
                </div>
                <div className="text-[11px] text-muted-foreground mt-1">
                  Recorded {formatDateTime(trace.created_at)}
                </div>
              </CardContent>
            </Card>
          </div>

          {/* Summary Banner */}
          <Card className="border-[#AB6CE8]/35 bg-[#AB6CE8]/5">
            <CardContent className="p-4 flex flex-wrap items-start justify-between gap-4">
              <div className="space-y-1 max-w-4xl">
                <div className="text-xs font-semibold text-[#7E3AF2] dark:text-[#B299EB] uppercase tracking-wider flex items-center gap-1.5">
                  <Sparkles className="h-3.5 w-3.5" />
                  {beginnerMode ? "Plain-English Explanation" : "Grounded Decision Summary"}
                </div>
                <p className="text-sm leading-relaxed text-foreground">{trace.decision_summary}</p>
              </div>
              {trace.abstention_reason && trace.abstention_reason !== "NONE" && (
                <div className="rounded-md border border-[#F59E0B]/40 bg-[#F59E0B]/10 px-3 py-2 text-xs text-[#F59E0B]">
                  <div className="font-semibold">
                    {beginnerMode
                      ? "Why the system held back from guessing:"
                      : `Abstention Code: ${trace.abstention_reason}`}
                  </div>
                  <div className="text-muted-foreground mt-0.5">
                    TruthGuard fails closed whenever proof, effective dates, or document precedence cannot be confirmed.
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          {/* B.3 Interactive Decision Flow Graph + Right Inspector */}
          <div className="grid gap-6 lg:grid-cols-12">
            <Card className="lg:col-span-8">
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2">
                  <GitBranch className="h-4 w-4 text-[#AB6CE8]" />
                  Interactive 13-Stage Decision Pipeline
                </CardTitle>
                <CardDescription>
                  Click any node to inspect inputs, outputs, and why that stage passed, warned, or blocked the decision.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <DecisionFlowGraph
                  steps={trace.steps}
                  selectedStepKey={selectedStep?.stage_key ?? "USER_QUERY"}
                  onSelectStep={setSelectedStageKey}
                  beginnerMode={beginnerMode}
                />
              </CardContent>
            </Card>

            <Card className="lg:col-span-4 flex flex-col">
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm">Stage Inspector</CardTitle>
                  {selectedStep && <StatusBadge value={selectedStep.status} />}
                </div>
                <CardDescription>
                  {selectedStep
                    ? `Step ${selectedStep.step_order} of ${trace.steps.length} · ${selectedStep.stage_key}`
                    : "Select a stage on the graph"}
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4 text-xs flex-1 overflow-y-auto">
                {selectedStep && (
                  <>
                    <div>
                      <div className="font-semibold text-sm text-[#7E3AF2] dark:text-[#B299EB]">
                        {beginnerMode ? selectedStep.beginner_title : selectedStep.title}
                      </div>
                      <p className="mt-1.5 leading-relaxed text-foreground">
                        {beginnerMode ? selectedStep.simple_explanation : selectedStep.technical_explanation}
                      </p>
                    </div>

                    <div className="rounded-md border border-border bg-secondary/40 p-2.5">
                      <div className="text-muted-foreground font-medium">Backend Service</div>
                      <div className="font-mono text-[11px] mt-0.5">{selectedStep.service_name}</div>
                    </div>

                    <div>
                      <div className="font-semibold mb-1 text-muted-foreground">Inputs Used</div>
                      <pre className="rounded-md border border-[#AB6CE8]/25 bg-[#0A0B14] p-2 text-[11px] overflow-x-auto text-[#FBF7F6]">
                        {JSON.stringify(selectedStep.input_summary, null, 2)}
                      </pre>
                    </div>

                    <div>
                      <div className="font-semibold mb-1 text-muted-foreground">Observed Output</div>
                      <pre className="rounded-md border border-[#AB6CE8]/25 bg-[#0A0B14] p-2 text-[11px] overflow-x-auto text-[#FBF7F6]">
                        {JSON.stringify(selectedStep.output_summary, null, 2)}
                      </pre>
                    </div>

                    {selectedStep.source_references.length > 0 && (
                      <div>
                        <div className="font-semibold mb-1 text-muted-foreground">Source References</div>
                        <div className="flex flex-wrap gap-1">
                          {selectedStep.source_references.map((ref) => (
                            <Badge key={ref} variant="blue" className="font-mono text-[10px]">
                              {ref}
                            </Badge>
                          ))}
                        </div>
                      </div>
                    )}
                  </>
                )}
              </CardContent>
            </Card>
          </div>

          {/* B.4 Hybrid Retrieval & Graph RAG Breakdown */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <FileSearch className="h-4 w-4 text-[#67B8A1]" />
                Hybrid Retrieval & Graph RAG Scoring Breakdown
              </CardTitle>
              <CardDescription>
                Shows how each candidate evidence passage was ranked using TruthGuard's configured 5-signal formula (
                {Object.entries(trace.retrieval_weights || {})
                  .map(([k, v]) => `${k}: ${Math.round(v * 100)}%`)
                  .join(" · ") || "Semantic 40% · BM25 20% · Graph 15% · Authority 15% · Temporal 10%"}
                ).
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid gap-2 sm:grid-cols-5 text-xs">
                {RETRIEVAL_LABELS_BEGINNER.map((sig) => (
                  <div key={sig.key} className="rounded-md border border-border p-2.5 bg-secondary/30">
                    <div className="flex items-center justify-between font-semibold">
                      <span className="capitalize">{sig.key}</span>
                      <span className="font-mono" style={{ color: sig.color }}>
                        {Math.round((trace.retrieval_weights?.[sig.key] ?? sig.weight) * 100)}%
                      </span>
                    </div>
                    <div className="text-[11px] text-muted-foreground mt-1">
                      {beginnerMode ? sig.label : `Configured weight ${(trace.retrieval_weights?.[sig.key] ?? sig.weight).toFixed(2)}`}
                    </div>
                  </div>
                ))}
              </div>

              {retrievalChartData.length > 0 ? (
                <div className="h-60 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={retrievalChartData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                      <XAxis dataKey="name" tick={{ fontSize: 10, fill: "#94A3B8" }} />
                      <YAxis domain={[0, 100]} tick={{ fontSize: 10, fill: "#94A3B8" }} unit="%" />
                      <RechartsTooltip
                        contentStyle={{ backgroundColor: "#191927", borderColor: "rgba(171, 108, 232, 0.35)", color: "#FBF7F6", fontSize: "12px" }}
                      />
                      <Legend verticalAlign="top" height={28} />
                      <Bar dataKey="Semantic" fill="#AB6CE8" />
                      <Bar dataKey="Keyword" fill="#67B8A1" />
                      <Bar dataKey="Graph" fill="#B299EB" />
                      <Bar dataKey="Authority" fill="#03FF5A" />
                      <Bar dataKey="Temporal" fill="#F59E0B" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">
                  No passage retrieval vector candidates were linked to this verification record.
                </p>
              )}
            </CardContent>
          </Card>

          {/* B.5 Evidence Explorer + B.6 Claim Comparison Side-by-Side */}
          <div className="grid gap-6 lg:grid-cols-12">
            <Card className="lg:col-span-6">
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-[#22C55E]" />
                  Categorized Evidence Explorer ({trace.evidence.length})
                </CardTitle>
                <CardDescription>
                  Click any document reference to inspect the full Document Dossier and provenance chunk.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4 text-xs">
                {(
                  [
                    { key: "SUPPORTING", label: "Supporting Evidence", variant: "verified" as const },
                    { key: "CONTRADICTING", label: "Contradicting Evidence", variant: "contradicted" as const },
                    { key: "CONTEXTUAL", label: "Contextual / Background Evidence", variant: "blue" as const },
                    {
                      key: "REJECTED_OR_FLAGGED",
                      label: "Rejected / Injection-Flagged / Unverified",
                      variant: "partial" as const,
                    },
                  ] as const
                ).map((group) => {
                  const list = evidenceBuckets[group.key];
                  if (list.length === 0) return null;
                  return (
                    <div key={group.key} className="space-y-2">
                      <div className="flex items-center gap-2 font-semibold">
                        <Badge variant={group.variant}>{group.label}</Badge>
                        <span className="text-muted-foreground">({list.length})</span>
                      </div>
                      {list.map((ev, i) => (
                        <div key={ev.evidence_id ?? i} className="rounded-md border border-border bg-secondary/30 p-3 space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-foreground">
                              {ev.document_title || ev.filename || ev.document_id}
                            </span>
                            <div className="flex items-center gap-2">
                              {ev.page_number != null && <Badge variant="neutral">Page {ev.page_number}</Badge>}
                              {ev.document_id && (
                                <Link
                                  to={`/documents/${ev.document_id}`}
                                  className="inline-flex items-center gap-1 text-[#7E3AF2] dark:text-[#B299EB] hover:underline"
                                >
                                  Open Doc <ExternalLink className="h-3 w-3" />
                                </Link>
                              )}
                            </div>
                          </div>
                          <p className="text-muted-foreground leading-relaxed">
                            {ev.evidence_text || ev.excerpt}
                          </p>
                        </div>
                      ))}
                    </div>
                  );
                })}
                {trace.evidence.length === 0 && (
                  <p className="text-muted-foreground">No evidence passages persisted for this execution.</p>
                )}
              </CardContent>
            </Card>

            <Card className="lg:col-span-6">
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Brain className="h-4 w-4 text-[#AB6CE8]" />
                  Claim Comparison & Contradiction Analysis
                </CardTitle>
                <CardDescription>
                  Extracted claims paired across source documents to expose agreement, nuance, or direct numeric/modal
                  conflict.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                {trace.relationship_analysis.length > 0 ? (
                  trace.relationship_analysis.map((pair, idx) => {
                    const leftClaim = trace.claims.find(
                      (c) => c.claim_id === (pair.claim_a_id || pair.left_claim_id)
                    );
                    const rightClaim = trace.claims.find(
                      (c) => c.claim_id === (pair.claim_b_id || pair.right_claim_id)
                    );
                    return (
                      <div key={idx} className="rounded-md border border-border p-3 bg-secondary/30 space-y-2">
                        <div className="flex items-center justify-between">
                          <StatusBadge value={pair.comparison_type || "UNRESOLVED"} />
                          <span className="font-mono text-[10px] text-muted-foreground">
                            {pair.normalized_subject ? `${pair.normalized_subject}` : `Pair #${idx + 1}`}
                          </span>
                        </div>
                        <div className="grid gap-2 sm:grid-cols-2">
                          <div className="rounded border border-border bg-background/60 p-2">
                            <div className="text-[10px] text-muted-foreground">Claim A</div>
                            <div className="mt-0.5 text-foreground">
                              {pair.left_text || leftClaim?.claim_text || pair.claim_a_id || pair.left_claim_id}
                            </div>
                          </div>
                          <div className="rounded border border-border bg-background/60 p-2">
                            <div className="text-[10px] text-muted-foreground">Claim B</div>
                            <div className="mt-0.5 text-foreground">
                              {pair.right_text || rightClaim?.claim_text || pair.claim_b_id || pair.right_claim_id}
                            </div>
                          </div>
                        </div>
                        {(pair.rationale || pair.explanation) && (
                          <p className="text-muted-foreground">{pair.rationale || pair.explanation}</p>
                        )}
                      </div>
                    );
                  })
                ) : trace.claims.length > 0 ? (
                  trace.claims.map((c, idx) => (
                    <div key={c.claim_id ?? idx} className="rounded-md border border-border p-3 bg-secondary/30">
                      <div className="font-mono text-[10px] text-[#0F766E] dark:text-[#67B8A1]">
                        {c.subject} · {c.predicate} = {c.object_value}
                      </div>
                      <div className="mt-1 text-foreground">{c.claim_text}</div>
                    </div>
                  ))
                ) : (
                  <p className="text-muted-foreground">No structured claim pairs linked to this execution.</p>
                )}
              </CardContent>
            </Card>
          </div>

          {/* B.7 Temporal + B.8 Authority + B.9 Verification Checks */}
          <div className="grid gap-6 lg:grid-cols-3">
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-sm">
                  <Clock className="h-4 w-4 text-[#F59E0B]" />
                  Temporal Reasoning (Bitemporal Timeline)
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2.5 text-xs">
                {trace.temporal_checks.length === 0 ? (
                  <p className="text-muted-foreground">No temporal document checks logged.</p>
                ) : (
                  trace.temporal_checks.map((tc, idx) => (
                    <div key={idx} className="rounded-md border border-border p-2.5 bg-secondary/30 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold truncate">
                          {tc.document_title || tc.filename || tc.document_id || tc.claim_id}
                        </span>
                        <Badge variant={tc.applicable_on_date || tc.is_active || tc.status === "CURRENTLY_APPLICABLE" ? "verified" : "partial"}>
                          {tc.status || (tc.applicable_on_date || tc.is_active ? "ACTIVE" : "CHECKED")}
                        </Badge>
                      </div>
                      <div className="text-[11px] text-muted-foreground">
                        Valid Time: {tc.valid_from || tc.effective_date || tc.effective_from || "Unresolved"} → {tc.valid_to || "Present"}
                      </div>
                      {(tc.transaction_recorded_at || tc.recorded_at) && (
                        <div className="text-[11px] text-muted-foreground">
                          Transaction Time: {tc.transaction_recorded_at || tc.recorded_at}
                        </div>
                      )}
                      {(tc.rationale || tc.note) && <p className="text-[11px] text-foreground">{tc.rationale || tc.note}</p>}
                    </div>
                  ))
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-sm">
                  <Scale className="h-4 w-4 text-[#22C55E]" />
                  Authority & Precedence Hierarchy
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2.5 text-xs">
                {trace.authority_checks.length === 0 ? (
                  <p className="text-muted-foreground">No authority comparison records logged.</p>
                ) : (
                  trace.authority_checks.map((ac, idx) => (
                    <div key={idx} className="rounded-md border border-border p-2.5 bg-secondary/30 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold truncate">
                          {ac.pair || ac.document_title || ac.filename || ac.document_id}
                        </span>
                        <Badge variant={ac.winner || ac.is_resolved ? "verified" : "neutral"}>
                          {ac.winner || ac.winning_document_id
                            ? "Prevailing Authority"
                            : ac.outcome || `Rank ${ac.authority_rank ?? "?"}`}
                        </Badge>
                      </div>
                      {ac.document_type && (
                        <div className="text-[11px] text-muted-foreground">Type: {ac.document_type}</div>
                      )}
                      {(ac.rationale || ac.reason) && (
                        <p className="text-[11px] text-foreground">{ac.rationale || ac.reason}</p>
                      )}
                    </div>
                  ))
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-sm">
                  <ShieldAlert className="h-4 w-4 text-[#EF4444]" />
                  Verification & Abstention Checks
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2.5 text-xs">
                {trace.verification_checks.map((chk, idx) => (
                  <div key={idx} className="rounded-md border border-border p-2.5 bg-secondary/30 flex items-start gap-2">
                    {chk.status === "PASSED" ? (
                      <CheckCircle2 className="h-4 w-4 text-[#22C55E] shrink-0 mt-0.5" />
                    ) : chk.status === "FAILED" ? (
                      <AlertTriangle className="h-4 w-4 text-[#EF4444] shrink-0 mt-0.5" />
                    ) : (
                      <HelpCircle className="h-4 w-4 text-[#F59E0B] shrink-0 mt-0.5" />
                    )}
                    <div>
                      <div className="font-semibold">
                        {beginnerMode ? chk.simple_label || chk.check_name : chk.check_name}
                      </div>
                      <div className="text-[11px] text-muted-foreground mt-0.5">{chk.reason || chk.detail}</div>
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
