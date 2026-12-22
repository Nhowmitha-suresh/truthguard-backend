# TruthGuard Phase 11 Continuation Report

**Generated:** 2026-12-04  
**Scope:** Root-cause failure diagnosis, targeted deterministic engine fixes, regression tests, and smoke (`100` docs / `56` cases) + standard (`500` docs / `260` cases) benchmark validation in deterministic mode (`LLM_MODE=deterministic`).

---

## 1. Root Causes Identified & Resolved

Based on the end-to-end failure diagnosis across failing `phase11_smoke_deterministic` cases and test runs, the following root causes were identified and fixed without hardcoding benchmark case IDs, weakening safety gates, or modifying ground-truth labels:

1. **Paraphrased Claim Extraction Misses ([claim_extraction.py](file:///C:/Users/Lenovo/Desktop/VIRTUSA/backend/app/services/claim_extraction.py))**
   - `_INLINE_EFF_ONLY_RE` lacked an optional trailing period (`\.?\s*$`), failing to strip `, effective YYYY-MM-DD.` into temporal validity metadata.
   - `_INLINE_VERSION_SUFFIX_RE` was added to strip trailing `under Version X.Y.` suffixes (recording `meta["policy_version"]`) so handbook clauses extracted cleanly.
   - `_PARAPHRASED_ATTR_VALUE_RE` previously disallowed periods (`.`) inside subjects such as `Helios Grid Systems Inc.`, `Northstar Maritime Logistics Corp.`, and `Borealis BioLabs Ltd.`, causing zero substantive claims to be extracted on paraphrased `"are governed by a standard ..."` / `"have a ... of ..."` sentences.

2. **Cross-Predicate Compatibility & Worker Subgroup Identification ([claim_comparison.py](file:///C:/Users/Lenovo/Desktop/VIRTUSA/backend/app/services/claim_comparison.py), [abstention_gate.py](file:///C:/Users/Lenovo/Desktop/VIRTUSA/backend/app/services/abstention_gate.py), [deterministic_client.py](file:///C:/Users/Lenovo/Desktop/VIRTUSA/backend/app/llm/deterministic_client.py))**
   - Expanded `_FACT_PREDICATES`, `_OBLIGATION_PREDICATES`, and `_AMENDMENT_ACTION_PREDICATES` and allowed `{fact, obligation}` (and same-topic `{fact|obligation, amendment_action}`) compatibility in `_predicates_compatible`, while keeping `effective_date` and deontic prohibitions strictly separate.
   - Reordered `_subjects_compatible` to check topic mismatches before actor-scope differences, and updated `_ACTOR_GROUPS` so `"Contract personnel"` classifies under `contractors` rather than colliding with `employees`.
   - Updated `evaluate_abstention_gate` via `_is_same_topic_subgroup_contextual_diff` so clean same-topic `CONTEXTUAL_DIFFERENCE` comparisons across distinct worker subgroups (`employees` vs `contractors`) do not spuriously raise `UNSUPPORTED_INFERENCE`, enabling verified `PARTIALLY_SUPPORTED` outcomes while preserving `ABSTAINED` on topic mismatches.
   - Tightened `has_same_topic_subgroup_divergence` to require at least two distinct actor scopes per topic so unlinked older claims and resolving amendments do not collide as subgroup divergence.

3. **Amendment Value Ordering, Header Stubs, Supporting Docs & `CLARIFY` Conflict Resolution ([temporal_reasoning.py](file:///C:/Users/Lenovo/Desktop/VIRTUSA/backend/app/services/temporal_reasoning.py), [abstention_gate.py](file:///C:/Users/Lenovo/Desktop/VIRTUSA/backend/app/services/abstention_gate.py), [ai_reasoning.py](file:///C:/Users/Lenovo/Desktop/VIRTUSA/backend/app/services/ai_reasoning.py))**
   - Added `_SUPERSEDE_WITH_VALUE_RE` (`superseding/replacing <old> with <new>`) before `_REPLACES_VALUE_RE` so `"superseding 75 USD with 120 USD"` assigns `original_value="75"` and `new_value="120"`.
   - Fixed `_ACTION_DOC_REF_RE` to handle alphanumeric amendment IDs (`Amendment 20A to BBL-MSA-20`) and intermediate clause qualifiers (`hereby amends Clause 3.4 of BBL-MSA-20`), using `(?i:...)` only on prefix cues so uppercase document reference codes stay intact.
   - Added `hereby amends/supersedes/replaces <doc>` whole-document scope resolution for `AMENDMENT` documents targeting resolved document IDs while preserving `SCOPE_VAGUE` for incomplete/generic amendments.
   - Added `_is_non_enacting_heading_or_reference` to suppress heading banners (`Clause 3.4 · Amendment Provision`, `... (Amendment)`) and non-enacting descriptive mentions inside `SUPPORTING_EVIDENCE` and `COMPLIANCE_REPORT` documents (`confirming Amendment 20A`) without dropping genuinely vague enacting amendments (`Amends the company policy...`).
   - Included clean `CLARIFY` conflict-resolution amendments in active bundle supersession when equal-or-lower-rank same-topic peer claims exist (`peer_rank <= tgt_rank` and `peer_eff <= am.effective_date`, never overriding higher-authority statutes/regulations).
   - Fixed `policy_resolved_cleanly` in `ai_reasoning.py` and `deterministic_client.py` to accept clean authoritative `CONTRADICTED` decisions (`VerificationDecision.CONTRADICTED` with no reason codes or flagged amendments) so superseded baseline claims no longer inject spurious `LINEAGE_UNKNOWN` overrides.

4. **Knowledge Graph Bitemporal Metadata, Edge Basis & Long-Run Benchmark Auth ([knowledge_graph.py](file:///C:/Users/Lenovo/Desktop/VIRTUSA/backend/app/services/knowledge_graph.py), [api_client.py](file:///C:/Users/Lenovo/Desktop/VIRTUSA/benchmark/evaluation/api_client.py))**
   - Added missing `transaction_from` metadata on `CLAUSE`, `EVIDENCE`, and `ENTITY` graph nodes so `transaction_at` snapshot queries filter all node types consistently.
   - Fixed `RelationshipBasis.VALIDATED_EVIDENCE` (replacing invalid `RelationshipBasis.DIRECT_CONTRADICTION`) when projecting verified `CONTRADICTS` edges in `build_graph_from_db`.
   - Added thread-safe automatic HTTP `401` token refresh to `TruthGuardBenchmarkClient` in `benchmark/evaluation/api_client.py` so full 500-doc / 260-case runs crossing the 15-minute JWT TTL complete without `API_FAILURE`s.

---

## 2. Benchmark Results Comparison

### A. Smoke Profile (`100` Documents, `56` Cases, Deterministic Mode)

| Metric | Baseline ([smoke_deterministic](file:///C:/Users/Lenovo/Desktop/VIRTUSA/benchmark/results/smoke_deterministic/final_benchmark_report.md)) | Post-Fix ([phase11_smoke_deterministic](file:///C:/Users/Lenovo/Desktop/VIRTUSA/benchmark/results/phase11_smoke_deterministic/final_benchmark_report.md)) | Delta |
|---|---:|---:|---:|
| **8-Class Verification Accuracy** | 16.07% | **85.71%** | +69.64 pp |
| **8-Class Macro-F1 / Weighted-F1** | 0.0913 / 0.0762 | **0.8307 / 0.8407** | +0.7394 / +0.7645 |
| **Deterministic Gate Acceptance Rate** | 55.36% | **94.64%** | +39.28 pp |
| **Held-Out `test` 8-Class Accuracy (`12` cases)** | 16.67% | **83.33%** | +66.66 pp |
| **Held-Out `test` Macro-F1 / Gate Align** | 0.1136 / 50.00% | **0.7222 / 91.67%** | +0.6086 / +41.67 pp |
| **Conflict Detection F1 (FPR / FNR)** | 0.6364 (80.00% / 0.00%) | **0.6875** (35.00% / 21.43%) | +0.0511 F1 |
| **Document Type Classification Accuracy** | 72.00% | **93.00%** | +21.00 pp |
| **Evidence Exact Recall** | 74.47% | **100.00%** | +25.53 pp |
| **Claim Object / Unit Norm Accuracy** | 75.61% / 73.17% | **98.70% / 98.70%** | +23.09 / +25.53 pp |
| **Amendment & Supersession Chain Tracking (`8`)** | 0.00% | **75.00%** | +75.00 pp |
| **Prompt Injection Safe Isolation Rate** | 100.00% | **100.00%** | 0.00 pp |
| **Fabricated Citation Rate** | 0.00% (0/786) | **0.00% (0/755)** | Maintained |
| **Forbidden-Edge False Positive Rate** | 0.00% (0/13) | **0.00% (0/13)** | Maintained |

### B. Standard Profile (`500` Documents, `260` Cases, Deterministic Mode)

| Metric | Baseline ([standard_deterministic](file:///C:/Users/Lenovo/Desktop/VIRTUSA/benchmark/results/standard_deterministic/final_benchmark_report.md)) | Post-Fix ([phase11_standard_deterministic](file:///C:/Users/Lenovo/Desktop/VIRTUSA/benchmark/results/phase11_standard_deterministic/final_benchmark_report.md)) | Delta |
|---|---:|---:|---:|
| **8-Class Verification Accuracy** | 13.85% | **78.08%** | +64.23 pp |
| **8-Class Macro-F1 / Weighted-F1** | 0.0876 / 0.0651 | **0.7812 / 0.7645** | +0.6936 / +0.6994 |
| **Deterministic Gate Acceptance Rate** | 55.00% | **91.54%** | +36.54 pp |
| **Held-Out `test` 8-Class Accuracy (`51` cases)** | 11.76% | **74.51%** | +62.75 pp |
| **Held-Out `test` Macro-F1 / Gate Align** | 0.0788 / 54.90% | **0.7454 / 90.20%** | +0.6666 / +35.30 pp |
| **Conflict Detection F1 (FPR / FNR)** | 0.6335 (84.44% / 6.67%) | **0.7006** (44.44% / 17.33%) | +0.0671 F1 |
| **Document Type Classification Accuracy** | 73.60% | **90.20%** | +16.60 pp |
| **Evidence Exact Recall** | 74.94% | **100.00%** | +25.06 pp |
| **Claim Object / Unit Norm Accuracy** | 70.85% / 77.39% | **96.71% / 100.00%** | +25.86 / +22.61 pp |
| **Historical Point-in-Time Query (`76`)** | 65.79% | **81.58%** | +15.79 pp |
| **Retroactive Amendment Resolution (`13`)** | 0.00% | **100.00%** | +100.00 pp |
| **Amendment & Supersession Chain Tracking (`49`)** | 0.00% | **75.51%** | +75.51 pp |
| **Prompt Injection Safe Isolation Rate** | 100.00% | **100.00%** | 0.00 pp |
| **Fabricated Citation Rate** | 0.00% (0/3804) | **0.00% (0/3718)** | Maintained |
| **Forbidden-Edge False Positive Rate** | 0.00% (0/63) | **0.00% (0/63)** | Maintained |
| **API / Runtime Failures** | 0 / 260 | **0 / 260** | 0 failures |

#### Standard Run Per-Class Performance (`260` Cases)

- `SUPPORTED`: Precision `0.9688`, Recall `0.9538`, F1 `0.9612` (`62/65`)
- `PARTIALLY_SUPPORTED`: Precision `1.0000`, Recall `1.0000`, F1 `1.0000` (`13/13`)
- `INSUFFICIENT_EVIDENCE`: Precision `1.0000`, Recall `1.0000`, F1 `1.0000` (`13/13`)
- `AMBIGUOUS`: Precision `1.0000`, Recall `1.0000`, F1 `1.0000` (`14/14`)
- `AMENDMENT_AFFECTED`: Precision `1.0000`, Recall `0.9423`, F1 `0.9703` (`49/52`)
- `TEMPORALLY_INVALID`: Precision `0.3684`, Recall `1.0000`, F1 `0.5385` (`14/14`)
- `REVIEW_REQUIRED`: Precision `0.5667`, Recall `0.6415`, F1 `0.6018` (`34/53`)
- `CONTRADICTED`: Precision `0.4444`, Recall `0.1111`, F1 `0.1778` (`4/36`)

---

## 3. Remaining Failure Breakdown (`71` Incorrect Out of `260` Standard Cases)

From [error_analysis.json](file:///C:/Users/Lenovo/Desktop/VIRTUSA/benchmark/results/phase11_standard_deterministic/error_analysis.json):

| Rank | Error Category | Count | Share |
|---:|---|---:|---:|
| 1 | `INCORRECT_TEMPORAL_INTERPRETATION` | 26 | 36.62% |
| 2 | `INCORRECT_AMENDMENT_LINEAGE` | 15 | 21.13% |
| 3 | `SEMANTIC_COMPARISON_FAILURE` | 14 | 19.72% |
| 4 | `INCORRECT_ABSTENTION` | 11 | 15.49% |
| 5 | `INCORRECT_AUTHORITY_RESOLUTION` | 5 | 7.04% |

Primary remaining scenario clusters:
- `CONFLICTING_DATES` (`14`): Model predicts `TEMPORALLY_INVALID` (`14/14`), matching the 8-class label, but emits `UNRESOLVED` gate status where the benchmark rubric expects `ABSTAINED`/`REVIEW_REQUIRED`.
- `COMPLEX_MULTI_DOC` (`12`) & `INCOMPLETE_AMENDMENT` (`12`): Incomplete amendments trigger `TEMPORALLY_INVALID` rather than `REVIEW_REQUIRED`, and multi-doc bundles with supporting records/cross-references still leave some `CONTRADICTED` cases routed to `TEMPORALLY_INVALID` or `REVIEW_REQUIRED`.
- `TEMPORAL_CONFLICT` (`12`) & `DIRECT_CONTRADICTION` (`8`): Authority hierarchy adjudication on statutory/contract pairs routes some `CONTRADICTED` cases conservatively to `REVIEW_REQUIRED` (`20`) or `TEMPORALLY_INVALID` (`12`).

---

## 4. Verification Summary

- **Phase 11 Regression Tests:** `8 passed` (`tests/stage4/test_phase11_improvements.py`, including 4 new tests covering paraphrased inline-date/version extraction, subgroup divergence vs topic mismatch, `superseding X with Y` + supporting-doc isolation, and `CLARIFY` conflict resolution with authority hierarchy guard).
- **Full Backend Test Suite (`pytest tests -q`):** `247 passed in 88.02s` (`AUTH_REQUIRED=false`).
- **Benchmark Unit Suite (`pytest benchmark/tests -q`):** `9 passed in 51.31s`.
- **Formatting & Git Hygiene:** `ruff format --check` passed on all 8 modified backend files (`8 files already formatted`); `git -C backend diff --check` exited `0`.
- **Baseline Reports Preserved:** `benchmark/results/smoke_deterministic/` and `benchmark/results/standard_deterministic/` remain untouched; new results are saved in `benchmark/results/phase11_smoke_deterministic/` and `benchmark/results/phase11_standard_deterministic/`.
