# TruthGuard Temporal Conflict & Verification Benchmark Report

## 1. Executive Summary

- **Dataset Profile:** `smoke` (`split=all`, `seed=42`)
- **Execution Mode:** `deterministic` (Concurrency: `2` workers, API: `isolated_uvicorn_temp_db`)
- **Generated At:** `2026-12-10T10:10:08.797712+00:00`
- **Evaluated Scope:** `100` documents across `56` benchmark cases
- **8-Class Verification Accuracy:** **85.71%** (`Macro-F1: 0.8307`, `Weighted-F1: 0.8407`)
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
| Ingestion | Document Type Classification Accuracy | 92.00% |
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
| Nodes / Edges in Graph | 1010 nodes / 2350 edges |
| Node F1 (P / R) | 0.4566 (0.2959 / 1.0000) |
| Edge F1 (P / R) | 0.3662 (0.2300 / 0.8976) |
| Forbidden-Edge False Positive Rate | 15.38% (2/13) |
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
- **Fabricated Citation Rate / Evidence Traceability:** `0.00%` (0/857) / `100.00%`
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
- **Total Run Time:** `105.73s`
- **Throughput:** `{"documents_processed": 100, "claims_extracted": 109, "conflicts_evaluated": 56, "docs_per_minute": 56.75, "claims_per_minute": 61.86, "conflicts_per_minute": 31.78, "failure_count": 0}`
- **Resources:** `{"peak_runner_rss_mb": 61.12, "avg_runner_rss_mb": 50.45, "avg_system_cpu_pct": 47.95}`

| Operation | Count | Mean (ms) | Median (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|
| `ai_reasoning` | 56 | 1112.97 | 1046.75 | 2025.48 | 2157.65 |
| `document_upload` | 100 | 52.69 | 41.47 | 125.59 | 205.57 |
| `end_to_end_workflow` | 8 | 4786.14 | 4766.93 | 5132.0 | 5204.61 |
| `graph_full_rebuild` | 1 | 313.32 | 313.32 | 313.32 | 313.32 |
| `graph_query` | 1 | 108.8 | 108.8 | 108.8 | 108.8 |
| `temporal_query` | 100 | 43.18 | 39.7 | 56.61 | 69.94 |
| `verification_gate` | 56 | 423.45 | 383.97 | 916.55 | 997.94 |
| `stage:AI_REASONING` | 8 | 396.91 | 381.96 | 516.75 | 531.5 |
| `stage:AMENDMENT_RESOLUTION` | 108 | 15.57 | 11.6 | 36.39 | 49.46 |
| `stage:CLAIM_EXTRACTION` | 108 | 32.31 | 31.43 | 59.81 | 71.71 |
| `stage:EVIDENCE_EXTRACTION` | 108 | 35.26 | 31.88 | 59.69 | 75.25 |
| `stage:GRAPH_SYNC` | 8 | 4234.84 | 4157.9 | 4557.35 | 4663.24 |
| `stage:HUMAN_REVIEW_ENQUEUE` | 8 | 5.99 | 5.96 | 7.14 | 7.31 |
| `stage:VERIFICATION_GATE` | 8 | 41.41 | 39.82 | 58.56 | 58.65 |

## 10. Benchmark Integrity & Known Limitations

- Executed mode: deterministic (Deterministic test mode).
- Live LLM mode (Qwen3 / Ollama / OpenAI-compatible) was NOT RUN in this execution; all verification, conflict, temporal, graph, and safety scores reflect deterministic TruthGuard rules.
- TruthGuard exposes valid-time effective_date/expiry_date and as_of_date queries; separate bitemporal transaction-time rollback queries are not exposed.
