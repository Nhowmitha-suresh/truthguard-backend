# TruthGuard — Complete RAG & Policy Verification Pipeline Audit

**Audit Date:** 2026-12-18  
**Model Configuration Verified:** `gemini` / `gemini-3.5-flash-lite` (Live LLM, no fine-tuning or weight modification performed), local offline `all-MiniLM-L6-v2` embeddings, SQLite + ChromaDB (`truthguard_chunks`) + NetworkX `MultiDiGraph`.

---

## 1. End-to-End Execution Path Audited

1. **Upload & Validation (`POST /api/v1/documents/upload`, `document_management.py`, `document_extraction.py`):**
   - `detect_file_format` verifies magic bytes (`%PDF-`, `PK\x03\x04` + `word/document.xml`, decodable text without binary NULs) and rejects disguised binaries (e.g. PNG/ELF/generic ZIP) and empty/corrupt PDFs.
   - SHA-256 deduplication prevents duplicate ingestion and skips launching duplicate workflows.
2. **Extraction, Tables, OCR Diagnostics & Structure-Aware Chunking (`document_extraction.py`):**
   - PyMuPDF extracts text page-by-page (`sort=True`), tables via `page.find_tables()`, and records per-page OCR diagnostics (`OCR_UNAVAILABLE` when `tesseract` is missing on image-only PDFs).
   - `build_chunks` preserves page numbers, global offsets (`char_start`, `char_end`), clause IDs, injection flags, and snaps boundaries cleanly at `\n\n` / `\n` / sentence boundaries.
3. **Domain-Independent Metadata & Classification (`document_classification.py`, `document_management.py`):**
   - Separates **file format** (`pdf`, `docx`, `txt`), **category** (`document_type`, with `category_fallback=True` for unseen domains), **authority** (`authority_rank` + `authority_explicitly_unknown` for untrusted OCR/explicit `UNKNOWN`), and **approval/applicability** (`is_draft`, `proposed_effective_date`, `effective_date`, `expiry_date`).
4. **Evidence & Claim Extraction (`evidence_extraction.py`, `claim_extraction.py`):**
   - Extracts obligations, permissions, prohibitions (`prohibited`, `forbidden`, `banned`, `disallowed`, `not permitted/allowed`, `may not`, `cannot`), conditions, exceptions, and numerical limits with exact chunk/offset provenance.
5. **Vector Indexing & Graph Sync (`vector_store.py`, `knowledge_graph.py`):**
   - Indexes non-injection-flagged chunks into persistent ChromaDB with `draft`/`superseded`/`effective_date` metadata; persists NetworkX `MultiDiGraph` to `knowledge_graph.json` from SQLite source-of-truth records.
   - Both survive full SQLite engine disposal & FastAPI app restart.
6. **Query Understanding, Hybrid Retrieval & Deterministic Verification (`kb_chat.py`, `temp_sessions.py`, `llm.py`):**
   - `should_use_kb_retrieval` routes both policy/compliance queries and unseen-domain factual/comparison queries to KB retrieval when completed documents exist.
   - `_select_diverse_evidence` selects round-robin across documents before filling remaining slots by score, preventing single-document crowding.
   - Superseded historical documents (`superseded_doc_ids`) are tagged `SUPERSEDED` and excluded from triggering false `CONTRADICTED` decisions in `temp_sessions.py`.
   - `gemini-3.5-flash-lite` synthesizes explanations strictly from verified facts; missing evidence returns explicit abstention (`NO_EVIDENCE` / `DATE_UNRESOLVED` / `AUTHORITY_UNKNOWN`).

---

## 2. Confirmed vs Suspected Findings

| Finding | Classification | Status |
|---|---|---|
| Extension-only rejection & missing PDF table/OCR diagnostics | **Confirmed defect** | **FIXED** (`document_extraction.py`, `DocumentsPage.tsx`) |
| Blanket `UNKNOWN`-category rejection in `kb_chat.py` | **Confirmed defect** | **FIXED** (`_is_explicit_unknown_authority` + `category_fallback`) |
| Unseen-domain queries bypassing KB in `/api/v1/llm/chat` | **Confirmed defect** | **FIXED** (`should_use_kb_retrieval`) |
| Superseded historical relationships triggering `CONTRADICTED` in `temp_sessions.py` | **Confirmed defect** | **FIXED** (`temp_sessions.py` excludes `superseded_doc_ids` from `relevant_conflicts`) |
| Single-document crowding in top-k citations | **Confirmed defect** | **FIXED** (`_select_diverse_evidence`, `limit=10`) |
| Top-6 retrieval missing `"Privilege Leave"` when competing DOCX ranked higher | **Confirmed limitation** | **PARTIAL** (honest abstention preserved; mitigated by `_select_diverse_evidence` + `limit=10`) |
| Host lacks `tesseract` OCR binary for image-only scanned PDFs | **Environment limitation** | **NOT VERIFIED** for live OCR recovery (`OCR_UNAVAILABLE` reported honestly) |
