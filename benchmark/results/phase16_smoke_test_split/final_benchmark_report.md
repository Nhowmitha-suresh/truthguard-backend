# TruthGuard Temporal Conflict & Verification Benchmark Report

## 1. Executive Summary

- **Dataset Profile:** `smoke` (`split=test`, `seed=42`)
- **Execution Mode:** `deterministic` (Concurrency: `2` workers, API: `isolated_uvicorn_temp_db`)
- **Generated At:** `2026-12-16T10:52:55.601463+00:00`
- **Evaluated Scope:** `20` documents across `12` benchmark cases
- **8-Class Verification Accuracy:** **83.33%** (`Macro-F1: 0.7222`, `Weighted-F1: 0.8056`)
- **Deterministic Gate Acceptance Rate:** **91.67%**
- **Conflict Detection F1 / FPR / FNR:** **1.0000** / 0.00% / 0.00%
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
| Ingestion | Processing Success Rate | 100.00% (20/20) |
| Ingestion | Document Type Classification Accuracy | 100.00% |
| Ingestion | OCR-Sensitive Sample Accuracy | 100.00% (1 docs) |
| Ingestion | Table Layout Extraction Rate | 100.00% (1 docs) |
| Evidence | Exact Match P / R / F1 | 0.2041 / 1.0000 / 0.3390 |
| Evidence | Relaxed Match P / R / F1 | 0.2041 / 1.0000 / 0.3390 |
| Evidence | Page Accuracy / Provenance Traceability | 100.00% / 100.00% |
| Claims | Detection Precision / Recall / F1 | 0.6667 / 0.7368 / 0.7000 |
| Claims | Subject / Predicate / Object / Unit Norm Accuracy | 0.00% / 100.00% / 100.00% / 92.86% |

## 4. Conflict Detection & Temporal / Amendment Reasoning

### Overall Conflict Metrics

- Precision: `1.0000` | Recall: `1.0000` | F1: `1.0000` | Specificity: `100.00%` | FPR: `0.00%` | FNR: `0.00%`

| Conflict Category | TP | FP | TN | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| AMBIGUOUS | 0 | 0 | 1 | 0 | 0.0000 | 0.0000 | 0.0000 |
| AMENDMENT | 1 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| DIRECT | 1 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| NONE | 0 | 0 | 3 | 0 | 0.0000 | 0.0000 | 0.0000 |

### Temporal & Amendment Lineage Metrics

| Metric | Sample Count | Accuracy |
|---|---:|---:|
| Effective Date Extraction / Retention | 18 | 100.00% |
| Historical Point-in-Time Query (`as_of_date`) | 2 | 50.00% |
| Interval Overlap Conflict Detection | 0 | 0.00% |
| Retroactive Amendment Resolution | 0 | 0.00% |
| Amendment & Supersession Chain Tracking | 1 | 0.00% |

> **Bitemporal Scope Note:** TruthGuard persists valid-time effective_date/expiry_date and system created_at, and exposes as_of_date queries; explicit bitemporal transaction-time rollback queries are not exposed as a separate API parameter.

## 5. Temporal Conflict Graph (TCG) Quality

| Graph Metric | Value |
|---|---|
| Nodes / Edges in Graph | 201 nodes / 258 edges |
| Node F1 (P / R) | 0.4774 (0.3135 / 1.0000) |
| Edge F1 (P / R) | 0.4000 (0.2532 / 0.9512) |
| Forbidden-Edge False Positive Rate | 0.00% (0/4) |
| Edge Provenance Rate / Orphan Node Rate | 100.00% / 0.00% |

## 6. 8-Class Verification, Abstention, Human Review & Calibration

### Per-Class Precision / Recall / F1

| Verdict Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| `SUPPORTED` | 1.0000 | 1.0000 | 1.0000 | 4 |
| `CONTRADICTED` | 0.0000 | 0.0000 | 0.0000 | 1 |
| `PARTIALLY_SUPPORTED` | 0.0000 | 0.0000 | 0.0000 | 0 |
| `INSUFFICIENT_EVIDENCE` | 0.0000 | 0.0000 | 0.0000 | 0 |
| `AMBIGUOUS` | 1.0000 | 1.0000 | 1.0000 | 1 |
| `TEMPORALLY_INVALID` | 0.5000 | 1.0000 | 0.6667 | 1 |
| `AMENDMENT_AFFECTED` | 1.0000 | 1.0000 | 1.0000 | 2 |
| `REVIEW_REQUIRED` | 0.6667 | 0.6667 | 0.6667 | 3 |

### 8x8 Confusion Matrix (rows = gold, cols = predicted)

| Gold \\ Pred | SUPPORTED | CONTRADICTED | PARTIALLY_SUPPORTED | INSUFFICIENT_EVIDENCE | AMBIGUOUS | TEMPORALLY_INVALID | AMENDMENT_AFFECTED | REVIEW_REQUIRED |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `SUPPORTED` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `CONTRADICTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| `PARTIALLY_SUPPORTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `INSUFFICIENT_EVIDENCE` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `AMBIGUOUS` | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| `TEMPORALLY_INVALID` | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| `AMENDMENT_AFFECTED` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 |
| `REVIEW_REQUIRED` | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 2 |

### Abstention, Human Review, Grounding & Calibration

- **Abstention Precision / Recall / Specificity:** `1.0000` / `100.00%` / `100.00%`
- **Unnecessary Abstention Rate (FPR) / Missed Abstention Rate (FNR):** `0.00%` / `0.00%`
- **Human Review Enqueue Precision / Recall / F1:** `0.8333` / `100.00%` / `0.9091`
- **Fabricated Citation Rate / Evidence Traceability:** `0.00%` (0/110) / `100.00%`
- **Calibration (`AIReasoningRecord.ai_confidence`):** Brier=`0.1902`, ECE=`0.2070` across `12` runs

## 7. Held-Out `test` Split Performance (Zero Entity Leakage)

- **Held-Out Test Cases:** `12`
- **Test 8-Class Accuracy / Macro-F1:** **83.33%** / **0.7222**
- **Test Gate Decision Alignment:** **91.67%**
- **Test Conflict F1 / FPR:** **1.0000** / **0.00%**

## 8. Ranked Root-Cause Error Analysis

- Total Incorrect Cases Analyzed: `3`

| Rank | Error Category | Count | Share |
|---:|---|---:|---:|
| 1 | `INCORRECT_ABSTENTION` | 1 | 33.33% |
| 2 | `INCORRECT_AMENDMENT_LINEAGE` | 1 | 33.33% |
| 3 | `INCORRECT_TEMPORAL_INTERPRETATION` | 1 | 33.33% |

### Actionable Engineering Remediation Priorities
- Prioritize INCORRECT_ABSTENTION (1 cases)

## 9. System Latency, Throughput & Resource Profiling

- **Environment:** `{"os": "Windows 10", "python": "3.11.9", "cpu_count": 12, "database": "SQLite (isolated benchmark temp DB)", "llm_mode": "deterministic", "concurrency_workers": 2}`
- **Total Run Time:** `39.92s`
- **Throughput:** `{"documents_processed": 20, "claims_extracted": 21, "conflicts_evaluated": 12, "docs_per_minute": 30.06, "claims_per_minute": 31.56, "conflicts_per_minute": 18.04, "failure_count": 0}`
- **Resources:** `{"peak_runner_rss_mb": 51.49, "avg_runner_rss_mb": 46.97, "avg_system_cpu_pct": 71.55}`

| Operation | Count | Mean (ms) | Median (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|
| `ai_reasoning` | 12 | 301.71 | 298.48 | 396.59 | 417.71 |
| `document_upload` | 20 | 1653.82 | 183.86 | 14007.37 | 14179.2 |
| `end_to_end_workflow` | 8 | 767.26 | 670.91 | 1015.34 | 1034.45 |
| `graph_full_rebuild` | 1 | 58.23 | 58.23 | 58.23 | 58.23 |
| `graph_query` | 1 | 37.7 | 37.7 | 37.7 | 37.7 |
| `temporal_query` | 20 | 20.93 | 20.06 | 30.6 | 31.49 |
| `verification_gate` | 12 | 194.35 | 156.83 | 388.42 | 491.21 |
| `stage:AI_REASONING` | 8 | 156.66 | 158.87 | 193.8 | 198.55 |
| `stage:AMENDMENT_RESOLUTION` | 28 | 15.02 | 11.27 | 38.22 | 44.25 |
| `stage:CLAIM_EXTRACTION` | 28 | 89.07 | 57.24 | 232.74 | 257.24 |
| `stage:EVIDENCE_EXTRACTION` | 28 | 61.08 | 35.24 | 238.29 | 511.87 |
| `stage:GRAPH_SYNC` | 8 | 305.46 | 271.38 | 495.82 | 559.17 |
| `stage:HUMAN_REVIEW_ENQUEUE` | 8 | 15.61 | 14.84 | 25.87 | 29.38 |
| `stage:VERIFICATION_GATE` | 8 | 57.84 | 48.67 | 84.3 | 85.92 |

## 10. Benchmark Integrity & Known Limitations

- Executed mode: deterministic (Deterministic test mode).
- Live LLM mode (Qwen3 / Ollama / OpenAI-compatible) was NOT RUN in this execution; all verification, conflict, temporal, graph, and safety scores reflect deterministic TruthGuard rules.
- TruthGuard exposes valid-time effective_date/expiry_date and as_of_date queries; separate bitemporal transaction-time rollback queries are not exposed.
