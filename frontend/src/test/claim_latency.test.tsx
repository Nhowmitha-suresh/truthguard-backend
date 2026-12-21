import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { NotificationProvider } from "@/contexts/NotificationContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { EvidenceClaimsPage } from "@/pages/EvidenceClaimsPage";
import { apiClient } from "@/lib/api";

function renderWithProviders(element: React.ReactNode, route = "/evidence-claims") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <NotificationProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={[route]}>
              <Routes>
                <Route path={route} element={element} />
              </Routes>
            </MemoryRouter>
          </AuthProvider>
        </NotificationProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

describe("EvidenceClaimsPage Performance & Latency Monitor", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("displays per-claim timing in seconds, Unavailable for missing/failed metrics, and aggregates", async () => {
    const now = new Date().toISOString();
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/documents") {
        return {
          data: {
            items: [
              {
                document_id: "doc-1",
                filename: "ED-2026-07.pdf",
                document_type: "REGULATORY",
                authority_rank: 70,
                processing_status: "COMPLETED",
                chunk_count: 2,
                claim_count: 3,
                injection_flagged: false,
                is_archived: false,
                archived_at: null,
                created_at: now,
              },
            ],
            total: 1,
            offset: 0,
            limit: 100,
          },
        };
      }
      if (url === "/api/v1/claims") {
        return {
          data: {
            items: [
              {
                claim_id: "claim-001-aaaa",
                document_id: "doc-1",
                document_version_id: "ver-1",
                evidence_id: "ev-1",
                subject: "Employees",
                predicate: "in_office_days",
                object_value: "4 days",
                claim_text: "Employees must work 4 days.",
                claim_type: "POLICY_FACT",
                normalized_value: "4",
                normalized_unit: "days",
                normalized_date: "2026-08-10",
                confidence: 0.95,
                extraction_method: "LLM_QWEN3",
                metadata: {},
                execution_metrics: {
                  model_name: "gemini-3.5-flash-lite",
                  provider: "gemini",
                  llm_latency_ms: 1250,
                  claim_processing_time_ms: 1680,
                  status: "SUCCESS",
                  retry_count: 0,
                },
                entities: [],
                created_at: now,
                updated_at: now,
              },
              {
                claim_id: "claim-002-bbbb",
                document_id: "doc-1",
                document_version_id: "ver-1",
                evidence_id: "ev-1",
                subject: "Executives",
                predicate: "exception",
                object_value: "2 days",
                claim_text: "Band 6+ may retain 2 days.",
                claim_type: "POLICY_FACT",
                normalized_value: "2",
                normalized_unit: "days",
                normalized_date: "2026-08-10",
                confidence: 0.85,
                extraction_method: "DETERMINISTIC",
                metadata: {},
                execution_metrics: {
                  model_name: "gemini-3.5-flash-lite",
                  provider: "gemini",
                  llm_latency_ms: null,
                  claim_processing_time_ms: 410,
                  status: "FAILED",
                  retry_count: 2,
                },
                entities: [],
                created_at: now,
                updated_at: now,
              },
              {
                claim_id: "claim-003-cccc",
                document_id: "doc-1",
                document_version_id: "ver-1",
                evidence_id: "ev-1",
                subject: "Legacy Rule",
                predicate: "note",
                object_value: "Legacy",
                claim_text: "Legacy claim without timing.",
                claim_type: "POLICY_FACT",
                normalized_value: null,
                normalized_unit: null,
                normalized_date: null,
                confidence: 0.8,
                extraction_method: "DETERMINISTIC",
                metadata: {},
                execution_metrics: null,
                entities: [],
                created_at: now,
                updated_at: now,
              },
            ],
            total: 3,
            offset: 0,
            limit: 100,
            performance_summary: {
              total_claims: 3,
              claims_with_llm_timing: 1,
              avg_llm_latency_ms: 1250,
              min_llm_latency_ms: 1250,
              max_llm_latency_ms: 1250,
              wall_clock_duration_ms: 2100,
            },
          },
        };
      }
      return { data: { items: [], total: 0, offset: 0, limit: 100 } };
    });

    renderWithProviders(<EvidenceClaimsPage />);

    const toggleBtn = await screen.findByRole("button", { name: /Performance & Latency/i });
    fireEvent.click(toggleBtn);

    await waitFor(() => {
      expect(screen.getByText("Claim 01")).toBeInTheDocument();
      expect(screen.getAllByText("1.25 seconds").length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText("1.68 seconds")).toBeInTheDocument();
      expect(screen.getByText("0.41 seconds")).toBeInTheDocument();
      expect(screen.getByText("Completed")).toBeInTheDocument();
      expect(screen.getByText("Failed")).toBeInTheDocument();
      expect(screen.getByText("Retries: 2")).toBeInTheDocument();
      expect(screen.getAllByText("Unavailable").length).toBeGreaterThanOrEqual(2);
    });
  });
});
