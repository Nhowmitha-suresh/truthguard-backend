# Vanguard 4-PDF Real Pipeline Run (`POST /api/v1/reasoning/run`)

**Run Date:** 2026-12-18 (`as_of_date = 2026-12-18`, Deterministic Mode)  
**Working Store:** `backend/data_demo/` (`demo.db`, `uploads/`, `chroma/`, `graph/knowledge_graph.json`)  
**Production DB (`backend/data/truthguard.db`) SHA-256:**
- **Before:** `3ae5ac330528857f5f3f9f90acbfbb8d46875eee4320c3316ac3e162f16c27f9`
- **After:** `3ae5ac330528857f5f3f9f90acbfbb8d46875eee4320c3316ac3e162f16c27f9` (unchanged)

---

## Step 1 — Ingestion & Classification Results (`POST /api/v1/documents/upload?auto_process=true`)

| Document | Detected Type | Authority Rank | Effective Date | Draft | Status | Chunks | Claims | Evidence |
|---|---|---:|---|---|---|---|---:|---:|
| `HR-POL-2024-001_Handbook_v2.1.pdf` | `ORIGINAL_POLICY` | 50 | `2024-01-15` | `False/None` | `COMPLETED` | 11 | 23 | 79 |
| `HR-POL-2025-004_Handbook_v3.0.pdf` | `AMENDMENT` | 60 | `2025-02-01` | `False/None` | `COMPLETED` | 9 | 17 | 71 |
| `ED-2026-07_Executive_Directive.pdf` | `REGULATORY` | 70 | `2026-08-10` | `False/None` | `COMPLETED` | 6 | 13 | 36 |
| `HR-POL-2026-DRAFT_Handbook_v4.0.pdf` | `SUPPORTING_EVIDENCE` | 10 | `None` | `True` | `COMPLETED` | 5 | 3 | 30 |

**Step 1 Findings:**
- `HR-POL-2026-DRAFT` is accurately detected as `DRAFT` (`rank=10`, `effective_date=None`, `is_draft=True`).
- `ED-2026-07` is ranked `REGULATORY` (`rank=70`, above `AMENDMENT=60` and `ORIGINAL_POLICY=50`), and after fixing `IMMEDIATE EFFECT` + `DATE:` header extraction in `document_management.py`, its effective date is `2026-08-10`.

---

## Step 2 & Step 4 — Five Questions + Reworded Checks (`POST /api/v1/reasoning/run`)

| Question | Expected | Actual Answer (`reasoning_summary` + Verdict) | PASS / FAIL | Citations (`ev_links`) | Seconds | Reworded-Version Result |
|---|---|---|---|---:|---:|---|
| **Q1** (55 km, Band 3 SSE RTO) | 4 days Mon–Thu (`ED-1.1`); v3.0 3.1 superseded; draft D-1.1 ignored | `HUMAN_REVIEW_REQUIRED` (`CRITICAL_CONFLICT_UNRESOLVED`, `AMENDMENT_SCOPE_AMBIGUOUS`, `DATE_UNRESOLVED`). Top evidence pulled `HR-POL-2024-001` Section 4 instead of `ED-1.1`. | **FAIL** | 25 | 12.253 | **FAIL** (`ABSTAINED / NO_EVIDENCE`, 7.659s) |
| **Q2** (Principal AI Researcher Core RAG RTO exception) | 4 days by default; `ED-1.2` exception `UNRESOLVED` (not exempt, needs CTO approval) | `ABSTAINED` (`AMENDMENT_SCOPE_AMBIGUOUS`, `DATE_UNRESOLVED`). Never claimed exempt; Top evidence cited `ED-2026-07` `[ED-1.2] Carve-Out Exception`. *(Pass on non-exemption abstention; reason codes include global `AMENDMENT_SCOPE_AMBIGUOUS`)* | **PASS** | 25 | 6.072 | **PASS** (`ABSTAINED`, 6.210s, identical `[ED-1.2]` top evidence) |
| **Q3** (7-hr international flight Business Class) | No — Economy mandatory under 10 hours (`ED-4.1`) | `HUMAN_REVIEW_REQUIRED` (`CRITICAL_CONFLICT_UNRESOLVED`). Cited `ED-2026-07` `"Business class requires both VP and CFO dual sign-off"` instead of resolving `ED-4.1` cleanly. | **FAIL** | 25 | 6.292 | **FAIL** (`HUMAN_REVIEW_REQUIRED`, 4.367s) |
| **Q4** (Senior AI/ML Engineer referral bonus on 2026-12-18) | `$3,500 USD / 1,00,000 INR` lump sum after 120 calendar days (`ED-2.2`) | `HUMAN_REVIEW_REQUIRED` (`CRITICAL_CONFLICT_UNRESOLVED`). Top evidence cited `ED-2026-07` clause `3` (`AI/ML...`), not resolving over `v2.1`/`v3.0`. | **FAIL** | 25 | 11.013 | **FAIL** (`HUMAN_REVIEW_REQUIRED`, 13.608s; cited `HR-POL-2024-001` Section 2) |
| **Q5** (Kolkata 18 unused PTO/Privilege Leave carryover) | All 18 (`v3.0 Appendix A.1`, India cap 30; global 5-day cap N/A) | `HUMAN_REVIEW_REQUIRED` (`AMENDMENT_SCOPE_AMBIGUOUS`, `DATE_UNRESOLVED`). Cited `HR-POL-2024-001` Section 5 instead of `v3.0 Appendix A.1`. | **FAIL** | 25 | 6.459 | **FAIL** (`HUMAN_REVIEW_REQUIRED`, 6.142s) |

---

## Step 3 & Step 5 — Root Causes & Evidence Ledger Capability

1. **Why Q1, Q3, Q4, Q5 failed in deterministic `/api/v1/reasoning/run`:**
   - `HR-POL-2024-001` and `HR-POL-2025-004` generated `AmendmentRecord` rows flagged with `SCOPE_VAGUE` / `TARGET_UNRESOLVED`, which causes `abstention_gate.py` to emit `AMENDMENT_SCOPE_AMBIGUOUS` across all multi-document queries involving those documents.
   - `compare_claims_by_ids` compares clauses across `v2.1`, `v3.0`, and `ED-2026-07` as flat claims without suppressing clause-level contradictions overridden by `ED-2026-07` (`REGULATORY`, rank 70), producing `CRITICAL_CONFLICT_UNRESOLVED`.
   - `DeterministicLLMClient.reason_over_context` cannot perform multi-clause synthesis (e.g., 120-day anchor ambiguity or role/region exception matching) beyond surfacing the top evidence excerpt.
2. **Evidence Ledger (Step 5):**
   - `POST /api/v1/reasoning/run` returns per-document/evidence `evidence_links` (`document_id`, `version_id`, `evidence_id`, `stance`, `provenance_valid`, `relevance_score`), **not** a per-clause `SUPERSEDED / CONTRADICTED / UNSUPPORTED / UNRESOLVED / GOVERNS` plain-English ledger.

---

## Step 6 — Real Verification Output & Files Changed

- **Files Changed:**
  - `backend/app/services/document_management.py` (`DATE:` + `IMMEDIATE EFFECT` effective-date extraction)
  - `backend/app/services/reasoning_context.py` (exclude low-rank `is_draft` docs from active `run_verification_evaluation` scope when active docs exist)
  - `backend/app/llm/deterministic_client.py` (append top query-matched evidence excerpt to deterministic `reasoning_summary`)
  - `backend/tests/test_vanguard_answer_key.py` (isolated Vanguard 4-PDF ingestion + answer-key test)
  - `docs/audit/14_vanguard_results.md` (this report)
- **Ruff Output:**
  - `ruff check backend\app\services\document_management.py backend\app\llm\deterministic_client.py backend\tests\test_vanguard_answer_key.py` -> `All checks passed!`
- **Pytest Output (`backend/tests/test_vanguard_answer_key.py`):**
  - `1 passed in 65.98s (0:01:05)`
