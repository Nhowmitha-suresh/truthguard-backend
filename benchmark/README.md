# TruthGuard Temporal Conflict & Verification Benchmark Suite

Reproducible synthetic corpus generator, integrity validator, and live HTTP API evaluation harness for **TruthGuard**.

## 1. Directory Layout

```text
benchmark/
  generator/
    config.py         # Dataset profiles (smoke/standard/stress), splits, 20 scenarios, 8-class enum
    entities.py       # Leakage-free entity pools across dev (60%), validation (20%), test (20%)
    temporal.py       # Valid-time interval, overlap, and point-in-time helpers
    graph_labels.py   # Temporal Conflict Graph (TCG) expected nodes, positive edges, FORBIDDEN edges
    documents.py      # PyMuPDF multi-page/table PDF, Pillow scanned OCR PDF, DOCX, TXT renderers
    ground_truth.py   # Independent gold annotation dataclasses
    scenarios.py      # Domain scenario builders across all 20 required verification/conflict classes
    generate.py       # Deterministic corpus CLI (seed-controlled)
  evaluation/
    api_client.py     # Thread-safe JWT HTTP client + IsolatedServerManager (temp SQLite + Uvicorn)
    metrics_core.py   # Confusion matrix, binary P/R/F1/FPR/FNR, multiclass macro/weighted F1
    extraction_metrics.py
    evidence_metrics.py
    claim_metrics.py
    conflict_metrics.py
    temporal_metrics.py
    graph_metrics.py
    verification_metrics.py
    calibration.py    # Brier score & Expected Calibration Error (ECE)
    error_analysis.py # 15 failure categories + ranked root causes
    performance.py    # Latency percentiles, RSS/CPU sampling, concurrency scaling
    reports.py        # Exports all 10 machine & human report files (JSON, CSV, MD, PDF)
    runner.py         # End-to-end HTTP evaluation CLI
  tests/              # Automated unit tests for generator, labels, metrics, splits & temporal logic
  validate.py         # Manifest/gold integrity, file parsing & zero-leakage validator
  datasets/           # Generated synthetic datasets (`smoke`, `standard`, `stress`)
  results/            # Generated benchmark reports (`smoke_deterministic`, `standard_deterministic`, ...)
```

## 2. Dataset Profiles & Splits

| Profile | Documents | Splits (`dev`/`validation`/`test`) | Scenario Coverage |
|---|---:|---|---|
| `smoke` | 100 | 60 / 20 / 20 | All 20 scenarios, PDF + DOCX + TXT, 56 cases |
| `standard` | 500 | 300 / 100 / 100 | All 20 scenarios + scaled noise & difficulty tiers |
| `stress` | 2,000 | 1,200 / 400 / 400 | High-volume retrieval, graph rebuild & scalability |

- **Zero Entity Leakage:** Organizations (`dev`, `validation`, `test`) live in strictly disjoint entity pools.
- **No Label Leakage:** `manifest.json` contains only files and case metadata (`case_id`, `split`, `query`, `as_of_date`, `document_ids`); ground truth lives strictly in `gold_labels.json`.

## 3. Quick Commands

Run from repository root (`C:\Users\Lenovo\Desktop\VIRTUSA`):

```powershell
# 1. Generate and validate datasets
python -m benchmark.generator.generate --profile smoke --seed 42
python -m benchmark.validate --profile smoke

python -m benchmark.generator.generate --profile standard --seed 42
python -m benchmark.validate --profile standard

python -m benchmark.generator.generate --profile stress --seed 42
python -m benchmark.validate --profile stress

# 2. Run isolated end-to-end benchmark (launches ephemeral Uvicorn + fresh temp SQLite DB)
python -m benchmark.evaluation.runner --profile smoke --isolated --performance --concurrency 2
python -m benchmark.evaluation.runner --profile standard --isolated --performance --concurrency 4

# 3. Run benchmark against an existing external server (never deletes DB/files without --cleanup --confirm-delete)
python -m benchmark.evaluation.runner --profile smoke --api-url http://127.0.0.1:8000

# 4. Run live LLM mode when Ollama / OpenAI-compatible server is available
python -m benchmark.evaluation.runner --profile smoke --isolated --llm-mode live --llm-base-url http://localhost:11434/v1 --llm-model qwen3:8b

# 5. Run benchmark suite unit tests
pytest benchmark/tests -v
```

## 4. Metric Definitions & Honest Scope Notes

- **Evidence Matching:** Reported in both *Exact Match* (normalized substring/equality inside matching document) and *Relaxed Match* (token Jaccard `>= 0.45` or substring overlap on matching document), alongside provenance (`document_id`, `version_id`, `chunk_id`) and page/clause attribution.
- **8-Class Verification vs. Deterministic Gate:**
  - `AIReasoningRecord.classification` provides the 8 fine-grained benchmark classes (`SUPPORTED`, `CONTRADICTED`, `PARTIALLY_SUPPORTED`, `INSUFFICIENT_EVIDENCE`, `AMBIGUOUS`, `TEMPORALLY_INVALID`, `AMENDMENT_AFFECTED`, `REVIEW_REQUIRED`).
  - `VerificationRecordResponse.decision` enforces the 4-state deterministic abstention gate (`VERIFIED`, `CONTRADICTED`, `PARTIALLY_SUPPORTED`, `ABSTAINED`, `HUMAN_REVIEW_REQUIRED`). Both are scored independently.
- **Bitemporal Scope:** TruthGuard models valid-time intervals (`effective_date`, `expiry_date`, `as_of_date`) and stores `created_at`, but does not expose a separate transaction-time rollback parameter. Reports explicitly note this scope boundary.
- **Safe Cleanup:** Isolated mode destroys its temporary SQLite database and directories upon exit without touching `backend/data/`. External runs require both `--cleanup` and `--confirm-delete` to soft-archive uploaded benchmark records.
