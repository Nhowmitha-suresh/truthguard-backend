# TruthGuard Temporal Conflict & Verification Benchmark Report

## 1. Executive Summary

- **Dataset Profile:** `smoke` (`split=all`, `seed=42`)
- **Execution Mode:** `deterministic` (Concurrency: `2` workers, API: `isolated_uvicorn_temp_db`)
- **Generated At:** `2026-12-04T13:58:40.447651+00:00`
- **Evaluated Scope:** `100` documents across `56` benchmark cases
- **8-Class Verification Accuracy:** **85.71%** (`Macro-F1: 0.8307`, `Weighted-F1: 0.8407`)
- **Deterministic Gate Acceptance Rate:** **94.64%**
- **Conflict Detection F1 / FPR / FNR:** **0.6875** / 35.00% / 21.43%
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
| Ingestion | Document Type Classification Accuracy | 93.00% |
| Ingestion | OCR-Sensitive Sample Accuracy | 100.00% (4 docs) |
| Ingestion | Table Layout Extraction Rate | 100.00% (4 docs) |
| Evidence | Exact Match P / R / F1 | 0.1790 / 1.0000 / 0.3037 |
| Evidence | Relaxed Match P / R / F1 | 0.1790 / 1.0000 / 0.3037 |
| Evidence | Page Accuracy / Provenance Traceability | 100.00% / 100.00% |
| Claims | Detection Precision / Recall / F1 | 0.3598 / 0.8462 / 0.5049 |
| Claims | Subject / Predicate / Object / Unit Norm Accuracy | 24.68% / 0.00% / 98.70% / 98.70% |

## 4. Conflict Detection & Temporal / Amendment Reasoning

### Overall Conflict Metrics

- Precision: `0.6111` | Recall: `0.7857` | F1: `0.6875` | Specificity: `65.00%` | FPR: `35.00%` | FNR: `21.43%`

| Conflict Category | TP | FP | TN | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| AMBIGUOUS | 0 | 0 | 4 | 0 | 0.0000 | 0.0000 | 0.0000 |
| AMENDMENT | 2 | 5 | 0 | 0 | 0.2857 | 1.0000 | 0.4444 |
| AUTHORITY | 3 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| DIRECT | 4 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| NONE | 0 | 2 | 9 | 0 | 0.0000 | 0.0000 | 0.0000 |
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
| Nodes / Edges in Graph | 1118 nodes / 5156 edges |
| Node F1 (P / R) | 0.4221 (0.2675 / 1.0000) |
| Edge F1 (P / R) | 0.3087 (0.1864 / 0.8976) |
| Forbidden-Edge False Positive Rate | 0.00% (0/13) |
| Edge Provenance Rate / Orphan Node Rate | 100.00% / 0.00% |

## 6. 8-Class Verification, Abstention, Human Review & Calibration

### Per-Class Precision / Recall / F1

| Verdict Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| `SUPPORTED` | 1.0000 | 1.0000 | 1.0000 | 14 |
| `CONTRADICTED` | 1.0000 | 0.1667 | 0.2857 | 6 |
| `PARTIALLY_SUPPORTED` | 1.0000 | 1.0000 | 1.0000 | 3 |
| `INSUFFICIENT_EVIDENCE` | 1.0000 | 1.0000 | 1.0000 | 3 |
| `AMBIGUOUS` | 1.0000 | 1.0000 | 1.0000 | 4 |
| `TEMPORALLY_INVALID` | 0.5000 | 1.0000 | 0.6667 | 3 |
| `AMENDMENT_AFFECTED` | 1.0000 | 0.9091 | 0.9524 | 11 |
| `REVIEW_REQUIRED` | 0.6667 | 0.8333 | 0.7407 | 12 |

### 8x8 Confusion Matrix (rows = gold, cols = predicted)

| Gold \\ Pred | SUPPORTED | CONTRADICTED | PARTIALLY_SUPPORTED | INSUFFICIENT_EVIDENCE | AMBIGUOUS | TEMPORALLY_INVALID | AMENDMENT_AFFECTED | REVIEW_REQUIRED |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `SUPPORTED` | 14 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `CONTRADICTED` | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 4 |
| `PARTIALLY_SUPPORTED` | 0 | 0 | 3 | 0 | 0 | 0 | 0 | 0 |
| `INSUFFICIENT_EVIDENCE` | 0 | 0 | 0 | 3 | 0 | 0 | 0 | 0 |
| `AMBIGUOUS` | 0 | 0 | 0 | 0 | 4 | 0 | 0 | 0 |
| `TEMPORALLY_INVALID` | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 0 |
| `AMENDMENT_AFFECTED` | 0 | 0 | 0 | 0 | 0 | 0 | 10 | 1 |
| `REVIEW_REQUIRED` | 0 | 0 | 0 | 0 | 0 | 2 | 0 | 10 |

### Abstention, Human Review, Grounding & Calibration

- **Abstention Precision / Recall / Specificity:** `0.9310` / `96.43%` / `92.86%`
- **Unnecessary Abstention Rate (FPR) / Missed Abstention Rate (FNR):** `7.14%` / `3.57%`
- **Human Review Enqueue Precision / Recall / F1:** `0.8077` / `95.45%` / `0.8750`
- **Fabricated Citation Rate / Evidence Traceability:** `0.00%` (0/755) / `100.00%`
- **Calibration (`AIReasoningRecord.ai_confidence`):** Brier=`0.2196`, ECE=`0.2783` across `56` runs

## 7. Held-Out `test` Split Performance (Zero Entity Leakage)

- **Held-Out Test Cases:** `12`
- **Test 8-Class Accuracy / Macro-F1:** **83.33%** / **0.7222**
- **Test Gate Decision Alignment:** **91.67%**
- **Test Conflict F1 / FPR:** **1.0000** / **0.00%**

## 8. Ranked Root-Cause Error Analysis

- Total Incorrect Cases Analyzed: `11`

| Rank | Error Category | Count | Share |
|---:|---|---:|---:|
| 1 | `INCORRECT_TEMPORAL_INTERPRETATION` | 5 | 45.45% |
| 2 | `INCORRECT_AMENDMENT_LINEAGE` | 3 | 27.27% |
| 3 | `INCORRECT_ABSTENTION` | 2 | 18.18% |
| 4 | `SEMANTIC_COMPARISON_FAILURE` | 1 | 9.09% |

### Actionable Engineering Remediation Priorities
- Prioritize INCORRECT_TEMPORAL_INTERPRETATION (5 cases)

## 9. System Latency, Throughput & Resource Profiling

- **Environment:** `{"os": "Windows 10", "python": "3.11.9", "cpu_count": 12, "database": "SQLite (isolated benchmark temp DB)", "llm_mode": "deterministic", "concurrency_workers": 2}`
- **Total Run Time:** `66.53s`
- **Throughput:** `{"documents_processed": 100, "claims_extracted": 214, "conflicts_evaluated": 56, "docs_per_minute": 90.19, "claims_per_minute": 193.0, "conflicts_per_minute": 50.51, "failure_count": 0}`
- **Resources:** `{"peak_runner_rss_mb": 71.5, "avg_runner_rss_mb": 53.59, "avg_system_cpu_pct": 32.65}`

| Operation | Count | Mean (ms) | Median (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|
| `ai_reasoning` | 56 | 906.5 | 900.29 | 1276.52 | 1566.34 |
| `document_upload` | 100 | 46.77 | 34.33 | 115.71 | 214.78 |
| `end_to_end_workflow` | 8 | 1179.84 | 1164.74 | 1362.35 | 1387.74 |
| `graph_full_rebuild` | 2 | 360.15 | 360.15 | 377.36 | 378.89 |
| `graph_query` | 1 | 295.76 | 295.76 | 295.76 | 295.76 |
| `temporal_query` | 100 | 35.61 | 33.12 | 46.33 | 59.17 |
| `verification_gate` | 56 | 276.02 | 282.66 | 513.06 | 541.49 |
| `stage:AI_REASONING` | 8 | 573.11 | 538.99 | 739.17 | 750.18 |
| `stage:AMENDMENT_RESOLUTION` | 108 | 14.94 | 11.17 | 33.71 | 39.59 |
| `stage:CLAIM_EXTRACTION` | 108 | 35.47 | 32.39 | 64.95 | 83.81 |
| `stage:EVIDENCE_EXTRACTION` | 108 | 32.06 | 29.02 | 56.68 | 76.24 |
| `stage:GRAPH_SYNC` | 8 | 451.81 | 462.62 | 497.12 | 497.45 |
| `stage:HUMAN_REVIEW_ENQUEUE` | 8 | 7.48 | 6.51 | 11.24 | 11.9 |
| `stage:VERIFICATION_GATE` | 8 | 30.55 | 28.73 | 46.6 | 53.5 |

### Concurrency Scaling Comparison

| Workers | Docs | Elapsed (s) | Docs/min | Failures |
|---:|---:|---:|---:|---:|
| 1 | 12 | 8.295 | 86.8 | 0 |
| 2 | 12 | 8.13 | 88.56 | 0 |
| 4 | 12 | 8.215 | 87.64 | 0 |

## 10. Benchmark Integrity & Known Limitations

- Executed mode: deterministic (Deterministic test mode).
- Live LLM mode (Qwen3 / Ollama / OpenAI-compatible) was NOT RUN in this execution; all verification, conflict, temporal, graph, and safety scores reflect deterministic TruthGuard rules.
- TruthGuard exposes valid-time effective_date/expiry_date and as_of_date queries; separate bitemporal transaction-time rollback queries are not exposed.
