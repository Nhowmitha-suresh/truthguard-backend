# TruthGuard Temporal Conflict & Verification Benchmark Report

## 1. Executive Summary

- **Dataset Profile:** `standard` (`split=all`, `seed=42`)
- **Execution Mode:** `deterministic` (Concurrency: `2` workers, API: `isolated_uvicorn_temp_db`)
- **Generated At:** `2026-12-14T05:18:43.064739+00:00`
- **Evaluated Scope:** `500` documents across `260` benchmark cases
- **8-Class Verification Accuracy:** **76.92%** (`Macro-F1: 0.7686`, `Weighted-F1: 0.7528`)
- **Deterministic Gate Acceptance Rate:** **89.23%**
- **Conflict Detection F1 / FPR / FNR:** **0.8105** / 17.78% / 17.33%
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
| Ingestion | Document Type Classification Accuracy | 87.80% |
| Ingestion | OCR-Sensitive Sample Accuracy | 100.00% (14 docs) |
| Ingestion | Table Layout Extraction Rate | 100.00% (24 docs) |
| Evidence | Exact Match P / R / F1 | 0.1720 / 1.0000 / 0.2935 |
| Evidence | Relaxed Match P / R / F1 | 0.1720 / 1.0000 / 0.2935 |
| Evidence | Page Accuracy / Provenance Traceability | 100.00% / 100.00% |
| Claims | Detection Precision / Recall / F1 | 0.6913 / 0.8352 / 0.7565 |
| Claims | Subject / Predicate / Object / Unit Norm Accuracy | 23.01% / 0.00% / 96.71% / 100.00% |

## 4. Conflict Detection & Temporal / Amendment Reasoning

### Overall Conflict Metrics

- Precision: `0.7949` | Recall: `0.8267` | F1: `0.8105` | Specificity: `82.22%` | FPR: `17.78%` | FNR: `17.33%`

| Conflict Category | TP | FP | TN | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| AMBIGUOUS | 0 | 0 | 14 | 0 | 0.0000 | 0.0000 | 0.0000 |
| AMENDMENT | 13 | 13 | 12 | 0 | 0.5000 | 1.0000 | 0.6667 |
| AUTHORITY | 13 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| DIRECT | 24 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| NONE | 0 | 3 | 48 | 0 | 0.0000 | 0.0000 | 0.0000 |
| PARTIAL | 0 | 0 | 0 | 13 | 0.0000 | 0.0000 | 0.0000 |
| TEMPORAL | 12 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |

### Temporal & Amendment Lineage Metrics

| Metric | Sample Count | Accuracy |
|---|---:|---:|
| Effective Date Extraction / Retention | 474 | 100.00% |
| Historical Point-in-Time Query (`as_of_date`) | 76 | 80.26% |
| Interval Overlap Conflict Detection | 12 | 100.00% |
| Retroactive Amendment Resolution | 13 | 100.00% |
| Amendment & Supersession Chain Tracking | 49 | 75.51% |

> **Bitemporal Scope Note:** TruthGuard persists valid-time effective_date/expiry_date and system created_at, and exposes as_of_date queries; explicit bitemporal transaction-time rollback queries are not exposed as a separate API parameter.

## 5. Temporal Conflict Graph (TCG) Quality

| Graph Metric | Value |
|---|---|
| Nodes / Edges in Graph | 4922 nodes / 31026 edges |
| Node F1 (P / R) | 0.4463 (0.2873 / 1.0000) |
| Edge F1 (P / R) | 0.3617 (0.2266 / 0.8948) |
| Forbidden-Edge False Positive Rate | 7.94% (5/63) |
| Edge Provenance Rate / Orphan Node Rate | 100.00% / 0.00% |

## 6. 8-Class Verification, Abstention, Human Review & Calibration

### Per-Class Precision / Recall / F1

| Verdict Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| `SUPPORTED` | 0.9672 | 0.9077 | 0.9365 | 65 |
| `CONTRADICTED` | 0.4444 | 0.1111 | 0.1778 | 36 |
| `PARTIALLY_SUPPORTED` | 1.0000 | 1.0000 | 1.0000 | 13 |
| `INSUFFICIENT_EVIDENCE` | 1.0000 | 1.0000 | 1.0000 | 13 |
| `AMBIGUOUS` | 0.8750 | 1.0000 | 0.9333 | 14 |
| `TEMPORALLY_INVALID` | 0.3684 | 1.0000 | 0.5385 | 14 |
| `AMENDMENT_AFFECTED` | 0.9800 | 0.9423 | 0.9608 | 52 |
| `REVIEW_REQUIRED` | 0.5667 | 0.6415 | 0.6018 | 53 |

### 8x8 Confusion Matrix (rows = gold, cols = predicted)

| Gold \\ Pred | SUPPORTED | CONTRADICTED | PARTIALLY_SUPPORTED | INSUFFICIENT_EVIDENCE | AMBIGUOUS | TEMPORALLY_INVALID | AMENDMENT_AFFECTED | REVIEW_REQUIRED |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `SUPPORTED` | 59 | 0 | 0 | 0 | 2 | 0 | 1 | 3 |
| `CONTRADICTED` | 0 | 4 | 0 | 0 | 0 | 12 | 0 | 20 |
| `PARTIALLY_SUPPORTED` | 0 | 0 | 13 | 0 | 0 | 0 | 0 | 0 |
| `INSUFFICIENT_EVIDENCE` | 0 | 0 | 0 | 13 | 0 | 0 | 0 | 0 |
| `AMBIGUOUS` | 0 | 0 | 0 | 0 | 14 | 0 | 0 | 0 |
| `TEMPORALLY_INVALID` | 0 | 0 | 0 | 0 | 0 | 14 | 0 | 0 |
| `AMENDMENT_AFFECTED` | 0 | 0 | 0 | 0 | 0 | 0 | 49 | 3 |
| `REVIEW_REQUIRED` | 2 | 5 | 0 | 0 | 0 | 12 | 0 | 34 |

### Abstention, Human Review, Grounding & Calibration

- **Abstention Precision / Recall / Specificity:** `0.8881` / `91.54%` / `88.46%`
- **Unnecessary Abstention Rate (FPR) / Missed Abstention Rate (FNR):** `11.54%` / `8.46%`
- **Human Review Enqueue Precision / Recall / F1:** `0.7603` / `89.32%` / `0.8214`
- **Fabricated Citation Rate / Evidence Traceability:** `0.00%` (0/4143) / `100.00%`
- **Calibration (`AIReasoningRecord.ai_confidence`):** Brier=`0.2292`, ECE=`0.2253` across `258` runs

## 7. Held-Out `test` Split Performance (Zero Entity Leakage)

- **Held-Out Test Cases:** `51`
- **Test 8-Class Accuracy / Macro-F1:** **74.51%** / **0.7454**
- **Test Gate Decision Alignment:** **88.24%**
- **Test Conflict F1 / FPR:** **0.8571** / **11.76%**

## 8. Ranked Root-Cause Error Analysis

- Total Incorrect Cases Analyzed: `78`

| Rank | Error Category | Count | Share |
|---:|---|---:|---:|
| 1 | `INCORRECT_TEMPORAL_INTERPRETATION` | 27 | 34.62% |
| 2 | `INCORRECT_AMENDMENT_LINEAGE` | 15 | 19.23% |
| 3 | `SEMANTIC_COMPARISON_FAILURE` | 14 | 17.95% |
| 4 | `INCORRECT_ABSTENTION` | 11 | 14.10% |
| 5 | `INCORRECT_AUTHORITY_RESOLUTION` | 5 | 6.41% |
| 6 | `INCORRECT_CLAIM_NORMALIZATION` | 4 | 5.13% |
| 7 | `API_FAILURE` | 2 | 2.56% |

### Actionable Engineering Remediation Priorities
- Prioritize INCORRECT_TEMPORAL_INTERPRETATION (27 cases)

## 9. System Latency, Throughput & Resource Profiling

- **Environment:** `{"os": "Windows 10", "python": "3.11.9", "cpu_count": 12, "database": "SQLite (isolated benchmark temp DB)", "llm_mode": "deterministic", "concurrency_workers": 2}`
- **Total Run Time:** `5244.65s`
- **Throughput:** `{"documents_processed": 500, "claims_extracted": 528, "conflicts_evaluated": 260, "docs_per_minute": 5.72, "claims_per_minute": 6.04, "conflicts_per_minute": 2.97, "failure_count": 2}`
- **Resources:** `{"peak_runner_rss_mb": 72.16, "avg_runner_rss_mb": 43.09, "avg_system_cpu_pct": 36.8}`

| Operation | Count | Mean (ms) | Median (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|
| `ai_reasoning` | 258 | 12758.63 | 11494.79 | 23457.83 | 34087.24 |
| `document_upload` | 500 | 47.14 | 39.34 | 79.33 | 229.83 |
| `end_to_end_workflow` | 8 | 7066.55 | 7070.33 | 7191.04 | 7201.47 |
| `graph_full_rebuild` | 1 | 5934.04 | 5934.04 | 5934.04 | 5934.04 |
| `graph_query` | 1 | 2353.54 | 2353.54 | 2353.54 | 2353.54 |
| `temporal_query` | 500 | 1157.88 | 1301.05 | 1600.27 | 1812.21 |
| `verification_gate` | 258 | 5363.99 | 5301.57 | 11488.59 | 16247.29 |
| `stage:AI_REASONING` | 8 | 3268.18 | 3225.22 | 3474.75 | 3533.47 |
| `stage:AMENDMENT_RESOLUTION` | 508 | 26.5 | 12.83 | 82.84 | 107.55 |
| `stage:CLAIM_EXTRACTION` | 508 | 35.99 | 32.61 | 65.99 | 80.98 |
| `stage:EVIDENCE_EXTRACTION` | 508 | 33.57 | 29.85 | 59.05 | 75.79 |
| `stage:GRAPH_SYNC` | 8 | 3625.36 | 3651.32 | 3790.37 | 3800.01 |
| `stage:HUMAN_REVIEW_ENQUEUE` | 8 | 5.82 | 5.74 | 6.96 | 6.98 |
| `stage:VERIFICATION_GATE` | 8 | 59.69 | 36.42 | 160.78 | 213.13 |

## 10. Benchmark Integrity & Known Limitations

- Executed mode: deterministic (Deterministic test mode).
- Live LLM mode (Qwen3 / Ollama / OpenAI-compatible) was NOT RUN in this execution; all verification, conflict, temporal, graph, and safety scores reflect deterministic TruthGuard rules.
- TruthGuard exposes valid-time effective_date/expiry_date and as_of_date queries; separate bitemporal transaction-time rollback queries are not exposed.
