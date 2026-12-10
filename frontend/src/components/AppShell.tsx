import React, { useMemo, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  Bell,
  ChevronRight,
  Clock,
  Cpu,
  FileBarChart2,
  FileSearch,
  Files,
  FlaskConical,
  GitCompare,
  History,
  Layers,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Sun,
  UserCheck,
  Users,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { useTheme } from "@/contexts/ThemeContext";
import { useNotifications } from "@/contexts/NotificationContext";
import { dashboardApi, healthApi } from "@/services/api";
import { formatDateTime } from "@/lib/utils";
import { Badge, Button, Dropdown, Input, Tooltip } from "@/components/ui/primitives";
import { ExecutionModeBadge } from "@/components/FeedbackStates";

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  roles?: Array<"ADMIN" | "ANALYST" | "REVIEWER" | "VIEWER">;
}

const PRIMARY_NAV: NavItem[] = [
  { to: "/dashboard", label: "Overview", icon: LayoutDashboard },
  { to: "/documents", label: "Documents", icon: Files },
  { to: "/evidence-claims", label: "Claim Extraction", icon: FileSearch },
  { to: "/graph", label: "Knowledge Graph", icon: Network },
  { to: "/amendments", label: "Temporal Reasoning", icon: Clock },
  { to: "/conflicts", label: "Conflict Detection", icon: GitCompare },
  { to: "/verification", label: "AI Verification", icon: ShieldCheck },
  { to: "/benchmark", label: "Benchmark & Evaluation", icon: BarChart3 },
  { to: "/reports", label: "Reports", icon: FileBarChart2 },
  { to: "/settings", label: "Settings", icon: Settings },
];

const AI_LAB_NAV: NavItem[] = [
  { to: "/ai-lab/training", label: "AI Training Studio", icon: Cpu },
  { to: "/ai-lab/models", label: "Model Registry", icon: Layers },
  { to: "/ai-lab/explainability", label: "Explainable AI Lab", icon: Sparkles },
  { to: "/ai-lab/evaluation", label: "Model Evaluation", icon: FlaskConical },
];

const OPERATIONS_NAV: NavItem[] = [
  { to: "/workflows", label: "Workflows", icon: Activity },
  { to: "/reviews", label: "Human Review", icon: UserCheck },
  { to: "/audit-logs", label: "Audit Trail", icon: History, roles: ["ADMIN", "REVIEWER"] },
  { to: "/admin/users", label: "Users & RBAC", icon: Users, roles: ["ADMIN"] },
];

const ROUTE_TITLES: Record<string, string> = {
  dashboard: "Overview",
  documents: "Documents",
  "evidence-claims": "Claim Extraction",
  claims: "Claim Extraction",
  graph: "Knowledge Graph",
  amendments: "Temporal Reasoning",
  temporal: "Temporal Reasoning",
  conflicts: "Conflict Detection",
  compare: "Claim Comparison",
  verification: "AI Verification",
  reasoning: "AI Reasoning Studio",
  "ai-lab": "AI Lab",
  training: "AI Training Studio",
  models: "Model Registry",
  explainability: "Explainable AI Lab",
  evaluation: "Model Evaluation",
  benchmark: "Benchmark & Evaluation",
  reports: "Reports",
  settings: "Settings",
  workflows: "Workflows",
  reviews: "Human Review",
  search: "Global Search",
  "audit-logs": "Audit Trail",
  admin: "Administration",
  users: "Users & RBAC",
};

export function AppShell() {
  const { user, logout } = useAuth();
  const { resolvedTheme, setTheme } = useTheme();
  const { notifications, unreadCount, markAllRead, clearHistory } = useNotifications();
  const navigate = useNavigate();
  const location = useLocation();

  const [searchTerm, setSearchTerm] = useState("");
  const [mobileOpen, setMobileOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);

  const healthQuery = useQuery({
    queryKey: ["backend-health"],
    queryFn: ({ signal }) => healthApi.getHealth(signal),
    retry: false,
    refetchInterval: 30_000,
  });

  const readyQuery = useQuery({
    queryKey: ["backend-readiness"],
    queryFn: ({ signal }) => healthApi.getReadiness(signal),
    retry: false,
    refetchInterval: 30_000,
  });

  const settingsQuery = useQuery({
    queryKey: ["runtime-settings"],
    queryFn: ({ signal }) => healthApi.getSettings(signal),
    staleTime: 60_000,
  });

  const summaryQuery = useQuery({
    queryKey: ["dashboard-summary"],
    queryFn: ({ signal }) => dashboardApi.getSummary(signal),
    refetchInterval: 20_000,
  });

  const breadcrumbs = useMemo(() => {
    const segments = location.pathname.split("/").filter(Boolean);
    return segments.map((seg, idx) => {
      const path = `/${segments.slice(0, idx + 1).join("/")}`;
      const label =
        ROUTE_TITLES[seg] ||
        (seg.length > 20 ? `${seg.slice(0, 8)}...${seg.slice(-4)}` : seg);
      return { path, label };
    });
  }, [location.pathname]);

  const backendHealthy =
    !healthQuery.isError &&
    !readyQuery.isError &&
    healthQuery.data?.status === "ok" &&
    readyQuery.data?.ready === true;

  const backendUnavailable = healthQuery.isError || readyQuery.isError;
  const activeWorkflows = summaryQuery.data?.active_workflows ?? 0;

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = searchTerm.trim();
    if (!cleaned) return;
    navigate(`/search?q=${encodeURIComponent(cleaned)}`);
    setMobileOpen(false);
  };

  const visibleOperations = OPERATIONS_NAV.filter(
    (item) => !item.roles || (user && item.roles.includes(user.role))
  );

  const renderNavLink = (item: NavItem, isCollapsed: boolean) => {
    const Icon = item.icon;
    const linkEl = (
      <NavLink
        key={item.to}
        to={item.to}
        onClick={() => setMobileOpen(false)}
        className={({ isActive }) =>
          `group relative flex items-center gap-3 rounded-md px-3 py-2 text-[13px] font-medium transition-colors ${
            isCollapsed ? "justify-center px-2" : ""
          } ${
            isActive
              ? "bg-[#4F8CFF]/15 text-[#4F8CFF] font-semibold"
              : "text-muted-foreground hover:bg-accent/70 hover:text-foreground"
          }`
        }
      >
        {({ isActive }) => (
          <>
            {isActive && (
              <span className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r bg-[#4F8CFF]" />
            )}
            <Icon className="h-4 w-4 shrink-0" />
            {!isCollapsed && <span className="truncate">{item.label}</span>}
          </>
        )}
      </NavLink>
    );

    if (isCollapsed) {
      return (
        <Tooltip key={item.to} label={item.label} side="right">
          {linkEl}
        </Tooltip>
      );
    }
    return linkEl;
  };

  const buildSidebar = (isCollapsed: boolean) => (
    <div className="flex h-full flex-col justify-between p-3">
      <div className="space-y-4 overflow-y-auto pr-0.5">
        <div className="flex items-center justify-between gap-2 px-1.5 pt-1">
          <Link
            to="/dashboard"
            className={`flex items-center gap-2.5 min-w-0 ${isCollapsed ? "justify-center w-full" : ""}`}
          >
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-[#4F8CFF] via-[#2563EB] to-[#8B5CF6] text-white shadow-md shadow-[#4F8CFF]/20">
              <ShieldCheck className="h-5 w-5" />
            </div>
            {!isCollapsed && (
              <div className="min-w-0">
                <div className="font-bold text-sm tracking-tight text-foreground">TruthGuard</div>
                <div className="text-[10px] text-muted-foreground truncate">
                  Trust Every Claim. Verify Every Source.
                </div>
              </div>
            )}
          </Link>
          <button
            className="lg:hidden p-1 text-muted-foreground hover:text-foreground"
            onClick={() => setMobileOpen(false)}
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="space-y-1">
          {!isCollapsed && (
            <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground/80">
              Intelligence Platform
            </div>
          )}
          <nav className="space-y-0.5" aria-label="Main navigation">
            {PRIMARY_NAV.map((item) => renderNavLink(item, isCollapsed))}
          </nav>
        </div>

        <div className="space-y-1 border-t pt-3">
          {!isCollapsed && (
            <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground/80">
              AI Training &amp; XAI Lab
            </div>
          )}
          <nav className="space-y-0.5" aria-label="AI Lab navigation">
            {AI_LAB_NAV.map((item) => renderNavLink(item, isCollapsed))}
          </nav>
        </div>

        <div className="space-y-1 border-t pt-3">
          {!isCollapsed && (
            <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground/80">
              Governance &amp; Ops
            </div>
          )}
          <nav className="space-y-0.5" aria-label="Governance navigation">
            {visibleOperations.map((item) => renderNavLink(item, isCollapsed))}
          </nav>
        </div>
      </div>

      <div className="space-y-2 border-t pt-3">
        {user && !isCollapsed && (
          <div className="rounded-lg border border-border/70 bg-secondary/40 p-2.5 text-xs space-y-1">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-foreground truncate">
                {user.full_name || user.username}
              </span>
              <Badge variant="blue">{user.role}</Badge>
            </div>
            <div className="text-[11px] text-muted-foreground truncate">{user.email}</div>
          </div>
        )}
        <div className="flex items-center gap-1.5">
          <Button
            variant="outline"
            size="sm"
            className={`flex-1 ${isCollapsed ? "px-0 justify-center" : "justify-start"}`}
            onClick={() => void logout()}
            title="Sign Out"
          >
            <LogOut className="h-3.5 w-3.5 shrink-0" />
            {!isCollapsed && <span>Sign Out</span>}
          </Button>
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="hidden lg:inline-flex h-8 w-8 items-center justify-center rounded-md border border-border bg-card text-muted-foreground hover:bg-accent hover:text-foreground"
            aria-label={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {isCollapsed ? (
              <PanelLeftOpen className="h-4 w-4" />
            ) : (
              <PanelLeftClose className="h-4 w-4" />
            )}
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-background text-foreground">
      <aside
        className={`hidden lg:flex lg:flex-col lg:shrink-0 border-r border-border bg-secondaryBg transition-all duration-200 ${
          collapsed ? "lg:w-[74px]" : "lg:w-64"
        }`}
      >
        {buildSidebar(collapsed)}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/60 backdrop-blur-sm"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 w-64 border-r border-border bg-secondaryBg flex flex-col">
            {buildSidebar(false)}
          </aside>
        </div>
      )}

      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 border-b border-border/80 bg-secondaryBg/90 backdrop-blur-md">
          <div className="flex h-14 items-center justify-between gap-3 px-4 lg:px-6">
            <div className="flex items-center gap-3 min-w-0">
              <button
                className="lg:hidden p-1.5 rounded-md border border-border bg-card"
                onClick={() => setMobileOpen(true)}
                aria-label="Open navigation"
              >
                <Menu className="h-4 w-4" />
              </button>

              <nav aria-label="Breadcrumb" className="hidden sm:flex items-center gap-1.5 text-xs min-w-0">
                <Link to="/dashboard" className="text-muted-foreground hover:text-foreground">
                  TruthGuard
                </Link>
                {breadcrumbs.map((bc, idx) => (
                  <React.Fragment key={bc.path}>
                    <ChevronRight className="h-3.5 w-3.5 text-muted-foreground/60 shrink-0" />
                    {idx === breadcrumbs.length - 1 ? (
                      <span className="font-semibold text-foreground truncate">{bc.label}</span>
                    ) : (
                      <Link
                        to={bc.path}
                        className="text-muted-foreground hover:text-foreground truncate"
                      >
                        {bc.label}
                      </Link>
                    )}
                  </React.Fragment>
                ))}
              </nav>

              <form onSubmit={handleSearchSubmit} className="relative w-44 sm:w-64 md:w-72">
                <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-muted-foreground" />
                <Input
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  placeholder="Search docs, claims, entities..."
                  className="pl-8 h-8 text-xs bg-card/80"
                  aria-label="Global search"
                />
              </form>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              {/* Real API Health Connection Status */}
              <div
                title={
                  backendUnavailable
                    ? "Backend API unavailable"
                    : backendHealthy
                      ? `Connected · Verified ${formatDateTime(readyQuery.data?.timestamp)}`
                      : "Backend degraded or checking readiness"
                }
                className={`hidden md:inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium ${
                  backendUnavailable
                    ? "border-[#EF4444]/40 bg-[#EF4444]/15 text-[#EF4444]"
                    : backendHealthy
                      ? "border-[#22C55E]/35 bg-[#22C55E]/10 text-[#22C55E]"
                      : "border-[#F59E0B]/40 bg-[#F59E0B]/10 text-[#F59E0B]"
                }`}
              >
                {backendUnavailable ? (
                  <>
                    <WifiOff className="h-3 w-3" />
                    <span>API Offline</span>
                  </>
                ) : backendHealthy ? (
                  <>
                    <Wifi className="h-3 w-3" />
                    <span>API Connected</span>
                  </>
                ) : (
                  <>
                    <ShieldAlert className="h-3 w-3" />
                    <span>{healthQuery.isLoading ? "Checking API..." : "API Degraded"}</span>
                  </>
                )}
              </div>

              {/* Active Pipeline Indicator */}
              {activeWorkflows > 0 && (
                <Link
                  to="/workflows"
                  className="hidden sm:inline-flex items-center gap-1.5 rounded-full border border-[#4F8CFF]/35 bg-[#4F8CFF]/15 px-2.5 py-1 text-[11px] font-medium text-[#4F8CFF]"
                >
                  <Activity className="h-3 w-3 animate-pulse" />
                  <span>{activeWorkflows} Processing</span>
                </Link>
              )}

              <div className="hidden xl:block">
                <ExecutionModeBadge
                  label={
                    healthQuery.data?.execution_mode_label ||
                    settingsQuery.data?.execution_mode_label
                  }
                />
              </div>

              {/* Notification Center */}
              <Dropdown
                trigger={
                  <button
                    type="button"
                    onClick={markAllRead}
                    className="relative inline-flex h-8 w-8 items-center justify-center rounded-md border border-border bg-card text-muted-foreground hover:text-foreground hover:bg-accent"
                    aria-label="Notifications"
                  >
                    <Bell className="h-4 w-4" />
                    {unreadCount > 0 && (
                      <span className="absolute -top-1 -right-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-[#4F8CFF] px-1 text-[9px] font-bold text-white">
                        {unreadCount}
                      </span>
                    )}
                  </button>
                }
              >
                <div className="w-72 p-2 space-y-2">
                  <div className="flex items-center justify-between border-b pb-1.5">
                    <span className="text-xs font-semibold">Notifications</span>
                    {notifications.length > 0 && (
                      <button
                        type="button"
                        onClick={clearHistory}
                        className="text-[11px] text-primary hover:underline"
                      >
                        Clear
                      </button>
                    )}
                  </div>
                  {notifications.length === 0 ? (
                    <p className="text-xs text-muted-foreground py-3 text-center">
                      No recent workspace notifications.
                    </p>
                  ) : (
                    <div className="max-h-60 overflow-y-auto space-y-1.5">
                      {notifications.slice(0, 8).map((n) => (
                        <div key={n.id} className="rounded border border-border/70 bg-muted/40 p-2 text-xs">
                          <div className="font-medium">{n.title}</div>
                          {n.message && <div className="text-muted-foreground mt-0.5">{n.message}</div>}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </Dropdown>

              <Button
                variant="outline"
                size="sm"
                className="h-8 w-8 px-0"
                onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
                aria-label="Toggle color theme"
                title={`Switch to ${resolvedTheme === "dark" ? "light" : "dark"} mode`}
              >
                {resolvedTheme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
              </Button>

              {user && (
                <Dropdown
                  trigger={
                    <button
                      type="button"
                      className="hidden sm:inline-flex items-center gap-2 rounded-md border border-border bg-card px-2.5 py-1 text-xs font-medium hover:bg-accent"
                    >
                      <span className="h-5 w-5 rounded-full bg-[#4F8CFF]/20 text-[#4F8CFF] flex items-center justify-center font-bold text-[10px]">
                        {(user.username?.[0] || "U").toUpperCase()}
                      </span>
                      <span className="max-w-[90px] truncate">{user.username}</span>
                    </button>
                  }
                >
                  <div className="p-1 space-y-1 text-xs">
                    <div className="px-2 py-1.5 border-b">
                      <div className="font-semibold">{user.full_name || user.username}</div>
                      <div className="text-[11px] text-muted-foreground">{user.role}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => navigate("/settings")}
                      className="w-full text-left rounded px-2 py-1.5 hover:bg-accent flex items-center gap-2"
                    >
                      <Settings className="h-3.5 w-3.5" /> Settings
                    </button>
                    <button
                      type="button"
                      onClick={() => void logout()}
                      className="w-full text-left rounded px-2 py-1.5 hover:bg-accent text-destructive flex items-center gap-2"
                    >
                      <LogOut className="h-3.5 w-3.5" /> Sign Out
                    </button>
                  </div>
                </Dropdown>
              )}
            </div>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-6 max-w-[1640px] w-full mx-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
