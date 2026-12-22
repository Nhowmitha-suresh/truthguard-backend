import { apiClient } from "@/lib/api";
import type {
  AmendmentRecordItem,
  AuditEventItem,
  ChatConversationCreateRequest,
  ChatConversationDetailResponse,
  ChatConversationListResponse,
  ChatConversationSummary,
  ClaimCompareResponse,
  DashboardSummaryResponse,
  DocumentAmendmentLineageResponse,
  DocumentDetailResponse,
  DocumentRelationshipItem,
  DocumentSummary,
  DocumentUploadResponse,
  DocumentVersionItem,
  DocumentAccessGrantRequest,
  DocumentAccessListResponse,
  DocumentAccessPolicyResponse,
  EffectiveClauseState,
  EvidenceRecordItem,
  ExtractedClaimItem,
  GlobalSearchResponse,
  GraphLineageResponse,
  GraphResponseSchema,
  HealthResponse,
  HumanReviewCaseItem,
  LLMChatRequest,
  LLMChatResponse,
  LLMConnectionTestResponse,
  LLMProviderStatusResponse,
  MetricsResponse,
  PaginatedResponse,
  PersistenceIntegrityResponse,
  PublicRuntimeSettingsResponse,
  ReadinessResponse,
  ReasoningRecordResponse,
  TempSessionAskResponse,
  TempSessionClearResponse,
  TempSessionCompareResponse,
  TempSessionListResponse,
  TempSessionResponse,
  TempSessionUploadResponse,
  TemporalResolutionResult,
  TemporalValidityAssessment,
  VerificationRecordResponse,
  WorkflowRunResponse,
} from "@/types/api";

export const healthApi = {
  getHealth: async (signal?: AbortSignal) =>
    (await apiClient.get<HealthResponse>("/health", { signal })).data,
  getReadiness: async (signal?: AbortSignal) =>
    (await apiClient.get<ReadinessResponse>("/api/v1/health/ready", { signal })).data,
  getIntegrity: async (signal?: AbortSignal) =>
    (await apiClient.get<PersistenceIntegrityResponse>("/api/v1/health/integrity", { signal })).data,
  getMetrics: async (signal?: AbortSignal) =>
    (await apiClient.get<MetricsResponse>("/metrics", { signal })).data,
  getSettings: async (signal?: AbortSignal) =>
    (await apiClient.get<PublicRuntimeSettingsResponse>("/api/v1/settings", { signal })).data,
};

export const dashboardApi = {
  getSummary: async (signal?: AbortSignal) =>
    (await apiClient.get<DashboardSummaryResponse>("/api/v1/dashboard/summary", { signal })).data,
  search: async (params: { q: string; limit?: number; types?: string }, signal?: AbortSignal) =>
    (await apiClient.get<GlobalSearchResponse>("/api/v1/search", { params, signal })).data,
};

export const documentsApi = {
  list: async (
    params: {
      offset?: number;
      limit?: number;
      document_type?: string;
      status?: string;
      search?: string;
      sort_by?: "created_at" | "filename" | "authority_rank" | "file_size_bytes";
      sort_order?: "asc" | "desc";
      include_archived?: boolean;
    },
    signal?: AbortSignal
  ) => (await apiClient.get<PaginatedResponse<DocumentSummary>>("/api/v1/documents", { params, signal })).data,

  getDetail: async (documentId: string, signal?: AbortSignal) =>
    (await apiClient.get<DocumentDetailResponse>(`/api/v1/documents/${documentId}`, { signal })).data,

  getVersions: async (documentId: string, signal?: AbortSignal) =>
    (
      await apiClient.get<{ document_id: string; items: DocumentVersionItem[] }>(
        `/api/v1/documents/${documentId}/versions`,
        { signal }
      )
    ).data,

  upload: async (files: File[], autoProcess = true) => {
    const formData = new FormData();
    files.forEach((file) => formData.append("files", file));
    return (
      await apiClient.post<DocumentUploadResponse>(
        `/api/v1/documents/upload?auto_process=${autoProcess}`,
        formData
      )
    ).data;
  },

  setArchive: async (documentId: string, archived: boolean) =>
    (await apiClient.patch<DocumentSummary>(`/api/v1/documents/${documentId}/archive`, { archived })).data,

  processWorkflow: async (documentId: string, asyncMode = true) =>
    (
      await apiClient.post<WorkflowRunResponse>(
        `/api/v1/workflows/documents/${documentId}/process?async_mode=${asyncMode}`,
        {}
      )
    ).data,

  extractEvidence: async (documentId: string) =>
    (await apiClient.post(`/api/v1/documents/${documentId}/evidence/extract`, {})).data,

  extractClaims: async (documentId: string, useLlm = true) =>
    (await apiClient.post(`/api/v1/documents/${documentId}/claims/extract`, { use_llm: useLlm })).data,

  extractAmendments: async (documentId: string, createRelationships = true) =>
    (
      await apiClient.post(`/api/v1/documents/${documentId}/amendments/extract`, {
        create_relationships: createRelationships,
      })
    ).data,
};

export const evidenceClaimsApi = {
  listClaims: async (
    params: {
      offset?: number;
      limit?: number;
      document_id?: string;
      evidence_id?: string;
      claim_type?: string;
      entity?: string;
    },
    signal?: AbortSignal
  ) => (await apiClient.get<PaginatedResponse<ExtractedClaimItem>>("/api/v1/claims", { params, signal })).data,

  getClaim: async (claimId: string, signal?: AbortSignal) =>
    (await apiClient.get<ExtractedClaimItem>(`/api/v1/claims/${claimId}`, { signal })).data,

  compareClaims: async (claimIds: string[], asOfDate?: string | null) =>
    (
      await apiClient.post<ClaimCompareResponse>("/api/v1/claims/compare", {
        claim_ids: claimIds,
        as_of_date: asOfDate || null,
      })
    ).data,

  listEvidence: async (
    params: {
      offset?: number;
      limit?: number;
      category?: string;
      document_id?: string;
      version_id?: string;
    },
    signal?: AbortSignal
  ) =>
    (await apiClient.get<PaginatedResponse<EvidenceRecordItem>>("/api/v1/evidence", { params, signal }))
      .data,

  getEvidence: async (evidenceId: string, signal?: AbortSignal) =>
    (await apiClient.get<EvidenceRecordItem>(`/api/v1/evidence/${evidenceId}`, { signal })).data,
};

export const graphApi = {
  getGraph: async (
    params: {
      node_type?: string;
      relationship_type?: string;
      refresh?: boolean;
      valid_at?: string;
      transaction_at?: string;
    },
    signal?: AbortSignal
  ) => (await apiClient.get<GraphResponseSchema>("/api/v1/graph", { params, signal })).data,

  getDocumentSubgraph: async (documentId: string, refresh = false, signal?: AbortSignal) =>
    (
      await apiClient.get<GraphResponseSchema>(`/api/v1/graph/documents/${documentId}`, {
        params: { refresh },
        signal,
      })
    ).data,

  getGraphLineage: async (
    documentId: string,
    targetClause?: string,
    signal?: AbortSignal,
    refresh = false
  ) =>
    (
      await apiClient.get<GraphLineageResponse>(`/api/v1/graph/lineage/${documentId}`, {
        params: {
          ...(targetClause ? { target_clause: targetClause } : {}),
          ...(refresh ? { refresh: true } : {}),
        },
        signal,
      })
    ).data,

  rebuild: async () =>
    (await apiClient.post<GraphResponseSchema>("/api/v1/graph/rebuild", {})).data,
};

export const temporalApi = {
  listAmendments: async (
    params: {
      offset?: number;
      limit?: number;
      target_document_id?: string;
      amendment_document_id?: string;
      target_clause?: string;
    },
    signal?: AbortSignal
  ) =>
    (await apiClient.get<PaginatedResponse<AmendmentRecordItem>>("/api/v1/amendments", { params, signal }))
      .data,

  resolvePolicy: async (
    payload: {
      entity: string;
      attribute: string;
      as_of_date: string;
      target_document_id?: string | null;
    },
    clauseId?: string
  ) =>
    (
      await apiClient.post<TemporalResolutionResult>("/api/v1/amendments/resolve", payload, {
        params: clauseId ? { clause_id: clauseId } : undefined,
      })
    ).data,

  getDocumentLineage: async (
    documentId: string,
    params?: { as_of_date?: string; clause_id?: string },
    signal?: AbortSignal
  ) =>
    (
      await apiClient.get<DocumentAmendmentLineageResponse>(
        `/api/v1/amendments/documents/${documentId}/lineage`,
        { params, signal }
      )
    ).data,

  getClauseState: async (
    documentId: string,
    clauseId: string,
    asOfDate: string,
    signal?: AbortSignal
  ) =>
    (
      await apiClient.get<EffectiveClauseState>(
        `/api/v1/amendments/clauses/${documentId}/${encodeURIComponent(clauseId)}`,
        { params: { as_of_date: asOfDate }, signal }
      )
    ).data,

  evaluateClaimValidity: async (claimId: string, asOfDate: string, signal?: AbortSignal) =>
    (
      await apiClient.get<TemporalValidityAssessment>(`/api/v1/amendments/claims/${claimId}/validity`, {
        params: { as_of_date: asOfDate },
        signal,
      })
    ).data,
};

export const relationshipsApi = {
  list: async (
    params: {
      offset?: number;
      limit?: number;
      relationship_type?: string;
      document_id?: string;
      claim_id?: string;
    },
    signal?: AbortSignal
  ) =>
    (
      await apiClient.get<PaginatedResponse<DocumentRelationshipItem>>("/api/v1/relationships", {
        params,
        signal,
      })
    ).data,

  analyze: async (params?: { document_id?: string; as_of_date?: string }) =>
    (
      await apiClient.post<PaginatedResponse<DocumentRelationshipItem>>(
        "/api/v1/relationships/analyze",
        {},
        { params }
      )
    ).data,
};

export const verificationReasoningApi = {
  runVerification: async (payload: {
    query: string;
    document_ids: string[];
    claim_ids?: string[];
    as_of_date?: string | null;
    entity?: string | null;
    attribute?: string | null;
  }) =>
    (await apiClient.post<VerificationRecordResponse>("/api/v1/verification/run", payload)).data,

  listVerifications: async (
    params: { offset?: number; limit?: number; document_id?: string; decision?: string },
    signal?: AbortSignal
  ) =>
    (
      await apiClient.get<PaginatedResponse<VerificationRecordResponse>>("/api/v1/verification", {
        params,
        signal,
      })
    ).data,

  runReasoning: async (payload: {
    query: string;
    document_ids: string[];
    claim_ids?: string[];
    as_of_date?: string | null;
    reasoning_type?: "CLAIM_REASONING" | "DOCUMENT_REASONING" | "MULTI_DOCUMENT_REASONING";
  }) => (await apiClient.post<ReasoningRecordResponse>("/api/v1/reasoning/run", payload)).data,

  listReasoning: async (
    params: {
      offset?: number;
      limit?: number;
      classification?: string;
      decision?: string;
      document_id?: string;
    },
    signal?: AbortSignal
  ) =>
    (await apiClient.get<PaginatedResponse<ReasoningRecordResponse>>("/api/v1/reasoning", { params, signal }))
      .data,
};

export const reviewsWorkflowsApi = {
  listReviews: async (
    params: { offset?: number; limit?: number; status?: string; ai_recommendation?: string },
    signal?: AbortSignal
  ) =>
    (await apiClient.get<PaginatedResponse<HumanReviewCaseItem>>("/api/v1/reviews", { params, signal }))
      .data,

  submitReviewDecision: async (
    reviewId: string,
    payload: { decision: "APPROVE" | "REJECT" | "UNRESOLVED"; explanation: string }
  ) =>
    (await apiClient.post<HumanReviewCaseItem>(`/api/v1/reviews/${reviewId}/decision`, payload)).data,

  assignReview: async (reviewId: string, reviewerUserId: string) =>
    (
      await apiClient.post<HumanReviewCaseItem>(`/api/v1/reviews/${reviewId}/assign`, {
        reviewer_user_id: reviewerUserId,
      })
    ).data,

  listWorkflows: async (params: { offset?: number; limit?: number; status?: string }, signal?: AbortSignal) =>
    (await apiClient.get<PaginatedResponse<WorkflowRunResponse>>("/api/v1/workflows", { params, signal }))
      .data,

  listAuditLogs: async (params: { offset?: number; limit?: number; action?: string }, signal?: AbortSignal) =>
    (await apiClient.get<PaginatedResponse<AuditEventItem>>("/api/v1/audit-logs", { params, signal })).data,
};

export const reportsApi = {
  downloadReport: async (
    kind: "verification" | "reasoning" | "documents",
    id: string,
    format: "pdf" | "json" | "csv"
  ) => {
    const safeFormat = kind === "documents" && format === "csv" ? "json" : format;
    const response = await apiClient.get<Blob>(`/api/v1/reports/${kind}/${id}`, {
      params: { format: safeFormat },
      responseType: "blob",
    });
    const disposition = response.headers["content-disposition"] as string | undefined;
    const match = disposition?.match(/filename="?([^"]+)"?/i);
    const filename = match?.[1] || `truthguard_${kind}_${id.slice(0, 8)}.${safeFormat}`;
    const url = URL.createObjectURL(response.data);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    return filename;
  },
};

export const tempSessionsApi = {
  list: async (signal?: AbortSignal) =>
    (await apiClient.get<TempSessionListResponse>("/api/v1/temp-sessions", { signal })).data,

  create: async (payload?: { title?: string; ttl_hours?: number }) =>
    (await apiClient.post<TempSessionResponse>("/api/v1/temp-sessions", payload ?? {})).data,

  get: async (sessionId: string, signal?: AbortSignal) =>
    (await apiClient.get<TempSessionResponse>(`/api/v1/temp-sessions/${sessionId}`, { signal }))
      .data,

  upload: async (sessionId: string, files: File[]) => {
    const formData = new FormData();
    files.forEach((f) => formData.append("files", f));
    return (
      await apiClient.post<TempSessionUploadResponse>(
        `/api/v1/temp-sessions/${sessionId}/upload`,
        formData
      )
    ).data;
  },

  ask: async (sessionId: string, payload: { question: string; as_of_date?: string | null }) =>
    (
      await apiClient.post<TempSessionAskResponse>(
        `/api/v1/temp-sessions/${sessionId}/ask`,
        payload
      )
    ).data,

  compare: async (sessionId: string, asOfDate?: string | null) =>
    (
      await apiClient.post<TempSessionCompareResponse>(
        `/api/v1/temp-sessions/${sessionId}/compare`,
        { as_of_date: asOfDate || null }
      )
    ).data,

  listEvidence: async (
    sessionId: string,
    params?: { offset?: number; limit?: number },
    signal?: AbortSignal
  ) =>
    (
      await apiClient.get<PaginatedResponse<EvidenceRecordItem>>(
        `/api/v1/temp-sessions/${sessionId}/evidence`,
        { params, signal }
      )
    ).data,

  listClaims: async (
    sessionId: string,
    params?: { offset?: number; limit?: number },
    signal?: AbortSignal
  ) =>
    (
      await apiClient.get<PaginatedResponse<ExtractedClaimItem>>(
        `/api/v1/temp-sessions/${sessionId}/claims`,
        { params, signal }
      )
    ).data,

  clear: async (sessionId: string) =>
    (await apiClient.delete<TempSessionClearResponse>(`/api/v1/temp-sessions/${sessionId}`)).data,
};

export const llmApi = {
  status: async (signal?: AbortSignal) =>
    (await apiClient.get<LLMProviderStatusResponse>("/api/v1/llm/status", { signal })).data,

  testConnection: async () =>
    (await apiClient.post<LLMConnectionTestResponse>("/api/v1/llm/test-connection", {})).data,

  chat: async (payload: LLMChatRequest) =>
    (await apiClient.post<LLMChatResponse>("/api/v1/llm/chat", payload)).data,

  listConversations: async (signal?: AbortSignal) =>
    (await apiClient.get<ChatConversationListResponse>("/api/v1/llm/conversations", { signal }))
      .data,

  createConversation: async (payload: ChatConversationCreateRequest = {}) =>
    (await apiClient.post<ChatConversationSummary>("/api/v1/llm/conversations", payload)).data,

  getConversation: async (conversationId: string, signal?: AbortSignal) =>
    (
      await apiClient.get<ChatConversationDetailResponse>(
        `/api/v1/llm/conversations/${encodeURIComponent(conversationId)}`,
        { signal },
      )
    ).data,

  renameConversation: async (conversationId: string, title: string) =>
    (
      await apiClient.patch<ChatConversationSummary>(
        `/api/v1/llm/conversations/${encodeURIComponent(conversationId)}`,
        { title },
      )
    ).data,

  deleteConversation: async (conversationId: string) => {
    await apiClient.delete(`/api/v1/llm/conversations/${encodeURIComponent(conversationId)}`);
  },
};

export const documentAccessApi = {
  listAll: async (documentId?: string, signal?: AbortSignal) =>
    (
      await apiClient.get<DocumentAccessListResponse>("/api/v1/documents/access-policies", {
        params: documentId ? { document_id: documentId } : undefined,
        signal,
      })
    ).data,

  listForDocument: async (documentId: string, signal?: AbortSignal) =>
    (
      await apiClient.get<DocumentAccessListResponse>(`/api/v1/documents/${documentId}/access`, {
        signal,
      })
    ).data,

  grant: async (documentId: string, payload: DocumentAccessGrantRequest) =>
    (
      await apiClient.post<DocumentAccessPolicyResponse>(
        `/api/v1/documents/${documentId}/access`,
        payload,
      )
    ).data,

  revoke: async (documentId: string, policyId: string) => {
    await apiClient.delete(`/api/v1/documents/${documentId}/access/${policyId}`);
  },
};

export const adminUsersApi = {
  revokeSessions: async (userId: string) =>
    (await apiClient.post(`/api/v1/users/${userId}/revoke-sessions`, {})).data,

  getUserAccess: async (userId: string, signal?: AbortSignal) =>
    (await apiClient.get<DocumentAccessListResponse>(`/api/v1/users/${userId}/access`, { signal }))
      .data,
};
