import React, { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { NotificationProvider } from "@/contexts/NotificationContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { ProtectedRoute } from "@/components/ProtectedRoute";
import { AppShell } from "@/components/AppShell";
import { LoadingPanel } from "@/components/FeedbackStates";
import { LoginPage } from "@/pages/LoginPage";
import { RegisterPage } from "@/pages/RegisterPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { UploadDocumentsPage } from "@/pages/UploadDocumentsPage";
import { DocumentsPage } from "@/pages/DocumentsPage";
import { DocumentDetailPage } from "@/pages/DocumentDetailPage";
import { EvidenceClaimsPage } from "@/pages/EvidenceClaimsPage";
import { CompareClaimsPage } from "@/pages/CompareClaimsPage";
import { AmendmentsPage } from "@/pages/AmendmentsPage";
import { VerificationPage } from "@/pages/VerificationPage";
import { ReasoningPage } from "@/pages/ReasoningPage";
import { WorkflowsPage } from "@/pages/WorkflowsPage";
import { HumanReviewPage } from "@/pages/HumanReviewPage";
import { SearchPage } from "@/pages/SearchPage";
import { AuditLogsPage } from "@/pages/AuditLogsPage";
import { AdminUsersPage } from "@/pages/AdminUsersPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { SplashScreen } from "@/components/SplashScreen";

const GraphPage = lazy(() =>
  import("@/pages/GraphPage").then((m) => ({ default: m.GraphPage }))
);
const AskTruthGuardPage = lazy(() =>
  import("@/pages/AskTruthGuardPage").then((m) => ({ default: m.AskTruthGuardPage }))
);
const ConflictsPage = lazy(() =>
  import("@/pages/ConflictsPage").then((m) => ({ default: m.ConflictsPage }))
);
const BenchmarkPage = lazy(() =>
  import("@/pages/BenchmarkPage").then((m) => ({ default: m.BenchmarkPage }))
);
const ReportsPage = lazy(() =>
  import("@/pages/ReportsPage").then((m) => ({ default: m.ReportsPage }))
);
const TrainingStudioPage = lazy(() =>
  import("@/pages/TrainingStudioPage").then((m) => ({ default: m.TrainingStudioPage }))
);
const ModelsRegistryPage = lazy(() =>
  import("@/pages/ModelsRegistryPage").then((m) => ({ default: m.ModelsRegistryPage }))
);
const ExplainabilityPage = lazy(() =>
  import("@/pages/ExplainabilityPage").then((m) => ({ default: m.ExplainabilityPage }))
);
const ModelEvaluationPage = lazy(() =>
  import("@/pages/ModelEvaluationPage").then((m) => ({ default: m.ModelEvaluationPage }))
);

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

export function AppRoutes() {
  return (
    <Suspense fallback={<LoadingPanel label="Loading workspace..." />}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />

        <Route element={<ProtectedRoute />}>
          <Route element={<AppShell />}>
            <Route path="/" element={<Navigate to="/dashboard" replace />} />
            <Route path="/ask" element={<AskTruthGuardPage />} />
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/upload" element={<UploadDocumentsPage />} />
            <Route path="/documents" element={<DocumentsPage />} />
            <Route path="/documents/:documentId" element={<DocumentDetailPage />} />
            <Route path="/evidence-claims" element={<EvidenceClaimsPage />} />
            <Route path="/claims" element={<EvidenceClaimsPage />} />
            <Route path="/compare" element={<CompareClaimsPage />} />
            <Route path="/amendments" element={<AmendmentsPage />} />
            <Route path="/temporal" element={<AmendmentsPage />} />
            <Route path="/conflicts" element={<ConflictsPage />} />
            <Route path="/graph" element={<GraphPage />} />
            <Route path="/verification" element={<VerificationPage />} />
            <Route path="/reasoning" element={<ReasoningPage />} />
            <Route path="/ai-lab/training" element={<TrainingStudioPage />} />
            <Route path="/ai-lab/models" element={<ModelsRegistryPage />} />
            <Route path="/ai-lab/explainability" element={<ExplainabilityPage />} />
            <Route path="/ai-lab/explainability/:executionId" element={<ExplainabilityPage />} />
            <Route path="/ai-lab/evaluation" element={<ModelEvaluationPage />} />
            <Route path="/benchmark" element={<BenchmarkPage />} />
            <Route path="/reports" element={<ReportsPage />} />
            <Route path="/workflows" element={<WorkflowsPage />} />
            <Route path="/reviews" element={<HumanReviewPage />} />
            <Route path="/search" element={<SearchPage />} />
            <Route path="/settings" element={<SettingsPage />} />

            <Route element={<ProtectedRoute allowedRoles={["ADMIN", "REVIEWER"]} />}>
              <Route path="/audit-logs" element={<AuditLogsPage />} />
            </Route>

            <Route element={<ProtectedRoute allowedRoles={["ADMIN"]} />}>
              <Route path="/admin/users" element={<AdminUsersPage />} />
            </Route>
          </Route>
        </Route>

        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </Suspense>
  );
}

class AppErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { hasError: boolean; message: string }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, message: error.message };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen flex flex-col items-center justify-center p-6 text-center space-y-3">
          <h2 className="text-lg font-semibold">Unexpected Interface Error</h2>
          <p className="text-sm text-muted-foreground max-w-md">{this.state.message}</p>
          <button
            className="rounded-md bg-primary px-4 py-2 text-sm text-primary-foreground"
            onClick={() => window.location.reload()}
          >
            Reload Workspace
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

export default function App() {
  const [showSplash, setShowSplash] = React.useState(() => {
    try {
      return window.sessionStorage.getItem("tg_splash_seen") !== "1";
    } catch {
      return false;
    }
  });

  const handleSplashComplete = React.useCallback(() => {
    try {
      window.sessionStorage.setItem("tg_splash_seen", "1");
    } catch {
      // ignore storage restrictions
    }
    setShowSplash(false);
  }, []);

  return (
    <AppErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider>
          <NotificationProvider>
            <AuthProvider>
              <BrowserRouter>
                {showSplash && <SplashScreen onComplete={handleSplashComplete} />}
                <AppRoutes />
              </BrowserRouter>
            </AuthProvider>
          </NotificationProvider>
        </ThemeProvider>
      </QueryClientProvider>
    </AppErrorBoundary>
  );
}
