# TRUTHGUARD Architecture Decision Records (ADRs)

## ADR-001: Workspace Root Layout
- **Decision:** Place `backend/`, `frontend/`, `data/`, `evaluation/`, `scripts/`, `docs/`, `Makefile`, `.env.example`, and `docker-compose.yml` directly under the repository root (`c:\Users\Lenovo\Desktop\VIRTUSA`).
- **Rationale:** Matches standard single-repo multi-component Docker/CI workflows without redundant nesting.

## ADR-002: Strict Separation of LLM Proposals and Deterministic Decisions
- **Decision:** Define `LLMClientProtocol` returning schema-validated Pydantic proposals (`ClaimProposalList`, `AmendmentProposalList`, `CriticNotes`, `ExplanationDraft`) while isolating all binding decisions (`decide()`, citation validation, temporal resolution, authority ranking) in pure deterministic Python modules.
- **Rationale:** Ensures an LLM cannot hallucinate citations, override missing-date/authority rules, or succumb to prompt injection in uploaded documents.

## ADR-003: Honest Dual Execution Mode (`live` vs `deterministic`)
- **Decision:** Provide `LiveQwenClient` (OpenAI-compatible endpoint for Qwen3 via vLLM/Ollama/hosted API) and `DeterministicRuleClient` behind the same `LLMClientProtocol`, surfacing `"Live LLM"` or `"Deterministic test mode"` in every response and health check.
- **Rationale:** Enables reproducible, offline automated testing and demonstration without mislabeling rule-based heuristics as LLM inference.

## ADR-004: Staged Creation of Modules (No Empty Placeholders)
- **Decision:** Create backend subpackages strictly in the stage where they receive real, tested implementation, starting with `schemas/`, `llm/`, `api/health.py`, `config.py`, `exceptions.py`, `logging_config.py`, and `main.py` in Stage 0.
- **Rationale:** Enforces the non-negotiable engineering rule against creating empty placeholder files.
