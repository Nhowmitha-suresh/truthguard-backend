# TRUTHGUARD System Architecture

## 1. Architectural Overview

TruthGuard is a single-deployable, modular FastAPI + React/TypeScript platform built around the principle **Evidence before answers** and strict separation between **AI-assisted reasoning (proposals)** and **deterministic verification (decisions)**.

```text
USER
  ↓
REACT + TYPESCRIPT + VITE FRONTEND (Tailwind, Recharts, React Flow)
  ↓  REST / SSE / Polling
FASTAPI BACKEND
  ├── Document Ingestion Engine (PyMuPDF, python-docx, TXT, magic-byte & SHA-256 validation)
  ├── Claim Extraction & Normalization Engine (Rule-based + Qwen3 structured extraction)
  ├── Persistence Layer:
  │     ├── SQLAlchemy 2.x + SQLite (Source of Truth)
  │     ├── ChromaDB + SentenceTransformers (all-MiniLM-L6-v2)
  │     └── NetworkX Knowledge Graph (Node-link JSON persisted + rebuildable from SQL)
  ├── Hybrid Graph RAG Retrieval (Semantic + BM25 + Metadata + Graph Expansion)
  ├── LangGraph Multi-Agent Orchestration (Retriever → Synthesizer → Critic → Resolver)
  ├── Deterministic Verification Engine (Citation Validator, Temporal Engine, Abstention Gate)
  ├── Human Review & Append-Only Audit Overlay
  └── Report Generator (JSON + PDF)
```

## 2. Module Boundaries

| Package | Responsibility |
|---|---|
| `app/config.py` | Environment-driven Pydantic Settings, retrieval weight validation, directory initialization. |
| `app/exceptions.py` | Typed domain errors and centralized FastAPI error handlers. |
| `app/logging_config.py` | Structured logging with secret/passage redaction guards. |
| `app/schemas/` | Pure Pydantic v2 contracts, enums, API I/O, and agent state schemas. |
| `app/llm/` | `LLMClientProtocol`, `DeterministicLLMClient`, `LiveQwenLLMClient`, and untrusted-data prompt framing. |
| `app/api/` | Thin FastAPI routers delegating to service/repository layers. |
| `app/database/` | *(Stage 1)* SQLAlchemy 2.x ORM models and repository classes. |
| `app/ingestion/` | *(Stage 1)* File validation, page/clause extraction, classification, duplicate/version registration. |
| `app/claims/` | *(Stage 2)* Extraction, verbatim validation, normalization, comparison. |
| `app/amendments/` | *(Stage 3)* Amendment parsing, scope validation, temporal effective-state resolution. |
| `app/graph/` | *(Stage 4)* Evidence-backed NetworkX graph construction, serialization, and SQL reconstruction. |
| `app/retrieval/` | *(Stage 5)* Hybrid retrieval (ChromaDB + BM25 + metadata + NetworkX expansion). |
| `app/verification/` | *(Stage 6)* Citation validation, authority resolver, evidence quality, pure `decide()` abstention gate. |
| `app/agents/` & `app/workflows/` | *(Stage 7)* LangGraph stateful workflow, 4 coordinated agents, bounded retries, trace persistence. |
| `app/human_review/` | *(Stage 8)* Review queue, overlay decisions, append-only audit log. |
| `app/reports/` | *(Stage 8)* Persisted verification JSON & PDF report export. |

## 3. Data Authority & Immutability

- **SQLite (via SQLAlchemy 2.x repositories)** is the canonical source of truth for all documents, versions, chunks, claims, amendments, verifications, traces, review cases, and audit events.
- **ChromaDB** and **NetworkX** are derived/synchronized indexes that can be rebuilt from SQL records.
- Original uploaded files and extracted passages are immutable. Amendments and human review decisions are stored as lineage/overlay layers, never overwriting historical records.
