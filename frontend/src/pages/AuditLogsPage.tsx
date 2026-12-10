import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api";
import { formatDateTime } from "@/lib/utils";
import type { PaginatedResponse } from "@/types/api";
import { Card, CardContent, Input } from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";

interface AuditItem {
  event_id: string;
  entity_type: string;
  entity_id: string;
  action: string;
  actor: string;
  actor_role: string | null;
  request_id: string | null;
  ip_address: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}

export function AuditLogsPage() {
  const [actionFilter, setActionFilter] = useState("");
  const [actorFilter, setActorFilter] = useState("");

  const auditQuery = useQuery({
    queryKey: ["audit-logs", { actionFilter, actorFilter }],
    queryFn: async () => {
      const params: Record<string, string | number> = { limit: 100 };
      if (actionFilter.trim()) params.action = actionFilter.trim();
      if (actorFilter.trim()) params.actor = actorFilter.trim();
      const res = await apiClient.get<PaginatedResponse<AuditItem>>("/api/v1/audit-logs", {
        params,
      });
      return res.data;
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Immutable Security &amp; Audit Trail</h1>
        <p className="text-sm text-muted-foreground">
          Append-only log of authentication, ingestion, human review overlays, and exports
        </p>
      </div>

      <Card>
        <CardContent className="p-4 flex flex-wrap gap-3">
          <Input
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            placeholder="Filter exact action (e.g. LOGIN_SUCCESS)"
            className="max-w-xs"
          />
          <Input
            value={actorFilter}
            onChange={(e) => setActorFilter(e.target.value)}
            placeholder="Filter exact actor username"
            className="max-w-xs"
          />
        </CardContent>
      </Card>

      {auditQuery.isLoading ? (
        <LoadingPanel />
      ) : auditQuery.error ? (
        <ErrorBanner error={auditQuery.error} />
      ) : !auditQuery.data?.items.length ? (
        <EmptyState title="No audit events found" description="No entries match the current filters." />
      ) : (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="border-b bg-muted/40 text-muted-foreground">
                <tr>
                  <th className="text-left p-3">Timestamp</th>
                  <th className="text-left p-3">Action</th>
                  <th className="text-left p-3">Actor</th>
                  <th className="text-left p-3">Target Entity</th>
                  <th className="text-left p-3">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {auditQuery.data.items.map((ev) => (
                  <tr key={ev.event_id} className="hover:bg-muted/30">
                    <td className="p-3 whitespace-nowrap">{formatDateTime(ev.created_at)}</td>
                    <td className="p-3 font-mono font-semibold">{ev.action}</td>
                    <td className="p-3">
                      {ev.actor} {ev.actor_role ? `(${ev.actor_role})` : ""}
                    </td>
                    <td className="p-3 font-mono">
                      {ev.entity_type}:{ev.entity_id.slice(0, 12)}
                    </td>
                    <td className="p-3 font-mono text-[11px] max-w-md truncate">
                      {JSON.stringify(ev.payload)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
