# TruthGuard Temporal Conflict & Verification Benchmark Report

## 1. Executive Summary

- **Dataset Profile:** `smoke` (`split=all`, `seed=42`)
- **Execution Mode:** `deterministic` (Concurrency: `2` workers, API: `isolated_uvicorn_temp_db`)
- **Generated At:** `2026-12-03T14:54:06.176372+00:00`
- **Evaluated Scope:** `100` documents across `56` benchmark cases
- **8-Class Verification Accuracy:** **16.07%** (`Macro-F1: 0.0913`, `Weighted-F1: 0.0762`)
- **Deterministic Gate Acceptance Rate:** **55.36%**
- **Conflict Detection F1 / FPR / FNR:** **0.6364** / 80.00% / 0.00%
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
| Ingestion | Document Type Classification Accuracy | 72.00% |
| Ingestion | OCR-Sensitive Sample Accuracy | 100.00% (4 docs) |
| Ingestion | Table Layout Extraction Rate | 100.00% (4 docs) |
| Evidence | Exact Match P / R / F1 | 0.1313 / 0.7447 / 0.2233 |
| Evidence | Relaxed Match P / R / F1 | 0.1313 / 0.7447 / 0.2233 |
| Evidence | Page Accuracy / Provenance Traceability | 100.00% / 100.00% |
| Claims | Detection Precision / Recall / F1 | 0.2470 / 0.4505 / 0.3191 |
| Claims | Subject / Predicate / Object / Unit Norm Accuracy | 0.00% / 0.00% / 75.61% / 73.17% |

## 4. Conflict Detection & Temporal / Amendment Reasoning

### Overall Conflict Metrics

- Precision: `0.4667` | Recall: `1.0000` | F1: `0.6364` | Specificity: `20.00%` | FPR: `80.00%` | FNR: `0.00%`

| Conflict Category | TP | FP | TN | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| AMBIGUOUS | 0 | 0 | 4 | 0 | 0.0000 | 0.0000 | 0.0000 |
| AMENDMENT | 2 | 5 | 0 | 0 | 0.2857 | 1.0000 | 0.4444 |
| AUTHORITY | 3 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| DIRECT | 4 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| NONE | 0 | 11 | 0 | 0 | 0.0000 | 0.0000 | 0.0000 |
| PARTIAL | 3 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| TEMPORAL | 2 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |

### Temporal & Amendment Lineage Metrics

| Metric | Sample Count | Accuracy |
|---|---:|---:|
| Effective Date Extraction / Retention | 94 | 100.00% |
| Historical Point-in-Time Query (`as_of_date`) | 14 | 64.29% |
| Interval Overlap Conflict Detection | 2 | 100.00% |
| Retroactive Amendment Resolution | 3 | 0.00% |
| Amendment & Supersession Chain Tracking | 8 | 0.00% |

> **Bitemporal Scope Note:** TruthGuard persists valid-time effective_date/expiry_date and system created_at, and exposes as_of_date queries; explicit bitemporal transaction-time rollback queries are not exposed as a separate API parameter.

## 5. Temporal Conflict Graph (TCG) Quality

| Graph Metric | Value |
|---|---|
| Nodes / Edges in Graph | 1100 nodes / 3348 edges |
| Node F1 (P / R) | 0.4242 (0.2692 / 1.0000) |
| Edge F1 (P / R) | 0.3252 (0.2012 / 0.8488) |
| Forbidden-Edge False Positive Rate | 0.00% (0/13) |
| Edge Provenance Rate / Orphan Node Rate | 100.00% / 0.00% |

## 6. 8-Class Verification, Abstention, Human Review & Calibration

### Per-Class Precision / Recall / F1

| Verdict Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| `SUPPORTED` | 0.0000 | 0.0000 | 0.0000 | 14 |
| `CONTRADICTED` | 0.0000 | 0.0000 | 0.0000 | 6 |
| `PARTIALLY_SUPPORTED` | 0.0000 | 0.0000 | 0.0000 | 3 |
| `INSUFFICIENT_EVIDENCE` | 0.0000 | 0.0000 | 0.0000 | 3 |
| `AMBIGUOUS` | 0.0000 | 0.0000 | 0.0000 | 4 |
| `TEMPORALLY_INVALID` | 0.3333 | 1.0000 | 0.5000 | 3 |
| `AMENDMENT_AFFECTED` | 0.0000 | 0.0000 | 0.0000 | 11 |
| `REVIEW_REQUIRED` | 0.1500 | 0.5000 | 0.2308 | 12 |

### 8x8 Confusion Matrix (rows = gold, cols = predicted)

| Gold \\ Pred | SUPPORTED | CONTRADICTED | PARTIALLY_SUPPORTED | INSUFFICIENT_EVIDENCE | AMBIGUOUS | TEMPORALLY_INVALID | AMENDMENT_AFFECTED | REVIEW_REQUIRED |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `SUPPORTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 14 |
| `CONTRADICTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 |
| `PARTIALLY_SUPPORTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| `INSUFFICIENT_EVIDENCE` | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `AMBIGUOUS` | 0 | 0 | 0 | 0 | 0 | 4 | 0 | 0 |
| `TEMPORALLY_INVALID` | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 0 |
| `AMENDMENT_AFFECTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 11 |
| `REVIEW_REQUIRED` | 3 | 0 | 0 | 0 | 1 | 2 | 0 | 6 |

### Abstention, Human Review, Grounding & Calibration

- **Abstention Precision / Recall / Specificity:** `0.4400` / `78.57%` / `0.00%`
- **Unnecessary Abstention Rate (FPR) / Missed Abstention Rate (FNR):** `100.00%` / `21.43%`
- **Human Review Enqueue Precision / Recall / F1:** `0.3800` / `86.36%` / `0.5278`
- **Fabricated Citation Rate / Evidence Traceability:** `0.00%` (0/786) / `100.00%`
- **Calibration (`AIReasoningRecord.ai_confidence`):** Brier=`0.2859`, ECE=`0.3732` across `56` runs

## 7. Held-Out `test` Split Performance (Zero Entity Leakage)

- **Held-Out Test Cases:** `12`
- **Test 8-Class Accuracy / Macro-F1:** **16.67%** / **0.1136**
- **Test Gate Decision Alignment:** **50.00%**
- **Test Conflict F1 / FPR:** **0.5714** / **75.00%**

## 8. Ranked Root-Cause Error Analysis

- Total Incorrect Cases Analyzed: `50`

| Rank | Error Category | Count | Share |
|---:|---|---:|---:|
| 1 | `INCORRECT_ABSTENTION` | 19 | 38.00% |
| 2 | `INCORRECT_AMENDMENT_LINEAGE` | 13 | 26.00% |
| 3 | `SEMANTIC_COMPARISON_FAILURE` | 9 | 18.00% |
| 4 | `INCORRECT_TEMPORAL_INTERPRETATION` | 7 | 14.00% |
| 5 | `INCORRECT_CLAIM_NORMALIZATION` | 2 | 4.00% |

### Actionable Engineering Remediation Priorities
- Prioritize INCORRECT_ABSTENTION (19 cases)

## 9. System Latency, Throughput & Resource Profiling

- **Environment:** `{"os": "Windows 10", "python": "3.11.9", "cpu_count": 12, "database": "SQLite (isolated benchmark temp DB)", "llm_mode": "deterministic", "concurrency_workers": 2}`
- **Total Run Time:** `46.18s`
- **Throughput:** `{"documents_processed": 100, "claims_extracted": 166, "conflicts_evaluated": 56, "docs_per_minute": 129.93, "claims_per_minute": 215.68, "conflicts_per_minute": 72.76, "failure_count": 0}`
- **Resources:** `{"peak_runner_rss_mb": 69.66, "avg_runner_rss_mb": 54.11, "avg_system_cpu_pct": 37.08}`

| Operation | Count | Mean (ms) | Median (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|
| `ai_reasoning` | 56 | 408.77 | 373.28 | 747.09 | 1012.62 |
| `document_upload` | 100 | 51.84 | 33.33 | 186.73 | 509.28 |
| `end_to_end_workflow` | 8 | 576.65 | 575.29 | 685.86 | 694.79 |
| `graph_full_rebuild` | 2 | 369.49 | 369.49 | 369.57 | 369.57 |
| `graph_query` | 1 | 131.78 | 131.78 | 131.78 | 131.78 |
| `temporal_query` | 100 | 21.53 | 20.04 | 28.8 | 37.43 |
| `verification_gate` | 56 | 234.84 | 211.33 | 495.83 | 568.0 |
| `stage:AI_REASONING` | 8 | 141.6 | 123.92 | 219.01 | 251.15 |
| `stage:AMENDMENT_RESOLUTION` | 108 | 11.34 | 10.15 | 19.76 | 28.53 |
| `stage:CLAIM_EXTRACTION` | 108 | 35.46 | 34.01 | 62.73 | 66.28 |
| `stage:EVIDENCE_EXTRACTION` | 108 | 30.67 | 29.41 | 54.2 | 74.66 |
| `stage:GRAPH_SYNC` | 8 | 307.75 | 331.4 | 371.89 | 378.17 |
| `stage:HUMAN_REVIEW_ENQUEUE` | 8 | 5.4 | 5.54 | 5.98 | 6.03 |
| `stage:VERIFICATION_GATE` | 8 | 28.56 | 25.44 | 41.51 | 42.76 |

### Concurrency Scaling Comparison

| Workers | Docs | Elapsed (s) | Docs/min | Failures |
|---:|---:|---:|---:|---:|
| 1 | 12 | 9.29 | 77.5 | 0 |
| 2 | 12 | 8.192 | 87.89 | 0 |
| 4 | 12 | 9.281 | 77.58 | 0 |

## 10. Benchmark Integrity & Known Limitations

- Executed mode: deterministic (Deterministic test mode).
- Live LLM mode (Qwen3 / Ollama / OpenAI-compatible) was NOT RUN in this execution; all verification, conflict, temporal, graph, and safety scores reflect deterministic TruthGuard rules.
- TruthGuard exposes valid-time effective_date/expiry_date and as_of_date queries; separate bitemporal transaction-time rollback queries are not exposed.
