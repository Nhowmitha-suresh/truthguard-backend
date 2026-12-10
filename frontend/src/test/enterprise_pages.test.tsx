import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { NotificationProvider } from "@/contexts/NotificationContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { AppRoutes } from "@/App";
import { apiClient } from "@/lib/api";
import { BenchmarkPage } from "@/pages/BenchmarkPage";
import { ReportsPage } from "@/pages/ReportsPage";
import { ConflictsPage } from "@/pages/ConflictsPage";

function renderWithProviders(ui: React.ReactNode, initialEntries = ["/"]) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <NotificationProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={initialEntries}>{ui}</MemoryRouter>
          </AuthProvider>
        </NotificationProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

describe("Enterprise UI Pages & Backend Schema Alignment", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
  });

  it("defaults to dark theme and updates root element class", () => {
    renderWithProviders(<BenchmarkPage />);
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("renders historical Phase 11 Benchmark Center clearly labeled and supports Smoke/Standard toggle", () => {
    renderWithProviders(<BenchmarkPage />);
    expect(screen.getByText(/Benchmark & Evaluation Center/i)).toBeInTheDocument();
    expect(screen.getByText(/Recorded Historical Phase 11 Reference Artifacts/i)).toBeInTheDocument();
    expect(screen.getByText("78.08%")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Smoke \(100 Docs \/ 56 Cases\)/i }));
    expect(screen.getByText("85.71%")).toBeInTheDocument();
  });

  it("enforces backend report format constraints in Reports Center", async () => {
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return {
          data: { initialized: true, auth_required: false, public_registration_allowed: false },
        } as never;
      }
      if (url === "/api/v1/verification") {
        return {
          data: {
            items: [
              {
                verification_id: "ver-12345678",
                query: "Verify SLA penalty clause",
                as_of_date: null,
                execution_mode: "deterministic",
                status: "COMPLETED",
                decision: "VERIFIED",
                primary_abstention_reason: null,
                reason_codes: [],
                review_required: false,
                injection_flagged: false,
                resolved_value: "30 days",
                resolved_unit: "days",
                explanation: "Supported by contract.",
                gate_summary: {},
                iterations: 1,
                document_links: [],
                claim_links: [],
                evidence_links: [],
                created_at: new Date().toISOString(),
                completed_at: null,
              },
            ],
            total: 1,
            offset: 0,
            limit: 50,
          },
        } as never;
      }
      if (url === "/api/v1/reasoning") {
        return { data: { items: [], total: 0, offset: 0, limit: 50 } } as never;
      }
      if (url === "/api/v1/documents") {
        return {
          data: {
            items: [
              {
                document_id: "doc-12345678",
                filename: "master_contract.pdf",
                file_format: "pdf",
                file_size_bytes: 1024,
                sha256: "abc",
                document_type: "CONTRACT",
                classification_confidence: 0.95,
                classification_method: "rules",
                authority_rank: 3,
                status: "COMPLETED",
                effective_date: "2025-01-01",
                version_label: "v1.0",
                is_duplicate_of: null,
                error_message: null,
                chunk_count: 4,
                claim_count: 6,
                injection_flagged: false,
                is_archived: false,
                archived_at: null,
                created_at: new Date().toISOString(),
              },
            ],
            total: 1,
            offset: 0,
            limit: 50,
          },
        } as never;
      }
      return { data: {} } as never;
    });

    renderWithProviders(<ReportsPage />);
    await waitFor(() => {
      expect(screen.getByText("Verify SLA penalty clause")).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "CSV" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Document Dossiers/i }));
    await waitFor(() => {
      expect(screen.getByText("master_contract.pdf")).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: "CSV" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "PDF" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "JSON" })).toBeInTheDocument();
  });

  it("renders Conflict Detection Workspace uniting relationships, verifications, and reviews", async () => {
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return {
          data: { initialized: true, auth_required: false, public_registration_allowed: false },
        } as never;
      }
      if (url === "/api/v1/relationships") {
        return {
          data: {
            items: [
              {
                relationship_id: "rel-1",
                source_document_id: "doc-a",
                target_document_id: "doc-b",
                source_claim_id: "clm-1",
                target_claim_id: "clm-2",
                relationship_type: "CONTRADICTS",
                target_clause_id: "Section 4.1",
                effective_date: "2025-01-01",
                expiry_date: null,
                evidence_reference: "ev-1",
                relationship_basis: "Claim value 20 days conflicts with 15 days",
                is_retroactive: false,
                confidence: 0.91,
              },
            ],
            total: 1,
            offset: 0,
            limit: 100,
          },
        } as never;
      }
      if (url === "/api/v1/verification") {
        return { data: { items: [], total: 0, offset: 0, limit: 100 } } as never;
      }
      if (url === "/api/v1/reviews") {
        return { data: { items: [], total: 0, offset: 0, limit: 100 } } as never;
      }
      if (url === "/api/v1/claims") {
        return { data: { items: [], total: 0, offset: 0, limit: 200 } } as never;
      }
      if (url === "/api/v1/documents") {
        return { data: { items: [], total: 0, offset: 0, limit: 100 } } as never;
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
      return { data: { items: [], total: 0 } } as never;
    });

    renderWithProviders(<ConflictsPage />);
    await waitFor(
      () => {
        expect(screen.getByText(/Conflict Detection & Contradiction Registry/i)).toBeInTheDocument();
        expect(
          screen.getAllByText(/Claim value 20 days conflicts with 15 days/i).length
        ).toBeGreaterThan(0);
      },
      { timeout: 4000 }
    );
  });

  it(
    "renders Knowledge Graph page using backend schema node metadata and source_id/target_id edges",
    async () => {
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return {
          data: { initialized: true, auth_required: false, public_registration_allowed: false },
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
      if (url === "/api/v1/graph") {
        return {
          data: {
            nodes: [
              {
                node_id: "node-doc-1",
                node_type: "DOCUMENT",
                label: "hr_policy.pdf",
                metadata: { authority_rank: 2 },
              },
              {
                node_id: "node-clm-1",
                node_type: "CLAIM",
                label: "Annual Leave = 20 days",
                metadata: { effective_date: "2025-01-01" },
              },
            ],
            edges: [
              {
                source_id: "node-doc-1",
                target_id: "node-clm-1",
                relationship_type: "CONTAINS_CLAIM",
                evidence_reference: "ev-1",
                timestamp: "2025-01-01",
                confidence: 0.98,
                metadata: {},
              },
            ],
            node_count: 2,
            edge_count: 1,
            from_cache: false,
            valid_at: null,
            transaction_at: null,
          },
        } as never;
      }
      if (url === "/api/v1/documents") {
        return { data: { items: [], total: 0, offset: 0, limit: 100 } } as never;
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
      if (url === "/api/v1/settings") {
        return { data: { execution_mode_label: "Deterministic test mode" } } as never;
      }
      if (url === "/api/v1/dashboard/summary") {
        return {
          data: {
            active_workflows: 0,
            failed_workflows: 0,
            pending_reviews: 0,
            recent_verifications: [],
            recent_workflows: [],
          },
        } as never;
      }
      return { data: { items: [], total: 0, offset: 0, limit: 100 } } as never;
    });

    renderWithProviders(<AppRoutes />, ["/graph"]);
    await waitFor(
      () => {
        expect(screen.getByText(/Temporal Conflict Graph \(TCG\)/i)).toBeInTheDocument();
        expect(screen.getByText(/Showing 2 of 2 nodes/i)).toBeInTheDocument();
      },
      { timeout: 15000 }
    );
  },
  25000
);
});
