# TRUTHGUARD

**Tagline:** Don't just retrieve information. Verify its truth across documents.  
**Core Philosophy:** Evidence before answers.  
**Design Principle:** *The LLM proposes. Deterministic Python decides.*

TruthGuard is a full-stack agentic AI-powered document intelligence, legal-document analysis, evidence verification, and cross-document reasoning platform.

---

## Key Capabilities & Safety Architecture

1. **Multi-Format Ingestion & Security (`Phase 1–2`)**:
   - PDF (PyMuPDF), DOCX (python-docx), and TXT ingestion with magic-byte validation, SHA-256 deduplication, authority classification (`REGULATORY > AMENDMENT > ORIGINAL_POLICY > CONTRACT > ...`), page/clause chunking, and prompt-injection pattern detection.
2. **Claim Extraction & Deterministic Comparison (`Phase 3–4`)**:
   - Verbatim-grounded evidence extraction, normalized numeric/unit/temporal claim extraction, and pairwise cross-document comparison (`EXACT_AGREEMENT`, `DIRECT_CONTRADICTION`, `CONTEXTUAL_DIFFERENCE`, etc.).
3. **Amendment & Temporal Resolution (`Phase 4`)**:
   - Chronological immutable document versioning, partial clause-level amendment scoping, ambiguity flagging (`DATE_MISSING`, `SCOPE_VAGUE`, `TARGET_UNRESOLVED`, `AUTHORITY_UNLINKED`, `CONFLICTING_SAME_DATE`), and point-in-time `as_of_date` resolution.
4. **Evidence-Backed Knowledge Graph (`Phase 4`)**:
   - SQLite-sourced, rebuildable NetworkX knowledge graph requiring explicit `relationship_basis` and verbatim `evidence_reference` on every edge.
5. **Fail-Closed Abstention Gate & AI Reasoning Engine (`Phase 4–5`)**:
   - Ordered 14-rule deterministic `ABSTENTION_PRECEDENCE` gate guarantees untrusted injections, unresolved authority conflicts, or missing provenance never yield `VERIFIED`.
   - Safety-constrained AI reasoning (`Live LLM` vs `Deterministic test mode`) clearly separated from deterministic verdicts, paired with 7-dimension qualitative Evidence Quality grading.
6. **Durable Background Workflow Engine (`Phase 6`)**:
   - Persisted `WorkflowRun`, `WorkflowStage`, and `WorkflowEvent` state machines with idempotency keys, exponential-backoff retries, cooperative cancellation, timeout enforcement, startup crash recovery, and SSE streaming.
7. **Human Review Overlay, Reports & Full-Stack Workspace (`Phase 7–7B`)**:
   - React 19 + TypeScript + Vite + Tailwind + React Query + React Flow + Recharts frontend with 14+ operational workspaces, interactive knowledge graph, live workflow monitor, human review decision overlay (preserving immutable AI decisions), and PDF/CSV/JSON report exports.
8. **Production Security, RBAC, Rate Limiting & Audit Trail (`Phase 8`)**:
   - PBKDF2-SHA256 password hashing, HS256 JWT + HttpOnly cookies with CSRF validation, 4 RBAC roles (`ADMIN`, `ANALYST`, `REVIEWER`, `VIEWER`), account lockout, sliding-window rate limiting, security headers, path-traversal-guarded storage, and append-only `AuditEvent` logging.

---

## Project Layout

- `backend/` — FastAPI backend, SQLAlchemy 2.x + Alembic migrations, verification engines, durable workflows, security/RBAC, ReportLab PDF export, and `pytest` suites (Stages 0–8)
- `frontend/` — React + TypeScript + Vite SPA, Vitest unit tests, Playwright E2E suite, and Nginx production container config
- `docs/` — Technical contracts (`CONTRACTS.md`), architecture (`ARCHITECTURE.md`), and ADRs (`DECISIONS.md`)
- `docker-compose.yml` — Multi-container deployment with persistent volumes and health checks

---

## Local Development Quick Start

### 1. Configure Environment

```powershell
copy .env.example .env
# Set AUTH_SECRET_KEY to a random 32+ character string before production deployment.
```

### 2. Backend Setup & Migrations

```powershell
cd backend
..\.venv\Scripts\alembic.exe upgrade head
..\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

Optional CLI user provisioning (no default hardcoded credentials):

```powershell
cd backend
..\.venv\Scripts\python.exe -m app.scripts.seed_admin --email admin@example.com --username admin --password YourStrongPassword1 --role ADMIN
```

If starting with an empty database, visiting the frontend automatically opens the **Initial Administrator Bootstrap** setup flow once.

### 3. Frontend Setup

```powershell
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5173`. API requests to `/api`, `/health`, and `/metrics` proxy to `http://127.0.0.1:8000`.

---

## Verification & Testing

```powershell
# Backend lint, formatting, and complete Stage 0-8 pytest suite
cd backend
..\.venv\Scripts\ruff.exe format --check app tests
..\.venv\Scripts\ruff.exe check app tests
..\.venv\Scripts\pytest.exe tests -v

# Frontend TypeScript check, Vitest unit suite, production build, and Playwright E2E
cd frontend
npm run typecheck
npm test
npm run build
npm run test:e2e
```

---

## Docker Deployment (`Phase 10`)

```bash
docker compose up --build -d
```

- Frontend & Reverse Proxy: `http://localhost:3000`
- Backend API & OpenAPI Docs: `http://localhost:8000/docs`
- Health / Readiness: `http://localhost:8000/health` and `http://localhost:8000/api/v1/health/ready`
- Operational Metrics: `http://localhost:8000/metrics`
