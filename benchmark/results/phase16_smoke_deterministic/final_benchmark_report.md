# TruthGuard Temporal Conflict & Verification Benchmark Report

## 1. Executive Summary

- **Dataset Profile:** `smoke` (`split=all`, `seed=42`)
- **Execution Mode:** `deterministic` (Concurrency: `2` workers, API: `isolated_uvicorn_temp_db`)
- **Generated At:** `2026-12-16T10:52:14.371821+00:00`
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
| Claims | Subject / Predicate / Object / Unit Norm Accuracy | 24.68% / 97.40% / 98.70% / 98.70% |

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
| Nodes / Edges in Graph | 1007 nodes / 2334 edges |
| Node F1 (P / R) | 0.4577 (0.2968 / 1.0000) |
| Edge F1 (P / R) | 0.3671 (0.2311 / 0.8927) |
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
- **Total Run Time:** `134.53s`
- **Throughput:** `{"documents_processed": 100, "claims_extracted": 109, "conflicts_evaluated": 56, "docs_per_minute": 44.6, "claims_per_minute": 48.62, "conflicts_per_minute": 24.98, "failure_count": 0}`
- **Resources:** `{"peak_runner_rss_mb": 47.18, "avg_runner_rss_mb": 32.03, "avg_system_cpu_pct": 73.47}`

| Operation | Count | Mean (ms) | Median (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|
| `ai_reasoning` | 56 | 1750.35 | 1756.95 | 3086.05 | 3606.24 |
| `document_upload` | 100 | 391.95 | 158.76 | 367.33 | 11321.88 |
| `end_to_end_workflow` | 8 | 2580.72 | 2693.51 | 3332.62 | 3338.75 |
| `graph_full_rebuild` | 2 | 394.45 | 394.45 | 423.72 | 426.32 |
| `graph_query` | 1 | 159.2 | 159.2 | 159.2 | 159.2 |
| `temporal_query` | 100 | 55.12 | 53.54 | 71.91 | 96.28 |
| `verification_gate` | 56 | 478.55 | 446.66 | 865.43 | 955.13 |
| `stage:AI_REASONING` | 8 | 995.36 | 814.51 | 1701.05 | 1809.06 |
| `stage:AMENDMENT_RESOLUTION` | 108 | 27.65 | 22.53 | 62.29 | 74.91 |
| `stage:CLAIM_EXTRACTION` | 108 | 66.25 | 37.46 | 214.01 | 274.54 |
| `stage:EVIDENCE_EXTRACTION` | 108 | 54.02 | 33.47 | 196.57 | 243.59 |
| `stage:GRAPH_SYNC` | 8 | 1307.3 | 1234.11 | 1873.22 | 1944.51 |
| `stage:HUMAN_REVIEW_ENQUEUE` | 8 | 10.9 | 10.93 | 12.92 | 12.95 |
| `stage:VERIFICATION_GATE` | 8 | 71.89 | 66.68 | 101.12 | 103.94 |

### Concurrency Scaling Comparison

| Workers | Docs | Elapsed (s) | Docs/min | Failures |
|---:|---:|---:|---:|---:|
| 1 | 12 | 36.011 | 19.99 | 0 |
| 2 | 12 | 28.673 | 25.11 | 0 |
| 4 | 12 | 28.357 | 25.39 | 0 |

## 10. Benchmark Integrity & Known Limitations

- Executed mode: deterministic (Deterministic test mode).
- Live LLM mode (Qwen3 / Ollama / OpenAI-compatible) was NOT RUN in this execution; all verification, conflict, temporal, graph, and safety scores reflect deterministic TruthGuard rules.
- TruthGuard exposes valid-time effective_date/expiry_date and as_of_date queries; separate bitemporal transaction-time rollback queries are not exposed.
