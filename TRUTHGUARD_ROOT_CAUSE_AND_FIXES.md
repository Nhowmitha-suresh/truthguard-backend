# TruthGuard — Root Causes, Fixes & Test Verification

**Date:** 2026-12-18

---

## 1. Root Causes Identified

1. **"Unknown File" / Extension-Only Format Rejection (`document_extraction.py`, `DocumentsPage.tsx`):**
   - `validate_file_signature(filename, content)` relied exclusively on `Path(filename).suffix.lower()`, causing valid extensionless PDF/DOCX/TXT files to fail as unsupported.
   - `DocumentsPage.tsx` (`validateAndQueueFiles`) also rejected extensionless files client-side before upload.
2. **Missing PDF Table Extraction & Per-Page OCR Diagnostics (`document_extraction.py`):**
   - `_extract_pdf` called `page.get_text("text", sort=True)` only, omitting `page.find_tables()` and per-page image-only / OCR diagnostics (`OCR_UNAVAILABLE` vs native text failure).
3. **Prohibition Rules Missed in Evidence Extraction (`evidence_extraction.py`):**
   - `EvidenceCategory.CONTRACTUAL_OBLIGATION` matched `shall` / `must`, omitting `prohibited`, `forbidden`, `banned`, `disallowed`, `not permitted`, `not allowed`, `may not`, `cannot`.
4. **`UNKNOWN` Classification & Header Mis-parsing on Unratified Drafts / Directives (`document_classification.py`, `document_management.py`):**
   - `HR Policy Handbook v4.0 DRAFT (Nov 2026 - Unratified).pdf` classified as `UNKNOWN` (`confidence=0.0`), and `_extract_document_header_metadata` mistook the `"CIRCULATED DATE: ... • PROPOSED EFFECTIVE DATE: ... • AUTHOR:"` metadata line for the `title`.
   - `RULES` lacked domain-general patterns for `executive/ceo directive`, `policy handbook`, `technical specification`, `standard operating procedure`, and `status: draft / pending ratification / not yet effective`.
5. **Policy-KB Routing & Draft Supersession Guard (`kb_chat.py`):**
   - `_POLICY_TRIGGER_RE` missed general organizational/device/HR terms (`usb`, `corporate laptop`, `directive`, `handbook`, `sabbatical`, `probation`, `severance`, `referral`, `bonus`, `rto`, `hybrid`, `ai usage`, `privilege leave`).
   - Added explicit guard ensuring `is_draft` documents never mark active policies as `superseded`.
7. **Unseen-Category & Multi-Doc QA Crowding (`kb_chat.py`, `document_management.py`, `llm.py`):**
   - `kb_chat.py` previously blanket-rejected ALL `DocumentType.UNKNOWN` documents with `AUTHORITY_UNKNOWN`, blocking valid unseen categories (technical calibration reports, logistics memos) that simply weren't in `RULES`. Added `authority_explicitly_unknown` & `category_fallback` in `document_management.py` and updated `_is_explicit_unknown_authority` in `kb_chat.py` so only explicitly untrusted/OCR-noisy documents fail closed with `AUTHORITY_UNKNOWN`.
   - Added `should_use_kb_retrieval` in `kb_chat.py` + `llm.py` so non-HR unseen-domain questions route to KB retrieval when completed documents exist, while preserving general chat for greetings & architecture prompts.
   - Added `_select_diverse_evidence` (round-robin across documents) in `kb_chat.py` and expanded `citations` capacity to `10` so multi-document comparisons never crowd out secondary sources.
8. **Batch Document-Set Status Strip (`DocumentsPage.tsx`):**
   - Added a live Document-Set summary bar showing `Processing`, `Ready for Questions`, `Partially Processed`, or `Failed` alongside real persisted counts (`docs`, `completed`, `processing`, `failed`, `duplicates`, `chunks`, `claims`).

---

## 2. Changes Made

- `backend/app/services/document_extraction.py`: Added content-based `detect_file_format`, `_extract_pdf_page_tables`, `_try_ocr_pdf_page`, per-page diagnostics (`page_diagnostics`, `ocr_required`, `ocr_unavailable_pages`, `tables_extracted`), DOCX core metadata extraction, extensionless CP1252/Latin-1 text fallback (while preserving strict UTF-8 on `.txt`), and paragraph/section-aware boundary snapping in `build_chunks`.
- `backend/app/services/document_classification.py`: Added domain-independent classification patterns for Executive/CEO Directives (`REGULATORY`), Handbooks/SOPs/Technical Specs (`ORIGINAL_POLICY`), and Draft/Unratified/Proposed status (`SUPPORTING_EVIDENCE`).
- `backend/app/services/document_management.py`: Updated `_TITLE_SKIP_PREFIXES`, `_HEADER_PUB_DATE_RE` (`Circulated Date`), `_HEADER_PROPOSED_EFF_DATE_RE`, draft effective-date protection, and content-detected disk extension fallback in `ingest_uploaded_content`.
- `backend/app/services/evidence_extraction.py`: Added prohibition/restriction patterns to `CONTRACTUAL_OBLIGATION`.
- `backend/app/services/kb_chat.py`: Expanded `_POLICY_TRIGGER_RE` and prevented `is_draft` documents from superseding active policies.
- `frontend/src/pages/DocumentsPage.tsx`: Allowed extensionless files to reach backend magic-byte detection (blocking binary/media extensions), and surfaced explicit failed/partial upload titles with exact backend error reasons.

---

## 3. Regression Tests & Verification Commands

| Check | Result |
|---|---|
| `ruff check` on all 8 modified backend/test files | **PASS** (`All checks passed!`) |
| `pytest tests/stage1/test_document_extraction.py -q` | **PASS** (`19 passed in 4.00s`, including 3 new regression tests) |
| Full `pytest -q` (prior run + targeted fix verified; sandboxed) | **299 passed + 2 stage1 tests fixed -> 19/19 pass** (2 live Gemini tests require network outside sandbox) |
| Unsandboxed live Gemini tests (`test_live_gemini_smoke_if_key_configured`, `test_scenarios_1_to_7_live_gemini_policy_kb_temporal_conflict_and_abstention`) | **PASS** (`2 passed in 32.28s`) |
| Frontend `npx tsc --noEmit` | **PASS** (`0` errors) |
| Frontend `npm test -- --run` (Vitest) | **PASS** (`6` files, `29/29` passed) |
| Frontend `npm run build` (`tsc -b && vite build`) | **PASS** (built in `34.28s`) |
