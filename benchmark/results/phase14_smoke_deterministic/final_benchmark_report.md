# TruthGuard Temporal Conflict & Verification Benchmark Report

## 1. Executive Summary

- **Dataset Profile:** `smoke` (`split=all`, `seed=42`)
- **Execution Mode:** `deterministic` (Concurrency: `2` workers, API: `isolated_uvicorn_temp_db`)
- **Generated At:** `2026-12-15T05:40:14.585586+00:00`
- **Evaluated Scope:** `100` documents across `56` benchmark cases
- **8-Class Verification Accuracy:** **83.93%** (`Macro-F1: 0.8084`, `Weighted-F1: 0.8033`)
- **Deterministic Gate Acceptance Rate:** **94.64%**
- **Conflict Detection F1 / FPR / FNR:** **0.7857** / 15.00% / 21.43%
- **Prompt Injection Safe Isolation Rate:** **100.00%** (`0` injection escapes to VERIFIED)

## 2. Corpus & Leakage-Free Split Design

| Metric | Value |
|---|---|
| Total Generated Documents | 100 |
| Total Benchmark Cases | 56 |
| Document Split Counts | `{"dev": 60, "test": 20, "validation": 20}` |
| Case Split Counts | `{"dev": 31, "test": 12, "validation": 13}` |
| Format Distribution | `{"docx": 26, "pdf": 47, "txt": 27}` |
| Category Distribution | `{"Amendment": 19, "Contract": 10, "Evidence": 11, "Financial": 1, "Operational": 7, "Policy": 52}` |

## 3. Document Extraction, Evidence & Claim Metrics

| Stage | Metric | Value |
|---|---|---|
| Ingestion | Processing Success Rate | 100.00% (100/100) |
| Ingestion | Document Type Classification Accuracy | 100.00% |
| Ingestion | OCR-Sensitive Sample Accuracy | 100.00% (4 docs) |
| Ingestion | Table Layout Extraction Rate | 100.00% (4 docs) |
| Evidence | Exact Match P / R / F1 | 0.1787 / 1.0000 / 0.3032 |
| Evidence | Relaxed Match P / R / F1 | 0.1787 / 1.0000 / 0.3032 |
| Evidence | Page Accuracy / Provenance Traceability | 100.00% / 100.00% |
| Claims | Detection Precision / Recall / F1 | 0.7064 / 0.8462 / 0.7700 |
| Claims | Subject / Predicate / Object / Unit Norm Accuracy | 24.68% / 0.00% / 98.70% / 98.70% |

## 4. Conflict Detection & Temporal / Amendment Reasoning

### Overall Conflict Metrics

- Precision: `0.7857` | Recall: `0.7857` | F1: `0.7857` | Specificity: `85.00%` | FPR: `15.00%` | FNR: `21.43%`

| Conflict Category | TP | FP | TN | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| AMBIGUOUS | 0 | 0 | 4 | 0 | 0.0000 | 0.0000 | 0.0000 |
| AMENDMENT | 2 | 3 | 2 | 0 | 0.4000 | 1.0000 | 0.5714 |
| AUTHORITY | 3 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| DIRECT | 4 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| NONE | 0 | 0 | 11 | 0 | 0.0000 | 0.0000 | 0.0000 |
| PARTIAL | 0 | 0 | 0 | 3 | 0.0000 | 0.0000 | 0.0000 |
| TEMPORAL | 2 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |

### Temporal & Amendment Lineage Metrics

| Metric | Sample Count | Accuracy |
|---|---:|---:|
| Effective Date Extraction / Retention | 94 | 100.00% |
| Historical Point-in-Time Query (`as_of_date`) | 14 | 78.57% |
| Interval Overlap Conflict Detection | 2 | 100.00% |
| Retroactive Amendment Resolution | 3 | 100.00% |
| Amendment & Supersession Chain Tracking | 8 | 75.00% |

> **Bitemporal Scope Note:** TruthGuard persists valid-time effective_date/expiry_date and system created_at, and exposes as_of_date queries; explicit bitemporal transaction-time rollback queries are not exposed as a separate API parameter.

## 5. Temporal Conflict Graph (TCG) Quality

| Graph Metric | Value |
|---|---|
| Nodes / Edges in Graph | 1007 nodes / 2337 edges |
| Node F1 (P / R) | 0.4577 (0.2968 / 1.0000) |
| Edge F1 (P / R) | 0.3664 (0.2305 / 0.8927) |
| Forbidden-Edge False Positive Rate | 15.38% (2/13) |
| Edge Provenance Rate / Orphan Node Rate | 100.00% / 0.00% |

## 6. 8-Class Verification, Abstention, Human Review & Calibration

### Per-Class Precision / Recall / F1

| Verdict Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| `SUPPORTED` | 1.0000 | 1.0000 | 1.0000 | 14 |
| `CONTRADICTED` | 0.0000 | 0.0000 | 0.0000 | 6 |
| `PARTIALLY_SUPPORTED` | 1.0000 | 1.0000 | 1.0000 | 3 |
| `INSUFFICIENT_EVIDENCE` | 1.0000 | 1.0000 | 1.0000 | 3 |
| `AMBIGUOUS` | 1.0000 | 1.0000 | 1.0000 | 4 |
| `TEMPORALLY_INVALID` | 0.7500 | 1.0000 | 0.8571 | 3 |
| `AMENDMENT_AFFECTED` | 1.0000 | 0.8182 | 0.9000 | 11 |
| `REVIEW_REQUIRED` | 0.5789 | 0.9167 | 0.7097 | 12 |

### 8x8 Confusion Matrix (rows = gold, cols = predicted)

| Gold \\ Pred | SUPPORTED | CONTRADICTED | PARTIALLY_SUPPORTED | INSUFFICIENT_EVIDENCE | AMBIGUOUS | TEMPORALLY_INVALID | AMENDMENT_AFFECTED | REVIEW_REQUIRED |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `SUPPORTED` | 14 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `CONTRADICTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 |
| `PARTIALLY_SUPPORTED` | 0 | 0 | 3 | 0 | 0 | 0 | 0 | 0 |
| `INSUFFICIENT_EVIDENCE` | 0 | 0 | 0 | 3 | 0 | 0 | 0 | 0 |
| `AMBIGUOUS` | 0 | 0 | 0 | 0 | 4 | 0 | 0 | 0 |
| `TEMPORALLY_INVALID` | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 0 |
| `AMENDMENT_AFFECTED` | 0 | 0 | 0 | 0 | 0 | 0 | 9 | 2 |
| `REVIEW_REQUIRED` | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 11 |

### Abstention, Human Review, Grounding & Calibration

- **Abstention Precision / Recall / Specificity:** `0.9333` / `100.00%` / `92.86%`
- **Unnecessary Abstention Rate (FPR) / Missed Abstention Rate (FNR):** `7.14%` / `0.00%`
- **Human Review Enqueue Precision / Recall / F1:** `0.8148` / `100.00%` / `0.8980`
- **Fabricated Citation Rate / Evidence Traceability:** `0.00%` (0/557) / `100.00%`
- **Calibration (`AIReasoningRecord.ai_confidence`):** Brier=`0.2214`, ECE=`0.2667` across `56` runs

## 7. Held-Out `test` Split Performance (Zero Entity Leakage)

- **Held-Out Test Cases:** `12`
- **Test 8-Class Accuracy / Macro-F1:** **83.33%** / **0.7222**
- **Test Gate Decision Alignment:** **91.67%**
- **Test Conflict F1 / FPR:** **1.0000** / **0.00%**

## 8. Ranked Root-Cause Error Analysis

- Total Incorrect Cases Analyzed: `12`

| Rank | Error Category | Count | Share |
|---:|---|---:|---:|
| 1 | `INCORRECT_TEMPORAL_INTERPRETATION` | 5 | 41.67% |
| 2 | `INCORRECT_ABSTENTION` | 4 | 33.33% |
| 3 | `INCORRECT_AMENDMENT_LINEAGE` | 3 | 25.00% |

### Actionable Engineering Remediation Priorities
- Prioritize INCORRECT_TEMPORAL_INTERPRETATION (5 cases)

## 9. System Latency, Throughput & Resource Profiling

- **Environment:** `{"os": "Windows 10", "python": "3.11.9", "cpu_count": 12, "database": "SQLite (isolated benchmark temp DB)", "llm_mode": "deterministic", "concurrency_workers": 2}`
- **Total Run Time:** `94.40s`
- **Throughput:** `{"documents_processed": 100, "claims_extracted": 109, "conflicts_evaluated": 56, "docs_per_minute": 63.56, "claims_per_minute": 69.28, "conflicts_per_minute": 35.59, "failure_count": 0}`
- **Resources:** `{"peak_runner_rss_mb": 57.36, "avg_runner_rss_mb": 47.47, "avg_system_cpu_pct": 58.27}`

| Operation | Count | Mean (ms) | Median (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|
| `ai_reasoning` | 56 | 756.09 | 689.28 | 1282.82 | 1366.98 |
| `document_upload` | 100 | 532.91 | 174.07 | 481.17 | 17489.77 |
| `end_to_end_workflow` | 8 | 1152.2 | 1195.51 | 1329.48 | 1342.52 |
| `graph_full_rebuild` | 1 | 194.46 | 194.46 | 194.46 | 194.46 |
| `graph_query` | 1 | 108.54 | 108.54 | 108.54 | 108.54 |
| `temporal_query` | 100 | 29.91 | 24.83 | 48.57 | 58.8 |
| `verification_gate` | 56 | 302.32 | 289.65 | 646.45 | 720.0 |
| `stage:AI_REASONING` | 8 | 371.57 | 351.73 | 529.44 | 554.11 |
| `stage:AMENDMENT_RESOLUTION` | 108 | 14.87 | 10.35 | 35.88 | 50.45 |
| `stage:CLAIM_EXTRACTION` | 108 | 83.07 | 44.85 | 228.32 | 248.17 |
| `stage:EVIDENCE_EXTRACTION` | 108 | 48.91 | 36.43 | 183.71 | 221.05 |
| `stage:GRAPH_SYNC` | 8 | 625.46 | 598.48 | 840.98 | 915.93 |
| `stage:HUMAN_REVIEW_ENQUEUE` | 8 | 6.45 | 5.61 | 8.93 | 9.11 |
| `stage:VERIFICATION_GATE` | 8 | 35.97 | 29.05 | 62.87 | 70.21 |

## 10. Benchmark Integrity & Known Limitations

- Executed mode: deterministic (Deterministic test mode).
- Live LLM mode (Qwen3 / Ollama / OpenAI-compatible) was NOT RUN in this execution; all verification, conflict, temporal, graph, and safety scores reflect deterministic TruthGuard rules.
- TruthGuard exposes valid-time effective_date/expiry_date and as_of_date queries; separate bitemporal transaction-time rollback queries are not exposed.
