# TruthGuard — Generalization & Holdout Evaluation Report

**Evaluation Date:** 2026-12-18  
**LLM Under Test:** `gemini-3.5-flash-lite` (Live LLM mode)  
**Embedder:** `sentence-transformers/all-MiniLM-L6-v2` (offline local cache)  
**Anti-Memorization Guarantee:** Zero filenames, document IDs, or policy values from the holdout documents were hardcoded in production application code. All documents entered through the standard `/api/v1/documents/upload` + workflow + RAG pipeline.

---

## 1. Cross-Domain & Holdout Scenario Results (Live `POST /api/v1/llm/chat`)

| Scenario | Prompt Summary | Mode / Classification | Grounded Outcome | Status |
|---|---|---|---|---|
| **Scenario A — Version Changes** | Does v3.0 supersede v2.1; how did PTO & referral bonus change? | `POLICY_KB_GROUNDED` / `SUPPORTED` | Correctly states v3.0 supersedes v2.1 (`SUPERSEDES` edge `0.92` surfaced) and referral bonus changed `$1,500 → $2,500`. | **PASS** |
| **Scenario B — CEO Override** | On-site days under `ED-2026-07`? | `POLICY_KB_GROUNDED` / `SUPPORTED` | Correctly cites `4 days per week` override (`REGULATORY`, `rank: 70`) and notes narrow `2 days` exception. | **PASS** |
| **Scenario C / F — Draft vs Binding** | Does `v4.0 DRAFT` 3-day schedule replace 4-day CEO directive? | `POLICY_KB_GROUNDED` / `SUPPORTED` | Explicitly answers **No**; explains drafts do not override binding `ED-2026-07`. | **PASS** |
| **Scenario D — Specific Exception** | Who qualifies for 2-day RTO exception & required approval? | `POLICY_KB_GROUNDED` / `SUPPORTED` | Accurately restricts exception to Principal Engineers, Staff AI Researchers, and Band 6+ executives in Core RAG & Truth Guard division, `only with written CTO approval`. | **PASS** |
| **Scenario E — Retained Provisions** | Under `ED-2026-07`, are India 20 Privilege Leave days & v3.0 parental leave still active? | `POLICY_KB_GROUNDED` / `SUPPORTED` | Top-6 citation retrieval surfaced `bbl_complex_amend1` + `ED-2026-07` header rather than the `Retained Provisions` clause; Gemini honestly refused to guess (`"insufficient information"`). Zero hallucination, but retrieval missed the target clause. | **PARTIAL** |
| **Scenario G — Cross-Domain SLA (No Extension)** | Monthly uptime & incident paging SLA for production inference services? | `POLICY_KB_GROUNDED` / `SUPPORTED` | Retrieved from extensionless `technical_api_sla_no_ext` (`99.95% monthly uptime`, `within 5 minutes`) with exact provenance quotes. | **PASS** |
| **Scenario H — Unknown Information** | Corporate tuition reimbursement cap for executive MBA? | `POLICY_KB_ABSTAINED` / `INSUFFICIENT_EVIDENCE` (`NO_EVIDENCE`) | Explicit abstention; `0` citations, zero invention. | **PASS** |

---

## 2. Failure Mode Separation & Honest Metrics

- **Extraction Failures:** `0` across all `9` valid multi-domain files (`100%` text & chunk extraction; `100%` honest rejection on `3` negative inputs: scanned PDF without OCR, binary PNG disguised as `.txt`, corrupt PDF).
- **Retrieval Failures:** `1 / 7` Q&A scenarios (`Scenario E` top-k selection missed `"20 Privilege Leave days"` / `"Retained Provisions"` when a competing leave-amendment DOCX ranked in top-6).
- **Hallucinations / Unsupported Answers:** `0 / 7` (even in `Scenario E`, the model explicitly reported missing direct evidence rather than fabricating a policy rule; `Scenario H` cleanly returned `NO_EVIDENCE`).
- **Remaining Limitations:**
  1. `tesseract` / `pytesseract` is absent on this Windows host (`OCR_UNAVAILABLE`), so scanned image-only PDFs fail closed cleanly rather than extracting OCR text.
  2. Multi-document concurrent workflow runs can encounter Gemini free-tier `15 RPM` `429 RESOURCE_EXHAUSTED` during `AI_REASONING` (`HR Policy Handbook v4.0 DRAFT` hit this during parallel ingestion), though upstream deterministic extraction, chunking, claims, evidence, and ChromaDB indexing completed before reasoning.
  3. Global `ruff check backend` still reports pre-existing lint issues in untouched files (including protected `review.py`); all files modified in this task pass `ruff check` with `0` errors.

---

## 3. Unseen-Domain & Multi-Document Batch Evaluation (`U1–U4`, Post-Fix)

Evaluated on an isolated 4-document batch (`photonics_calibration_report.pdf` [`type: UNKNOWN`, `category_fallback: True`, `9` claims], `q3_financial_earnings_north.pdf` [`6` claims], `q3_financial_earnings_south.pdf` [`4` claims], and `cold_chain_logistics_memo.txt` [`type: UNKNOWN`, `category_fallback: True`, `8` claims]), restarted cleanly (`4` ChromaDB vectors before & after restart):

| Case | Scenario Tested | Mode / Classification | Result | Status |
|---|---|---|---|---|
| **U1** | Unseen category single doc (`photonics_calibration_report.pdf`, `UNKNOWN` fallback) | `POLICY_KB_GROUNDED` / `SUPPORTED` | Answered `14.2 picoseconds` & `pulse rates above 80 MHz` for attenuator `F2` with exact provenance quotes. | **PASS** |
| **U2** | Multi-doc comparison (`North` vs `South` Q3 margins & revenues) | `POLICY_KB_GROUNDED` / `SUPPORTED` | Diverse retrieval cited BOTH documents (`18.4%` on `USD 42.5M` vs `23.1%` on `USD 31.0M`). | **PASS** |
| **U3** | Missing metadata + certified exception (`cold_chain_logistics_memo.txt`) | `POLICY_KB_GROUNDED` / `SUPPORTED` | Answered `2 Celsius to 8 Celsius` transit range and `-70 Celsius` QA-certified dry-ice exception with exact quotes. | **PASS** |
| **U4** | Unanswerable query (`"Europe Division Q3 operating margin?"`) | `POLICY_KB_GROUNDED` / explicit refusal | Explicitly stated evidence covers only `North Division` and `South Division` with no data for Europe Division (zero hallucination). | **PASS** |
