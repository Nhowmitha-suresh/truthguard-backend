import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StatusBadge } from "@/components/StatusBadge";
import { ExecutionModeBadge } from "@/components/FeedbackStates";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { NotificationProvider } from "@/contexts/NotificationContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { AppRoutes } from "@/App";
import { apiClient } from "@/lib/api";

describe("TruthGuard Frontend Components & Routing", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders semantic status badges cleanly", () => {
    render(
      <div>
        <StatusBadge value="VERIFIED" />
        <StatusBadge value="ABSTAINED" />
        <StatusBadge value="HUMAN_REVIEW_REQUIRED" />
      </div>
    );
    expect(screen.getByText("VERIFIED")).toBeInTheDocument();
    expect(screen.getByText("ABSTAINED")).toBeInTheDocument();
    expect(screen.getByText("HUMAN_REVIEW_REQUIRED")).toBeInTheDocument();
  });

  it("distinguishes Deterministic test mode vs Live LLM display label", () => {
    const { rerender } = render(<ExecutionModeBadge label="Deterministic test mode" />);
    expect(screen.getByText("Deterministic test mode")).toBeInTheDocument();

    rerender(<ExecutionModeBadge label="Live LLM" />);
    expect(screen.getByText("Live LLM")).toBeInTheDocument();
  });

  it("redirects unauthenticated user to Admin bootstrap when workspace uninitialized", async () => {
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return {
          data: { initialized: false, auth_required: true, public_registration_allowed: true },
        } as never;
      }
      throw new Error("Unauthorized");
    });

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <ThemeProvider>
          <NotificationProvider>
            <AuthProvider>
              <MemoryRouter initialEntries={["/dashboard"]}>
                <AppRoutes />
              </MemoryRouter>
            </AuthProvider>
          </NotificationProvider>
        </ThemeProvider>
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("Initialize Administrator")).toBeInTheDocument();
    });
  });

  it("renders dashboard KPIs and charts when authenticated", async () => {
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return {
          data: { initialized: true, auth_required: true, public_registration_allowed: true },
        } as never;
      }
      if (url === "/api/v1/auth/me") {
        return {
          data: {
            user_id: "u1",
            email: "admin@truthguard.local",
            username: "admin",
            full_name: "TruthGuard Admin",
            role: "ADMIN",
            is_active: true,
            failed_login_attempts: 0,
            locked_until: null,
            last_login_at: null,
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          },
        } as never;
      }
      if (url === "/api/v1/settings") {
        return { data: { execution_mode_label: "Deterministic test mode" } } as never;
      }
      if (url === "/health") {
        return {
          data: {
            status: "ok",
            app_name: "TruthGuard",
            version: "1.0.0",
            environment: "test",
            execution_mode: "deterministic",
            execution_mode_label: "Deterministic test mode",
            llm_model: "qwen3",
            embedding_model: "nomic",
            timestamp: new Date().toISOString(),
          },
        } as never;
      }
      if (url === "/api/v1/health/ready") {
        return { data: { ready: true, checks: [], timestamp: new Date().toISOString() } } as never;
      }
      if (
        url === "/api/v1/documents" ||
        url === "/api/v1/amendments" ||
        url === "/api/v1/relationships" ||
        url === "/api/v1/verification" ||
        url === "/api/v1/reasoning"
      ) {
        return { data: { items: [], total: 0, offset: 0, limit: 100 } } as never;
      }
      if (url === "/api/v1/dashboard/summary") {
        return {
          data: {
            execution_mode: "deterministic",
            execution_mode_label: "Deterministic test mode",
            total_documents: 4,
            archived_documents: 0,
            injection_flagged_documents: 1,
            total_evidence: 12,
            total_claims: 9,
            total_amendments: 2,
            flagged_amendments: 1,
            total_verifications: 5,
            total_reasoning_runs: 3,
            pending_reviews: 2,
            completed_reviews: 1,
            active_workflows: 0,
            failed_workflows: 0,
            verification_breakdown: [{ label: "ABSTAINED", count: 3 }],
            document_type_breakdown: [{ label: "ORIGINAL_POLICY", count: 3 }],
            workflow_status_breakdown: [{ label: "COMPLETED", count: 4 }],
            recent_verifications: [],
            recent_workflows: [],
          },
        } as never;
      }
      return { data: {} } as never;
    });

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <ThemeProvider>
          <NotificationProvider>
            <AuthProvider>
              <MemoryRouter initialEntries={["/dashboard"]}>
                <AppRoutes />
              </MemoryRouter>
            </AuthProvider>
          </NotificationProvider>
        </ThemeProvider>
      </QueryClientProvider>
    );

    await waitFor(
      () => {
        expect(screen.getByText("Executive Operations Overview")).toBeInTheDocument();
      },
      { timeout: 5000 }
    );
    expect(screen.getAllByText("4").length).toBeGreaterThan(0);
    expect(screen.getByText(/12 evidence spans indexed/i)).toBeInTheDocument();
    expect(screen.getByText("9")).toBeInTheDocument();
    expect(screen.getByText("Users & RBAC")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: /Floating feature navigation/i })).toBeInTheDocument();
    expect(screen.getByText("Ask & Verify")).toBeInTheDocument();
    expect(screen.getByText("Ledger")).toBeInTheDocument();
    expect(screen.getByText("AI Lab")).toBeInTheDocument();
  });

  it("renders asymmetrical landing network constellation and floating auth card on /login", async () => {
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return {
          data: { initialized: true, auth_required: true, public_registration_allowed: true },
        } as never;
      }
      throw new Error("Unauthorized");
    });

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <ThemeProvider>
          <NotificationProvider>
            <AuthProvider>
              <MemoryRouter initialEntries={["/login"]}>
                <AppRoutes />
              </MemoryRouter>
            </AuthProvider>
          </NotificationProvider>
        </ThemeProvider>
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("Sign in to TruthGuard")).toBeInTheDocument();
    });
    expect(screen.getByRole("img", { name: /Abstract document relationship network/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign In" }).className).toContain("bg-[#03FF5A]");
  });
});
