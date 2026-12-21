import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  FileSearch,
  FileText,
  GitCompare,
  Layers,
  MessageSquareText,
  Network,
  RefreshCw,
  ScrollText,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import {
  dashboardApi,
  documentsApi,
  healthApi,
  relationshipsApi,
  temporalApi,
  verificationReasoningApi,
} from "@/services/api";
import { formatDateTime } from "@/lib/utils";
import { Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Select } from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, ExecutionModeBadge, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

const SEMANTIC_COLORS: Record<string, string> = {
  VERIFIED: "#03FF5A",
  SUPPORTED: "#03FF5A",
  COMPLETED: "#67B8A1",
  CONTRADICTED: "#EF4444",
  FAILED: "#EF4444",
  TIMED_OUT: "#EF4444",
  PARTIALLY_SUPPORTED: "#F59E0B",
  HUMAN_REVIEW_REQUIRED: "#F59E0B",
  ABSTAINED: "#B299EB",
  UNRESOLVED: "#7A7499",
  RUNNING: "#AB6CE8",
  QUEUED: "#67B8A1",
  AMENDMENT_AFFECTED: "#AB6CE8",
};

const FALLBACK_COLORS = ["#AB6CE8", "#03FF5A", "#B299EB", "#67B8A1", "#F59E0B", "#EF4444", "#7A7499"];

const OVERVIEW_FEATURE_NAV = [
  { label: "Documents", desc: "Corpus & ingestion", to: "/documents", icon: FileText, accent: "text-[#7E3AF2] dark:text-[#AB6CE8]" },
  { label: "Ask & Verify", desc: "Q&A & proof", to: "/ask", icon: MessageSquareText, accent: "text-[#059669] dark:text-[#03FF5A]" },
  { label: "Conflicts", desc: "Contradictions", to: "/conflicts", icon: GitCompare, accent: "text-[#B45309] dark:text-[#FBBF24]" },
  { label: "Claims", desc: "Extracted rules", to: "/evidence-claims", icon: FileSearch, accent: "text-[#0F766E] dark:text-[#67B8A1]" },
  { label: "Graph", desc: "Conflict lineage", to: "/graph", icon: Network, accent: "text-[#7E3AF2] dark:text-[#B299EB]" },
  { label: "Timeline", desc: "Amendment dates", to: "/amendments", icon: Clock, accent: "text-[#7E3AF2] dark:text-[#AB6CE8]" },
  { label: "Ledger", desc: "Verdict history", to: "/verification", icon: ScrollText, accent: "text-[#059669] dark:text-[#03FF5A]" },
  { label: "AI Lab", desc: "Training & XAI", to: "/ai-lab/training", icon: Cpu, accent: "text-[#0F766E] dark:text-[#67B8A1]" },
];

const CHART_TOOLTIP_STYLE = {
  backgroundColor: "#191927",
  borderColor: "rgba(171, 108, 232, 0.35)",
  borderRadius: "0.6rem",
  color: "#FBF7F6",
  fontSize: "12px",
};

type DateWindow = "7d" | "30d" | "all";

function filterByDateWindow<T>(items: T[], getDate: (item: T) => string | null | undefined, window: DateWindow): T[] {
  if (window === "all") return items;
  const days = window === "7d" ? 7 : 30;
  const cutoff = Date.now() - days * 24 * 60 * 60 * 1000;
  return items.filter((item) => {
    const raw = getDate(item);
    if (!raw) return true;
    const ms = new Date(raw).getTime();
    return Number.isNaN(ms) || ms >= cutoff;
  });
}

function groupByDay<T>(items: T[], getDate: (item: T) => string | null | undefined): Array<{ date: string; count: number }> {
  const counts = new Map<string, number>();
  items.forEach((item) => {
    const raw = getDate(item);
    if (!raw) return;
    const day = raw.slice(0, 10);
    counts.set(day, (counts.get(day) ?? 0) + 1);
  });
  return Array.from(counts.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([date, count]) => ({ date, count }));
}

export function DashboardPage() {
  const [dateWindow, setDateWindow] = useState<DateWindow>("all");

  const summaryQuery = useQuery({
    queryKey: ["dashboard-summary"],
    queryFn: ({ signal }) => dashboardApi.getSummary(signal),
    refetchInterval: 20_000,
  });

  const healthQuery = useQuery({
    queryKey: ["backend-health"],
    queryFn: ({ signal }) => healthApi.getHealth(signal),
    retry: false,
  });

  const readyQuery = useQuery({
    queryKey: ["backend-readiness"],
    queryFn: ({ signal }) => healthApi.getReadiness(signal),
    retry: false,
  });

  const docsQuery = useQuery({
    queryKey: ["dashboard-docs-sample"],
    queryFn: ({ signal }) => documentsApi.list({ limit: 100, include_archived: true }, signal),
  });

  const amendmentsQuery = useQuery({
    queryKey: ["dashboard-amendments-sample"],
    queryFn: ({ signal }) => temporalApi.listAmendments({ limit: 100 }, signal),
  });

  const conflictsQuery = useQuery({
    queryKey: ["dashboard-conflicts-sample"],
    queryFn: ({ signal }) => relationshipsApi.list({ relationship_type: "CONTRADICTS", limit: 100 }, signal),
  });

  const verificationsQuery = useQuery({
    queryKey: ["dashboard-verifications-sample"],
    queryFn: ({ signal }) => verificationReasoningApi.listVerifications({ limit: 100 }, signal),
  });

  const reasoningQuery = useQuery({
    queryKey: ["dashboard-reasoning-sample"],
    queryFn: ({ signal }) => verificationReasoningApi.listReasoning({ limit: 100 }, signal),
  });

  const {
    ingestionSeries,
    conflictTrendSeries,
    amendmentSeries,
    confidenceSeries,
    temporalDistSeries,
    failedDocsCount,
    verifiedCount,
    abstainedCount,
    contradictedCount,
  } = useMemo(() => {
    const docs = filterByDateWindow(docsQuery.data?.items ?? [], (d) => d.created_at, dateWindow);
    const ams = filterByDateWindow(amendmentsQuery.data?.items ?? [], (a) => a.effective_date, dateWindow);
    const rels = filterByDateWindow(conflictsQuery.data?.items ?? [], (r) => r.created_at, dateWindow);
    const vers = filterByDateWindow(verificationsQuery.data?.items ?? [], (v) => v.created_at, dateWindow);
    const rsns = filterByDateWindow(reasoningQuery.data?.items ?? [], (r) => r.created_at, dateWindow);

    const ingestionSeries = groupByDay(docs, (d) => d.created_at);
    const amendmentSeries = groupByDay(ams, (a) => a.effective_date);

    const contradictedVers = vers.filter((v) => v.decision === "CONTRADICTED");
    const conflictDayMap = new Map<string, { date: string; relationships: number; verifications: number }>();
    rels.forEach((r) => {
      const day = r.created_at.slice(0, 10);
      const entry = conflictDayMap.get(day) ?? { date: day, relationships: 0, verifications: 0 };
      entry.relationships += 1;
      conflictDayMap.set(day, entry);
    });
    contradictedVers.forEach((v) => {
      const day = v.created_at.slice(0, 10);
      const entry = conflictDayMap.get(day) ?? { date: day, relationships: 0, verifications: 0 };
      entry.verifications += 1;
      conflictDayMap.set(day, entry);
    });
    const conflictTrendSeries = Array.from(conflictDayMap.values()).sort((a, b) =>
      a.date.localeCompare(b.date)
    );

    const confidenceSeries = rsns
      .slice()
      .reverse()
      .slice(-15)
      .map((r, i) => ({
        run: `#${i + 1}`,
        confidencePct: Math.round((r.ai_confidence ?? 0) * 100),
        classification: r.classification,
      }));

    const flagCounts = new Map<string, number>();
    ams.forEach((a) => {
      if (!a.flags.length) {
        flagCounts.set("CLEAN", (flagCounts.get("CLEAN") ?? 0) + 1);
      } else {
        a.flags.forEach((f) => flagCounts.set(f, (flagCounts.get(f) ?? 0) + 1));
      }
    });
    const temporalDistSeries = Array.from(flagCounts.entries()).map(([label, count]) => ({
      label,
      count,
    }));

    const breakdown = summaryQuery.data?.verification_breakdown ?? [];
    const lookup = (label: string) => breakdown.find((b) => b.label === label)?.count ?? 0;

    return {
      ingestionSeries,
      conflictTrendSeries,
      amendmentSeries,
      confidenceSeries,
      temporalDistSeries,
      failedDocsCount: (docsQuery.data?.items ?? []).filter((d) => d.status === "FAILED").length,
      verifiedCount: lookup("VERIFIED"),
      abstainedCount: lookup("ABSTAINED"),
      contradictedCount:
        summaryQuery.data?.canonical_counts?.detected_conflicts ??
        Math.max(lookup("CONTRADICTED"), conflictsQuery.data?.total ?? 0),
    };
  }, [
    docsQuery.data,
    amendmentsQuery.data,
    conflictsQuery.data,
    verificationsQuery.data,
    reasoningQuery.data,
    summaryQuery.data,
    dateWindow,
  ]);

  if (summaryQuery.isLoading) {
    return <LoadingPanel label="Loading live telemetry from TruthGuard database..." />;
  }
  if (summaryQuery.error) {
    return <ErrorBanner error={summaryQuery.error} onRetry={() => void summaryQuery.refetch()} />;
  }
  const data = summaryQuery.data;
  if (!data) return null;

  const processedDocs = Math.max(0, data.total_documents - failedDocsCount);

  const kpis = [
    {
      label: "Total Documents",
      value: data.total_documents,
      icon: FileText,
      sub: `${data.archived_documents} archived · ${data.injection_flagged_documents} injection-flagged`,
      tone: "text-[#7E3AF2] dark:text-[#AB6CE8] bg-[#AB6CE8]/15",
      to: "/documents",
    },
    {
      label: "Processed Documents",
      value: processedDocs,
      icon: CheckCircle2,
      sub: `${data.total_evidence} evidence spans indexed`,
      tone: "text-[#15803D] dark:text-[#03FF5A] bg-[#03FF5A]/12",
      to: "/documents",
    },
    {
      label: "Extracted Claims",
      value: data.total_claims,
      icon: Layers,
      sub: "Normalized & provenance-linked",
      tone: "text-[#0F766E] dark:text-[#67B8A1] bg-[#67B8A1]/15",
      to: "/evidence-claims",
    },
    {
      label: "Detected Conflicts",
      value: contradictedCount,
      icon: GitCompare,
      sub: data.canonical_counts
        ? `${data.canonical_counts.actual_contradictions} contradictions · ${data.canonical_counts.temporal_conflicts} temporal · ${data.pending_reviews} pending reviews`
        : `${data.pending_reviews} pending review cases`,
      tone: "text-[#B91C1C] dark:text-[#F87171] bg-[#EF4444]/15",
      to: "/conflicts",
    },
    {
      label: "Active Amendments",
      value: data.total_amendments,
      icon: Clock,
      sub: `${data.flagged_amendments} flagged for review`,
      tone: "text-[#7E3AF2] dark:text-[#B299EB] bg-[#AB6CE8]/15",
      to: "/amendments",
    },
    {
      label: "Verified Claims / Runs",
      value: verifiedCount,
      icon: ShieldCheck,
      sub: `${data.total_verifications} total verification runs`,
      tone: "text-[#15803D] dark:text-[#03FF5A] bg-[#03FF5A]/12",
      to: "/verification",
    },
    {
      label: "Abstained Queries",
      value: abstainedCount,
      icon: ShieldAlert,
      sub: `${data.total_reasoning_runs} AI reasoning runs`,
      tone: "text-[#5B4E80] dark:text-[#B299EB] bg-[#B299EB]/15",
      to: "/verification",
    },
    {
      label: "Processing Failures",
      value: failedDocsCount + data.failed_workflows,
      icon: XCircle,
      sub: `${failedDocsCount} docs · ${data.failed_workflows} workflows`,
      tone: "text-[#B91C1C] dark:text-[#F87171] bg-[#EF4444]/15",
      to: "/workflows",
    },
  ];

  const dbCheck = readyQuery.data?.checks.find((c) => c.name === "database");
  const storageCheck = readyQuery.data?.checks.find((c) => c.name === "storage");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight">Executive Operations Overview</h1>
          <p className="text-xs sm:text-sm text-muted-foreground">
            Real-time document intelligence, provenance safety, temporal lineage, and conflict telemetry
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Select
            value={dateWindow}
            onChange={(e) => setDateWindow(e.target.value as DateWindow)}
            className="w-36 h-8 text-xs"
            aria-label="Chart date range filter"
          >
            <option value="all">All Time</option>
            <option value="30d">Last 30 Days</option>
            <option value="7d">Last 7 Days</option>
          </Select>
          <ExecutionModeBadge label={data.execution_mode_label} />
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              void summaryQuery.refetch();
              void healthQuery.refetch();
              void readyQuery.refetch();
            }}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
          <Link to="/documents">
            <Button size="sm">Upload Documents</Button>
          </Link>
        </div>
      </div>

      {/* Compact Floating Feature Navigation */}
      <nav aria-label="Floating feature navigation">
        <Card className="p-3 dark:border-[#AB6CE8]/28">
          <div className="grid gap-2 grid-cols-2 sm:grid-cols-4 lg:grid-cols-8">
            {OVERVIEW_FEATURE_NAV.map((item) => {
              const Icon = item.icon;
              return (
                <Link
                  key={item.to}
                  to={item.to}
                  className="group flex items-center gap-2.5 rounded-lg border border-transparent bg-secondary/50 dark:bg-[#151520] px-2.5 py-2 transition-all hover:border-[#AB6CE8]/45 hover:bg-card"
                >
                  <span className={`shrink-0 ${item.accent}`}>
                    <Icon className="h-4 w-4" />
                  </span>
                  <span className="min-w-0 flex flex-col">
                    <span className="text-xs font-semibold text-foreground truncate group-hover:text-[#059669] dark:group-hover:text-[#03FF5A] transition-colors">
                      {item.label}
                    </span>
                    <span className="text-[10px] text-muted-foreground truncate">
                      {item.desc}
                    </span>
                  </span>
                </Link>
              );
            })}
          </div>
        </Card>
      </nav>

      {data.injection_flagged_documents > 0 && (
        <Card className="border-[#F59E0B]/40 bg-[#F59E0B]/10 p-3.5 flex items-center gap-3 text-xs sm:text-sm">
          <AlertTriangle className="h-4 w-4 text-[#F59E0B] shrink-0" />
          <span>
            <strong>{data.injection_flagged_documents}</strong> document(s) carry prompt-injection markers. Deterministic abstention gates enforce fail-closed isolation.
          </span>
        </Card>
      )}

      {/* 8 KPI Cards */}
      <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
        {kpis.map((kpi) => {
          const Icon = kpi.icon;
          return (
            <Link key={kpi.label} to={kpi.to} className="block group">
              <Card className="h-full hover:border-primary/40 transition-colors">
                <CardContent className="p-4 flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-xs font-medium text-muted-foreground">{kpi.label}</p>
                    <p className="text-2xl font-bold tabular-nums mt-1 group-hover:text-primary transition-colors">
                      {kpi.value}
                    </p>
                    <p className="text-[11px] text-muted-foreground mt-1 truncate">{kpi.sub}</p>
                  </div>
                  <div className={`p-2 rounded-md shrink-0 ${kpi.tone}`}>
                    <Icon className="h-4 w-4" />
                  </div>
                </CardContent>
              </Card>
            </Link>
          );
        })}
      </div>

      {/* Charts Grid */}
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Document Ingestion Over Time</CardTitle>
            <CardDescription>Daily uploaded documents across active and archived corpus</CardDescription>
          </CardHeader>
          <CardContent className="h-64">
            {ingestionSeries.length === 0 ? (
              <EmptyState title="No ingestion data" description="Upload documents to populate ingestion velocity." />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={ingestionSeries}>
                  <defs>
                    <linearGradient id="ingestGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#AB6CE8" stopOpacity={0.38} />
                      <stop offset="95%" stopColor="#AB6CE8" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.14} />
                  <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                  <Area type="monotone" dataKey="count" name="Documents" stroke="#AB6CE8" fill="url(#ingestGrad)" strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Verification Outcomes</CardTitle>
            <CardDescription>Distribution across deterministic abstention gate verdicts</CardDescription>
          </CardHeader>
          <CardContent className="h-64">
            {data.verification_breakdown.length === 0 ? (
              <EmptyState title="No verification runs yet" description="Run a verification evaluation to inspect verdict distributions." />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={data.verification_breakdown}
                    dataKey="count"
                    nameKey="label"
                    innerRadius={52}
                    outerRadius={82}
                    paddingAngle={3}
                  >
                    {data.verification_breakdown.map((entry, idx) => (
                      <Cell
                        key={entry.label}
                        fill={SEMANTIC_COLORS[entry.label] || FALLBACK_COLORS[idx % FALLBACK_COLORS.length]}
                      />
                    ))}
                  </Pie>
                  <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                </PieChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Conflict Detection Trends</CardTitle>
            <CardDescription>Contradictory relationships and confirmed contradictions by date</CardDescription>
          </CardHeader>
          <CardContent className="h-64">
            {conflictTrendSeries.length === 0 ? (
              <EmptyState title="No conflict events in window" description="Detected CONTRADICTS edges and contradictions will plot here." />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={conflictTrendSeries}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.15} />
                  <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                  <Bar dataKey="relationships" name="Graph Contradictions" fill="#EF4444" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="verifications" name="Gate Contradicted" fill="#F59E0B" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Amendment Activity Timeline</CardTitle>
            <CardDescription>Effective dates of extracted statutory and policy amendments</CardDescription>
          </CardHeader>
          <CardContent className="h-64">
            {amendmentSeries.length === 0 ? (
              <EmptyState title="No dated amendments" description="Amendments with effective dates will populate the timeline." />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={amendmentSeries}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.15} />
                  <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                  <Bar dataKey="count" name="Amendments" fill="#B299EB" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Document Processing &amp; Workflow Status</CardTitle>
            <CardDescription>Durable background execution status across pipelines</CardDescription>
          </CardHeader>
          <CardContent className="h-64">
            {data.workflow_status_breakdown.length === 0 ? (
              <EmptyState title="No workflows executed" description="Process uploaded documents to inspect pipeline stage health." />
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data.workflow_status_breakdown}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.15} />
                  <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                  <Bar dataKey="count" name="Workflows" radius={[4, 4, 0, 0]}>
                    {data.workflow_status_breakdown.map((item, idx) => (
                      <Cell
                        key={item.label}
                        fill={SEMANTIC_COLORS[item.label] || FALLBACK_COLORS[idx % FALLBACK_COLORS.length]}
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Verification Confidence &amp; Temporal Flag Distribution</CardTitle>
            <CardDescription>Recent AI confidence percentages and amendment resolution flags</CardDescription>
          </CardHeader>
          <CardContent className="h-64 grid grid-cols-1 md:grid-cols-2 gap-3">
            <div className="h-full min-h-[190px]">
              {confidenceSeries.length === 0 ? (
                <div className="h-full flex items-center justify-center text-xs text-muted-foreground border rounded-md border-dashed">
                  No reasoning runs yet
                </div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={confidenceSeries}>
                    <CartesianGrid strokeDasharray="3 3" opacity={0.15} />
                    <XAxis dataKey="run" tick={{ fontSize: 10 }} />
                    <YAxis domain={[0, 100]} tick={{ fontSize: 10 }} />
                    <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                    <Area type="monotone" dataKey="confidencePct" name="Confidence %" stroke="#03FF5A" fill="#03FF5A" fillOpacity={0.14} />
                  </AreaChart>
                </ResponsiveContainer>
              )}
            </div>
            <div className="h-full min-h-[190px]">
              {temporalDistSeries.length === 0 ? (
                <div className="h-full flex items-center justify-center text-xs text-muted-foreground border rounded-md border-dashed">
                  No amendment flags recorded
                </div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={temporalDistSeries} layout="vertical">
                    <CartesianGrid strokeDasharray="3 3" opacity={0.15} />
                    <XAxis type="number" allowDecimals={false} tick={{ fontSize: 10 }} />
                    <YAxis dataKey="label" type="category" width={92} tick={{ fontSize: 9 }} />
                    <Tooltip contentStyle={CHART_TOOLTIP_STYLE} />
                    <Bar dataKey="count" name="Amendments" fill="#AB6CE8" radius={[0, 4, 4, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </div>
          </CardContent>
        </Card>
      </div>

      {/* System Health & Corpus Breakdown */}
      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>System Health &amp; Service Telemetry</CardTitle>
            <CardDescription>
              Direct status from /health and /api/v1/health/ready (no synthetic status fallbacks)
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
            <div className="rounded-lg border p-3 space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground font-medium">Backend API</span>
                <Badge variant={healthQuery.isError ? "contradicted" : "verified"}>
                  {healthQuery.isError ? "Unavailable" : healthQuery.data?.status === "ok" ? "Online" : "Checking"}
                </Badge>
              </div>
              <div className="text-[11px] text-muted-foreground">
                v{healthQuery.data?.version || "—"} · {healthQuery.data?.environment || "—"}
              </div>
            </div>

            <div className="rounded-lg border p-3 space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground font-medium flex items-center gap-1">
                  <Database className="h-3.5 w-3.5" /> SQLite / SQL DB
                </span>
                <Badge variant={dbCheck?.healthy ? "verified" : readyQuery.isError ? "contradicted" : "neutral"}>
                  {dbCheck ? (dbCheck.healthy ? "Healthy" : "Unhealthy") : "Unavailable"}
                </Badge>
              </div>
              <div className="text-[11px] text-muted-foreground truncate">
                {dbCheck?.detail || "Check failed"}
              </div>
            </div>

            <div className="rounded-lg border p-3 space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground font-medium">Document Storage</span>
                <Badge variant={storageCheck?.healthy ? "verified" : readyQuery.isError ? "contradicted" : "neutral"}>
                  {storageCheck ? (storageCheck.healthy ? "Ready" : "Error") : "Unavailable"}
                </Badge>
              </div>
              <div className="text-[11px] text-muted-foreground truncate">
                {storageCheck?.detail || "Unavailable"}
              </div>
            </div>

            <div className="rounded-lg border p-3 space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground font-medium">LLM Provider</span>
                <Badge variant="violet">{healthQuery.data?.execution_mode_label || "—"}</Badge>
              </div>
              <div className="text-[11px] text-muted-foreground truncate">
                {healthQuery.data?.llm_model || "Not reported"}
              </div>
            </div>

            <div className="rounded-lg border p-3 space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground font-medium">RAG Embeddings</span>
                <Badge variant="cyan">Configured</Badge>
              </div>
              <div className="text-[11px] text-muted-foreground truncate">
                {healthQuery.data?.embedding_model || "Not exposed"}
              </div>
            </div>

            <div className="rounded-lg border p-3 space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground font-medium flex items-center gap-1">
                  <Network className="h-3.5 w-3.5" /> Graph Cache
                </span>
                <Badge variant="blue">Rebuildable</Badge>
              </div>
              <div className="text-[11px] text-muted-foreground truncate">
                Last probe: {formatDateTime(readyQuery.data?.timestamp || healthQuery.data?.timestamp)}
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Document Classification Mix</CardTitle>
            <CardDescription>Classified corpus breakdown</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {data.document_type_breakdown.length === 0 ? (
              <p className="text-xs text-muted-foreground py-4 text-center">No documents ingested.</p>
            ) : (
              data.document_type_breakdown.map((item) => (
                <div key={item.label} className="flex items-center justify-between text-xs border-b border-border/60 pb-1.5 last:border-none">
                  <span className="font-mono text-[11px]">{item.label}</span>
                  <span className="font-semibold tabular-nums">{item.count}</span>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      {/* Recent Activity Feeds */}
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle>Recent Verification Runs</CardTitle>
              <CardDescription>Latest abstention gate decisions</CardDescription>
            </div>
            <Link to="/verification" className="text-xs text-primary hover:underline">
              Open Workspace
            </Link>
          </CardHeader>
          <CardContent className="space-y-2.5">
            {data.recent_verifications.length === 0 ? (
              <p className="text-xs text-muted-foreground py-4 text-center">No verifications executed yet.</p>
            ) : (
              data.recent_verifications.map((item) => (
                <Link
                  key={item.verification_id}
                  to={`/verification?id=${item.verification_id}`}
                  className="flex items-start justify-between gap-3 rounded-md border p-3 text-xs hover:border-primary/40 transition-colors"
                >
                  <div className="space-y-1 min-w-0">
                    <p className="font-medium truncate">{item.query}</p>
                    <p className="text-[11px] text-muted-foreground">
                      {formatDateTime(item.created_at)}
                      {item.primary_abstention_reason ? ` · ${item.primary_abstention_reason}` : ""}
                    </p>
                  </div>
                  <StatusBadge value={item.decision} />
                </Link>
              ))
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle>Recent Uploads, Amendments &amp; Workflows</CardTitle>
              <CardDescription>Latest documents, amendments, and pipeline runs</CardDescription>
            </div>
            <Link to="/documents" className="text-xs text-primary hover:underline">
              All Documents
            </Link>
          </CardHeader>
          <CardContent className="space-y-2.5">
            {(docsQuery.data?.items ?? []).slice(0, 3).map((doc) => (
              <Link
                key={doc.document_id}
                to={`/documents/${doc.document_id}`}
                className="flex items-center justify-between gap-3 rounded-md border p-2.5 text-xs hover:border-primary/40 transition-colors"
              >
                <div className="min-w-0">
                  <div className="font-medium truncate">{doc.filename}</div>
                  <div className="text-[11px] text-muted-foreground">
                    {doc.document_type} · {doc.claim_count} claims · {formatDateTime(doc.created_at)}
                  </div>
                </div>
                <StatusBadge value={doc.status} />
              </Link>
            ))}

            {(amendmentsQuery.data?.items ?? []).slice(0, 2).map((am) => (
              <Link
                key={am.amendment_id}
                to="/amendments"
                className="flex items-center justify-between gap-3 rounded-md border p-2.5 text-xs hover:border-primary/40 transition-colors"
              >
                <div className="min-w-0">
                  <div className="font-medium truncate">
                    Amendment ({am.operation}): {am.amendment_filename} → {am.target_document_ref || "Unresolved"}
                  </div>
                  <div className="text-[11px] text-muted-foreground">
                    Effective {am.effective_date || "missing"} · Clause {am.target_clause || am.scope}
                  </div>
                </div>
                <Badge variant={am.flags.length ? "partial" : "verified"}>
                  {am.flags.length ? am.flags[0] : "VALID"}
                </Badge>
              </Link>
            ))}

            {data.recent_workflows.slice(0, 2).map((wf) => (
              <Link
                key={wf.workflow_id}
                to="/workflows"
                className="flex items-center justify-between gap-3 rounded-md border p-2.5 text-xs hover:border-primary/40 transition-colors"
              >
                <div className="min-w-0">
                  <div className="font-medium truncate">{wf.workflow_type}</div>
                  <div className="text-[11px] text-muted-foreground">
                    {wf.current_stage || "Completed"} · {wf.progress_pct}% · {formatDateTime(wf.created_at)}
                  </div>
                </div>
                <StatusBadge value={wf.status} />
              </Link>
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
