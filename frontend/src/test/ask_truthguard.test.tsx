import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { NotificationProvider } from "@/contexts/NotificationContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { apiClient } from "@/lib/api";
import { AskTruthGuardPage } from "@/pages/AskTruthGuardPage";

function renderWithProviders(element: React.ReactNode, route = "/ask") {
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

describe("Ask TruthGuard isolated workspace", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it("renders session Q&A workspace, asks grounded historical question, and clears session", async () => {
    const now = new Date().toISOString();
    const sessionDetail = {
      session_id: "sess-1111-2222",
      title: "Ad-hoc Review",
      status: "ACTIVE",
      owner_username: "admin",
      expires_at: now,
      created_at: now,
      updated_at: now,
      documents: [
        {
          document_id: "doc-temp-1",
          filename: "vendor_sla.txt",
          document_type: "CONTRACT",
          authority_rank: 40,
          effective_date: "2025-01-01",
          chunk_count: 1,
          claim_count: 2,
          injection_flagged: false,
          created_at: now,
        },
      ],
      relationship_count: 0,
      conflict_count: 0,
      amendment_count: 0,
    };

    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return { data: { initialized: true, auth_required: false, public_registration_allowed: true } } as never;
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
            created_at: now,
            updated_at: now,
          },
        } as never;
      }
      if (url === "/api/v1/temp-sessions") {
        return { data: { items: [sessionDetail], total: 1 } } as never;
      }
      if (url === "/api/v1/temp-sessions/sess-1111-2222") {
        return { data: sessionDetail } as never;
      }
      if (url === "/api/v1/temp-sessions/sess-1111-2222/evidence") {
        return {
          data: {
            items: [
              {
                evidence_id: "ev-temp-1",
                document_id: "doc-temp-1",
                version_id: "ver-1",
                chunk_id: "ch-1",
                evidence_text: "Response SLA is 12 hours for Severity-1 incidents.",
                evidence_category: "CONTRACTUAL_OBLIGATION",
                page_number: 1,
                start_offset: 0,
                end_offset: 48,
                extraction_method: "rule_based",
                confidence_score: 0.9,
                metadata: {},
                created_at: now,
                updated_at: now,
              },
            ],
            total: 1,
            offset: 0,
            limit: 50,
          },
        } as never;
      }
      if (url === "/api/v1/temp-sessions/sess-1111-2222/claims") {
        return {
          data: {
            items: [
              {
                claim_id: "cl-temp-1",
                document_id: "doc-temp-1",
                document_version_id: "ver-1",
                evidence_id: "ev-temp-1",
                subject: "vendor",
                predicate: "response_sla",
                object_value: "12 hours",
                claim_text: "Response SLA is 12 hours",
                claim_type: "OBLIGATION",
                normalized_value: "12",
                normalized_unit: "hours",
                normalized_date: null,
                confidence: 0.9,
                extraction_method: "rule_based",
                metadata: {},
                entities: [],
                created_at: now,
                updated_at: now,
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

    vi.spyOn(apiClient, "post").mockImplementation(async (url: string) => {
      if (url === "/api/v1/temp-sessions/sess-1111-2222/ask") {
        return {
          data: {
            session_id: "sess-1111-2222",
            question: "What is the escalation SLA?",
            as_of_date: "2025-05-01",
            temporal_mode: "HISTORICAL",
            answer: "Based on vendor_sla.txt (effective 2025-01-01): Response SLA is 12 hours.",
            classification: "SUPPORTED",
            confidence: 0.9,
            abstention_reason: null,
            uncertainty_explanation: "Supported cleanly by active session evidence.",
            active_rule_summary: "vendor_sla.txt (p.1, effective 2025-01-01)",
            supporting_evidence: [
              {
                evidence_id: "ev-1",
                document_id: "doc-temp-1",
                filename: "vendor_sla.txt",
                page_number: 1,
                quote: "Vendor escalation response SLA is 12 hours.",
                stance: "SUPPORTS",
                effective_date: "2025-01-01",
                authority_rank: 40,
              },
            ],
            contradicting_evidence: [],
            detected_conflicts: [],
            reasoning_trace: [
              { step_order: 1, stage: "Session Document Scope", status: "PASSED", summary: "Scoped to session" },
            ],
          },
        } as never;
      }
      return { data: {} } as never;
    });

    const delSpy = vi.spyOn(apiClient, "delete").mockResolvedValue({
      data: {
        session_id: "sess-1111-2222",
        deleted_documents: 1,
        deleted_files: 1,
        message: "Cleared temporary session",
      },
    } as never);

    renderWithProviders(<AskTruthGuardPage />);
    fireEvent.click(screen.getByRole("tab", { name: /Document Intelligence/i }));

    await waitFor(() => {
      expect(screen.getByText("vendor_sla.txt")).toBeInTheDocument();
    });

    fireEvent.change(
      screen.getByPlaceholderText(/Ask what a policy requires/i),
      { target: { value: "What is the escalation SLA?" } }
    );
    fireEvent.change(screen.getByLabelText("As-of date"), { target: { value: "2025-05-01" } });
    fireEvent.click(screen.getByRole("button", { name: /Ask TruthGuard/i }));

    await waitFor(() => {
      expect(
        screen.getAllByText((_c, el) =>
          Boolean(el?.textContent?.includes("Response SLA is 12 hours"))
        ).length
      ).toBeGreaterThanOrEqual(1);
    });
    expect(screen.queryByText(/Vendor escalation response SLA is 12 hours/i)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Why this answer\?/i }));
    expect(screen.getByText(/Vendor escalation response SLA is 12 hours/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /View Temporary Claims & Evidence/i }));
    await waitFor(() => {
      expect(screen.getByText(/Temporary Claims \(1\)/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Response SLA is 12 hours for Severity-1 incidents\./i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Clear Session/i }));
    await waitFor(() => {
      expect(delSpy).toHaveBeenCalledWith("/api/v1/temp-sessions/sess-1111-2222");
    });
  });

  it("shows inline validation on empty session without calling /ask and preserves typed question", async () => {
    const now = new Date().toISOString();
    const emptySession = {
      session_id: "sess-empty-001",
      title: "Empty Session",
      status: "ACTIVE",
      owner_username: "admin",
      expires_at: now,
      created_at: now,
      updated_at: now,
      documents: [],
      relationship_count: 0,
      conflict_count: 0,
      amendment_count: 0,
    };

    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return { data: { initialized: true, auth_required: false, public_registration_allowed: true } } as never;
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
            created_at: now,
            updated_at: now,
          },
        } as never;
      }
      if (url === "/api/v1/temp-sessions") {
        return { data: { items: [emptySession], total: 1 } } as never;
      }
      if (url === "/api/v1/temp-sessions/sess-empty-001") {
        return { data: emptySession } as never;
      }
      return { data: {} } as never;
    });

    const postSpy = vi.spyOn(apiClient, "post").mockResolvedValue({ data: {} } as never);

    renderWithProviders(<AskTruthGuardPage />);
    fireEvent.click(screen.getByRole("tab", { name: /Document Intelligence/i }));

    await waitFor(() => {
      expect(screen.getByText(/Session is empty/i)).toBeInTheDocument();
    });

    const textarea = screen.getByPlaceholderText(/Ask what a policy requires/i) as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: "What is the hotel reimbursement limit?" } });
    fireEvent.click(screen.getByRole("button", { name: /Ask TruthGuard/i }));

    await waitFor(() => {
      expect(
        screen.getByText(
          "Upload at least one document to this session before asking an evidence-grounded question."
        )
      ).toBeInTheDocument();
    });
    expect(postSpy).not.toHaveBeenCalled();
    expect(textarea.value).toBe("What is the hotel reimbursement limit?");
  });

  it("shows loading state, prevents duplicate clicks, and displays API errors", async () => {
    const now = new Date().toISOString();
    const sessionDetail = {
      session_id: "sess-live-002",
      title: "Live Session",
      status: "ACTIVE",
      owner_username: "admin",
      expires_at: now,
      created_at: now,
      updated_at: now,
      documents: [
        {
          document_id: "doc-1",
          filename: "travel.pdf",
          document_type: "ORIGINAL_POLICY",
          authority_rank: 60,
          effective_date: "2026-01-01",
          chunk_count: 1,
          claim_count: 1,
          injection_flagged: false,
          created_at: now,
        },
      ],
      relationship_count: 0,
      conflict_count: 0,
      amendment_count: 0,
    };

    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return { data: { initialized: true, auth_required: false, public_registration_allowed: true } } as never;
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
            created_at: now,
            updated_at: now,
          },
        } as never;
      }
      if (url === "/api/v1/temp-sessions") {
        return { data: { items: [sessionDetail], total: 1 } } as never;
      }
      if (url === "/api/v1/temp-sessions/sess-live-002") {
        return { data: sessionDetail } as never;
      }
      return { data: {} } as never;
    });

    let rejectPost!: (err: unknown) => void;
    const postSpy = vi.spyOn(apiClient, "post").mockImplementation(
      () =>
        new Promise((_, reject) => {
          rejectPost = reject;
        }) as never
    );
    const consoleErrSpy = vi.spyOn(console, "error").mockImplementation(() => {});

    renderWithProviders(<AskTruthGuardPage />);
    fireEvent.click(screen.getByRole("tab", { name: /Document Intelligence/i }));

    await waitFor(() => {
      expect(screen.getByText("travel.pdf")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByPlaceholderText(/Ask what a policy requires/i), {
      target: { value: "What is the hotel cap?" },
    });

    const btn = screen.getByRole("button", { name: /Ask TruthGuard/i });
    fireEvent.click(btn);
    fireEvent.click(btn);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Verifying Evidence/i })).toBeDisabled();
    });
    expect(postSpy).toHaveBeenCalledTimes(1);

    rejectPost(new Error("Session reasoning timeout"));

    await waitFor(() => {
      expect(screen.getByText(/Session reasoning timeout/i)).toBeInTheDocument();
    });
    expect(consoleErrSpy).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /Ask TruthGuard/i })).not.toBeDisabled();
  });

  it("supports General AI Chat multi-turn conversation and surfaces provider errors with retry", async () => {
    const now = new Date().toISOString();
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return { data: { initialized: true, auth_required: false, public_registration_allowed: true } } as never;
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
            created_at: now,
            updated_at: now,
          },
        } as never;
      }
      if (url === "/api/v1/temp-sessions") {
        return { data: { items: [], total: 0 } } as never;
      }
      if (url === "/api/v1/llm/status") {
        return {
          data: {
            active_provider: "gemini",
            configured_model: "gemini-3.5-flash-lite",
            execution_mode: "live",
            execution_mode_label: "Live LLM",
            connection_status: "CONNECTED",
            api_key_configured: true,
            available_providers: ["gemini", "openai_compatible", "deterministic"],
            last_success_at: now,
            last_error_at: null,
            last_error_message: null,
            last_error_category: null,
            total_live_calls: 1,
            total_live_errors: 0,
          },
        } as never;
      }
      return { data: {} } as never;
    });

    const postSpy = vi
      .spyOn(apiClient, "post")
      .mockResolvedValueOnce({
        data: {
          reply: "Graph RAG combines vector retrieval with knowledge-graph traversal.",
          provider: "gemini",
          model: "gemini-3.5-flash-lite",
          execution_mode: "live",
          execution_mode_label: "Live LLM",
          is_deterministic: false,
          latency_ms: 420,
          timestamp: now,
        },
      } as never)
      .mockRejectedValueOnce(new Error("Gemini chat call failed (invalid_api_key)"))
      .mockResolvedValueOnce({
        data: {
          reply: "In simpler terms, it finds related facts using both meaning and links.",
          provider: "gemini",
          model: "gemini-3.5-flash-lite",
          execution_mode: "live",
          execution_mode_label: "Live LLM",
          is_deterministic: false,
          latency_ms: 390,
          timestamp: now,
        },
      } as never);
    vi.spyOn(console, "error").mockImplementation(() => {});

    renderWithProviders(<AskTruthGuardPage />);

    fireEvent.click(screen.getByRole("tab", { name: /General AI Chat/i }));
    await waitFor(() => {
      expect(screen.getByText(/General AI Chat \(Direct LLM Conversation\)/i)).toBeInTheDocument();
    });

    const chatBox = screen.getByPlaceholderText(/Ask a general question/i);
    fireEvent.change(chatBox, { target: { value: "Explain how Graph RAG works." } });
    fireEvent.click(screen.getByRole("button", { name: /^Send$/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Graph RAG combines vector retrieval with knowledge-graph traversal\./i)
      ).toBeInTheDocument();
    });

    fireEvent.change(chatBox, { target: { value: "Explain that in simpler terms." } });
    fireEvent.click(screen.getByRole("button", { name: /^Send$/i }));

    await waitFor(() => {
      expect(screen.getByText(/invalid_api_key/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Retry Last Message/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/In simpler terms, it finds related facts using both meaning and links\./i)
      ).toBeInTheDocument();
    });
    expect(postSpy).toHaveBeenCalledTimes(3);
  });

  it("persists conversation history across refresh, expands evidence table, and supports New Chat", async () => {
    window.sessionStorage.setItem("truthguard_ask_active_conversation_id", "conv-123");
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/temp-sessions") {
        return { data: { items: [], total: 0 } } as never;
      }
      if (url === "/api/v1/llm/status") {
        return {
          data: {
            active_provider: "gemini",
            configured_model: "gemini-3.5-flash-lite",
            execution_mode: "live_gemini",
            execution_mode_label: "Live Gemini API",
            connection_status: "CONNECTED",
            api_key_configured: true,
            available_providers: ["gemini", "openai_compatible", "deterministic"],
            last_success_at: null,
            last_error_at: null,
            last_error_message: null,
            last_error_category: null,
            total_live_calls: 1,
            total_live_errors: 0,
          },
        } as never;
      }
      if (url === "/api/v1/llm/conversations") {
        return {
          data: {
            items: [
              {
                conversation_id: "conv-123",
                title: "Remote work policy",
                temporary_session_id: null,
                message_count: 2,
                created_at: "2026-12-18T10:00:00Z",
                updated_at: "2026-12-18T10:01:00Z",
              },
            ],
            total: 1,
          },
        } as never;
      }
      if (url === "/api/v1/llm/conversations/conv-123") {
        return {
          data: {
            conversation_id: "conv-123",
            title: "Remote work policy",
            temporary_session_id: null,
            message_count: 2,
            created_at: "2026-12-18T10:00:00Z",
            updated_at: "2026-12-18T10:01:00Z",
            messages: [
              {
                message_id: "m1",
                conversation_id: "conv-123",
                role: "user",
                content: "What is the RTO rule?",
                citations: [],
                metadata: {},
                created_at: "2026-12-18T10:00:00Z",
              },
              {
                message_id: "m2",
                conversation_id: "conv-123",
                role: "assistant",
                content: "Employees must work in-office 4 days per week.",
                verification_status: "VERIFIED",
                abstention_reason: null,
                citations: [
                  {
                    evidence_id: "ev-1",
                    document_id: "doc-1",
                    filename: "ED-2026-07_Executive_Directive.pdf",
                    page_number: 1,
                    quote: "Effective 2026-08-10, 4 days/week in-office is mandatory.",
                    stance: "SUPPORTS",
                    effective_date: "2026-08-10",
                    authority_rank: 70,
                  },
                ],
                metadata: {
                  provider: "gemini",
                  model: "gemini-3.5-flash-lite",
                  mode_used: "POLICY_KB_GROUNDED",
                  as_of_date: "2026-12-18",
                },
                created_at: "2026-12-18T10:01:00Z",
              },
            ],
          },
        } as never;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    const patchSpy = vi
      .spyOn(apiClient, "patch")
      .mockResolvedValue({ data: { conversation_id: "conv-123", title: "Kolkata RTO" } } as never);
    const deleteSpy = vi
      .spyOn(apiClient, "delete")
      .mockResolvedValue({ data: { status: "deleted", conversation_id: "conv-123" } } as never);

    renderWithProviders(<AskTruthGuardPage />);

    fireEvent.click(screen.getByRole("tab", { name: /General AI Chat/i }));

    await waitFor(() => {
      expect(screen.getByText("4 days per week")).toBeInTheDocument();
    });
    expect(screen.getByText("Supported")).toBeInTheDocument();
    expect(screen.getByText("Remote work policy")).toBeInTheDocument();
    expect(screen.queryByText("ED-2026-07_Executive_Directive.pdf")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Why this answer\?/i }));
    expect(screen.getAllByText(/ED-2026-07_Executive_Directive\.pdf/i).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: /Rename conversation Remote work policy/i }));
    fireEvent.change(screen.getByLabelText(/Rename conversation title/i), {
      target: { value: "Kolkata RTO" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save conversation title/i }));
    await waitFor(() => {
      expect(patchSpy).toHaveBeenCalledWith("/api/v1/llm/conversations/conv-123", {
        title: "Kolkata RTO",
      });
    });

    fireEvent.click(screen.getByRole("button", { name: /Delete conversation Remote work policy/i }));
    expect(screen.getByText("Delete chat?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Confirm delete Remote work policy/i }));
    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledWith("/api/v1/llm/conversations/conv-123");
    });

    fireEvent.click(screen.getByRole("button", { name: /New Chat/i }));
    await waitFor(() => {
      expect(screen.queryByText("4 days per week")).not.toBeInTheDocument();
    });
    expect(window.sessionStorage.getItem("truthguard_ask_active_conversation_id")).toBeNull();
  });

  it("supports 5 sequential questions in one conversation and restores all 5 pairs after refresh", async () => {
    const questions = [
      "How many days must I attend the office?",
      "What if I receive written CTO approval?",
      "Does Band 3 qualify for the exception?",
      "Which policy provision governs my attendance?",
      "What happens if the policy changes next month?",
    ];
    const answers = [
      "You must attend 4 days per week.",
      "You may qualify for the 2-day exception if eligible.",
      "Band 3 alone does not qualify for the carve-out.",
      "Executive Directive ED-2026-07 Section ED-1.1 governs attendance.",
      "A future amendment takes effect only on its effective date.",
    ];
    const persistedMessages: Array<{
      message_id: string;
      conversation_id: string;
      role: "user" | "assistant";
      content: string;
      verification_status?: string;
      abstention_reason?: null;
      citations: never[];
      metadata: Record<string, unknown>;
      created_at: string;
    }> = [];

    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/temp-sessions") {
        return { data: { items: [], total: 0 } } as never;
      }
      if (url === "/api/v1/llm/status") {
        return {
          data: {
            active_provider: "gemini",
            configured_model: "gemini-3.5-flash-lite",
            execution_mode: "live_gemini",
            execution_mode_label: "Live Gemini API",
            connection_status: "CONNECTED",
            api_key_configured: true,
            available_providers: ["gemini", "openai_compatible", "deterministic"],
            last_success_at: null,
            last_error_at: null,
            last_error_message: null,
            last_error_category: null,
            total_live_calls: 5,
            total_live_errors: 0,
          },
        } as never;
      }
      if (url === "/api/v1/llm/conversations") {
        return {
          data: {
            items: persistedMessages.length
              ? [
                  {
                    conversation_id: "conv-seq-1",
                    title: questions[0],
                    temporary_session_id: null,
                    message_count: persistedMessages.length,
                    created_at: "2026-12-18T10:00:00Z",
                    updated_at: "2026-12-18T10:05:00Z",
                  },
                ]
              : [],
            total: persistedMessages.length ? 1 : 0,
          },
        } as never;
      }
      if (url === "/api/v1/llm/conversations/conv-seq-1") {
        return {
          data: {
            conversation_id: "conv-seq-1",
            title: questions[0],
            temporary_session_id: null,
            message_count: persistedMessages.length,
            created_at: "2026-12-18T10:00:00Z",
            updated_at: "2026-12-18T10:05:00Z",
            messages: persistedMessages,
          },
        } as never;
      }
      throw new Error(`Unexpected GET ${url}`);
    });

    let callIdx = 0;
    const postSpy = vi.spyOn(apiClient, "post").mockImplementation(async (url: string, body: unknown) => {
      if (url !== "/api/v1/llm/chat") {
        throw new Error(`Unexpected POST ${url}`);
      }
      const req = body as { conversation_id?: string | null };
      if (callIdx === 0) {
        expect(req.conversation_id).toBeNull();
      } else {
        expect(req.conversation_id).toBe("conv-seq-1");
      }
      const q = questions[callIdx];
      const a = answers[callIdx];
      callIdx += 1;
      persistedMessages.push(
        {
          message_id: `u-${callIdx}`,
          conversation_id: "conv-seq-1",
          role: "user",
          content: q,
          citations: [],
          metadata: {},
          created_at: "2026-12-18T10:00:00Z",
        },
        {
          message_id: `a-${callIdx}`,
          conversation_id: "conv-seq-1",
          role: "assistant",
          content: a,
          verification_status: "VERIFIED",
          abstention_reason: null,
          citations: [],
          metadata: { mode_used: "POLICY_KB_GROUNDED" },
          created_at: "2026-12-18T10:00:01Z",
        },
      );
      return {
        data: {
          reply: a,
          provider: "gemini",
          model: "gemini-3.5-flash-lite",
          execution_mode: "live_gemini",
          execution_mode_label: "Live Gemini API",
          is_deterministic: false,
          latency_ms: 90,
          timestamp: "2026-12-18T10:00:01Z",
          mode_used: "POLICY_KB_GROUNDED",
          classification: "SUPPORTED",
          abstention_reason: null,
          as_of_date: "2026-12-18",
          citations: [],
          contradicting_evidence: [],
          detected_conflicts: [],
          conversation_id: "conv-seq-1",
          message_id: `a-${callIdx}`,
          decision: callIdx === 1 ? "4 DAYS PER WEEK" : "SUPPORTED",
          short_answer: a,
          detailed_explanation: `Detailed policy reasoning for: ${q}`,
        },
      } as never;
    });

    const firstMount = renderWithProviders(<AskTruthGuardPage />);

    // Default tab is now the continuous chat interface
    const chatBox = await screen.findByPlaceholderText(/Ask a general question/i);
    for (let i = 0; i < questions.length; i += 1) {
      fireEvent.change(chatBox, { target: { value: questions[i] } });
      fireEvent.click(screen.getByRole("button", { name: /^Send$/i }));
      await waitFor(() => {
        expect(screen.getAllByText(questions[i]).length).toBeGreaterThan(0);
        expect(
          screen.getByText((_content, el) => el?.textContent === answers[i] && el.tagName === "DIV")
        ).toBeInTheDocument();
      });
    }

    expect(postSpy).toHaveBeenCalledTimes(5);
    expect(screen.getByText("4 DAYS PER WEEK")).toBeInTheDocument();
    expect(screen.queryByText(/Detailed policy reasoning for:/i)).not.toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: /Why this answer\?/i })[0]);
    expect(
      screen.getByText(/Detailed policy reasoning for: How many days must I attend the office\?/i)
    ).toBeInTheDocument();
    for (const q of questions) {
      expect(screen.getAllByText(q).length).toBeGreaterThan(0);
    }
    for (const a of answers) {
      expect(
        screen.getByText((_content, el) => el?.textContent === a && el.tagName === "DIV")
      ).toBeInTheDocument();
    }

    // Simulate browser refresh with sessionStorage preserved
    firstMount.unmount();
    renderWithProviders(<AskTruthGuardPage />);

    await waitFor(() => {
      for (const q of questions) {
        expect(screen.getAllByText(q).length).toBeGreaterThan(0);
      }
      for (const a of answers) {
        expect(
          screen.getByText((_content, el) => el?.textContent === a && el.tagName === "DIV")
        ).toBeInTheDocument();
      }
    });
  });

  it("displays independent response_time_ms below each answer, Generating answer... while pending, and no timing on error", async () => {
    const now = new Date().toISOString();
    let resolveDelayed!: (v: unknown) => void;
    let callNum = 0;

    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/llm/status") {
        return {
          data: {
            active_provider: "gemini",
            configured_model: "gemini-3.5-flash-lite",
            execution_mode: "live",
            execution_mode_label: "Live LLM",
            connection_status: "CONNECTED",
            api_key_configured: true,
            available_providers: ["gemini", "deterministic"],
            total_live_calls: 0,
            total_live_errors: 0,
          },
        };
      }
      if (url === "/api/v1/llm/conversations") {
        return { data: { items: [], total: 0 } };
      }
      if (url === "/api/v1/temp-sessions") {
        return { data: { items: [], total: 0 } };
      }
      return { data: {} };
    });

    vi.spyOn(apiClient, "post").mockImplementation(async (url: string) => {
      if (url === "/api/v1/llm/chat") {
        callNum += 1;
        if (callNum === 1) {
          return new Promise((resolve) => {
            resolveDelayed = resolve;
          });
        }
        if (callNum === 2) {
          return {
            data: {
              reply: "Second answer text.",
              provider: "gemini",
              model: "gemini-3.5-flash-lite",
              execution_mode: "live",
              execution_mode_label: "Live LLM",
              is_deterministic: false,
              latency_ms: 900,
              response_time_ms: 1240,
              timestamp: now,
              mode_used: "POLICY_KB_GROUNDED",
              classification: "SUPPORTED",
              citations: [],
              detected_conflicts: [],
              conversation_id: "conv-rt",
              message_id: "msg-rt-2",
              short_answer: "Second answer text.",
            },
          };
        }
        throw new Error("Simulated network error");
      }
      return { data: {} };
    });

    renderWithProviders(<AskTruthGuardPage />);
    const chatBox = await screen.findByPlaceholderText(/Ask a general question/i);

    fireEvent.change(chatBox, { target: { value: "First question?" } });
    fireEvent.click(screen.getByRole("button", { name: /^Send$/i }));

    await waitFor(() => {
      expect(screen.getByText(/Generating answer\.\.\./i)).toBeInTheDocument();
    });

    resolveDelayed({
      data: {
        reply: "First answer text.",
        provider: "gemini",
        model: "gemini-3.5-flash-lite",
        execution_mode: "live",
        execution_mode_label: "Live LLM",
        is_deterministic: false,
        latency_ms: 2800,
        response_time_ms: 3420,
        timestamp: now,
        mode_used: "POLICY_KB_GROUNDED",
        classification: "SUPPORTED",
        citations: [],
        detected_conflicts: [],
        conversation_id: "conv-rt",
        message_id: "msg-rt-1",
        short_answer: "First answer text.",
      },
    });

    await waitFor(() => {
      expect(screen.getByText(/Response time:\s*3\.42 s/i)).toBeInTheDocument();
    });

    // Second question gets its own independent timing
    fireEvent.change(chatBox, { target: { value: "Second question?" } });
    fireEvent.click(screen.getByRole("button", { name: /^Send$/i }));

    await waitFor(() => {
      expect(screen.getByText(/Response time:\s*3\.42 s/i)).toBeInTheDocument();
      expect(screen.getByText(/Response time:\s*1\.24 s/i)).toBeInTheDocument();
    });

    // Third question fails and does not add a response time
    fireEvent.change(chatBox, { target: { value: "Failing question?" } });
    fireEvent.click(screen.getByRole("button", { name: /^Send$/i }));

    await waitFor(() => {
      expect(screen.getByText(/Simulated network error/i)).toBeInTheDocument();
    });
    expect(screen.getAllByText(/Response time:/i)).toHaveLength(2);
  });

  it("does not loop or flicker when an expired temporary session is encountered", async () => {
    const expiredId = "expired-session-001";
    let expiredGetCount = 0;

    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/llm/status") {
        return {
          data: {
            active_provider: "deterministic",
            configured_model: "deterministic",
            execution_mode: "deterministic",
            execution_mode_label: "Deterministic test mode",
            connection_status: "DETERMINISTIC",
            api_key_configured: false,
            available_providers: ["deterministic"],
            total_live_calls: 0,
            total_live_errors: 0,
          },
        };
      }
      if (url === "/api/v1/llm/conversations") {
        return { data: { items: [], total: 0 } };
      }
      if (url === "/api/v1/temp-sessions") {
        return {
          data: {
            items: [
              {
                session_id: expiredId,
                title: "Old Session",
                status: "ACTIVE",
                owner_username: "Nhowmitha_Suresh",
                expires_at: new Date(Date.now() + 60_000).toISOString(),
                created_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
                documents: [],
                relationship_count: 0,
                conflict_count: 0,
                amendment_count: 0,
              },
            ],
            total: 1,
          },
        };
      }
      if (url === `/api/v1/temp-sessions/${expiredId}`) {
        expiredGetCount += 1;
        throw {
          isAxiosError: true,
          response: {
            data: {
              detail: "Temporary document session has expired; create a new session to continue.",
            },
          },
        };
      }
      return { data: {} };
    });

    renderWithProviders(<AskTruthGuardPage />);

    // Switch to Document Intelligence mode
    const docModeBtn = await screen.findByRole("tab", { name: /Document Intelligence/i });
    fireEvent.click(docModeBtn);

    await waitFor(() => {
      expect(screen.getByText(/Previous session could not be loaded/i)).toBeInTheDocument();
      expect(screen.getByText("Session is empty")).toBeInTheDocument();
    });

    expect(screen.queryByText(/Loading session documents\.\.\./i)).not.toBeInTheDocument();
    expect(expiredGetCount).toBe(1);
  });

  it("supports Shared Knowledge Library selection, Related Claims & Document Versions, and Inline Knowledge Graph", async () => {
    const now = new Date().toISOString();
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return { data: { initialized: true, auth_required: false, public_registration_allowed: true } } as never;
      }
      if (url === "/api/v1/auth/me") {
        return {
          data: {
            user_id: "u-viewer",
            email: "viewer@truthguard.local",
            username: "viewer_user",
            full_name: "Viewer User",
            role: "VIEWER",
            is_active: true,
            failed_login_attempts: 0,
            locked_until: null,
            created_at: now,
          },
        } as never;
      }
      if (url === "/api/v1/llm/status") {
        return {
          data: {
            provider: "gemini",
            model: "gemini-3.5-flash-lite",
            execution_mode: "live_llm",
            execution_mode_label: "Live LLM",
            is_deterministic: false,
            api_key_configured: true,
            status: "READY",
          },
        } as never;
      }
      if (url === "/api/v1/llm/conversations") {
        return { data: { items: [], total: 0 } } as never;
      }
      if (url === "/api/v1/documents") {
        return {
          data: {
            items: [
              {
                document_id: "doc-lib-1",
                filename: "leave_policy_v2.pdf",
                document_type: "POLICY",
                authority_rank: 70,
                status: "COMPLETED",
                created_at: now,
                claim_count: 2,
                conflict_count: 0,
              },
            ],
            total: 1,
            offset: 0,
            limit: 100,
          },
        } as never;
      }
      if (url === "/api/v1/temp-sessions") {
        return { data: { items: [], total: 0 } } as never;
      }
      return { data: {} } as never;
    });

    const postSpy = vi.spyOn(apiClient, "post").mockImplementation(async (url: string) => {
      if (url === "/api/v1/llm/chat") {
        return {
          data: {
            reply: "Full-time employees receive 20 days of annual paid leave.",
            provider: "gemini",
            model: "gemini-3.5-flash-lite",
            execution_mode: "live_llm",
            execution_mode_label: "Live LLM",
            is_deterministic: false,
            latency_ms: 420,
            response_time_ms: 420,
            timestamp: now,
            mode_used: "POLICY_KB_GROUNDED",
            decision: "YES",
            answer_completeness: "VERIFIED",
            short_answer: "Full-time employees receive 20 days of annual paid leave.",
            detailed_explanation: "Grounded in leave_policy_v2.pdf.",
            selected_document_ids: ["doc-lib-1"],
            related_claims: [
              {
                claim_id: "cl-1",
                document_id: "doc-lib-1",
                filename: "leave_policy_v2.pdf",
                subject: "employees",
                predicate: "annual_leave",
                object_value: "20 days",
                claim_text: "Full-time employees receive 20 days of annual paid leave.",
                effective_date: "2025-01-01",
              },
            ],
            document_versions: [
              {
                version_id: "ver-1",
                document_id: "doc-lib-1",
                filename: "leave_policy_v2.pdf",
                version_label: "v2.0",
                effective_date: "2025-01-01",
              },
            ],
            inline_graph: {
              node_count: 0,
              edge_count: 0,
              nodes: [],
              edges: [],
            },
            citations: [],
            detected_conflicts: [],
          },
        } as never;
      }
      return { data: {} } as never;
    });

    renderWithProviders(<AskTruthGuardPage />);

    // Open Shared Knowledge Library picker and select doc-lib-1
    const libBtn = await screen.findByRole("button", { name: /Shared Knowledge Library/i });
    fireEvent.click(libBtn);
    const checkbox = await screen.findByRole("checkbox");
    fireEvent.click(checkbox);
    expect(screen.getByText(/Scoped to 1 selected document\(s\)/i)).toBeInTheDocument();

    // Send question
    const textarea = screen.getByPlaceholderText(/Ask a general question or policy follow-up/i);
    fireEvent.change(textarea, { target: { value: "How many annual leave days?" } });
    fireEvent.click(screen.getByRole("button", { name: /Send/i }));

    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith(
        "/api/v1/llm/chat",
        expect.objectContaining({
          selected_document_ids: ["doc-lib-1"],
        })
      );
      expect(screen.getByText(/annual paid leave/i)).toBeInTheDocument();
    });

    // Expand "Why this answer?" to verify Related Claims & Document Versions + Inline Graph empty state
    fireEvent.click(screen.getByRole("button", { name: /Why this answer\?/i }));
    await waitFor(() => {
      expect(screen.getByText(/Related Claims & Document Versions/i)).toBeInTheDocument();
      expect(screen.getByText(/leave_policy_v2\.pdf · v2\.0/i)).toBeInTheDocument();
      expect(screen.getByText(/No graph relationships found for the selected documents yet\./i)).toBeInTheDocument();
    });
  });
});
