# TruthGuard Temporal Conflict & Verification Benchmark Report

## 1. Executive Summary

- **Dataset Profile:** `standard` (`split=all`, `seed=42`)
- **Execution Mode:** `deterministic` (Concurrency: `2` workers, API: `isolated_uvicorn_temp_db`)
- **Generated At:** `2026-12-03T15:12:00.133766+00:00`
- **Evaluated Scope:** `500` documents across `260` benchmark cases
- **8-Class Verification Accuracy:** **13.85%** (`Macro-F1: 0.0876`, `Weighted-F1: 0.0651`)
- **Deterministic Gate Acceptance Rate:** **55.00%**
- **Conflict Detection F1 / FPR / FNR:** **0.6335** / 84.44% / 6.67%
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
| Ingestion | Document Type Classification Accuracy | 73.60% |
| Ingestion | OCR-Sensitive Sample Accuracy | 100.00% (14 docs) |
| Ingestion | Table Layout Extraction Rate | 100.00% (24 docs) |
| Evidence | Exact Match P / R / F1 | 0.1281 / 0.7494 / 0.2188 |
| Evidence | Relaxed Match P / R / F1 | 0.1281 / 0.7494 / 0.2188 |
| Evidence | Page Accuracy / Provenance Traceability | 100.00% / 100.00% |
| Claims | Detection Precision / Recall / F1 | 0.2415 / 0.4554 / 0.3156 |
| Claims | Subject / Predicate / Object / Unit Norm Accuracy | 1.51% / 0.00% / 70.85% / 77.39% |

## 4. Conflict Detection & Temporal / Amendment Reasoning

### Overall Conflict Metrics

- Precision: `0.4795` | Recall: `0.9333` | F1: `0.6335` | Specificity: `15.56%` | FPR: `84.44%` | FNR: `6.67%`

| Conflict Category | TP | FP | TN | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| AMBIGUOUS | 0 | 0 | 14 | 0 | 0.0000 | 0.0000 | 0.0000 |
| AMENDMENT | 13 | 25 | 0 | 0 | 0.3421 | 1.0000 | 0.5098 |
| AUTHORITY | 8 | 0 | 0 | 5 | 1.0000 | 0.6154 | 0.7619 |
| DIRECT | 24 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| NONE | 0 | 51 | 0 | 0 | 0.0000 | 0.0000 | 0.0000 |
| PARTIAL | 13 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| TEMPORAL | 12 | 0 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |

### Temporal & Amendment Lineage Metrics

| Metric | Sample Count | Accuracy |
|---|---:|---:|
| Effective Date Extraction / Retention | 474 | 100.00% |
| Historical Point-in-Time Query (`as_of_date`) | 76 | 65.79% |
| Interval Overlap Conflict Detection | 12 | 100.00% |
| Retroactive Amendment Resolution | 13 | 0.00% |
| Amendment & Supersession Chain Tracking | 49 | 0.00% |

> **Bitemporal Scope Note:** TruthGuard persists valid-time effective_date/expiry_date and system created_at, and exposes as_of_date queries; explicit bitemporal transaction-time rollback queries are not exposed as a separate API parameter.

## 5. Temporal Conflict Graph (TCG) Quality

| Graph Metric | Value |
|---|---|
| Nodes / Edges in Graph | 5390 nodes / 49172 edges |
| Node F1 (P / R) | 0.4156 (0.2623 / 1.0000) |
| Edge F1 (P / R) | 0.3176 (0.1958 / 0.8407) |
| Forbidden-Edge False Positive Rate | 0.00% (0/63) |
| Edge Provenance Rate / Orphan Node Rate | 100.00% / 0.00% |

## 6. 8-Class Verification, Abstention, Human Review & Calibration

### Per-Class Precision / Recall / F1

| Verdict Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| `SUPPORTED` | 0.0000 | 0.0000 | 0.0000 | 65 |
| `CONTRADICTED` | 0.0000 | 0.0000 | 0.0000 | 36 |
| `PARTIALLY_SUPPORTED` | 0.0000 | 0.0000 | 0.0000 | 13 |
| `INSUFFICIENT_EVIDENCE` | 0.0000 | 0.0000 | 0.0000 | 13 |
| `AMBIGUOUS` | 0.0000 | 0.0000 | 0.0000 | 14 |
| `TEMPORALLY_INVALID` | 0.3500 | 1.0000 | 0.5185 | 14 |
| `AMENDMENT_AFFECTED` | 0.0000 | 0.0000 | 0.0000 | 52 |
| `REVIEW_REQUIRED` | 0.1170 | 0.4151 | 0.1826 | 53 |

### 8x8 Confusion Matrix (rows = gold, cols = predicted)

| Gold \\ Pred | SUPPORTED | CONTRADICTED | PARTIALLY_SUPPORTED | INSUFFICIENT_EVIDENCE | AMBIGUOUS | TEMPORALLY_INVALID | AMENDMENT_AFFECTED | REVIEW_REQUIRED |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `SUPPORTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 65 |
| `CONTRADICTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 36 |
| `PARTIALLY_SUPPORTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 13 |
| `INSUFFICIENT_EVIDENCE` | 13 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `AMBIGUOUS` | 0 | 0 | 0 | 0 | 0 | 14 | 0 | 0 |
| `TEMPORALLY_INVALID` | 0 | 0 | 0 | 0 | 0 | 14 | 0 | 0 |
| `AMENDMENT_AFFECTED` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 52 |
| `REVIEW_REQUIRED` | 11 | 0 | 0 | 0 | 8 | 12 | 0 | 22 |

### Abstention, Human Review, Grounding & Calibration

- **Abstention Precision / Recall / Specificity:** `0.4492` / `81.54%` / `0.00%`
- **Unnecessary Abstention Rate (FPR) / Missed Abstention Rate (FNR):** `100.00%` / `18.46%`
- **Human Review Enqueue Precision / Recall / F1:** `0.3898` / `89.32%` / `0.5428`
- **Fabricated Citation Rate / Evidence Traceability:** `0.00%` (0/3804) / `100.00%`
- **Calibration (`AIReasoningRecord.ai_confidence`):** Brier=`0.2715`, ECE=`0.3882` across `260` runs

## 7. Held-Out `test` Split Performance (Zero Entity Leakage)

- **Held-Out Test Cases:** `51`
- **Test 8-Class Accuracy / Macro-F1:** **11.76%** / **0.0788**
- **Test Gate Decision Alignment:** **54.90%**
- **Test Conflict F1 / FPR:** **0.6000** / **82.35%**

## 8. Ranked Root-Cause Error Analysis

- Total Incorrect Cases Analyzed: `238`

| Rank | Error Category | Count | Share |
|---:|---|---:|---:|
| 1 | `INCORRECT_ABSTENTION` | 90 | 37.82% |
| 2 | `INCORRECT_AMENDMENT_LINEAGE` | 64 | 26.89% |
| 3 | `INCORRECT_TEMPORAL_INTERPRETATION` | 38 | 15.97% |
| 4 | `SEMANTIC_COMPARISON_FAILURE` | 34 | 14.29% |
| 5 | `INCORRECT_CLAIM_NORMALIZATION` | 7 | 2.94% |
| 6 | `INCORRECT_AUTHORITY_RESOLUTION` | 5 | 2.10% |

### Actionable Engineering Remediation Priorities
- Prioritize INCORRECT_ABSTENTION (90 cases)

## 9. System Latency, Throughput & Resource Profiling

- **Environment:** `{"os": "Windows 10", "python": "3.11.9", "cpu_count": 12, "database": "SQLite (isolated benchmark temp DB)", "llm_mode": "deterministic", "concurrency_workers": 2}`
- **Total Run Time:** `977.33s`
- **Throughput:** `{"documents_processed": 500, "claims_extracted": 824, "conflicts_evaluated": 260, "docs_per_minute": 30.7, "claims_per_minute": 50.59, "conflicts_per_minute": 15.96, "failure_count": 0}`
- **Resources:** `{"peak_runner_rss_mb": 87.3, "avg_runner_rss_mb": 64.28, "avg_system_cpu_pct": 25.95}`

| Operation | Count | Mean (ms) | Median (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|
| `ai_reasoning` | 260 | 3801.32 | 3485.36 | 8590.56 | 10907.72 |
| `document_upload` | 500 | 39.12 | 32.66 | 61.83 | 186.05 |
| `end_to_end_workflow` | 8 | 4607.29 | 4462.1 | 5406.44 | 5752.93 |
| `graph_full_rebuild` | 2 | 3233.86 | 3233.86 | 3344.74 | 3354.6 |
| `graph_query` | 1 | 1783.76 | 1783.76 | 1783.76 | 1783.76 |
| `temporal_query` | 500 | 278.25 | 256.87 | 368.96 | 387.34 |
| `verification_gate` | 260 | 1858.61 | 1677.83 | 5065.02 | 6116.4 |
| `stage:AI_REASONING` | 8 | 1302.86 | 1279.97 | 1662.0 | 1797.46 |
| `stage:AMENDMENT_RESOLUTION` | 508 | 12.1 | 10.21 | 18.99 | 43.15 |
| `stage:CLAIM_EXTRACTION` | 508 | 32.69 | 29.26 | 56.38 | 67.07 |
| `stage:EVIDENCE_EXTRACTION` | 508 | 28.76 | 25.24 | 51.49 | 71.13 |
| `stage:GRAPH_SYNC` | 8 | 3165.67 | 3068.12 | 3672.01 | 3855.83 |
| `stage:HUMAN_REVIEW_ENQUEUE` | 8 | 5.54 | 5.43 | 6.3 | 6.34 |
| `stage:VERIFICATION_GATE` | 8 | 28.8 | 26.8 | 40.89 | 44.96 |

### Concurrency Scaling Comparison

| Workers | Docs | Elapsed (s) | Docs/min | Failures |
|---:|---:|---:|---:|---:|
| 1 | 12 | 11.102 | 64.85 | 0 |
| 2 | 12 | 6.24 | 115.39 | 0 |
| 4 | 12 | 6.281 | 114.63 | 0 |

## 10. Benchmark Integrity & Known Limitations

- Executed mode: deterministic (Deterministic test mode).
- Live LLM mode (Qwen3 / Ollama / OpenAI-compatible) was NOT RUN in this execution; all verification, conflict, temporal, graph, and safety scores reflect deterministic TruthGuard rules.
- TruthGuard exposes valid-time effective_date/expiry_date and as_of_date queries; separate bitemporal transaction-time rollback queries are not exposed.
