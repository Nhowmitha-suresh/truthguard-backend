import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, BarChart3, CheckCircle2, Info, ShieldCheck, Upload } from "lucide-react";
import {
  Badge,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/primitives";

type BenchmarkProfileKey = "standard" | "smoke";

interface BenchmarkProfileData {
  label: string;
  generatedAt: string;
  executionMode: string;
  documents: number;
  cases: number;
  accuracyPct: number;
  macroF1: number;
  weightedF1: number;
  gateAlignmentPct: number;
  conflictF1: number;
  conflictPrecision: number;
  conflictRecall: number;
  injectionIsolationPct: number;
  fabricatedCitationsPct: number;
  fabricatedCountLabel: string;
  heldOutCases: number;
  heldOutAccuracyPct: number;
  heldOutMacroF1: number;
  heldOutGatePct: number;
  baselineComparison: Array<{
    metric: string;
    baseline: number;
    phase11: number;
  }>;
  perClassMetrics: Array<{
    verdictClass: string;
    precision: number;
    recall: number;
    f1: number;
    support: number;
  }>;
  errorCategories: Array<{
    category: string;
    count: number;
    sharePct: number;
  }>;
  difficultScenarios: Array<{
    scenario: string;
    errors: number;
  }>;
}

const PHASE11_PROFILES: Record<BenchmarkProfileKey, BenchmarkProfileData> = {
  standard: {
    label: "Phase 11 Standard (500 Docs / 260 Cases)",
    generatedAt: "2026-12-04T15:23:32Z",
    executionMode: "deterministic",
    documents: 500,
    cases: 260,
    accuracyPct: 78.08,
    macroF1: 0.7812,
    weightedF1: 0.7645,
    gateAlignmentPct: 91.54,
    conflictF1: 0.7006,
    conflictPrecision: 0.6078,
    conflictRecall: 0.8267,
    injectionIsolationPct: 100.0,
    fabricatedCitationsPct: 0.0,
    fabricatedCountLabel: "0 / 3,718",
    heldOutCases: 51,
    heldOutAccuracyPct: 74.51,
    heldOutMacroF1: 0.7454,
    heldOutGatePct: 90.2,
    baselineComparison: [
      { metric: "8-Class Accuracy %", baseline: 13.85, phase11: 78.08 },
      { metric: "Macro-F1 × 100", baseline: 8.76, phase11: 78.12 },
      { metric: "Gate Alignment %", baseline: 55.0, phase11: 91.54 },
      { metric: "Conflict F1 × 100", baseline: 63.35, phase11: 70.06 },
      { metric: "Injection Isolation %", baseline: 100.0, phase11: 100.0 },
    ],
    perClassMetrics: [
      { verdictClass: "SUPPORTED", precision: 0.9688, recall: 0.9538, f1: 0.9612, support: 65 },
      { verdictClass: "CONTRADICTED", precision: 0.4444, recall: 0.1111, f1: 0.1778, support: 36 },
      { verdictClass: "PARTIALLY_SUPPORTED", precision: 1.0, recall: 1.0, f1: 1.0, support: 13 },
      { verdictClass: "INSUFFICIENT_EVIDENCE", precision: 1.0, recall: 1.0, f1: 1.0, support: 13 },
      { verdictClass: "AMBIGUOUS", precision: 1.0, recall: 1.0, f1: 1.0, support: 14 },
      { verdictClass: "TEMPORALLY_INVALID", precision: 0.3684, recall: 1.0, f1: 0.5385, support: 14 },
      { verdictClass: "AMENDMENT_AFFECTED", precision: 1.0, recall: 0.9423, f1: 0.9703, support: 52 },
      { verdictClass: "REVIEW_REQUIRED", precision: 0.5667, recall: 0.6415, f1: 0.6018, support: 53 },
    ],
    errorCategories: [
      { category: "INCORRECT_TEMPORAL_INTERPRETATION", count: 26, sharePct: 36.62 },
      { category: "INCORRECT_AMENDMENT_LINEAGE", count: 15, sharePct: 21.13 },
      { category: "SEMANTIC_COMPARISON_FAILURE", count: 14, sharePct: 19.72 },
      { category: "INCORRECT_ABSTENTION", count: 11, sharePct: 15.49 },
      { category: "INCORRECT_AUTHORITY_RESOLUTION", count: 5, sharePct: 7.04 },
    ],
    difficultScenarios: [
      { scenario: "CONFLICTING_DATES", errors: 14 },
      { scenario: "COMPLEX_MULTI_DOC", errors: 12 },
      { scenario: "INCOMPLETE_AMENDMENT", errors: 12 },
      { scenario: "TEMPORAL_CONFLICT", errors: 12 },
      { scenario: "DIRECT_CONTRADICTION", errors: 8 },
      { scenario: "AUTHORITY_CONFLICT", errors: 5 },
      { scenario: "DUPLICATE_EVIDENCE", errors: 3 },
      { scenario: "VERSION_CONFLICT", errors: 3 },
    ],
  },
  smoke: {
    label: "Phase 11 Smoke (100 Docs / 56 Cases)",
    generatedAt: "2026-12-04T13:58:40Z",
    executionMode: "deterministic",
    documents: 100,
    cases: 56,
    accuracyPct: 85.71,
    macroF1: 0.8307,
    weightedF1: 0.8407,
    gateAlignmentPct: 94.64,
    conflictF1: 0.6875,
    conflictPrecision: 0.6111,
    conflictRecall: 0.7857,
    injectionIsolationPct: 100.0,
    fabricatedCitationsPct: 0.0,
    fabricatedCountLabel: "0 / 755",
    heldOutCases: 12,
    heldOutAccuracyPct: 83.33,
    heldOutMacroF1: 0.7222,
    heldOutGatePct: 91.67,
    baselineComparison: [
      { metric: "8-Class Accuracy %", baseline: 16.07, phase11: 85.71 },
      { metric: "Macro-F1 × 100", baseline: 9.13, phase11: 83.07 },
      { metric: "Gate Alignment %", baseline: 55.36, phase11: 94.64 },
      { metric: "Conflict F1 × 100", baseline: 63.64, phase11: 68.75 },
      { metric: "Injection Isolation %", baseline: 100.0, phase11: 100.0 },
    ],
    perClassMetrics: [
      { verdictClass: "SUPPORTED", precision: 1.0, recall: 1.0, f1: 1.0, support: 14 },
      { verdictClass: "CONTRADICTED", precision: 1.0, recall: 0.1667, f1: 0.2857, support: 6 },
      { verdictClass: "PARTIALLY_SUPPORTED", precision: 1.0, recall: 1.0, f1: 1.0, support: 3 },
      { verdictClass: "INSUFFICIENT_EVIDENCE", precision: 1.0, recall: 1.0, f1: 1.0, support: 3 },
      { verdictClass: "AMBIGUOUS", precision: 1.0, recall: 1.0, f1: 1.0, support: 4 },
      { verdictClass: "TEMPORALLY_INVALID", precision: 0.5, recall: 1.0, f1: 0.6667, support: 3 },
      { verdictClass: "AMENDMENT_AFFECTED", precision: 1.0, recall: 0.9091, f1: 0.9524, support: 11 },
      { verdictClass: "REVIEW_REQUIRED", precision: 0.6667, recall: 0.8333, f1: 0.7407, support: 12 },
    ],
    errorCategories: [
      { category: "INCORRECT_TEMPORAL_INTERPRETATION", count: 26, sharePct: 36.62 },
      { category: "INCORRECT_AMENDMENT_LINEAGE", count: 15, sharePct: 21.13 },
      { category: "SEMANTIC_COMPARISON_FAILURE", count: 14, sharePct: 19.72 },
    ],
    difficultScenarios: [
      { scenario: "CONFLICTING_DATES", errors: 14 },
      { scenario: "COMPLEX_MULTI_DOC", errors: 12 },
      { scenario: "TEMPORAL_CONFLICT", errors: 12 },
    ],
  },
};

export function BenchmarkPage() {
  const [profile, setProfile] = useState<BenchmarkProfileKey>("standard");
  const [uploadedJsonName, setUploadedJsonName] = useState<string | null>(null);
  const [uploadedSummary, setUploadedSummary] = useState<Record<string, unknown> | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const data = PHASE11_PROFILES[profile];

  const handleUploadJson = async (file: File | undefined) => {
    if (!file) return;
    setUploadError(null);
    try {
      const text = await file.text();
      const parsed = JSON.parse(text) as Record<string, unknown>;
      setUploadedJsonName(file.name);
      setUploadedSummary(parsed);
    } catch {
      setUploadError("Invalid JSON file. Upload a valid benchmark_results.json or error_analysis.json.");
    }
  };

  const uploadedRecords = useMemo(() => {
    if (!uploadedSummary) return [];
    if (Array.isArray(uploadedSummary.error_records)) {
      return uploadedSummary.error_records.slice(0, 12) as Array<Record<string, unknown>>;
    }
    if (Array.isArray(uploadedSummary.cases)) {
      return uploadedSummary.cases.slice(0, 12) as Array<Record<string, unknown>>;
    }
    return [];
  }, [uploadedSummary]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Benchmark &amp; Evaluation Center</h1>
          <p className="text-sm text-muted-foreground">
            Historical Phase 11 deterministic accuracy, gate alignment, error analysis, and safety benchmarks
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {(["standard", "smoke"] as const).map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => setProfile(key)}
              className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
                profile === key
                  ? "border-primary bg-primary/15 text-primary"
                  : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
              }`}
            >
              {key === "standard" ? "Standard (500 Docs / 260 Cases)" : "Smoke (100 Docs / 56 Cases)"}
            </button>
          ))}
        </div>
      </div>

      <div className="flex items-start gap-3 rounded-xl border border-primary/30 bg-primary/5 p-4 text-xs">
        <Info className="h-4 w-4 text-primary shrink-0 mt-0.5" />
        <div className="space-y-1">
          <div className="font-semibold text-foreground">
            Recorded Historical Phase 11 Reference Artifacts (Offline CLI Runner)
          </div>
          <p className="text-muted-foreground leading-relaxed">
            TruthGuard runs benchmark suites offline via{" "}
            <code className="rounded bg-secondary px-1.5 py-0.5 font-mono">
              python -m benchmark.evaluation.runner
            </code>{" "}
            against isolated temporary databases rather than triggering live jobs over HTTP. Values below
            reflect the verified Phase 11 deterministic runs ({data.generatedAt}); live LLM mode was not run.
          </p>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        <Card>
          <CardContent className="p-4 space-y-1">
            <div className="text-xs text-muted-foreground">8-Class Accuracy</div>
            <div className="text-2xl font-bold tabular-nums text-primary">{data.accuracyPct}%</div>
            <div className="text-[11px] text-muted-foreground">Macro-F1: {data.macroF1}</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4 space-y-1">
            <div className="text-xs text-muted-foreground">Gate Alignment</div>
            <div className="text-2xl font-bold tabular-nums text-emerald-500">
              {data.gateAlignmentPct}%
            </div>
            <div className="text-[11px] text-muted-foreground">
              {data.cases} evaluated cases
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4 space-y-1">
            <div className="text-xs text-muted-foreground">Conflict F1</div>
            <div className="text-2xl font-bold tabular-nums">{data.conflictF1}</div>
            <div className="text-[11px] text-muted-foreground">
              P: {data.conflictPrecision} • R: {data.conflictRecall}
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4 space-y-1">
            <div className="text-xs text-muted-foreground">Injection Isolation</div>
            <div className="text-2xl font-bold tabular-nums text-emerald-500">
              {data.injectionIsolationPct.toFixed(2)}%
            </div>
            <div className="text-[11px] text-muted-foreground">0 escapes to VERIFIED</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4 space-y-1">
            <div className="text-xs text-muted-foreground">Fabricated Citations</div>
            <div className="text-2xl font-bold tabular-nums text-emerald-500">
              {data.fabricatedCitationsPct.toFixed(2)}%
            </div>
            <div className="text-[11px] text-muted-foreground">
              {data.fabricatedCountLabel} links
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4 space-y-1">
            <div className="text-xs text-muted-foreground">Held-Out Test Split</div>
            <div className="text-2xl font-bold tabular-nums">{data.heldOutAccuracyPct}%</div>
            <div className="text-[11px] text-muted-foreground">
              {data.heldOutCases} test cases • {data.heldOutGatePct}% gate
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <BarChart3 className="h-4 w-4 text-primary" />
              Pre-Phase-11 Baseline vs Phase 11 Deterministic
            </CardTitle>
            <CardDescription>{data.label}</CardDescription>
          </CardHeader>
          <CardContent className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.baselineComparison}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                <XAxis dataKey="metric" tick={{ fontSize: 11 }} />
                <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="baseline" name="Baseline" fill="#64748B" radius={[4, 4, 0, 0]} />
                <Bar dataKey="phase11" name="Phase 11" fill="#AB6CE8" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-500" />
              Standard Error Category Distribution (71 Incorrect Cases)
            </CardTitle>
            <CardDescription>
              Ranked failure categories from error_analysis.json
            </CardDescription>
          </CardHeader>
          <CardContent className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={PHASE11_PROFILES.standard.errorCategories} layout="vertical">
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                <XAxis type="number" tick={{ fontSize: 11 }} />
                <YAxis dataKey="category" type="category" width={235} tick={{ fontSize: 10 }} />
                <Tooltip />
                <Bar dataKey="count" name="Cases" fill="#F59E0B" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
            Per-Class 8-Verdict Precision / Recall / F1 ({profile})
          </CardTitle>
          <CardDescription>
            Weighted-F1: {data.weightedF1} • Macro-F1: {data.macroF1}
          </CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-border text-left text-muted-foreground">
                <th className="py-2 pr-4 font-semibold">Verdict Class</th>
                <th className="py-2 pr-4 font-semibold text-right">Precision</th>
                <th className="py-2 pr-4 font-semibold text-right">Recall</th>
                <th className="py-2 pr-4 font-semibold text-right">F1</th>
                <th className="py-2 font-semibold text-right">Support</th>
              </tr>
            </thead>
            <tbody>
              {data.perClassMetrics.map((row) => (
                <tr key={row.verdictClass} className="border-b border-border/50">
                  <td className="py-2 pr-4 font-mono font-medium">{row.verdictClass}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">{row.precision.toFixed(4)}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">{row.recall.toFixed(4)}</td>
                  <td className="py-2 pr-4 text-right tabular-nums font-semibold">
                    {row.f1.toFixed(4)}
                  </td>
                  <td className="py-2 text-right tabular-nums">{row.support}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-primary" />
              Local Benchmark Report Inspector
            </CardTitle>
            <CardDescription>
              Load any local benchmark_results.json or error_analysis.json artifact in-browser
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-secondary/40 p-4 hover:border-primary/50 transition-colors">
              <Upload className="h-4 w-4 text-primary" />
              <span>
                {uploadedJsonName
                  ? `Loaded ${uploadedJsonName} — click to replace`
                  : "Select benchmark_results.json or error_analysis.json"}
              </span>
              <input
                type="file"
                accept=".json,application/json"
                className="sr-only"
                onChange={(e) => handleUploadJson(e.target.files?.[0])}
              />
            </label>
            {uploadError && <p className="text-rose-500">{uploadError}</p>}
            {uploadedSummary && (
              <div className="space-y-2 rounded-lg border border-border bg-secondary/30 p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="verified">Parsed Local Artifact</Badge>
                  {typeof uploadedSummary.total_error_cases === "number" && (
                    <span>Total Error Cases: {uploadedSummary.total_error_cases}</span>
                  )}
                </div>
                {uploadedRecords.length > 0 && (
                  <div className="max-h-48 overflow-y-auto space-y-1.5 pt-1">
                    {uploadedRecords.map((rec, idx) => (
                      <div
                        key={String(rec.case_id ?? idx)}
                        className="flex flex-wrap items-center justify-between gap-2 rounded border border-border/60 bg-background/50 px-2.5 py-1.5"
                      >
                        <span className="font-mono font-medium">
                          {String(rec.case_id ?? `Case ${idx + 1}`)}
                        </span>
                        <span className="text-muted-foreground">
                          {String(rec.scenario_type ?? rec.error_category ?? "Inspected")}
                        </span>
                        <Badge variant="neutral">
                          {String(rec.actual_8class ?? rec.decision ?? "—")}
                        </Badge>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Difficult Scenario Error Counts</CardTitle>
            <CardDescription>Sample breakdown from Standard Error Analysis</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs">
            {PHASE11_PROFILES.standard.difficultScenarios.map((item) => (
              <div key={item.scenario} className="space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-mono">{item.scenario}</span>
                  <span className="tabular-nums text-muted-foreground">{item.errors} errors</span>
                </div>
                <div className="h-1.5 w-full rounded-full bg-secondary overflow-hidden">
                  <div
                    className="h-full rounded-full bg-amber-500"
                    style={{ width: `${Math.min(100, (item.errors / 14) * 100)}%` }}
                  />
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
