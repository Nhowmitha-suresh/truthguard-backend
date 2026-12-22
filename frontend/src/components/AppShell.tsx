import { Link, Outlet, useLocation } from "react-router-dom";
import { ArrowLeft, History, LogOut, Moon, Sun } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { useTheme } from "@/contexts/ThemeContext";
import { Badge, Button } from "@/components/ui/primitives";
import { AmbientNetworkBackground } from "@/components/AmbientNetworkBackground";
import { TruthGuardLogo } from "@/components/LandingNetworkVisual";

const ROUTE_TITLES: Record<string, string> = {
  dashboard: "Dashboard",
  upload: "Upload Documents",
  documents: "My Documents",
  ask: "Ask TruthGuard",
  graph: "Knowledge Graph",
  "evidence-claims": "Extracted Claims",
  claims: "Extracted Claims",
  conflicts: "Conflict Detection",
  compare: "Claim Comparison",
  amendments: "Temporal Reasoning",
  temporal: "Temporal Reasoning",
  verification: "Verification",
  reasoning: "Reasoning",
  reviews: "Human Review",
  workflows: "Workflows",
  reports: "Reports",
  search: "Search",
  settings: "Settings",
  "audit-logs": "Audit Trail",
  admin: "Administration",
  users: "Users & RBAC",
};

export function AppShell() {
  const { user, hasRole, logout } = useAuth();
  const { resolvedTheme, setTheme } = useTheme();
  const location = useLocation();

  const segments = location.pathname.split("/").filter(Boolean);
  const rootSeg = segments[0] || "dashboard";
  const pageTitle = ROUTE_TITLES[rootSeg] || "TruthGuard";
  const isDashboard = location.pathname === "/dashboard" || location.pathname === "/";
  const canViewAudit = hasRole("ADMIN", "REVIEWER");

  return (
    <div className="relative min-h-screen bg-background text-foreground flex flex-col">
      <AmbientNetworkBackground />

      <header className="sticky top-0 z-30 border-b border-border/70 bg-background/85 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4 sm:px-6">
          <div className="flex items-center gap-3 min-w-0">
            <Link to="/dashboard" className="shrink-0" aria-label="TruthGuard Home">
              <TruthGuardLogo size="sm" />
            </Link>
            <span className="text-border hidden sm:inline">/</span>
            <h1 className="text-sm font-semibold text-foreground truncate">{pageTitle}</h1>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {!isDashboard && (
              <Link to="/dashboard">
                <Button variant="outline" size="sm" className="gap-1.5">
                  <ArrowLeft className="h-3.5 w-3.5" />
                  <span>Back to Dashboard</span>
                </Button>
              </Link>
            )}

            {canViewAudit && location.pathname !== "/audit-logs" && (
              <Link
                to="/audit-logs"
                className="hidden md:inline-flex items-center gap-1 rounded-md px-2.5 py-1.5 text-xs text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors"
              >
                <History className="h-3.5 w-3.5" />
                <span>Audit Trail</span>
              </Link>
            )}

            <Button
              variant="ghost"
              size="sm"
              aria-label="Toggle theme"
              onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
            >
              {resolvedTheme === "dark" ? (
                <Sun className="h-4 w-4" />
              ) : (
                <Moon className="h-4 w-4" />
              )}
            </Button>

            {user && (
              <div className="hidden sm:flex items-center gap-2 rounded-lg border border-border/60 bg-card/70 px-2.5 py-1 text-xs">
                <span className="font-medium truncate max-w-[120px]">{user.username}</span>
                <Badge variant="neutral" className="text-[10px]">
                  {user.role}
                </Badge>
              </div>
            )}

            <Button
              variant="ghost"
              size="sm"
              aria-label="Sign Out"
              onClick={() => void logout()}
              className="text-muted-foreground hover:text-foreground"
            >
              <LogOut className="h-4 w-4" />
              <span className="hidden sm:inline ml-1">Sign Out</span>
            </Button>
          </div>
        </div>
      </header>

      <main className="relative z-10 flex-1 mx-auto w-full max-w-6xl px-4 py-6 sm:px-6">
        <Outlet />
      </main>
    </div>
  );
}
