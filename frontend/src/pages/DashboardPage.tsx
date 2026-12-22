import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CloudUpload,
  FileSearch,
  Files,
  GitCompare,
  History,
  MessageCircleQuestion,
  Network,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Users,
} from "lucide-react";
import { apiClient } from "@/lib/api";
import { formatDateTime } from "@/lib/utils";
import { useAuth } from "@/contexts/AuthContext";
import type { RoleDashboardOverviewResponse } from "@/types/api";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/primitives";
import { LoadingPanel } from "@/components/FeedbackStates";

const EMPLOYEE_CARDS = [
  {
    title: "Upload Documents",
    description:
      "Upload permanent Knowledge Base documents (ADMIN/ANALYST) or use Ask TruthGuard for temporary uploads.",
    to: "/upload",
    icon: CloudUpload,
    accent: "text-[#AB6CE8] border-[#AB6CE8]/35 bg-[#AB6CE8]/10",
  },
  {
    title: "My Documents",
    description: "View and manage your authorized documents.",
    to: "/documents",
    icon: Files,
    accent: "text-[#67B8A1] border-[#67B8A1]/35 bg-[#67B8A1]/10",
  },
  {
    title: "Ask TruthGuard",
    description: "Ask questions and receive evidence-grounded answers from authorized documents.",
    to: "/ask",
    icon: MessageCircleQuestion,
    accent: "text-[#03FF5A] border-[#03FF5A]/35 bg-[#03FF5A]/10",
  },
  {
    title: "Knowledge Graph",
    description: "Visualize how authorized documents, claims, and evidence are connected.",
    to: "/graph",
    icon: Network,
    accent: "text-[#B299EB] border-[#B299EB]/35 bg-[#B299EB]/10",
  },
];

export function DashboardPage() {
  const { user, hasRole } = useAuth();
  const isAdmin = hasRole("ADMIN");
  const isReviewer = hasRole("REVIEWER");

  const overviewQuery = useQuery({
    queryKey: ["dashboard-role-overview", user?.user_id, user?.role],
    queryFn: async ({ signal }) =>
      (await apiClient.get<RoleDashboardOverviewResponse>("/api/v1/dashboard/role-overview", { signal })).data,
    retry: false,
  });

  const overview = overviewQuery.data;

  if (isAdmin) {
    return (
      <div className="space-y-6 py-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-2xl font-bold tracking-tight text-foreground">
                Admin Control Center
              </h2>
              <Badge variant="verified" className="text-[11px]">
                ADMIN
              </Badge>
            </div>
            <p className="text-sm text-muted-foreground">
              Live user administration, active refresh sessions, document inventory, human review queue, and security audit trail.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Link
              to="/admin/users"
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#AB6CE8]/40 bg-[#AB6CE8]/15 px-3 py-1.5 text-xs font-medium text-foreground hover:border-[#03FF5A]/60"
            >
              <Users className="h-3.5 w-3.5" /> Users &amp; Access
            </Link>
            <Link
              to="/reviews"
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-foreground hover:border-amber-400"
            >
              <Scale className="h-3.5 w-3.5" /> Human Review Queue
            </Link>
            <Link
              to="/audit-logs"
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#67B8A1]/40 bg-[#67B8A1]/15 px-3 py-1.5 text-xs font-medium text-foreground hover:border-[#03FF5A]/60"
            >
              <History className="h-3.5 w-3.5" /> Audit Logs
            </Link>
          </div>
        </div>

        {overviewQuery.isLoading ? (
          <LoadingPanel label="Loading administrative metrics..." />
        ) : overview ? (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <Card>
                <CardHeader className="pb-2">
                  <CardDescription>Users (Active / Inactive)</CardDescription>
                  <CardTitle className="text-2xl">
                    {overview.users?.total ?? 0}{" "}
                    <span className="text-xs font-normal text-muted-foreground">
                      ({overview.users?.active ?? 0} active · {overview.users?.inactive ?? 0} inactive)
                    </span>
                  </CardTitle>
                </CardHeader>
                <CardContent className="text-xs text-muted-foreground">
                  Active refresh sessions: <strong className="text-[#03FF5A]">{overview.users?.active_refresh_sessions ?? 0}</strong>
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="pb-2">
                  <CardDescription>Document Inventory</CardDescription>
                  <CardTitle className="text-2xl">{overview.documents?.total ?? 0}</CardTitle>
                </CardHeader>
                <CardContent className="text-xs text-muted-foreground">
                  Extracted claims: <strong className="text-foreground">{overview.documents?.total_claims ?? 0}</strong>
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="pb-2">
                  <CardDescription>Human Review Queue</CardDescription>
                  <CardTitle className="text-2xl text-amber-300">
                    {overview.human_review?.pending ?? 0} Pending
                  </CardTitle>
                </CardHeader>
                <CardContent className="text-xs text-muted-foreground">
                  Completed decisions: <strong className="text-foreground">{overview.human_review?.completed ?? 0}</strong>
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="pb-2">
                  <CardDescription>Unresolved Conflicts</CardDescription>
                  <CardTitle className="text-2xl text-rose-400">
                    {overview.documents?.unresolved_conflicts ?? 0}
                  </CardTitle>
                </CardHeader>
                <CardContent className="text-xs text-muted-foreground">
                  <Link to="/conflicts" className="text-[#B299EB] hover:text-[#03FF5A]">
                    Open Conflict Detection →
                  </Link>
                </CardContent>
              </Card>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Card>
                <CardHeader>
                  <CardTitle className="text-base flex items-center gap-2">
                    <Users className="h-4 w-4 text-[#AB6CE8]" />
                    Role Distribution &amp; Historical Last Logins
                  </CardTitle>
                  <CardDescription>
                    Historical last-login timestamps (distinct from active refresh sessions)
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-3 text-xs">
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(overview.users?.role_distribution ?? {}).map(([role, count]) => (
                      <Badge key={role} variant="neutral">
                        {role}: {count}
                      </Badge>
                    ))}
                  </div>
                  <div className="divide-y rounded-lg border">
                    {(overview.users?.recent_logins ?? []).map((u) => (
                      <div key={u.user_id} className="flex items-center justify-between px-3 py-2">
                        <div>
                          <span className="font-medium">{u.username}</span>{" "}
                          <span className="text-muted-foreground">({u.role})</span>
                        </div>
                        <span className="text-muted-foreground">
                          {u.last_login_at ? formatDateTime(u.last_login_at) : "Never logged in"}
                        </span>
                      </div>
                    ))}
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="text-base flex items-center gap-2">
                    <ShieldAlert className="h-4 w-4 text-amber-400" />
                    Recent Security &amp; Access Events
                  </CardTitle>
                  <CardDescription>
                    Real-time authorization denials, access grants, and role changes
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-2 text-xs">
                  {(overview.recent_security_events ?? []).length === 0 ? (
                    <p className="text-muted-foreground">No security events recorded yet.</p>
                  ) : (
                    <div className="divide-y rounded-lg border max-h-64 overflow-y-auto">
                      {(overview.recent_security_events ?? []).map((ev) => (
                        <div key={ev.event_id} className="px-3 py-2 space-y-0.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono font-semibold text-[#B299EB]">{ev.action}</span>
                            <span className="text-muted-foreground">{formatDateTime(ev.created_at)}</span>
                          </div>
                          <div className="text-muted-foreground">
                            Actor: <strong className="text-foreground">{ev.actor}</strong> · Entity: {ev.entity_id}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>

            <Card>
              <CardHeader>
                <CardTitle className="text-base flex items-center gap-2">
                  <Activity className="h-4 w-4 text-[#03FF5A]" />
                  Recent Document &amp; Platform Activity
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                  {EMPLOYEE_CARDS.map((card) => {
                    const Icon = card.icon;
                    return (
                      <Link key={card.to} to={card.to} className="rounded-lg border p-3 hover:border-[#AB6CE8]/60 transition-colors flex items-center gap-2.5">
                        <Icon className="h-4 w-4 text-[#B299EB] shrink-0" />
                        <span className="text-xs font-medium">{card.title}</span>
                      </Link>
                    );
                  })}
                </div>
              </CardContent>
            </Card>
          </>
        ) : null}
      </div>
    );
  }

  if (isReviewer) {
    return (
      <div className="space-y-6 py-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-2xl font-bold tracking-tight text-foreground">
                Reviewer &amp; Team Workspace
              </h2>
              <Badge variant="neutral" className="text-[11px]">
                {user?.role ?? "REVIEWER"}
              </Badge>
            </div>
            <p className="text-sm text-muted-foreground">
              Authorized document activity and assigned human review decisions.
            </p>
          </div>
          <Link
            to="/reviews"
            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-foreground hover:border-amber-400"
          >
            <Scale className="h-3.5 w-3.5" /> Open Human Review Queue
          </Link>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Authorized Documents</CardDescription>
              <CardTitle className="text-2xl">{overview?.authorized_document_count ?? 0}</CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Pending Human Reviews</CardDescription>
              <CardTitle className="text-2xl text-amber-300">
                {overview?.human_review?.pending ?? 0}
              </CardTitle>
            </CardHeader>
          </Card>
          <Card>
            <CardHeader className="pb-2">
              <CardDescription>Completed Reviews</CardDescription>
              <CardTitle className="text-2xl text-[#03FF5A]">
                {overview?.human_review?.completed ?? 0}
              </CardTitle>
            </CardHeader>
          </Card>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {EMPLOYEE_CARDS.filter((c) => c.to !== "/upload").map((card) => {
            const Icon = card.icon;
            return (
              <Link key={card.to} to={card.to} className="group block">
                <Card className="h-full hover:border-[#AB6CE8]/60 transition-colors">
                  <CardContent className="p-5 space-y-3">
                    <Icon className="h-5 w-5 text-[#B299EB]" />
                    <div className="font-semibold text-sm group-hover:text-[#03FF5A]">{card.title}</div>
                    <p className="text-xs text-muted-foreground">{card.description}</p>
                  </CardContent>
                </Card>
              </Link>
            );
          })}
        </div>
      </div>
    );
  }

  // EMPLOYEE Dashboard (ANALYST / VIEWER)
  return (
    <div className="min-h-[calc(100vh-8rem)] flex flex-col items-center justify-center py-6 space-y-8">
      <div className="text-center space-y-2 max-w-xl">
        <div className="inline-flex items-center gap-2 rounded-full border border-[#AB6CE8]/35 bg-[#AB6CE8]/10 px-3 py-1 text-xs text-[#B299EB]">
          <ShieldCheck className="h-3.5 w-3.5 text-[#03FF5A]" />
          <span>Role: {user?.role ?? "VIEWER"} · Employee Workspace</span>
        </div>
        <h2 className="text-2xl sm:text-3xl font-bold tracking-tight text-foreground">
          {user?.full_name ? `Welcome, ${user.full_name}` : "TruthGuard Workspace"}
        </h2>
        <p className="text-sm text-muted-foreground">
          Choose a task below to inspect authorized policies, ask grounded questions, or explore document connections.
          {typeof overview?.authorized_document_count === "number" && (
            <span className="block mt-1 text-xs text-[#67B8A1]">
              Authorized shared documents: {overview.authorized_document_count}
              {typeof overview?.temporary_sessions_count === "number"
                ? ` · Private temporary sessions: ${overview.temporary_sessions_count}`
                : ""}
            </span>
          )}
        </p>
      </div>

      <div
        role="navigation"
        aria-label="Primary feature cards"
        className="grid w-full max-w-4xl grid-cols-1 gap-5 md:grid-cols-2"
      >
        {EMPLOYEE_CARDS.map((card) => {
          const Icon = card.icon;
          return (
            <Link key={card.to} to={card.to} className="group block focus:outline-none">
              <Card className="h-full border-border/80 bg-card/90 transition-all duration-200 hover:border-[#AB6CE8]/60 hover:shadow-[0_0_28px_rgba(171,108,232,0.14)] group-focus-visible:ring-2 group-focus-visible:ring-[#AB6CE8]">
                <CardContent className="flex h-full flex-col justify-between p-6 space-y-5">
                  <div className="space-y-4">
                    <div
                      className={`inline-flex h-12 w-12 items-center justify-center rounded-xl border ${card.accent}`}
                    >
                      <Icon className="h-6 w-6" />
                    </div>
                    <div className="space-y-1.5">
                      <h3 className="text-lg font-semibold text-foreground group-hover:text-[#03FF5A] transition-colors">
                        {card.title}
                      </h3>
                      <p className="text-sm text-muted-foreground leading-relaxed">
                        {card.description}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 text-xs font-medium text-[#B299EB] group-hover:text-[#03FF5A] transition-colors">
                    <span>Open</span>
                    <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
                  </div>
                </CardContent>
              </Card>
            </Link>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center justify-center gap-4 text-xs text-muted-foreground">
        <Link
          to="/evidence-claims"
          className="inline-flex items-center gap-1.5 hover:text-foreground transition-colors"
        >
          <FileSearch className="h-3.5 w-3.5" />
          <span>Extracted Claims</span>
        </Link>
        <Link
          to="/conflicts"
          className="inline-flex items-center gap-1.5 hover:text-foreground transition-colors"
        >
          <GitCompare className="h-3.5 w-3.5" />
          <span>Conflict Detection</span>
        </Link>
        {overview && overview.authorized_document_count === 0 && (
          <span className="inline-flex items-center gap-1 text-amber-300">
            <AlertTriangle className="h-3.5 w-3.5" />
            Ask an Admin for shared document access or upload temporary files in Ask TruthGuard.
          </span>
        )}
      </div>
    </div>
  );
}
