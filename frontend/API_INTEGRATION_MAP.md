# TruthGuard Frontend–Backend API Integration Map (Phase 0 Audit)

**Audit Date:** 2026-12-05  
**Frontend Stack:** React 19 + TypeScript 5.7 + Vite 6 + Tailwind CSS 3.4 + `@tanstack/react-query` + `react-router-dom` v7 + `recharts` + `@xyflow/react` + `lucide-react` + `zod` + `react-hook-form` + `axios`  
**Backend Stack:** FastAPI + SQLAlchemy 2 (SQLite source of truth) + Alembic + NetworkX knowledge graph + JWT/HttpOnly cookie + CSRF double-submit security.

---

## 1. Existing Frontend Routes Inventory

| Current Route | Page Component | Purpose | Auth / RBAC |
|---|---|---|---|
| `/login` | `LoginPage` | User login + bootstrap redirect check | Public |
| `/register` | `RegisterPage` | Initial admin bootstrap or self-registration | Public |
| `/` | Redirect | Redirects to `/dashboard` | Authenticated |
| `/dashboard` | `DashboardPage` | Operations KPIs & charts (`dashboard/summary`) | Any authenticated |
| `/documents` | `DocumentsPage` | Document upload, filtering, archive, pipeline trigger | Any (`UPLOAD`/`ARCHIVE` ANALYST/ADMIN) |
| `/documents/:documentId` | `DocumentDetailPage` | Chunks, evidence, claims, amendments, dossier download | Any authenticated |
| `/evidence-claims` | `EvidenceClaimsPage` | Evidence passages & extracted claims browser | Any authenticated |
| `/compare` | `CompareClaimsPage` | Pairwise cross-document claim comparison | Any (`POST /claims/compare` ANALYST/REVIEWER/ADMIN) |
| `/amendments` | `AmendmentsPage` | Amendments list + temporal resolution simulator | Any (`POST /amendments/resolve` ANALYST/REVIEWER/ADMIN) |
| `/graph` | `GraphPage` | Interactive knowledge graph explorer (`@xyflow/react`) | Any (`POST /graph/rebuild` ANALYST/ADMIN) |
| `/verification` | `VerificationPage` | Abstention gate verification evaluation & history | Any (`POST /verification/run` ANALYST/ADMIN) |
| `/reasoning` | `ReasoningPage` | Phase 5 AI reasoning & explainability studio | Any (`POST /reasoning/*` ANALYST/ADMIN) |
| `/workflows` | `WorkflowsPage` | Durable background pipelines + SSE streaming | Any authenticated |
| `/reviews` | `HumanReviewPage` | Human-in-the-loop review queue & overlay decisions | Any (`POST /decision` REVIEWER/ADMIN) |
| `/search` | `SearchPage` | Unified cross-entity search | Any authenticated |
| `/settings` | `SettingsPage` | Theme, password rotation, runtime settings, readiness | Any authenticated |
| `/audit-logs` | `AuditLogsPage` | Append-only audit events table | `ADMIN`, `REVIEWER` |
| `/admin/users` | `AdminUsersPage` | User provisioning, roles, lockouts | `ADMIN` |

> **Target Enterprise Shell Navigation:** Consolidate primary workspace routes cleanly around Overview (`/dashboard`), Documents (`/documents`, `/documents/:documentId`), Claim Extraction (`/evidence-claims`, alias `/claims`), Knowledge Graph (`/graph`), Temporal Reasoning (`/amendments`, alias `/temporal`), Conflict Detection (`/conflicts`, uniting persisted contradictions + comparison + human review), AI Verification (`/verification`, unifying Verification Gate + AI Reasoning Studio & `/reasoning`), Benchmark & Evaluation (`/benchmark`), Reports (`/reports`), and Settings (`/settings`), while preserving backward-compatible routes (`/workflows`, `/reviews`, `/search`, `/compare`, `/audit-logs`, `/admin/users`) so existing workflows and deep links never break.

---

## 2. Complete Backend API Endpoint Catalog

### Health, Platform & Telemetry (`health.py`, `dashboard.py`)
| Method | Endpoint | Request Schema / Query | Response Schema | Auth |
|---|---|---|---|---|
| `GET` | `/health` | — | `HealthResponse` (`status`, `app_name`, `version`, `environment`, `execution_mode`, `execution_mode_label`, `llm_model`, `embedding_model`, `timestamp`) | Public |
| `GET` | `/api/v1/health/ready` | — | `ReadinessResponse` (`ready`, `checks[]`, `timestamp`; HTTP 503 if unready) | Public |
| `GET` | `/metrics` | — | `{ total_requests, error_5xx_responses, avg_latency_ms }` | Public |
| `GET` | `/api/v1/dashboard/summary` | — | `DashboardSummaryResponse` (counts, breakdowns, recent verifications & workflows) | Authenticated |
| `GET` | `/api/v1/search` | `q`, `limit`, `types` | `GlobalSearchResponse` (`query`, `total`, `hits[]`) | Authenticated |
| `GET` | `/api/v1/settings` | — | `PublicRuntimeSettingsResponse` (non-secret runtime config, retrieval weights) | Authenticated |

### Authentication & RBAC (`auth.py`, `users.py`)
| Method | Endpoint | Request Schema / Query | Response Schema | Auth |
|---|---|---|---|---|
| `GET` | `/api/v1/auth/bootstrap-status` | — | `BootstrapStatusResponse` | Public |
| `POST` | `/api/v1/auth/bootstrap` | `RegisterRequest` | `AuthTokenResponse` | Public (0 users only) |
| `POST` | `/api/v1/auth/register` | `RegisterRequest` | `AuthTokenResponse` | Public (when enabled) |
| `POST` | `/api/v1/auth/login` | `LoginRequest` (`identifier`, `password`) | `AuthTokenResponse` + cookies (`truthguard_csrf`) | Public |
| `POST` | `/api/v1/auth/refresh` | Optional `RefreshTokenRequest` / cookie | `AuthTokenResponse` | Cookie / token |
| `POST` | `/api/v1/auth/logout` | Optional `RefreshTokenRequest` / cookie | `{ logged_out: bool }` | Session |
| `GET` | `/api/v1/auth/me` | — | `UserSummary` | Authenticated |
| `POST` | `/api/v1/auth/change-password` | `ChangePasswordRequest` | `{ updated: bool }` | Authenticated |
| `GET` | `/api/v1/users` | `offset`, `limit`, `role` | `UserListResponse` | `ADMIN` |
| `POST` | `/api/v1/users` | `AdminCreateUserRequest` | `UserSummary` | `ADMIN` |
| `PATCH` | `/api/v1/users/{user_id}` | `AdminUpdateUserRequest` | `UserSummary` | `ADMIN` |

### Documents, Evidence & Claims (`documents.py`, `evidence.py`, `claims.py`)
| Method | Endpoint | Request Schema / Query | Response Schema | Auth |
|---|---|---|---|---|
| `POST` | `/api/v1/documents/upload` | `multipart/form-data` (`files`, PDF/DOCX/TXT) + `auto_process` | `DocumentUploadResponse` | `ANALYST`, `ADMIN` |
| `GET` | `/api/v1/documents` | `offset`, `limit`, `document_type`, `status`, `search`, `sort_by`, `sort_order`, `include_archived` | `DocumentListResponse` (`items: DocumentSummary[]`, `total`, `offset`, `limit`) | Authenticated |
| `GET` | `/api/v1/documents/{document_id}` | — | `DocumentDetailResponse` (`versions[]`, `chunks[]`, `metadata`) | Authenticated |
| `GET` | `/api/v1/documents/{document_id}/download` | — | Binary `FileResponse` | Authenticated |
| `PATCH` | `/api/v1/documents/{document_id}/archive` | `DocumentArchiveRequest` (`archived`) | `DocumentSummary` | `ANALYST`, `ADMIN` |
| `GET` | `/api/v1/documents/{document_id}/versions` | — | `DocumentVersionListResponse` | Authenticated |
| `GET` | `/api/v1/documents/{document_id}/chunks` | `offset`, `limit` | `DocumentChunkListResponse` | Authenticated |
| `POST` | `/api/v1/documents/{document_id}/evidence/extract` | — | `EvidenceExtractionResponse` | `ANALYST`, `ADMIN` |
| `GET` | `/api/v1/documents/{document_id}/evidence` | `offset`, `limit`, `category` | `DocumentEvidenceListResponse` | Authenticated |
| `POST` | `/api/v1/documents/{document_id}/claims/extract` | `ClaimExtractionRequest` (`use_llm`) | `ClaimExtractionResponse` | `ANALYST`, `ADMIN` |
| `GET` | `/api/v1/documents/{document_id}/claims` | `offset`, `limit`, `claim_type` | `ClaimListResponse` | Authenticated |
| `POST` | `/api/v1/documents/{document_id}/amendments/extract` | `AmendmentExtractionRequest` (`create_relationships`) | `AmendmentExtractionResponse` | `ANALYST`, `ADMIN` |
| `GET` | `/api/v1/evidence` | `offset`, `limit`, `category`, `document_id`, `version_id` | `EvidenceListResponse` | Authenticated |
| `GET` | `/api/v1/evidence/{evidence_id}` | — | `EvidenceSchema` | Authenticated |
| `GET` | `/api/v1/claims` | `offset`, `limit`, `document_id`, `evidence_id`, `claim_type`, `entity` | `ClaimListResponse` | Authenticated |
| `GET` | `/api/v1/claims/{claim_id}` | — | `ExtractedClaimResponse` | Authenticated |
| `POST` | `/api/v1/claims/compare` | `ClaimCompareRequest` (`claim_ids`, `as_of_date`) | `ClaimCompareResponse` (`as_of_date`, `total_pairs`, `comparisons: CrossDocumentClaimComparison[]`) | `ANALYST`, `REVIEWER`, `ADMIN` |

### Temporal Reasoning, Amendments, Relationships & Graph (`amendments.py`, `relationships.py`, `graph.py`)
| Method | Endpoint | Request Schema / Query | Response Schema | Auth |
|---|---|---|---|---|
| `GET` | `/api/v1/amendments` | `offset`, `limit`, `target_document_id`, `amendment_document_id`, `target_clause` | `AmendmentListResponse` (`AmendmentRecordSchema[]`) | Authenticated |
| `POST` | `/api/v1/amendments/resolve` | `TemporalResolutionRequest` + `clause_id` | `TemporalResolutionResult` | `ANALYST`, `REVIEWER`, `ADMIN` |
| `GET` | `/api/v1/amendments/clauses/{document_id}/{clause_id}` | `as_of_date`, `entity`, `attribute` | `EffectiveClauseState` | Authenticated |
| `GET` | `/api/v1/amendments/claims/{claim_id}/validity` | `as_of_date` | `TemporalValidityAssessment` | Authenticated |
| `GET` | `/api/v1/amendments/documents/{document_id}/lineage` | `as_of_date`, `clause_id` | `DocumentAmendmentLineageResponse` | Authenticated |
| `GET` | `/api/v1/amendments/{amendment_id}` | — | `AmendmentRecordSchema` | Authenticated |
| `POST` | `/api/v1/relationships` | `DocumentRelationshipCreate` | `DocumentRelationshipResponse` | `ANALYST`, `ADMIN` |
| `GET` | `/api/v1/relationships` | `offset`, `limit`, `relationship_type`, `document_id`, `claim_id` | `RelationshipListResponse` | Authenticated |
| `GET` | `/api/v1/relationships/{relationship_id}` | — | `DocumentRelationshipResponse` | Authenticated |
| `POST` | `/api/v1/graph/rebuild` | — | `GraphResponseSchema` | `ANALYST`, `ADMIN` |
| `GET` | `/api/v1/graph` | `node_type`, `relationship_type`, `refresh`, `valid_at`, `transaction_at` | `GraphResponseSchema` (`nodes[].metadata`, `edges[].source_id`, `edges[].target_id`) | Authenticated |
| `GET` | `/api/v1/graph/documents/{document_id}` | `refresh` | `GraphResponseSchema` | Authenticated |
| `GET` | `/api/v1/graph/lineage/{document_id}` | `target_clause`, `refresh` | `GraphLineageResponse` | Authenticated |

### Verification, AI Reasoning, Human Review, Workflows, Reports & Audit (`verification.py`, `reasoning.py`, `reviews.py`, `workflows.py`, `reports.py`, `audit.py`)
| Method | Endpoint | Request Schema / Query | Response Schema | Auth |
|---|---|---|---|---|
| `POST` | `/api/v1/verification/run` | `VerificationEvaluateRequest` | `VerificationRecordResponse` | `ANALYST`, `ADMIN` |
| `GET` | `/api/v1/verification` | `offset`, `limit`, `document_id`, `claim_id`, `decision` | `VerificationHistoryListResponse` | Authenticated |
| `GET` | `/api/v1/verification/{verification_id}` | — | `VerificationRecordResponse` | Authenticated |
| `POST` | `/api/v1/reasoning/run` | `ReasoningRunRequest` | `ReasoningRecordResponse` | `ANALYST`, `ADMIN` |
| `POST` | `/api/v1/reasoning/claims/{claim_id}` | `ClaimReasoningRequest` | `ReasoningRecordResponse` | `ANALYST`, `ADMIN` |
| `POST` | `/api/v1/reasoning/documents/{document_id}` | `DocumentReasoningRequest` | `ReasoningRecordResponse` | `ANALYST`, `ADMIN` |
| `GET` | `/api/v1/reasoning` | `offset`, `limit`, filters (`classification`, `decision`, `document_id`, `claim_id`, ...) | `ReasoningListResponse` | Authenticated |
| `GET` | `/api/v1/reasoning/{reasoning_id}` | — | `ReasoningRecordResponse` | Authenticated |
| `GET` | `/api/v1/reasoning/{reasoning_id}/explanation` | — | `ReasoningExplanationResponse` | Authenticated |
| `GET` | `/api/v1/reviews` | `offset`, `limit`, `status`, `ai_recommendation` | `HumanReviewListResponse` | Authenticated |
| `POST` | `/api/v1/reviews` | `HumanReviewCreateRequest` | `HumanReviewCaseSchema` | `ANALYST`, `REVIEWER`, `ADMIN` |
| `GET` | `/api/v1/reviews/{review_id}` | — | `HumanReviewCaseSchema` | Authenticated |
| `POST` | `/api/v1/reviews/{review_id}/decision` | `HumanReviewDecisionRequest` | `HumanReviewCaseSchema` | `REVIEWER`, `ADMIN` |
| `GET`/`POST` | `/api/v1/workflows`, `/documents/{id}/process`, `/{id}/cancel`, `/{id}/retry`, `/{id}/stream` | `WorkflowCreateRequest` | `WorkflowListResponse`, `WorkflowRunResponse`, SSE stream | Authenticated (`ANALYST`/`ADMIN` mutate) |
| `GET` | `/api/v1/reports/verification/{id}` | `format=pdf|json|csv` | Streaming attachment (`File` bytes) | Authenticated |
| `GET` | `/api/v1/reports/reasoning/{id}` | `format=pdf|json|csv` | Streaming attachment (`File` bytes) | Authenticated |
| `GET` | `/api/v1/reports/documents/{id}` | `format=pdf|json` | Streaming attachment (`File` bytes) | Authenticated |
| `GET` | `/api/v1/audit-logs` | `offset`, `limit`, `entity_type`, `entity_id`, `action`, `actor` | `AuditEventListResponse` | `ADMIN`, `REVIEWER` |

---

## 3. Existing Audit Findings, Schema Drift & Missing Backend APIs

### A. Existing Frontend Schema Drift Discovered During Audit
1. **`GraphResponseSchema` (`frontend/src/types/api.ts:213-231` vs `backend/app/schemas/graph.py:15-45`):**
   - Frontend mapped `nodes[].properties` and `edges[].{edge_id, source_node_id, target_node_id, metadata}`.
   - Backend emits `nodes[].metadata` and `edges[].{source_id, target_id, relationship_type, relationship_basis, evidence_reference, timestamp, confidence}`.
   - **Fix:** Align `types/api.ts` and `GraphPage.tsx` strictly to backend keys, fixing edge rendering and node inspector metadata.
2. **`ClaimCompareResponse` (`frontend/src/pages/CompareClaimsPage.tsx:11-25` vs `backend/app/schemas/claims.py:229-288`):**
   - Frontend expected `{ compared_count, summary_counts, comparisons: [{ entity, attribute, authority_conflict, temporally_overlapping }] }`.
   - Backend emits `{ as_of_date, total_pairs, comparisons: [{ comparison_id, claim_a_id, claim_b_id, evidence_a_id, evidence_b_id, document_a_id, document_b_id, normalized_subject, normalized_predicate, rationale, eligibility }] }`.
   - **Fix:** Align frontend comparison types and Conflict Detection / Compare UI strictly to backend `ClaimCompareResponse`.
3. **`AmendmentRecordSchema` (`frontend/src/types/api.ts:173-196` vs `backend/app/schemas/amendments.py:23-48`):**
   - Backend returns `amendment_filename`, `target_document_ref`, `flags: AmendmentFlag[]`, `effective_date`, `expiry_date`, and does not include `amendment_version_id` or `created_at`.

### B. Features & Backend Gaps Requiring Transparent Handling
| Capability | Status | Integration Strategy |
|---|---|---|
| Live remote benchmark trigger API (`POST /api/v1/benchmark/run`) | **Not implemented in backend** | Display Phase 11 deterministic Smoke (`100` docs, `56` cases, `85.71%` acc) & Standard (`500` docs, `260` cases, `78.08%` acc) reference results labeled as historical deterministic data, support importing local `benchmark_results.json` / `error_analysis.json` / `confusion_matrix.json` files for inspection, and display a transparent unavailable notice + CLI command for live execution. |
| Dedicated RAG service/vector health endpoint | **Exposed only via `/api/v1/settings` + `/api/v1/health/ready`** | Show live API `/health` (`llm_model`, `embedding_model`, `execution_mode_label`), `/api/v1/health/ready` (`database`, `storage`), and `/metrics` telemetry; display explicit `Not separately exposed` / runtime status indicators for unexposed sub-services without inventing statuses. |
| Bulk delete / bulk re-extract endpoint | **Single-document endpoints exist** | Support bulk selection with sequential API batch dispatch (`POST /api/v1/workflows/documents/{id}/process` and `PATCH /api/v1/documents/{id}/archive`) with per-item progress/error reporting. |
| Standalone `/api/v1/conflicts` CRUD | **Composed via `CONTRADICTS` relationships, `POST /api/v1/claims/compare`, `GET /api/v1/reviews`, `GET /api/v1/verification?decision=CONTRADICTED`** | Conflict Detection workspace unifies real `CONTRADICTS` relationships, flagged human review conflicts, contradicted verifications, and interactive claim comparisons. |
| Standalone system-level Benchmark / Conflict PDF export | **Document/Verification/Reasoning reports supported** | Connect `/api/v1/reports/verification/{id}`, `/api/v1/reports/reasoning/{id}`, and `/api/v1/reports/documents/{id}` directly for PDF/JSON/CSV; show backend-supported format constraints transparently. |

### C. Existing Reusable Components to Preserve & Upgrade
- `AppShell.tsx`, `ProtectedRoute.tsx`, `FeedbackStates.tsx` (`ExecutionModeBadge`, `ErrorBanner`, `EmptyState`, `LoadingPanel`), `StatusBadge.tsx`, `ui/primitives.tsx` (`Button`, `Card`, `Input`, `Textarea`, `Select`), `AuthContext.tsx`, `ThemeContext.tsx`, `lib/api.ts`, `lib/utils.ts`.
