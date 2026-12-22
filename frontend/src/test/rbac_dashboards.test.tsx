import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { NotificationProvider } from "@/contexts/NotificationContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { apiClient } from "@/lib/api";
import { DashboardPage } from "@/pages/DashboardPage";

function renderDashboard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <NotificationProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={["/dashboard"]}>
              <Routes>
                <Route path="/dashboard" element={<DashboardPage />} />
              </Routes>
            </MemoryRouter>
          </AuthProvider>
        </NotificationProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

describe("Role-specific Dashboards", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders Admin Control Center with real metrics for ADMIN role", async () => {
    const now = new Date().toISOString();
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return { data: { initialized: true, auth_required: true, public_registration_allowed: false } } as never;
      }
      if (url === "/api/v1/auth/me") {
        return {
          data: {
            user_id: "u-admin",
            email: "admin@truthguard.local",
            username: "admin_user",
            full_name: "Admin User",
            role: "ADMIN",
            is_active: true,
            failed_login_attempts: 0,
            locked_until: null,
            last_login_at: now,
            created_at: now,
            updated_at: now,
          },
        } as never;
      }
      if (url === "/api/v1/dashboard/role-overview") {
        return {
          data: {
            persona: "ADMIN",
            role: "ADMIN",
            users: {
              total: 4,
              active: 3,
              inactive: 1,
              active_refresh_sessions: 2,
              role_distribution: { ADMIN: 1, VIEWER: 3 },
              recent_logins: [],
            },
            documents: { total: 12, total_claims: 45, unresolved_conflicts: 3 },
            human_review: { pending: 2, completed: 5 },
            recent_security_events: [],
          },
        } as never;
      }
      return { data: {} } as never;
    });

    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText(/Admin Control Center/i)).toBeInTheDocument();
      expect(screen.getByText(/2 Pending/i)).toBeInTheDocument();
      expect(screen.getByText(/Users & Access/i)).toBeInTheDocument();
      expect(screen.getByText(/Audit Logs/i)).toBeInTheDocument();
    });
  });

  it("renders Employee Workspace without Admin controls for VIEWER role", async () => {
    const now = new Date().toISOString();
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return { data: { initialized: true, auth_required: true, public_registration_allowed: false } } as never;
      }
      if (url === "/api/v1/auth/me") {
        return {
          data: {
            user_id: "u-viewer",
            email: "viewer@truthguard.local",
            username: "viewer_user",
            full_name: "Employee Viewer",
            role: "VIEWER",
            is_active: true,
            failed_login_attempts: 0,
            locked_until: null,
            last_login_at: now,
            created_at: now,
            updated_at: now,
          },
        } as never;
      }
      if (url === "/api/v1/dashboard/role-overview") {
        return {
          data: {
            persona: "EMPLOYEE",
            role: "VIEWER",
            authorized_documents: [],
            authorized_document_count: 1,
            temporary_sessions_count: 2,
          },
        } as never;
      }
      return { data: {} } as never;
    });

    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText(/Role: VIEWER · Employee Workspace/i)).toBeInTheDocument();
      expect(screen.getByText(/Authorized shared documents: 1/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/Admin Control Center/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Audit Logs/i)).not.toBeInTheDocument();
  });
});
