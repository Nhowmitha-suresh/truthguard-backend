import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { NotificationProvider } from "@/contexts/NotificationContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { apiClient } from "@/lib/api";
import { DocumentsPage } from "@/pages/DocumentsPage";
import { AmendmentsPage } from "@/pages/AmendmentsPage";
import { DocumentDetailPage } from "@/pages/DocumentDetailPage";
import { ConflictsPage } from "@/pages/ConflictsPage";

function renderPage(ui: React.ReactNode, initialEntries = ["/"]) {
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

function mockPublicSettingsGet(extraGet?: (url: string) => unknown) {
  return vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
    if (url === "/api/v1/auth/bootstrap-status") {
      return {
        data: { initialized: true, auth_required: false, public_registration_allowed: false },
      } as never;
    }
    if (url === "/api/v1/auth/me") {
      return {
        data: {
          user_id: "u-1",
          email: "admin@truthguard.local",
          username: "admin",
          full_name: "Admin",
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
    if (extraGet) {
      const hit = extraGet(url);
      if (hit !== undefined) return hit as never;
    }
    return { data: { items: [], total: 0, offset: 0, limit: 50 } } as never;
  });
}

describe("Regression tests for Issues 1, 4, and 6", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
  });

  it("Issue 1: displays an amber warning banner when an uploaded document is a duplicate", async () => {
    mockPublicSettingsGet((url) => {
      if (url === "/api/v1/documents") {
        return { data: { items: [], total: 0, offset: 0, limit: 20 } };
      }
      return undefined;
    });

    vi.spyOn(apiClient, "post").mockResolvedValueOnce({
      data: {
        uploaded_count: 0,
        duplicate_count: 1,
        failed_count: 0,
        items: [
          {
            filename: "07_Information_Security_Policy.pdf",
            document_id: "doc-111",
            status: "COMPLETED",
            document_type: "ORIGINAL_POLICY",
            is_duplicate: true,
            workflow_id: null,
            error_message: null,
          },
        ],
      },
    } as never);

    renderPage(<DocumentsPage />);

    const input = await screen.findByLabelText("Choose documents to upload");
    const file = new File(["pdf"], "07_Information_Security_Policy.pdf", {
      type: "application/pdf",
    });
    fireEvent.change(input, { target: { files: [file] } });
    fireEvent.click(screen.getByRole("button", { name: /Upload & Ingest/i }));

    await waitFor(() => {
      expect(screen.getByTestId("upload-warning-banner")).toBeInTheDocument();
    });
    expect(screen.getByTestId("upload-warning-banner").textContent).toMatch(/Duplicate upload skipped/i);
    expect(screen.getByTestId("upload-warning-banner").textContent).toMatch(
      /0 newly ingested · 1 duplicate skipped/i
    );
  });

  it("Issue 4: safely handles zero-amendment document lineage using aligned backend fields", async () => {
    mockPublicSettingsGet((url) => {
      if (url === "/api/v1/documents") {
        return {
          data: {
            items: [
              {
                document_id: "doc-zero-amd",
                filename: "08_Travel_Expense_Policy.docx",
                file_format: "docx",
                file_size_bytes: 1200,
                sha256: "abc",
                document_type: "ORIGINAL_POLICY",
                classification_confidence: 0.9,
                classification_method: "RULE_BASED",
                authority_rank: 50,
                status: "COMPLETED",
                effective_date: "2024-03-01",
                version_label: "v1",
                is_duplicate_of: null,
                error_message: null,
                chunk_count: 2,
                claim_count: 1,
                injection_flagged: false,
                is_archived: false,
                archived_at: null,
                created_at: new Date().toISOString(),
              },
            ],
            total: 1,
            offset: 0,
            limit: 100,
          },
        };
      }
      if (url.includes("/api/v1/amendments/documents/doc-zero-amd/lineage")) {
        return {
          data: {
            document_id: "doc-zero-amd",
            filename: "08_Travel_Expense_Policy.docx",
            document_effective_date: "2024-03-01",
            as_of_date: "2026-01-01",
            clause_id: null,
            total_steps: 0,
            authoritative_count: 0,
            unresolved_count: 0,
            lineage_steps: [],
            unresolved_amendments: [],
            flags: [],
            abstention_reasons: [],
          },
        };
      }
      return undefined;
    });

    renderPage(<AmendmentsPage />);
    const select = await screen.findByLabelText("Select document to inspect chronological lineage");
    fireEvent.change(select, { target: { value: "doc-zero-amd" } });

    await waitFor(() => {
      expect(screen.getByTestId("empty-lineage-message")).toBeInTheDocument();
    });
    expect(screen.getByText(/Effective: 2024-03-01/)).toBeInTheDocument();
  });

  it("Issue 4b: DocumentDetailPage amendments tab renders cleanly with zero amendments", async () => {
    mockPublicSettingsGet((url) => {
      if (url === "/api/v1/documents/doc-detail-1") {
        return {
          data: {
            document_id: "doc-detail-1",
            filename: "07_Information_Security_Policy.pdf",
            file_format: "pdf",
            file_size_bytes: 900,
            sha256: "xyz",
            document_type: "ORIGINAL_POLICY",
            classification_confidence: 0.9,
            classification_method: "RULE_BASED",
            authority_rank: 50,
            status: "COMPLETED",
            effective_date: "2024-04-01",
            version_label: "v1",
            is_duplicate_of: null,
            error_message: null,
            chunk_count: 1,
            claim_count: 1,
            injection_flagged: false,
            is_archived: false,
            archived_at: null,
            created_at: new Date().toISOString(),
            classification_evidence_span: "Information Security",
            metadata: {},
            versions: [],
            chunks: [],
          },
        };
      }
      if (url.includes("/lineage")) {
        return {
          data: {
            document_id: "doc-detail-1",
            filename: "07_Information_Security_Policy.pdf",
            document_effective_date: "2024-04-01",
            as_of_date: null,
            clause_id: null,
            total_steps: 0,
            authoritative_count: 0,
            unresolved_count: 0,
            lineage_steps: [],
            unresolved_amendments: [],
            flags: [],
            abstention_reasons: [],
          },
        };
      }
      return undefined;
    });

    renderPage(
      <Routes>
        <Route path="/documents/:documentId" element={<DocumentDetailPage />} />
      </Routes>,
      ["/documents/doc-detail-1"]
    );

    const tab = await screen.findByRole("button", { name: /Amendments \(0\)/i });
    fireEvent.click(tab);

    await waitFor(() => {
      expect(screen.getByText(/Chronological Document Lineage \(0\)/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/No amendment or supersession lineage linked/i)).toBeInTheDocument();
  });

  it("Issue 6: ConflictsPage excludes NO_EVIDENCE and AUTHORITY_UNKNOWN non-contradiction escalations", async () => {
    mockPublicSettingsGet((url) => {
      if (url === "/api/v1/verification") {
        return {
          data: {
            items: [
              {
                verification_id: "ver-no-ev",
                query: "Unsupported cryptocurrency rule",
                as_of_date: null,
                execution_mode: "deterministic",
                status: "COMPLETED",
                decision: "HUMAN_REVIEW_REQUIRED",
                primary_abstention_reason: "NO_EVIDENCE",
                reason_codes: ["NO_EVIDENCE"],
                review_required: true,
                injection_flagged: false,
                resolved_value: null,
                resolved_unit: null,
                explanation: "No supporting evidence found.",
                gate_summary: { contradiction_confirmed: false },
                iterations: 1,
                document_links: [],
                claim_links: [],
                evidence_links: [],
                created_at: new Date().toISOString(),
                completed_at: null,
              },
              {
                verification_id: "ver-auth-unk",
                query: "Ambiguous document authority rule",
                as_of_date: null,
                execution_mode: "deterministic",
                status: "COMPLETED",
                decision: "HUMAN_REVIEW_REQUIRED",
                primary_abstention_reason: "AUTHORITY_UNKNOWN",
                reason_codes: ["AUTHORITY_UNKNOWN"],
                review_required: true,
                injection_flagged: false,
                resolved_value: null,
                resolved_unit: null,
                explanation: "Authority unknown.",
                gate_summary: { contradiction_confirmed: false },
                iterations: 1,
                document_links: [],
                claim_links: [],
                evidence_links: [],
                created_at: new Date().toISOString(),
                completed_at: null,
              },
              {
                verification_id: "ver-real-conflict",
                query: "Remote work days limit contradiction",
                as_of_date: "2025-06-01",
                execution_mode: "deterministic",
                status: "COMPLETED",
                decision: "CONTRADICTED",
                primary_abstention_reason: null,
                reason_codes: [],
                review_required: false,
                injection_flagged: false,
                resolved_value: "2",
                resolved_unit: "days",
                explanation: "Clean contradiction.",
                gate_summary: { contradiction_confirmed: true },
                iterations: 1,
                document_links: [],
                claim_links: [],
                evidence_links: [],
                created_at: new Date().toISOString(),
                completed_at: null,
              },
            ],
            total: 3,
            offset: 0,
            limit: 50,
          },
        };
      }
      if (url === "/api/v1/reviews") {
        return {
          data: {
            items: [
              {
                review_id: "rev-no-ev",
                verification_id: "ver-no-ev",
                query: "Unsupported cryptocurrency rule review",
                status: "PENDING",
                reason_codes: ["NO_EVIDENCE"],
                conflicting_claims: [],
                document_references: [],
                ai_recommendation: "ABSTAINED",
                reviewer_decision: null,
                reviewer_explanation: null,
                reviewed_by: null,
                reviewed_at: null,
                created_at: new Date().toISOString(),
              },
            ],
            total: 1,
            offset: 0,
            limit: 50,
          },
        };
      }
      return undefined;
    });

    renderPage(<ConflictsPage />);

    await waitFor(() => {
      expect(screen.getByText(/Remote work days limit contradiction/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/Unsupported cryptocurrency rule/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Ambiguous document authority rule/i)).not.toBeInTheDocument();
  });

  it("Phase 8: DocumentsPage displays persisted conflict, agreement, supersession, duplicate, and temporal counts", async () => {
    mockPublicSettingsGet((url) => {
      if (url === "/api/v1/documents") {
        return {
          data: {
            items: [
              {
                document_id: "doc-amend-b",
                filename: "03_Travel_Policy_Amendment_B_v2.docx",
                file_format: "docx",
                file_size_bytes: 2048,
                sha256: "abc123",
                document_type: "AMENDMENT",
                classification_confidence: 0.95,
                authority_rank: 80,
                status: "COMPLETED",
                version_label: "v2.0",
                effective_date: "2025-09-01",
                is_duplicate_of: null,
                chunk_count: 2,
                claim_count: 6,
                conflict_count: 2,
                agreement_count: 1,
                supersession_count: 1,
                duplicate_count: 1,
                temporal_conflict_count: 1,
                injection_flagged: false,
                is_archived: false,
                created_at: new Date().toISOString(),
              },
            ],
            total: 1,
            offset: 0,
            limit: 20,
          },
        };
      }
      if (url === "/api/v1/relationships") {
        return {
          data: {
            items: [
              {
                relationship_id: "rel-1",
                source_claim_id: "claim-faq",
                target_claim_id: "claim-amend-b",
                resolved_source_document_id: "doc-faq",
                resolved_target_document_id: "doc-amend-b",
                relationship_type: "STALE_INFORMATION",
                relationship_basis: "VALIDATED_EVIDENCE",
                evidence_id: "ev-1",
                evidence_reference: "Hotel cap INR 7,500 vs INR 8,000",
                confidence: 0.91,
                effective_date: "2025-09-01",
                reasoning_explanation: "FAQ reflects outdated pre-amendment hotel limit.",
                metadata: {},
                created_at: new Date().toISOString(),
              },
            ],
            total: 1,
            offset: 0,
            limit: 100,
          },
        };
      }
      return undefined;
    });

    renderPage(<DocumentsPage />);

    await waitFor(() => {
      expect(screen.getByText("03_Travel_Policy_Amendment_B_v2.docx")).toBeInTheDocument();
    });
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText(/✓1/)).toBeInTheDocument();
    expect(screen.getByText(/↻1/)).toBeInTheDocument();
    expect(screen.getByText(/≡1/)).toBeInTheDocument();
    expect(screen.getByText(/⏱1/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Analyze Conflicts/i })).toBeInTheDocument();
  });

  it("Phase 8: ConflictsPage renders claim-resolved semantic conflict types and reasoning", async () => {
    mockPublicSettingsGet((url) => {
      if (url === "/api/v1/documents") {
        return {
          data: {
            items: [
              {
                document_id: "doc-faq",
                filename: "04_Finance_FAQ_Travel_2025.docx",
                file_format: "docx",
                file_size_bytes: 1024,
                sha256: "faq1",
                document_type: "SUPPORTING_EVIDENCE",
                classification_confidence: 0.9,
                authority_rank: 35,
                status: "COMPLETED",
                version_label: "v1.0",
                effective_date: "2025-05-05",
                is_duplicate_of: null,
                chunk_count: 1,
                claim_count: 3,
                conflict_count: 1,
                agreement_count: 0,
                supersession_count: 0,
                duplicate_count: 0,
                temporal_conflict_count: 1,
                injection_flagged: false,
                is_archived: false,
                created_at: new Date().toISOString(),
              },
              {
                document_id: "doc-amend-b",
                filename: "03_Travel_Policy_Amendment_B_v2.docx",
                file_format: "docx",
                file_size_bytes: 2048,
                sha256: "amb1",
                document_type: "AMENDMENT",
                classification_confidence: 0.95,
                authority_rank: 80,
                status: "COMPLETED",
                version_label: "v2.0",
                effective_date: "2025-09-01",
                is_duplicate_of: null,
                chunk_count: 1,
                claim_count: 5,
                conflict_count: 1,
                agreement_count: 0,
                supersession_count: 1,
                duplicate_count: 0,
                temporal_conflict_count: 1,
                injection_flagged: false,
                is_archived: false,
                created_at: new Date().toISOString(),
              },
            ],
            total: 2,
            offset: 0,
            limit: 100,
          },
        };
      }
      if (url === "/api/v1/relationships") {
        return {
          data: {
            items: [
              {
                relationship_id: "rel-stale-1",
                source_claim_id: "c-faq",
                target_claim_id: "c-b",
                resolved_source_document_id: "doc-faq",
                resolved_target_document_id: "doc-amend-b",
                relationship_type: "STALE_INFORMATION",
                relationship_basis: "VALIDATED_EVIDENCE",
                evidence_id: "ev-1",
                evidence_reference: "Hotel cap INR 7,500 vs INR 8,000",
                confidence: 0.91,
                effective_date: "2025-09-01",
                reasoning_explanation: "Explanatory FAQ conflicts with Amendment B after Sept 1.",
                metadata: {},
                created_at: new Date().toISOString(),
              },
            ],
            total: 1,
            offset: 0,
            limit: 100,
          },
        };
      }
      return undefined;
    });

    renderPage(<ConflictsPage />);

    await waitFor(() => {
      expect(screen.getAllByText(/04_Finance_FAQ_Travel_2025\.docx/i).length).toBeGreaterThan(0);
    });
    fireEvent.click(screen.getAllByText(/04_Finance_FAQ_Travel_2025\.docx/i)[0]);
    await waitFor(() => {
      expect(
        screen.getByText(/Explanatory FAQ conflicts with Amendment B after Sept 1/i)
      ).toBeInTheDocument();
    });
  });
});
