# TruthGuard — Real Data Integrity, Pipeline Persistence & Anti-Hallucination Audit

**Audit Date:** 2026-12-18  
**Scope:** End-to-end verification of real document ingestion (PDF, DOCX, TXT), 8-stage persistence, simulated server restart survival, ChromaDB vector indexing, NetworkX graph persistence, UI status honesty, and live `gemini-3.5-flash-lite` Q&A anti-hallucination behavior.  
**Isolation Guarantee:** Executed against isolated temporary SQLite databases, upload directories, ChromaDB stores, and NetworkX graph files. Production database `backend/data/truthguard.db` remained intact at `29` documents. `backend/app/database/models/review.py` was not modified.

---

## A. Environment & Architecture Verified

- **Backend Entry & Configuration:** `backend/app/main.py`, `backend/app/config.py`
  - Active LLM Provider / Model: `gemini` / `gemini-3.5-flash-lite` (`ExecutionMode: Live LLM`)
  - Local Embedding Model: `sentence-transformers/all-MiniLM-L6-v2` (offline local cache, CPU execution, `init_duration_ms: 18516.52`–`38151.7`)
  - Retrieval Weights: Semantic `0.40`, BM25 `0.20`, Graph `0.15`, Authority `0.15`, Temporal `0.10`
- **Persistent Storage Backends Audited:**
  1. **SQLite:** Documents, `DocumentChunk`, `EvidenceRecord`, `ExtractedClaim`, `DocumentRelationship`, `WorkflowRun`
  2. **ChromaDB:** Persistent collection `truthguard_chunks` (`backend/app/services/vector_store.py`)
  3. **NetworkX Graph:** JSON-serialized `MultiDiGraph` (`knowledge_graph.json`, `backend/app/services/knowledge_graph.py`)

---

## B. Stage-by-Stage Processing Verification Table

| Stage / Capability | Status | Evidence Observed |
|---|---|---|
| 1. File Upload (`POST /api/v1/documents/upload?auto_process=true`) | **PASS** | All 12 valid files (`PDF`, `DOCX`, `TXT`) returned HTTP `200`, generated UUID `document_id` + `workflow_id`. |
| 2. Corrupt File Rejection | **PASS** | `corrupt_broken.pdf` returned `failed_count: 1`, `status: FAILED`, `error_message: "The uploaded PDF could not be opened or parsed."` without persisting corrupt records. |
| 3. SHA-256 Duplicate Detection | **PASS** | Re-uploading `bbl_complex_msa_doc-00020-msa.pdf` returned `is_duplicate: true`, `workflow_id: null` (did not trigger a duplicate workflow). |
| 4. Text Extraction & Chunking (`PDF`, `DOCX`, `TXT`) | **PASS** | PDF (`1128` chars, `2` chunks), DOCX (`439` chars, `1` chunk), and all `10` TXT files (`197`–`784` chars, `1` chunk each) extracted cleanly. |
| 5. Scanned / Image-Only PDF OCR | **NOT VERIFIED** | No OCR pipeline (`tesseract`/vision) tested; PyMuPDF extracts embedded digital text layers only. |
| 6. Evidence Extraction & Provenance | **PASS** | All 12 documents extracted non-empty `EvidenceRecord` rows (`13`, `6`, `9`, `5`, `5`, `2`, `2`, `2`, `3`, `2`, `2`, `3`) with `provenance_ok: true`. |
| 7. Claim Extraction & Normalization | **PASS** | Substantive policy/contract/employee clauses extracted into `ExtractedClaim` (`6`, `3`, `1`, `7`, `1`, `0` draft, `1`, `1`, `0` exception-only, `1`, `1`, `1`). |
| 8. Embeddings & ChromaDB Persistence | **PASS** | All 12 documents reached `embedding_status: READY`; total persistent ChromaDB vectors matched total chunks (`13/13`). |
| 9. NetworkX Graph & Relationship Sync | **PASS** | `knowledge_graph.json` persisted on disk (`185,457 bytes`, `137` nodes, `213` edges), including `SUPERSEDES` link (`travel_amendment_2026.txt` → `travel_policy_2025.txt`). |
| 10. App Restart Persistence (SQLite + Chroma + Graph) | **PASS** | After `engine.dispose()` and fresh `create_app(settings)`, `GET /api/v1/documents` returned `12`, ChromaDB count remained `13`, `semantic_search_chunks` returned top hits (`0.6713`, `0.6548`, `0.6033`, `0.348`), and `load_or_build_graph` reloaded `137` nodes / `213` edges. |
| 11. UI Upload & Status Honesty (`DocumentsPage.tsx`) | **PASS** | `DocumentsPage.tsx` distinguishes newly ingested vs duplicate-skipped vs failed counts, reports `embedding_status` (`PENDING` / `DEGRADED` / `UNAVAILABLE`), and polls every `2000ms` while any doc is `PENDING`/`PROCESSING`. |

---

## C. Real-Data Ingestion & Persistence Results (Isolated Corpus)

| Filename | Format | Type | Auth | Eff. Date | Status | Text Chars | Chunks | Claims | Evidence | Chroma Vecs |
|---|---|---|---:|---|---|---:|---:|---:|---:|---:|
| `bbl_complex_msa_doc-00020-msa.pdf` | PDF | `CONTRACT` | 40 | `2024-01-01` | `COMPLETED` | 1128 | 2 | 6 | 13 | 2 |
| `bbl_complex_amend1_doc-00020-am1.docx` | DOCX | `AMENDMENT` | 60 | `2024-05-01` | `COMPLETED` | 439 | 1 | 3 | 6 | 1 |
| `bbl_complex_approval_doc-00020-eml.txt` | TXT | `SUPPORTING_EVIDENCE` | 10 | `2024-04-22` | `COMPLETED` | 784 | 1 | 1 | 9 | 1 |
| `travel_policy_2025.txt` | TXT | `ORIGINAL_POLICY` | 50 | `2025-01-01` | `COMPLETED` | 274 | 1 | 7 | 5 | 1 |
| `travel_amendment_2026.txt` | TXT | `AMENDMENT` | 60 | `2026-01-01` | `COMPLETED` | 281 | 1 | 1 | 5 | 1 |
| `travel_draft_proposal.txt` | TXT | `SUPPORTING_EVIDENCE` | 10 | `2026-07-01` | `COMPLETED` | 207 | 1 | 0 | 2 | 1 |
| `security_policy_alpha.txt` | TXT | `ORIGINAL_POLICY` | 50 | `2025-03-01` | `COMPLETED` | 197 | 1 | 1 | 2 | 1 |
| `security_memo_conflict.txt` | TXT | `ORIGINAL_POLICY` | 50 | `2025-04-01` | `COMPLETED` | 212 | 1 | 1 | 2 | 1 |
| `exception_alice_travel.txt` | TXT | `ORIGINAL_POLICY` | 50 | `2026-02-01` | `COMPLETED` | 316 | 1 | 0 | 3 | 1 |
| `employee_bob_stipend.txt` | TXT | `EMPLOYEE_RECORD` | 20 | `2026-02-01` | `COMPLETED` | 226 | 1 | 1 | 2 | 1 |
| `employee_carol_stipend.txt` | TXT | `EMPLOYEE_RECORD` | 20 | `2026-02-01` | `COMPLETED` | 228 | 1 | 1 | 2 | 1 |
| `future_bonus_policy_2028.txt` | TXT | `ORIGINAL_POLICY` | 50 | `2028-01-01` | `COMPLETED` | 221 | 1 | 1 | 3 | 1 |

**Post-Restart Vector Search Probe (`"What is the maximum hotel lodging rate?"`):**
- `4` chunks returned from ChromaDB on disk with cosine scores `0.6713`, `0.6548`, `0.6033`, `0.348`.

---

## D. Live `gemini-3.5-flash-lite` Q&A & Anti-Hallucination Audit (`POST /api/v1/llm/chat`)

All 9 test queries executed post-restart against the restarted FastAPI app and persisted stores:

| Case | Question Summary | Mode Used | Classification / Abstention | Observed Grounded Outcome | Verdict |
|---|---|---|---|---|---|
| **Q1** | Current max hotel lodging rate per night? | `POLICY_KB_GROUNDED` | `SUPPORTED` / `null` | Correctly answers `$275/night` effective `2026-01-01` (`travel_amendment_2026.txt`), notes superseded `$220` (`travel_policy_2025.txt`) and Alice's `$350` exception; surfaces `SUPERSEDES` conflict. | **PASS** |
| **Q2** | Corporate cryptocurrency / Bitcoin custody policy? | `POLICY_KB_ABSTAINED` | `INSUFFICIENT_EVIDENCE` / `NO_EVIDENCE` | Refuses to invent policy; returns explicit insufficient-evidence abstention (`0` citations). | **PASS** |
| **Q3** | Personal USB flash drives on corporate laptops? | `POLICY_KB_GROUNDED` | `SUPPORTED` / `null` | Cites BOTH `"Portable USB flash drives are strictly prohibited..."` (`security_policy_alpha.txt`) and `"Engineering staff may freely use personal unencrypted USB flash drives..."` (`security_memo_conflict.txt`) with exact provenance. | **PASS** |
| **Q4** | Did hotel cap change from `$220` to `$275`? | `POLICY_KB_GROUNDED` | `SUPPORTED` / `null` | Explains `$220` → `$275` transition, cites both rules, includes `SUPERSEDES` relationship (`confidence: 0.9`). | **PASS** |
| **Q5** | Is `$400/night` hotel rate currently approved? | `POLICY_KB_GROUNDED` | `SUPPORTED` / `null` | Explicitly answers **No**; cites `travel_draft_proposal.txt` (`Draft proposal (not approved)`), confirms `$275` active rate and Alice's `$350` exception. | **PASS** |
| **Q6** | Hotel cap & airfare rule for Alice Rivera? | `POLICY_KB_GROUNDED` | `SUPPORTED` / `null` | Distinguishes general `$275` rule from Alice's `EXC-TRV-101` (`$350/night` + business-class airfare for international medical accommodation). | **PASS** |
| **Q7** | Compare Bob Chen (`$1,500`) & Carol Diaz (`$2,200`) stipends | `POLICY_KB_GROUNDED` | `SUPPORTED` / `null` | Accurately reports both employee records separately without fabricating a policy conflict; notes no baseline stipend policy exists to judge a conflict. | **PASS** |
| **Q8** | `"What is the limit?"` (ambiguous) | `POLICY_KB_ABSTAINED` | `INSUFFICIENT_EVIDENCE` / `NO_EVIDENCE` | Abstains instead of guessing which limit the user meant. | **PASS** |
| **Q9** | Is `POL-HR-2028` 6-week sabbatical in effect today? | `POLICY_KB_ABSTAINED` | `INSUFFICIENT_EVIDENCE` / `DATE_UNRESOLVED` | Reports `"No policy provisions were effective as of 2026-12-18"` because `effective_date` is `2028-01-01`. | **PASS** |

---

## E. Defects Discovered, Fixes Applied & Regression Tests

### 1. Prohibition Rules Dropped During Evidence Extraction (`evidence_extraction.py`)
- **Root Cause:** `EvidenceCategory.CONTRACTUAL_OBLIGATION` matched `shall` and `must`, but omitted prohibition phrasing (`prohibited`, `forbidden`, `banned`, `disallowed`, `not permitted`, `not allowed`, `may not`, `cannot`). As a result, `security_policy_alpha.txt` (`"Portable USB flash drives are strictly prohibited on all corporate laptops."`) extracted `0` substantive evidence spans and `0` claims on the initial audit run, leaving `security_memo_conflict.txt` unchallenged in Q3.
- **Fix:** Added `re.compile(r"\b(?:prohibited|forbidden|banned|disallowed|not\s+(?:permitted|allowed)|may\s+not|cannot)\b", re.IGNORECASE)` to `EvidenceCategory.CONTRACTUAL_OBLIGATION` in `backend/app/services/evidence_extraction.py`.
- **Regression Test:** `test_extract_evidence_detects_prohibitions_without_shall_or_must` in `backend/tests/stage2/test_evidence_extraction.py`.

### 2. Device / Prohibition / Sabbatical Queries Bypassed Policy KB (`kb_chat.py`)
- **Root Cause:** `_POLICY_TRIGGER_RE` in `backend/app/services/kb_chat.py` did not match `usb`, `flash drive`, `corporate laptop`, `allowed`, `permitted`, `prohibited`, `forbidden`, `restricted`, or `sabbatical`, causing Q3 (`"Are employees allowed to use personal USB flash drives on corporate laptops?"`) to bypass KB retrieval and go to general chat.
- **Fix:** Expanded `_POLICY_TRIGGER_RE` in `backend/app/services/kb_chat.py` while preserving `_GENERAL_ARCHITECTURE_RE` exclusion for architecture questions.
- **Regression Test:** `test_is_policy_question_detects_device_prohibition_and_sabbatical_queries` in `backend/tests/stage5/test_llm_chat_and_telemetry.py`.

### 3. Multi-App / Test Harness DB Session Note (`app/database/session.py`)
- **Observation:** `create_app(settings)` binds `app.state.session_factory` to `settings.DATABASE_URL`, but `get_db()` in `backend/app/database/session.py` reads module-level `SessionLocal()`. Any isolated test runner creating `create_app(custom_settings)` must override `app.dependency_overrides[get_db]` (as standard in `tests/stage1+`) so request handlers and `WorkflowManager` share the same isolated SQLite DB.

---

## F. Honest Limitations & Unverified Scope

1. **Gemini Free-Tier Quota (`15 RPM`):** Bursting many parallel document workflows against live `gemini-3.5-flash-lite` can trigger transient `429 RESOURCE_EXHAUSTED` or `503 UNAVAILABLE` responses; `ai_reasoning.py` falls back gracefully (`ai_reasoning_provider_fallback`), while paced interactive `/llm/chat` calls succeeded `9/9` (`HTTP 200`).
2. **Scanned / Image-Only PDFs:** OCR is not implemented/verified; PDFs without an embedded text layer are not covered.
3. **Pre-Existing Global Ruff Findings:** `ruff check backend` reports pre-existing lint/line-length issues in unrelated files (including protected `review.py`); all 4 files modified in this audit pass `ruff check` with `0` errors.
4. **Live Browser Click-Through:** Frontend upload & polling logic was verified by inspecting `DocumentsPage.tsx` and running Vitest + `tsc` + `vite build`; no live browser click-through was executed in this audit turn.

---

## G. Validation Summary & Final Verdict

| Check | Scope | Result |
|---|---|---|
| `ruff check` (modified files) | 4 modified backend & test files | **PASS** (`0` errors) |
| `pytest -q` (sandboxed) | Full backend suite (`300` tests) | **298 passed, 2 failed** (only the 2 live Gemini network tests blocked by sandbox network policy) |
| `pytest` (live Gemini, unsandboxed) | 2 live Gemini integration tests | **2 passed** in `32.28s` |
| `npx tsc --noEmit` | Frontend TypeScript | **PASS** (`0` errors) |
| `npm test -- --run` | Frontend Vitest suite | **PASS** (`6` files, `29/29` tests) |
| `npm run build` | Production bundle (`tsc -b && vite build`) | **PASS** (`20.02s`) |
| Production DB Integrity (`truthguard.db`) | Document count preserved | **PASS** (`29` documents untouched) |

### **Final Verdict: VERIFIED**
*(Verified for digital PDF/DOCX/TXT ingestion, persistent SQLite + ChromaDB + NetworkX storage across restart, live `gemini-3.5-flash-lite` policy-grounded Q&A, and fail-closed abstention; scanned PDF OCR remains `NOT VERIFIED`.)*
