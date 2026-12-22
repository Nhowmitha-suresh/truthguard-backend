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

  it("renders redesigned 4-card dashboard and minimal top navigation when authenticated", async () => {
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
            email: "employee@truthguard.local",
            username: "employee",
            full_name: "TruthGuard Admin",
            role: "VIEWER",
            is_active: true,
            failed_login_attempts: 0,
            locked_until: null,
            last_login_at: null,
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          },
        } as never;
      }
      if (url === "/api/v1/dashboard/role-overview") {
        return {
          data: {
            persona: "EMPLOYEE",
            role: "VIEWER",
            authorized_documents: [],
            authorized_document_count: 0,
            temporary_sessions_count: 0,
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
        expect(screen.getByText(/Welcome, TruthGuard Admin/i)).toBeInTheDocument();
      },
      { timeout: 5000 }
    );
    const nav = screen.getByRole("navigation", { name: /Primary feature cards/i });
    expect(nav).toBeInTheDocument();
    expect(screen.getByText("Upload Documents")).toBeInTheDocument();
    expect(screen.getByText("My Documents")).toBeInTheDocument();
    expect(screen.getByText("Ask TruthGuard")).toBeInTheDocument();
    expect(screen.getByText("Knowledge Graph")).toBeInTheDocument();
    expect(screen.queryByText("AI Training Studio")).not.toBeInTheDocument();
    expect(screen.queryByText("Model Registry")).not.toBeInTheDocument();
  });

  it("renders Welcome to TruthGuard login card with password toggle on /login", async () => {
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
      expect(screen.getByText("Welcome to TruthGuard")).toBeInTheDocument();
    });
    expect(screen.getByRole("img", { name: /Abstract document relationship network/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show password" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign In" }).className).toContain("bg-[#03FF5A]");
  });
});
