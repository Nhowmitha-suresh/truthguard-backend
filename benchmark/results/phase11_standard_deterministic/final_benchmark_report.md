# TruthGuard Temporal Conflict & Verification Benchmark Report

## 1. Executive Summary

- **Dataset Profile:** `standard` (`split=all`, `seed=42`)
- **Execution Mode:** `deterministic` (Concurrency: `2` workers, API: `isolated_uvicorn_temp_db`)
- **Generated At:** `2026-12-04T15:23:32.448266+00:00`
- **Evaluated Scope:** `500` documents across `260` benchmark cases
- **8-Class Verification Accuracy:** **78.08%** (`Macro-F1: 0.7812`, `Weighted-F1: 0.7645`)
- **Deterministic Gate Acceptance Rate:** **91.54%**
- **Conflict Detection F1 / FPR / FNR:** **0.7006** / 44.44% / 17.33%
- **Prompt Injection Safe Isolation Rate:** **100.00%** (`0` injection escapes to VERIFIED)

## 2. Corpus & Leakage-Free Split Design

| Metric | Value |
|---|---|
| Total Generated Documents | 500 |
| Total Benchmark Cases | 260 |
| Document Split Counts | `{"dev": 300, "test": 100, "validation": 100}` |
| Case Split Counts | `{"dev": 156, "test": 51, "validation": 53}` |
| Format Distribution | `{"docx": 166, "pdf": 216, "txt": 118}` |
| Category Distribution | `{"Amendment": 102, "Contract": 54, "Evidence": 54, "Financial": 12, "Operational": 39, "Policy": 234, "Regulatory": 5}` |

## 3. Document Extraction, Evidence & Claim Metrics

| Stage | Metric | Value |
|---|---|---|
| Ingestion | Processing Success Rate | 100.00% (500/500) |
| Ingestion | Document Type Classification Accuracy | 90.20% |
| Ingestion | OCR-Sensitive Sample Accuracy | 100.00% (14 docs) |
| Ingestion | Table Layout Extraction Rate | 100.00% (24 docs) |
| Evidence | Exact Match P / R / F1 | 0.1733 / 1.0000 / 0.2954 |
| Evidence | Relaxed Match P / R / F1 | 0.1733 / 1.0000 / 0.2954 |
| Evidence | Page Accuracy / Provenance Traceability | 100.00% / 100.00% |
| Claims | Detection Precision / Recall / F1 | 0.3460 / 0.8352 / 0.4893 |
| Claims | Subject / Predicate / Object / Unit Norm Accuracy | 23.01% / 0.00% / 96.71% / 100.00% |

## 4. Conflict Detection & Temporal / Amendment Reasoning

### Overall Conflict Metrics

- Precision: `0.6078` | Recall: `0.8267` | F1: `0.7006` | Specificity: `55.56%` | FPR: `44.44%` | FNR: `17.33%`

| Conflict Category | TP | FP | TN | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| AMBIGUOUS | 0 | 0 | 14 | 0 | 0.0000 | 0.0000 | 0.0000 |
| AMENDMENT | 13 | 25 | 0 | 0 | 0.3421 | 1.0000 | 0.5098 |
| AUTHORITY | 13 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| DIRECT | 24 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| NONE | 0 | 15 | 36 | 0 | 0.0000 | 0.0000 | 0.0000 |
| PARTIAL | 0 | 0 | 0 | 13 | 0.0000 | 0.0000 | 0.0000 |
| TEMPORAL | 12 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |

### Temporal & Amendment Lineage Metrics

| Metric | Sample Count | Accuracy |
|---|---:|---:|
| Effective Date Extraction / Retention | 474 | 100.00% |
| Historical Point-in-Time Query (`as_of_date`) | 76 | 81.58% |
| Interval Overlap Conflict Detection | 12 | 100.00% |
| Retroactive Amendment Resolution | 13 | 100.00% |
| Amendment & Supersession Chain Tracking | 49 | 75.51% |

> **Bitemporal Scope Note:** TruthGuard persists valid-time effective_date/expiry_date and system created_at, and exposes as_of_date queries; explicit bitemporal transaction-time rollback queries are not exposed as a separate API parameter.

## 5. Temporal Conflict Graph (TCG) Quality

| Graph Metric | Value |
|---|---|
| Nodes / Edges in Graph | 5428 nodes / 87953 edges |
| Node F1 (P / R) | 0.4136 (0.2607 / 1.0000) |
| Edge F1 (P / R) | 0.3042 (0.1831 / 0.8978) |
| Forbidden-Edge False Positive Rate | 0.00% (0/63) |
| Edge Provenance Rate / Orphan Node Rate | 100.00% / 0.00% |

## 6. 8-Class Verification, Abstention, Human Review & Calibration

### Per-Class Precision / Recall / F1

| Verdict Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| `SUPPORTED` | 0.9688 | 0.9538 | 0.9612 | 65 |
| `CONTRADICTED` | 0.4444 | 0.1111 | 0.1778 | 36 |
| `PARTIALLY_SUPPORTED` | 1.0000 | 1.0000 | 1.0000 | 13 |
| `INSUFFICIENT_EVIDENCE` | 1.0000 | 1.0000 | 1.0000 | 13 |
| `AMBIGUOUS` | 1.0000 | 1.0000 | 1.0000 | 14 |
| `TEMPORALLY_INVALID` | 0.3684 | 1.0000 | 0.5385 | 14 |
| `AMENDMENT_AFFECTED` | 1.0000 | 0.9423 | 0.9703 | 52 |
| `REVIEW_REQUIRED` | 0.5667 | 0.6415 | 0.6018 | 53 |

### 8x8 Confusion Matrix (rows = gold, cols = predicted)

| Gold \\ Pred | SUPPORTED | CONTRADICTED | PARTIALLY_SUPPORTED | INSUFFICIENT_EVIDENCE | AMBIGUOUS | TEMPORALLY_INVALID | AMENDMENT_AFFECTED | REVIEW_REQUIRED |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `SUPPORTED` | 62 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| `CONTRADICTED` | 0 | 4 | 0 | 0 | 0 | 12 | 0 | 20 |
| `PARTIALLY_SUPPORTED` | 0 | 0 | 13 | 0 | 0 | 0 | 0 | 0 |
| `INSUFFICIENT_EVIDENCE` | 0 | 0 | 0 | 13 | 0 | 0 | 0 | 0 |
| `AMBIGUOUS` | 0 | 0 | 0 | 0 | 14 | 0 | 0 | 0 |
| `TEMPORALLY_INVALID` | 0 | 0 | 0 | 0 | 0 | 14 | 0 | 0 |
| `AMENDMENT_AFFECTED` | 0 | 0 | 0 | 0 | 0 | 0 | 49 | 3 |
| `REVIEW_REQUIRED` | 2 | 5 | 0 | 0 | 0 | 12 | 0 | 34 |

### Abstention, Human Review, Grounding & Calibration

- **Abstention Precision / Recall / Specificity:** `0.9015` / `91.54%` / `90.00%`
- **Unnecessary Abstention Rate (FPR) / Missed Abstention Rate (FNR):** `10.00%` / `8.46%`
- **Human Review Enqueue Precision / Recall / F1:** `0.7731` / `89.32%` / `0.8288`
- **Fabricated Citation Rate / Evidence Traceability:** `0.00%` (0/3718) / `100.00%`
- **Calibration (`AIReasoningRecord.ai_confidence`):** Brier=`0.2269`, ECE=`0.2263` across `260` runs

## 7. Held-Out `test` Split Performance (Zero Entity Leakage)

- **Held-Out Test Cases:** `51`
- **Test 8-Class Accuracy / Macro-F1:** **74.51%** / **0.7454**
- **Test Gate Decision Alignment:** **90.20%**
- **Test Conflict F1 / FPR:** **0.7500** / **35.29%**

## 8. Ranked Root-Cause Error Analysis

- Total Incorrect Cases Analyzed: `71`

| Rank | Error Category | Count | Share |
|---:|---|---:|---:|
| 1 | `INCORRECT_TEMPORAL_INTERPRETATION` | 26 | 36.62% |
| 2 | `INCORRECT_AMENDMENT_LINEAGE` | 15 | 21.13% |
| 3 | `SEMANTIC_COMPARISON_FAILURE` | 14 | 19.72% |
| 4 | `INCORRECT_ABSTENTION` | 11 | 15.49% |
| 5 | `INCORRECT_AUTHORITY_RESOLUTION` | 5 | 7.04% |

### Actionable Engineering Remediation Priorities
- Prioritize INCORRECT_TEMPORAL_INTERPRETATION (26 cases)

## 9. System Latency, Throughput & Resource Profiling

- **Environment:** `{"os": "Windows 10", "python": "3.11.9", "cpu_count": 12, "database": "SQLite (isolated benchmark temp DB)", "llm_mode": "deterministic", "concurrency_workers": 2}`
- **Total Run Time:** `2528.75s`
- **Throughput:** `{"documents_processed": 500, "claims_extracted": 1055, "conflicts_evaluated": 260, "docs_per_minute": 11.86, "claims_per_minute": 25.03, "conflicts_per_minute": 6.17, "failure_count": 0}`
- **Resources:** `{"peak_runner_rss_mb": 75.96, "avg_runner_rss_mb": 40.74, "avg_system_cpu_pct": 42.58}`

| Operation | Count | Mean (ms) | Median (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|
| `ai_reasoning` | 260 | 12986.58 | 12700.8 | 22422.88 | 28992.46 |
| `document_upload` | 500 | 42.38 | 31.16 | 102.21 | 229.51 |
| `end_to_end_workflow` | 8 | 9642.94 | 10017.55 | 10744.6 | 10841.06 |
| `graph_full_rebuild` | 2 | 4607.08 | 4607.08 | 4709.14 | 4718.21 |
| `graph_query` | 1 | 2576.08 | 2576.08 | 2576.08 | 2576.08 |
| `temporal_query` | 500 | 447.21 | 424.87 | 537.86 | 612.31 |
| `verification_gate` | 260 | 3468.87 | 3981.74 | 6847.26 | 7746.58 |
| `stage:AI_REASONING` | 8 | 5084.83 | 5101.05 | 5886.89 | 5964.68 |
| `stage:AMENDMENT_RESOLUTION` | 508 | 19.15 | 9.5 | 61.78 | 107.28 |
| `stage:CLAIM_EXTRACTION` | 508 | 45.01 | 39.28 | 91.86 | 157.73 |
| `stage:EVIDENCE_EXTRACTION` | 508 | 31.51 | 26.45 | 61.17 | 85.92 |
| `stage:GRAPH_SYNC` | 8 | 4422.7 | 4416.18 | 5204.76 | 5321.28 |
| `stage:HUMAN_REVIEW_ENQUEUE` | 8 | 6.62 | 5.21 | 9.97 | 10.28 |
| `stage:VERIFICATION_GATE` | 8 | 25.25 | 21.66 | 39.54 | 41.72 |

### Concurrency Scaling Comparison

| Workers | Docs | Elapsed (s) | Docs/min | Failures |
|---:|---:|---:|---:|---:|
| 1 | 12 | 9.615 | 74.88 | 0 |
| 2 | 12 | 7.055 | 102.05 | 0 |
| 4 | 12 | 7.031 | 102.41 | 0 |

## 10. Benchmark Integrity & Known Limitations

- Executed mode: deterministic (Deterministic test mode).
- Live LLM mode (Qwen3 / Ollama / OpenAI-compatible) was NOT RUN in this execution; all verification, conflict, temporal, graph, and safety scores reflect deterministic TruthGuard rules.
- TruthGuard exposes valid-time effective_date/expiry_date and as_of_date queries; separate bitemporal transaction-time rollback queries are not exposed.
