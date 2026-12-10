import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "@/contexts/ThemeContext";
import { NotificationProvider } from "@/contexts/NotificationContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { apiClient } from "@/lib/api";
import { buildExplorerGraph, type GraphExplorerSources } from "@/services/api/graphExplorerAdapter";
import type { ExplorerFilterState } from "@/types/graphExplorer";
import { GraphPage } from "@/pages/GraphPage";

const BASE_FILTERS: ExplorerFilterState = {
  search: "",
  viewMode: "overview",
  nodeType: "",
  relationshipType: "",
  docScope: "",
  validAt: "",
  transactionAt: "",
  groupByDocumentFamily: true,
  showEvidenceLayer: false,
  expandedGroupIds: [],
  expandedEvidenceIds: [],
  focusedNodeId: null,
  selectedNodeId: null,
  selectedEdgeId: null,
};

function makeSampleSources(): GraphExplorerSources {
  return {
    graph: {
      node_count: 8,
      edge_count: 7,
      nodes: [
        {
          node_id: "doc:d1",
          node_type: "DOCUMENT",
          label: "policy_2024.pdf",
          metadata: {
            document_id: "d1",
            document_type: "ORIGINAL_POLICY",
            authority_rank: 50,
            status: "COMPLETED",
            effective_date: "2024-01-01",
            valid_from: "2024-01-01",
            transaction_from: "2024-01-02T09:00:00Z",
          },
        },
        {
          node_id: "ver:v1",
          node_type: "VERSION",
          label: "policy_2024.pdf (v1)",
          metadata: {
            version_id: "v1",
            document_id: "d1",
            version_label: "v1",
            effective_date: "2024-01-01",
            transaction_from: "2024-01-02T09:00:00Z",
          },
        },
        {
          node_id: "doc:d2",
          node_type: "DOCUMENT",
          label: "amendment_2025.pdf",
          metadata: {
            document_id: "d2",
            document_type: "AMENDMENT",
            authority_rank: 60,
            status: "COMPLETED",
            effective_date: "2025-01-01",
            valid_from: "2025-01-01",
            transaction_from: "2025-01-05T10:00:00Z",
          },
        },
        {
          node_id: "amend:a1",
          node_type: "AMENDMENT",
          label: "Amendment (SUPERSEDE) Section 2",
          metadata: {
            amendment_id: "a1",
            amendment_document_id: "d2",
            target_document_id: "d1",
            target_clause: "Section 2",
            operation: "SUPERSEDE",
            effective_date: "2025-01-01",
            valid_from: "2025-01-01",
            transaction_from: "2025-01-05T10:00:00Z",
            flags: [],
          },
        },
        {
          node_id: "claim:c1",
          node_type: "CLAIM",
          label: "employees entitled_to 15 days",
          metadata: {
            claim_id: "c1",
            document_id: "d1",
            document_version_id: "v1",
            evidence_id: "e1",
            claim_type: "ENTITLEMENT",
            valid_from: "2024-01-01",
            transaction_from: "2024-01-02T09:05:00Z",
          },
        },
        {
          node_id: "claim:c2",
          node_type: "CLAIM",
          label: "employees entitled_to 25 days",
          metadata: {
            claim_id: "c2",
            document_id: "d2",
            document_version_id: "v2",
            evidence_id: "e2",
            claim_type: "ENTITLEMENT",
            valid_from: "2025-01-01",
            transaction_from: "2025-01-05T10:05:00Z",
          },
        },
        {
          node_id: "ev:e1",
          node_type: "EVIDENCE",
          label: "All staff get 15 days annual leave.",
          metadata: {
            evidence_id: "e1",
            document_id: "d1",
            version_id: "v1",
            chunk_id: "ch1",
            category: "POLICY_STATEMENT",
            page_number: 1,
            transaction_from: "2024-01-02T09:01:00Z",
          },
        },
        {
          node_id: "ent:ent1",
          node_type: "ENTITY",
          label: "Full-Time Employees",
          metadata: {
            entity_id: "ent1",
            entity_type: "GROUP",
            normalized_name: "full-time employees",
            transaction_from: "2024-01-02T09:05:00Z",
          },
        },
      ],
      edges: [
        {
          source_id: "doc:d1",
          target_id: "ver:v1",
          relationship_type: "CONTAINS",
          relationship_basis: "explicit_reference",
          evidence_reference: "document_version:v1",
          timestamp: "2024-01-02T09:00:00Z",
          confidence: null,
        },
        {
          source_id: "amend:a1",
          target_id: "doc:d1",
          relationship_type: "SUPERSEDES",
          relationship_basis: "explicit_reference",
          evidence_reference: "evidence:e2",
          timestamp: "2025-01-05T10:00:00Z",
          confidence: 0.94,
        },
        {
          source_id: "claim:c1",
          target_id: "ev:e1",
          relationship_type: "DERIVED_FROM",
          relationship_basis: "validated_evidence",
          evidence_reference: "evidence:e1",
          timestamp: "2024-01-02T09:05:00Z",
          confidence: 0.9,
        },
        {
          source_id: "ev:e1",
          target_id: "claim:c1",
          relationship_type: "SUPPORTS",
          relationship_basis: "validated_evidence",
          evidence_reference: "evidence:e1",
          timestamp: "2024-01-02T09:05:00Z",
          confidence: 0.9,
        },
        {
          source_id: "claim:c1",
          target_id: "claim:c2",
          relationship_type: "CONTRADICTS",
          relationship_basis: "validated_evidence",
          evidence_reference: "verification:ver1",
          timestamp: "2025-01-06T12:00:00Z",
          confidence: 0.95,
        },
      ],
    },
    documents: [
      {
        document_id: "d1",
        filename: "policy_2024.pdf",
        file_format: "pdf",
        file_size_bytes: 1200,
        sha256: "hash1",
        document_type: "ORIGINAL_POLICY",
        classification_confidence: 0.95,
        classification_method: "rules",
        authority_rank: 50,
        status: "COMPLETED",
        effective_date: "2024-01-01",
        version_label: "v1",
        is_duplicate_of: null,
        error_message: null,
        chunk_count: 1,
        claim_count: 1,
        injection_flagged: false,
        is_archived: false,
        archived_at: null,
        created_at: "2024-01-02T09:00:00Z",
      },
      {
        document_id: "d2",
        filename: "amendment_2025.pdf",
        file_format: "pdf",
        file_size_bytes: 900,
        sha256: "hash2",
        document_type: "AMENDMENT",
        classification_confidence: 0.96,
        classification_method: "rules",
        authority_rank: 60,
        status: "COMPLETED",
        effective_date: "2025-01-01",
        version_label: "v1",
        is_duplicate_of: null,
        error_message: null,
        chunk_count: 1,
        claim_count: 1,
        injection_flagged: false,
        is_archived: false,
        archived_at: null,
        created_at: "2025-01-05T10:00:00Z",
      },
    ],
    amendments: [
      {
        amendment_id: "a1",
        amendment_document_id: "d2",
        amendment_filename: "amendment_2025.pdf",
        target_document_id: "d1",
        target_document_ref: "policy_2024.pdf",
        target_clause: "Section 2",
        entity: "employees",
        attribute: "annual_leave",
        original_value: "15",
        new_value: "25",
        unit: "days",
        operation: "SUPERSEDE",
        scope: "clause",
        effective_date: "2025-01-01",
        expiry_date: null,
        source_reference: "Clause 2 Amendment",
        page_number: 1,
        extraction_method: "rule_based",
        confidence: 0.94,
        flags: ["SCOPE_VAGUE"],
      },
    ],
    relationships: [],
    verifications: [
      {
        verification_id: "ver1",
        query: "Are employees entitled to 15 or 25 leave days?",
        as_of_date: "2025-01-10",
        execution_mode: "deterministic",
        status: "COMPLETED",
        decision: "CONTRADICTED",
        primary_abstention_reason: null,
        reason_codes: [],
        review_required: true,
        injection_flagged: false,
        resolved_value: null,
        resolved_unit: null,
        explanation: "Verified contradiction between 15 days and 25 days.",
        gate_summary: {},
        iterations: 1,
        document_links: [
          { document_id: "d1", version_id: "v1", role: "evaluated" },
          { document_id: "d2", version_id: null, role: "evaluated" },
        ],
        claim_links: [
          { claim_id: "c1", evidence_id: "e1", role: "contradicted" },
          { claim_id: "c2", evidence_id: "e2", role: "contradicting" },
        ],
        evidence_links: [],
        created_at: "2025-01-06T12:00:00Z",
        completed_at: "2025-01-06T12:00:01Z",
      },
    ],
    reviews: [],
  };
}

function renderGraphPage() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <NotificationProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={["/graph"]}>
              <GraphPage />
            </MemoryRouter>
          </AuthProvider>
        </NotificationProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

describe("Temporal Conflict Graph Explorer (Phase 12)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("collapses document families by default, suppresses bulk evidence, and projects verified conflicts cleanly", () => {
    const sources = makeSampleSources();
    const collapsed = buildExplorerGraph(sources, BASE_FILTERS);

    // d1 and d2 share a group via explicit SUPERSEDES / amendment lineage -> collapsed into 1 DOCUMENT_GROUP + 1 CONFLICT node
    expect(collapsed.groups).toHaveLength(1);
    expect(collapsed.groups[0].supersededCount).toBe(1);
    expect(collapsed.groups[0].verifiedConflictCount).toBe(1);
    expect(
      collapsed.visibleNodes.some((n) => n.explorerType === "DOCUMENT_GROUP")
    ).toBe(true);
    expect(collapsed.visibleNodes.some((n) => n.explorerType === "CONFLICT")).toBe(true);
    // Evidence hidden by default for performance
    expect(collapsed.visibleNodes.some((n) => n.explorerType === "EVIDENCE")).toBe(false);

    // Expanding the group reveals internal Document, Version, Clause-partial Amendment & Claims (still without bulk evidence)
    const expanded = buildExplorerGraph(sources, {
      ...BASE_FILTERS,
      expandedGroupIds: [collapsed.groups[0].groupId],
    });
    const docD1 = expanded.visibleNodes.find((n) => n.nodeId === "doc:d1");
    const amendA1 = expanded.visibleNodes.find((n) => n.nodeId === "amend:a1");
    expect(docD1?.isSuperseded).toBe(true);
    expect(amendA1?.isPartialSupersession).toBe(true);
    expect(amendA1?.amendmentFlags).toEqual(["SCOPE_VAGUE"]);
    expect(expanded.visibleNodes.some((n) => n.explorerType === "EVIDENCE")).toBe(false);

    // Expanding evidence on claim:c1 unlocks ev:e1 on-demand
    const withEvidence = buildExplorerGraph(sources, {
      ...BASE_FILTERS,
      expandedGroupIds: [collapsed.groups[0].groupId],
      expandedEvidenceIds: ["claim:c1"],
    });
    expect(withEvidence.visibleNodes.some((n) => n.nodeId === "ev:e1")).toBe(true);
  });

  it("filters separately by valid-time and transaction-time without inventing dates", () => {
    const sources = makeSampleSources();
    // Before 2025 amendment existed in TruthGuard transaction log -> d2, a1, ver1 excluded
    const earlyTxn = buildExplorerGraph(sources, {
      ...BASE_FILTERS,
      viewMode: "all",
      transactionAt: "2024-06-01T00:00",
    });
    expect(earlyTxn.visibleNodes.some((n) => n.nodeId === "doc:d1")).toBe(true);
    expect(earlyTxn.visibleNodes.some((n) => n.nodeId === "doc:d2")).toBe(false);
    expect(earlyTxn.stats.verifiedConflictCount).toBe(1); // allNodesList-based stat, while visible conflicts filtered out:
    expect(earlyTxn.visibleNodes.some((n) => n.explorerType === "CONFLICT")).toBe(false);

    // Valid-time filter in 2024-06-01 excludes policy effective 2025-01-01
    const earlyValid = buildExplorerGraph(sources, {
      ...BASE_FILTERS,
      viewMode: "all",
      validAt: "2024-06-01",
    });
    expect(earlyValid.visibleNodes.some((n) => n.nodeId === "doc:d1")).toBe(true);
    expect(earlyValid.visibleNodes.some((n) => n.nodeId === "doc:d2")).toBe(false);
  });

  it("bounds simultaneous rendered nodes on benchmark-scale graphs", () => {
    const bigGraph = {
      node_count: 500,
      edge_count: 0,
      nodes: Array.from({ length: 500 }, (_, i) => ({
        node_id: `claim:bulk-${i}`,
        node_type: "CLAIM",
        label: `Bulk Claim #${i}`,
        metadata: { claim_id: `bulk-${i}`, transaction_from: "2025-01-01T00:00:00Z" },
      })),
      edges: [],
    };
    const res = buildExplorerGraph(
      {
        graph: bigGraph,
        documents: [],
        amendments: [],
        relationships: [],
        verifications: [],
        reviews: [],
      },
      { ...BASE_FILTERS, viewMode: "all" }
    );
    expect(res.stats.truncatedForPerformance).toBe(true);
    expect(res.stats.renderedNodeCount).toBe(160);
  });

  it("handles empty and error states gracefully on GraphPage", async () => {
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return {
          data: { initialized: true, auth_required: false, public_registration_allowed: false },
        } as never;
      }
      if (url === "/api/v1/graph") {
        throw new Error("Graph cache offline");
      }
      return { data: { items: [], total: 0 } } as never;
    });

    renderGraphPage();
    await waitFor(
      () => {
        expect(screen.getByText(/Graph cache offline/i)).toBeInTheDocument();
      },
      { timeout: 4000 }
    );
  });

  it("renders GraphPage filters, timeline controls, and parses fixed GraphLineageResponse contract", async () => {
    const sources = makeSampleSources();
    vi.spyOn(apiClient, "get").mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/bootstrap-status") {
        return {
          data: { initialized: true, auth_required: false, public_registration_allowed: false },
        } as never;
      }
      if (url === "/api/v1/graph") {
        return { data: sources.graph } as never;
      }
      if (url === "/api/v1/documents") {
        return { data: { items: sources.documents, total: 2, offset: 0, limit: 100 } } as never;
      }
      if (url === "/api/v1/amendments") {
        return { data: { items: sources.amendments, total: 1, offset: 0, limit: 100 } } as never;
      }
      if (url === "/api/v1/verification") {
        return { data: { items: sources.verifications, total: 1, offset: 0, limit: 100 } } as never;
      }
      if (url === "/api/v1/relationships") {
        return { data: { items: [], total: 0, offset: 0, limit: 100 } } as never;
      }
      if (url === "/api/v1/reviews") {
        return { data: { items: [], total: 0, offset: 0, limit: 100 } } as never;
      }
      if (url.startsWith("/api/v1/graph/lineage/")) {
        return {
          data: {
            document_id: "d1",
            target_clause: null,
            lineage_edges: [
              {
                source_node_id: "amend:a1",
                source_type: "AMENDMENT",
                source_label: "Amendment (SUPERSEDE) Section 2",
                relationship_type: "SUPERSEDES",
                relationship_basis: "explicit_reference",
                evidence_reference: "evidence:e2",
                metadata: { valid_from: "2025-01-01", partial_supersession: true },
              },
            ],
            unresolved_amendments: sources.amendments,
          },
        } as never;
      }
      return { data: { items: [], total: 0 } } as never;
    });

    renderGraphPage();
    await waitFor(
      () => {
        expect(screen.getByText(/Temporal Conflict Graph \(TCG\)/i)).toBeInTheDocument();
        expect(screen.getByText(/Interactive Graph Canvas/i)).toBeInTheDocument();
        expect(screen.getByText(/Valid Time \(Policy Applicability\)/i)).toBeInTheDocument();
        expect(screen.getByText(/Transaction Time \(TruthGuard Recorded As-Of\)/i)).toBeInTheDocument();
      },
      { timeout: 5000 }
    );

    // Switch to Conflicts Only and Amendment History views cleanly
    fireEvent.click(screen.getByRole("button", { name: /Conflicts Only/i }));
    fireEvent.click(screen.getByRole("button", { name: /Amendment History/i }));
    fireEvent.click(screen.getByRole("button", { name: /Grouped Overview/i }));
  });
});
