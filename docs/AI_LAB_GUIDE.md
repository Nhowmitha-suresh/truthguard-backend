# TruthGuard AI Training, Model Registry & Explainability Lab Guide

TruthGuard's AI Lab connects QLoRA fine-tuning, controlled model governance, benchmark evaluation, and transparent step-by-step decision explainability directly to TruthGuard's deterministic verification and Graph RAG stack.

---

## 1. Routes Overview

| Route | Purpose | Who Should Use It |
| --- | --- | --- |
| `/ai-lab/training` | **AI Training Studio**: real hardware diagnostics, synthetic/JSONL dataset preparation, data-leakage validation, QLoRA configuration, dry-run validation, Cloud GPU script export, and live job telemetry. | ML Engineers & Policy Analysts (`ANALYST` / `ADMIN`) |
| `/ai-lab/models` | **Model Registry & Deployment**: distinguishes original pre-trained `qwen3:8b` from fine-tuned adapters, blocks promoting unevaluated weights, exports validated Ollama `Modelfile` tags, and provides one-click rollback. | Administrators (`ADMIN` for deploy/rollback) |
| `/ai-lab/explainability` (`/ai-lab/explainability/:executionId`) | **Explainable AI Decision Explorer**: Beginner Mode vs Technical Mode toggle, interactive 13-stage Decision Flow Graph, Hybrid RAG signal charts, categorized evidence, side-by-side claim comparison, bitemporal dates, authority precedence, and abstention checks. | All Users (`VIEWER`+), Auditors & Compliance Reviewers |
| `/ai-lab/evaluation` | **Model Evaluation & Comparison Lab**: runs held-out test evaluations comparing Pre-trained `qwen3:8b` vs fine-tuned candidates across 10 accuracy, abstention, citation, and JSON metrics. | Analysts & ML Engineers |

---

## 2. How QLoRA Fine-Tuning Works (Plain English)

1. **Base Model Preserved (`Qwen3 8B`)**: The pre-trained general AI already understands language, but is never overwritten.
2. **Curated Qwen3 Chat JSONL**: Training examples across all 9 TruthGuard domains (`CLAIM_EXTRACTION`, `CLAIM_NORMALISATION`, `AMENDMENT_DETECTION`, `CONFLICT_CLASSIFICATION`, `TEMPORAL_REASONING`, `AUTHORITY_INTERPRETATION`, `EVIDENCE_GROUNDED_ANSWERING`, `ABSTENTION`, `STRUCTURED_OUTPUT_GENERATION`) teach strict evidence grounding and abstention when proof is incomplete.
3. **QLoRA Adapters**: Rather than modifying all 8B parameters, 4-bit NF4 base quantization plus tiny low-rank adapter matrices (`peft` + `trl` `SFTTrainer`) adapt behavior efficiently.
4. **Leakage & Privacy Protection**:
   - Any row tagged `benchmark_split: "test"` is blocked from training.
   - Confidential or uploaded organizational datasets require explicit `org_data_approved: true` confirmation.
   - Near-duplicate groups are split deterministically so the same policy never spans train and test.
5. **CPU / No-GPU Hosts**: If CUDA or required packages (`peft`, `trl`, `bitsandbytes`) are absent, the studio reports `NOT_READY` honestly, refuses fake training runs, and exports a ready-to-run **Cloud GPU QLoRA Python bundle** (`GET /api/v1/ai-lab/training/jobs/{job_id}/cloud-bundle`).

---

## 3. Reading the Explainable AI Decision Explorer

Every verification run (`VerificationRecord`) or AI reasoning trace (`AIReasoningRecord`) generates a 13-stage persisted `DecisionTrace`:

1. **Beginner Mode** explains each stage in everyday language without ML jargon (e.g., *"How closely the meaning matches"*, *"Why the system held back from guessing"*).
2. **Technical Mode** exposes exact backend service names (`reasoning_context.py`, `claim_comparison.py`, `temporal_reasoning.py`, `authority.py`, `abstention_gate.py`), configured Hybrid RAG weights (`semantic 0.40`, `keyword BM25 0.20`, `graph 0.15`, `authority 0.15`, `temporal 0.10`), per-passage scores, and structured JSON inputs/outputs.
3. **Safety Boundary**: The LLM cannot override deterministic provenance validation, prompt-injection isolation, temporal validity gates, or abstention safeguards.

---

## 4. Database & API Verification Commands

Run backend migration and full backend + frontend verification from Windows PowerShell:

```powershell
# Backend Alembic check + pytest + ruff
cd C:\Users\Lenovo\Desktop\VIRTUSA\backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m pytest tests -q
..\.venv\Scripts\ruff.exe check app training tests
..\.venv\Scripts\ruff.exe format --check app training tests

# Frontend typecheck, unit tests & production bundle
cd C:\Users\Lenovo\Desktop\VIRTUSA\frontend
npx tsc --noEmit
npm run test
npm run build
```
