import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Activity, KeyRound, Moon, RefreshCw, Server, Sliders, Sun, Monitor } from "lucide-react";
import { apiClient, extractApiErrorMessage } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { useTheme } from "@/contexts/ThemeContext";
import { healthApi, llmApi } from "@/services/api";
import type { LLMConnectionTestResponse } from "@/types/api";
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
import { ErrorBanner, ExecutionModeBadge } from "@/components/FeedbackStates";

export function SettingsPage() {
  const { user } = useAuth();
  const { theme, resolvedTheme, setTheme } = useTheme();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [pwMessage, setPwMessage] = useState<string | null>(null);
  const [pwError, setPwError] = useState<string | null>(null);

  const settingsQuery = useQuery({
    queryKey: ["public-settings"],
    queryFn: ({ signal }) => healthApi.getSettings(signal),
  });

  const llmStatusQuery = useQuery({
    queryKey: ["llm-provider-status-settings"],
    queryFn: ({ signal }) => llmApi.status(signal),
    retry: false,
  });

  const [probeResult, setProbeResult] = useState<LLMConnectionTestResponse | null>(null);
  const testConnectionMutation = useMutation({
    mutationFn: () => llmApi.testConnection(),
    onSuccess: (res) => {
      setProbeResult(res);
      void llmStatusQuery.refetch();
      void settingsQuery.refetch();
    },
    onError: (err) => {
      setProbeResult({
        connected: false,
        provider: llmStatusQuery.data?.active_provider || "unknown",
        model: llmStatusQuery.data?.configured_model || "unknown",
        execution_mode: llmStatusQuery.data?.execution_mode || "live",
        connection_status: "ERROR",
        latency_ms: 0,
        response_preview: null,
        error: extractApiErrorMessage(err),
        checked_at: new Date().toISOString(),
      });
    },
  });

  const readyQuery = useQuery({
    queryKey: ["readiness-settings"],
    queryFn: ({ signal }) => healthApi.getReadiness(signal),
  });

  const integrityQuery = useQuery({
    queryKey: ["persistence-integrity-settings"],
    queryFn: ({ signal }) => healthApi.getIntegrity(signal),
    retry: false,
  });

  const metricsQuery = useQuery({
    queryKey: ["metrics-settings"],
    queryFn: ({ signal }) => healthApi.getMetrics(signal),
    retry: false,
  });

  const pwMutation = useMutation({
    mutationFn: async () => {
      await apiClient.post("/api/v1/auth/change-password", {
        current_password: currentPassword,
        new_password: newPassword,
      });
    },
    onSuccess: () => {
      setPwError(null);
      setPwMessage("Password updated successfully.");
      setCurrentPassword("");
      setNewPassword("");
    },
    onError: (err) => {
      setPwMessage(null);
      setPwError(extractApiErrorMessage(err));
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Workspace Settings &amp; Security</h1>
        <p className="text-sm text-muted-foreground">
          Manage appearance preferences, password rotation, retrieval weights, and non-secret backend runtime
          diagnostics
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-primary" />
              User Profile &amp; Appearance
            </CardTitle>
            <CardDescription>
              Signed in as {user?.username} ({user?.role})
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            <div className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-secondary/30 p-3 text-xs">
              <div>
                <span className="text-muted-foreground block">Username</span>
                <strong className="font-mono">{user?.username || "—"}</strong>
              </div>
              <div>
                <span className="text-muted-foreground block">Role</span>
                <Badge variant="blue" className="mt-0.5">
                  {user?.role || "VIEWER"}
                </Badge>
              </div>
              <div>
                <span className="text-muted-foreground block">Email</span>
                <strong>{user?.email || "—"}</strong>
              </div>
              <div>
                <span className="text-muted-foreground block">Resolved Theme</span>
                <strong className="capitalize">{resolvedTheme}</strong>
              </div>
            </div>

            <div className="space-y-2">
              <label className="text-xs font-medium text-muted-foreground block">
                Color Theme
              </label>
              <div className="grid grid-cols-3 gap-2">
                {[
                  { id: "dark" as const, label: "Dark", icon: Moon },
                  { id: "light" as const, label: "Light", icon: Sun },
                  { id: "system" as const, label: "System", icon: Monitor },
                ].map((opt) => {
                  const Icon = opt.icon;
                  const active = theme === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setTheme(opt.id)}
                      className={`flex items-center justify-center gap-1.5 rounded-lg border py-2 text-xs font-medium transition-colors ${
                        active
                          ? "border-primary bg-primary/15 text-primary"
                          : "border-border bg-secondary/40 text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {opt.label}
                    </button>
                  );
                })}
              </div>
              <Select
                value={theme}
                aria-label="Theme selector"
                onChange={(e) => setTheme(e.target.value as "light" | "dark" | "system")}
              >
                <option value="light">Light Mode</option>
                <option value="dark">Dark Mode</option>
                <option value="system">System Preference</option>
              </Select>
            </div>

            {user?.user_id !== "system-test" && (
              <div className="space-y-3 border-t border-border pt-4">
                <h4 className="text-xs font-semibold uppercase text-muted-foreground">
                  Change Password
                </h4>
                <Input
                  type="password"
                  placeholder="Current password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                />
                <Input
                  type="password"
                  placeholder="New strong password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                />
                <Button
                  size="sm"
                  disabled={!currentPassword || newPassword.length < 8 || pwMutation.isPending}
                  onClick={() => pwMutation.mutate()}
                >
                  Update Password
                </Button>
                {pwMessage && (
                  <p className="text-xs text-emerald-500 font-medium">{pwMessage}</p>
                )}
                {pwError && <ErrorBanner error={new Error(pwError)} />}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Server className="h-4 w-4 text-primary" />
                Runtime &amp; Readiness Diagnostics
              </CardTitle>
              <CardDescription>Non-secret system configuration</CardDescription>
            </div>
            <ExecutionModeBadge label={settingsQuery.data?.execution_mode_label} />
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            {settingsQuery.data && (
              <>
                <div className="grid grid-cols-2 gap-2.5 rounded-lg border border-border bg-secondary/30 p-3">
                  <div>
                    Environment: <strong>{settingsQuery.data.environment}</strong>
                  </div>
                  <div>
                    Model: <strong className="font-mono">{settingsQuery.data.llm_model}</strong>
                  </div>
                  <div>
                    Embeddings:{" "}
                    <strong className="font-mono">{settingsQuery.data.embedding_model}</strong>
                  </div>
                  <div>
                    Storage: <strong>{settingsQuery.data.storage_backend}</strong>
                  </div>
                  <div>
                    Max Upload: <strong>{settingsQuery.data.max_upload_size_mb} MB</strong>
                  </div>
                  <div>
                    Workers: <strong>{settingsQuery.data.workflow_max_workers} threads</strong>
                  </div>
                  <div>
                    Classification Threshold:{" "}
                    <strong>{settingsQuery.data.classification_confidence_threshold}</strong>
                  </div>
                  <div>
                    Max Agent Iterations:{" "}
                    <strong>{settingsQuery.data.max_agent_iterations}</strong>
                  </div>
                  <div>
                    Auth Enforced:{" "}
                    <strong>{settingsQuery.data.auth_required ? "Yes" : "No"}</strong>
                  </div>
                  <div>
                    Rate Limiting:{" "}
                    <strong>{settingsQuery.data.rate_limit_enabled ? "Yes" : "No"}</strong>
                  </div>
                </div>

                {Object.keys(settingsQuery.data.retrieval_weights || {}).length > 0 && (
                  <div className="space-y-2 border-t border-border pt-3">
                    <div className="flex items-center gap-1.5 font-semibold text-muted-foreground">
                      <Sliders className="h-3.5 w-3.5" /> Hybrid Retrieval Scoring Weights (Read-Only)
                    </div>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {Object.entries(settingsQuery.data.retrieval_weights).map(([k, v]) => (
                        <div
                          key={k}
                          className="flex items-center justify-between rounded border border-border px-2.5 py-1.5"
                        >
                          <span className="font-mono capitalize">{k.replace(/_/g, " ")}</span>
                          <span className="font-semibold tabular-nums">{v}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}

            {metricsQuery.data && (
              <div className="grid grid-cols-3 gap-2 border-t border-border pt-3">
                <div className="rounded border border-border p-2.5 text-center">
                  <div className="text-[11px] text-muted-foreground">Requests</div>
                  <div className="text-sm font-bold tabular-nums">
                    {metricsQuery.data.total_requests}
                  </div>
                </div>
                <div className="rounded border border-border p-2.5 text-center">
                  <div className="text-[11px] text-muted-foreground">5xx Errors</div>
                  <div className="text-sm font-bold tabular-nums">
                    {metricsQuery.data.error_5xx_responses}
                  </div>
                </div>
                <div className="rounded border border-border p-2.5 text-center">
                  <div className="text-[11px] text-muted-foreground">Avg Latency</div>
                  <div className="text-sm font-bold tabular-nums">
                    {metricsQuery.data.avg_latency_ms} ms
                  </div>
                </div>
              </div>
            )}

            {llmStatusQuery.data && (
              <div className="border-t border-border pt-3 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold">LLM Provider Operational Status</span>
                  <div className="flex items-center gap-2">
                    <Badge
                      variant={
                        llmStatusQuery.data.connection_status === "CONNECTED"
                          ? "verified"
                          : llmStatusQuery.data.connection_status === "ERROR"
                            ? "contradicted"
                            : "partial"
                      }
                    >
                      {llmStatusQuery.data.connection_status}
                    </Badge>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={testConnectionMutation.isPending}
                      onClick={() => testConnectionMutation.mutate()}
                    >
                      <RefreshCw className="h-3 w-3" />
                      {testConnectionMutation.isPending ? "Testing..." : "Test Live Connection"}
                    </Button>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2 rounded border border-border bg-secondary/20 p-2.5 text-[11px]">
                  <div>
                    Active Provider:{" "}
                    <strong className="font-mono">{llmStatusQuery.data.active_provider}</strong>
                  </div>
                  <div>
                    Configured Model:{" "}
                    <strong className="font-mono">{llmStatusQuery.data.configured_model}</strong>
                  </div>
                  <div>
                    Available:{" "}
                    <strong className="font-mono">
                      {llmStatusQuery.data.available_providers.join(", ")}
                    </strong>
                  </div>
                  <div>
                    Last Successful Inference:{" "}
                    <strong>
                      {llmStatusQuery.data.last_success_at
                        ? new Date(llmStatusQuery.data.last_success_at).toLocaleString()
                        : "Not yet verified"}
                    </strong>
                  </div>
                </div>
                {(probeResult?.error || llmStatusQuery.data.last_error_message) && (
                  <div className="rounded border border-rose-500/40 bg-rose-500/10 px-2.5 py-2 text-[11px] text-rose-400">
                    Provider Error: {probeResult?.error || llmStatusQuery.data.last_error_message}
                  </div>
                )}
                {probeResult?.connected && (
                  <div className="rounded border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-2 text-[11px] text-emerald-400">
                    Live probe succeeded in {probeResult.latency_ms} ms ({probeResult.provider} ·{" "}
                    {probeResult.model}): &ldquo;{probeResult.response_preview}&rdquo;
                  </div>
                )}
              </div>
            )}

            {readyQuery.data && (
              <div className="border-t border-border pt-3 space-y-1.5">
                <div className="flex items-center gap-1.5 font-semibold">
                  <Activity className="h-3.5 w-3.5 text-primary" />
                  Service Readiness: {readyQuery.data.ready ? "Healthy" : "Degraded"}
                </div>
                {readyQuery.data.checks.map((c) => (
                  <div
                    key={c.name}
                    className="flex justify-between rounded border border-border px-2.5 py-1.5"
                  >
                    <span className="font-mono">{c.name}</span>
                    <span className={c.healthy ? "text-emerald-500" : "text-rose-500"}>
                      {c.detail}
                    </span>
                  </div>
                ))}
              </div>
            )}

            {integrityQuery.data && (
              <div className="border-t border-border pt-3 space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="font-semibold">Storage &amp; Index Integrity</span>
                  <span className={integrityQuery.data.healthy ? "text-emerald-500 font-semibold" : "text-amber-500 font-semibold"}>
                    {integrityQuery.data.healthy ? "Synchronized" : "Attention Needed"}
                  </span>
                </div>
                <div className="grid gap-1.5 text-[11px] text-muted-foreground rounded border border-border p-2.5 bg-secondary/20">
                  <div>DB Revision: <strong className="text-foreground font-mono">{integrityQuery.data.alembic_version || "—"}</strong></div>
                  <div>Chroma Indexed Chunks: <strong className="text-foreground tabular-nums">{integrityQuery.data.chroma_indexed_chunks}</strong> / {integrityQuery.data.chunk_count}</div>
                  {integrityQuery.data.embedding_status && (
                    <div>
                      Embedding Engine: <strong className="text-foreground font-mono">{integrityQuery.data.embedding_status}</strong>
                      {(integrityQuery.data.pending_embedding_documents ?? 0) > 0 && (
                        <span> ({integrityQuery.data.pending_embedding_documents} queued)</span>
                      )}
                    </div>
                  )}
                  <div>Graph Nodes: <strong className="text-foreground tabular-nums">{integrityQuery.data.graph_node_count}</strong> ({integrityQuery.data.graph_in_sync ? "In Sync" : "Out of Sync"})</div>
                  {integrityQuery.data.warnings.map((w, i) => (
                    <div key={i} className="text-amber-500">{w}</div>
                  ))}
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
