# TruthGuard — Document Ingestion Audit

**Audit Date:** 2026-12-18  
**Isolation:** Executed against isolated temporary SQLite databases, upload directories, ChromaDB collections, and NetworkX graph files. Production `backend/data/truthguard.db` remained untouched at `29` documents. `backend/app/database/models/review.py` was not modified.

---

## 1. Files & Execution Paths Inspected

- **Frontend Upload & Status UI:** `frontend/src/pages/DocumentsPage.tsx` (`validateAndQueueFiles`, `uploadMutation`, `onSuccess`)
- **Backend Upload API:** `backend/app/api/documents.py` (`upload_documents`)
- **Ingestion Orchestration & Metadata:** `backend/app/services/document_management.py` (`ingest_uploaded_content`, `_extract_document_header_metadata`, `_TITLE_SKIP_PREFIXES`, `_HEADER_PUB_DATE_RE`, `_HEADER_EFF_DATE_RE`)
- **Format Detection, Extraction, OCR, Tables & Chunking:** `backend/app/services/document_extraction.py` (`detect_file_format`, `validate_file_signature`, `_extract_pdf`, `_extract_pdf_page_tables`, `_try_ocr_pdf_page`, `_extract_docx`, `_extract_txt`, `extract_document`, `build_chunks`)
- **Document Classification:** `backend/app/services/document_classification.py` (`classify_document`, `RULES`)
- **Persistent Vector Store:** `backend/app/services/vector_store.py` (`index_document_chunks`, `semantic_search_chunks`)

---

## 2. Format, Negative & Real-Data Ingestion Results

| Test Input | Format / Scenario | Status | Measured Proof |
|---|---|---|---|
| `HR Policy Handbook v4.0 DRAFT (Nov 2026 - Unratified).pdf` | Real mentor PDF (with table) | **PARTIAL** | Extracted `5` chunks, `33` claims, `56` evidence spans, `5` Chroma vectors, `tables_extracted: 1`, `type: SUPPORTING_EVIDENCE` (`is_draft: true`, `effective_date: null`). Note: workflow final status was `FAILED` due to Gemini 429 burst during concurrent `AI_REASONING`, though all extraction/chunk/claim/evidence/Chroma stages succeeded. |
| `Vanguard_HR_Handbook_v2.1_2024.pdf` | Policy PDF | **PASS** | `COMPLETED`, `1` chunk, `7` claims, `10` evidence, `1` Chroma vector, `effective_date: 2024-01-01`. |
| `Vanguard_HR_Handbook_v3.0_2025.pdf` | Amendment PDF | **PASS** | `COMPLETED`, `1` chunk, `9` claims, `11` evidence, `1` Chroma vector, `AMENDMENT`, `SUPERSEDES` v2.1. |
| `Executive_Directive_ED-2026-07.pdf` | Executive Directive PDF | **PASS** | `COMPLETED`, `1` chunk, `6` claims, `10` evidence, `1` Chroma vector, `REGULATORY` (`rank: 70`), `effective_date: 2026-09-01`. |
| `technical_api_sla_no_ext` | Extensionless PDF (`application/octet-stream`) | **PASS** | `detect_file_format` identified `pdf` via `%PDF-` magic bytes; `COMPLETED`, `1` chunk, `3` claims, `5` evidence, `1` Chroma vector. |
| `financial_expense_schedule_tables.pdf` | Table-heavy PDF | **PASS** | `COMPLETED`, `tables_extracted: 1`, `1` chunk, `3` claims, `8` evidence, `1` Chroma vector. |
| `bbl_complex_amend1_doc-00020-am1.docx` | DOCX with tables & headings | **PASS** | `COMPLETED`, `1` chunk, `2` claims, `5` evidence, `1` Chroma vector. |
| `circular_security_cp1252.txt` | Plain-text TXT | **PASS** | `COMPLETED`, `1` chunk, `3` claims, `5` evidence, `1` Chroma vector. (Legacy `.txt` keeps strict UTF-8 contract; extensionless text allows CP1252/Latin-1.) |
| `ambiguous_draft_notes.txt` | Missing metadata & ambiguous date (`Q2 TBD`) | **PASS** | `COMPLETED`, `effective_date: null` (did not fabricate a date), `0` claims, `1` evidence. |
| `Vanguard_HR_Handbook_v3.0_2025.pdf` (2nd upload) | Duplicate SHA-256 upload | **PASS** | `is_duplicate: true`, `workflow_id: null` (no duplicate workflow triggered). |
| `scanned_image_only.pdf` | Image-only PDF (no text layer) | **PASS** (Honest rejection) | Returned `status: FAILED`, `error_message: "No extractable text was found (scanned/image-only PDF detected on page(s) [1], and local OCR engine is unavailable)."` |
| `disguised_image.txt` | Binary PNG disguised as `.txt` | **PASS** (Honest rejection) | Returned `status: FAILED`, `error_message: "Unsupported file format: detected PNG image. Upload a PDF, DOCX, or TXT file."` |
| `corrupt_doc.pdf` | Corrupted PDF bytes | **PASS** (Honest rejection) | Returned `status: FAILED`, `error_message: "The uploaded PDF could not be opened or parsed."` |
| Scanned PDF OCR text recovery | Live OCR extraction | **NOT VERIFIED** | `tesseract` binary and `pytesseract` are not installed on this host (`tesseract: None`, `pytesseract: False`). |

---

## 3. Persistence & Restart Survival Proof

- **Before Restart:** ChromaDB `truthguard_chunks` count = `13`; NetworkX `knowledge_graph.json` = `237` nodes, `494` edges.
- **After Restart (`engine.dispose()` + fresh `create_app`):** ChromaDB count remained `13`, `semantic_search_chunks("API monthly uptime SLA")` returned `3` hits, and `load_or_build_graph` reloaded `237` nodes / `494` edges.
