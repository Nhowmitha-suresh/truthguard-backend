# TRUTHGUARD Technical Contracts

**Core Philosophy:** Evidence before answers.  
**Architectural Principle:** *The LLM proposes. Deterministic Python decides.*

---

## 1. Decision & Outcome Contracts

### 1.1 Verification Decisions (`VerificationDecision`)

| Decision | Meaning |
|---|---|
| `VERIFIED` | Sufficient, valid, temporally applicable, authoritative, verbatim-backed evidence agrees on the claim with no unresolved conflicts or triggered abstention gates. |
| `CONTRADICTED` | Valid, authoritative evidence directly contradicts the queried proposition or reveals irreconcilable conflicting claims of known authority without abstention blockers—Wait: unresolved authority conflicts must route to `ABSTAINED` / `HUMAN_REVIEW_REQUIRED`; `CONTRADICTED` applies when a specific queried assertion is refuted by higher/authoritative valid evidence. |
| `PARTIALLY_SUPPORTED` | Some material aspects of the query are supported by valid evidence, while non-blocking secondary aspects lack evidence (never used when a core claim lacks support or fails citation checks). |
| `UNRESOLVED` | Evidence exists and is cited, but cannot be conclusively resolved deterministically without additional context or human judgment. |
| `ABSTAINED` | Hard abstention gate triggered (e.g., `NO_EVIDENCE`, `INVALID_CITATION`, `DATE_UNRESOLVED`, `AUTHORITY_UNKNOWN`, `CRITICAL_CONFLICT_UNRESOLVED`, `MAX_ITERATIONS_REACHED`). |
| `HUMAN_REVIEW_REQUIRED` | Decision requires mandatory human review overlay (e.g., `AMENDMENT_SCOPE_AMBIGUOUS`, `MULTI_AUTHORITY_CONFLICT`, `CRITICAL_CONFLICT_UNRESOLVED`, `INJECTION_SUSPECTED`). |

### 1.2 Execution Mode Display Labels (`ExecutionMode`)

| Internal Enum | Environment `LLM_MODE` | Required UI / API Display Label |
|---|---|---|
| `LIVE_LLM` | `live` | `Live LLM` |
| `DETERMINISTIC` | `deterministic` | `Deterministic test mode` |

Deterministic rule-based processing MUST NEVER be labeled as LLM inference.

---

## 2. Document & Claim Contracts

### 2.1 Document Types (`DocumentType`)

- `ORIGINAL_POLICY`
- `AMENDMENT`
- `CONTRACT`
- `EMPLOYEE_RECORD`
- `REGULATORY`
- `COMPLIANCE_REPORT`
- `SUPPORTING_EVIDENCE`
- `UNKNOWN` (mandatory fallback when classification confidence < `CLASSIFICATION_CONFIDENCE_THRESHOLD`)

### 2.2 Authority Hierarchy (Deterministic)

Higher rank prevails only when an explicit, validated authority/amendment/supersession relationship exists; an `UNKNOWN` or unverified source can NEVER override an authoritative policy, and conflicting sources with equal or unlinked authority trigger `MULTI_AUTHORITY_CONFLICT` / `AUTHORITY_UNKNOWN` rather than silent selection.

1. `REGULATORY` (rank 70)
2. `AMENDMENT` (rank 60 — applies ONLY to its explicitly validated target document, clause, and effective date range)
3. `ORIGINAL_POLICY` (rank 50)
4. `CONTRACT` (rank 40)
5. `COMPLIANCE_REPORT` (rank 30)
6. `EMPLOYEE_RECORD` (rank 20)
7. `SUPPORTING_EVIDENCE` (rank 10)
8. `UNKNOWN` (rank 0 — non-authoritative)

### 2.3 Claim Comparison Types (`ComparisonType`)

1. `EXACT_AGREEMENT`
2. `SEMANTIC_AGREEMENT`
3. `DIRECT_CONTRADICTION`
4. `PARTIAL_CONTRADICTION`
5. `MISSING_INFORMATION`
6. `CONTEXTUAL_DIFFERENCE`
7. `UNRESOLVED_AMBIGUITY`

**Invariants:**
- Claims about different `(entity, attribute)` pairs MUST NOT be classified as contradictions.
- Claims from non-overlapping validity periods MUST NOT automatically be classified as contradictions.
- Supporting text for any extracted claim MUST be a verbatim substring of the source chunk; otherwise the claim is rejected before verification.

---

## 3. Amendment & Temporal Contracts

### 3.1 Operations (`AmendmentOperation`)

- `ADD`
- `MODIFY`
- `REPLACE`
- `DELETE`
- `SUPERSEDE`
- `CLARIFY`

### 3.2 Ambiguity Flags (`AmendmentFlag`)

- `TARGET_UNRESOLVED`
- `SCOPE_VAGUE`
- `DATE_MISSING`
- `AUTHORITY_UNLINKED`
- `CONFLICTING_SAME_DATE`

### 3.3 Temporal Resolution Invariants

1. Source documents and historical versions are immutable.
2. Partial amendments modify ONLY their explicitly targeted `(document, clause)` and preserve all unaffected clauses.
3. Missing effective date -> amendment is NOT silently applied (`DATE_MISSING`).
4. Query date earlier than original document effective date -> MUST NOT fall back to a later value (`ABSTAINED` / `DATE_UNRESOLVED` or `NO_EVIDENCE`).
5. Two conflicting amendments targeting the same clause on the same effective date -> `CONFLICTING_SAME_DATE` -> unresolved conflict / human review.

---

## 4. Knowledge Graph & Hybrid Retrieval Contracts

### 4.1 NetworkX Graph

- **Node types:** `DOCUMENT`, `VERSION`, `AMENDMENT`, `CLAUSE`, `CLAIM`, `ENTITY`, `EVIDENCE`, `VERIFICATION_RESULT`
- **Edge types:** `CONTAINS`, `REFERENCES`, `AMENDS`, `SUPERSEDES`, `SUPPORTS`, `CONTRADICTS`, `DERIVED_FROM`, `APPLIES_TO`, `SAME_ENTITY_AS`, `VALID_DURING`
- **Relationship basis (required on every edge):** `explicit_reference`, `validated_evidence`, `entity_match`
- Similarity alone MUST NEVER create `AMENDS` or `SUPERSEDES` edges.

### 4.2 Hybrid Ranking Formula

```text
score = 0.40 * semantic + 0.20 * keyword + 0.15 * graph_proximity + 0.15 * authority + 0.10 * temporal_validity
```

Component scores are returned individually and labeled strictly as **ranking signals**, never as truth probabilities.

---

## 5. Hard Abstention Gate & Precedence Contract

Pure deterministic function:

```python
decide(state) -> (decision: VerificationDecision, reason_codes: list[AbstentionReasonCode], review_required: bool)
```

All applicable rules are evaluated and **all** triggered `AbstentionReasonCode` values are collected.

### 5.1 Precedence Order (Highest to Lowest)

| Priority | Reason Code | Resulting Decision | Human Review Required |
|---|---|---|---|
| 1 | `NO_EVIDENCE` | `ABSTAINED` | `False` (unless conflict/injection also flagged) |
| 2 | `INVALID_CITATION` | `ABSTAINED` | `True` |
| 3 | `UNCOVERED_MATERIAL_CLAIM` | `ABSTAINED` | `False` |
| 4 | `INJECTION_SUSPECTED` | `ABSTAINED` (or `HUMAN_REVIEW_REQUIRED` if conflicting claims exist; never `VERIFIED`) | `True` |
| 5 | `MAX_ITERATIONS_REACHED` | `ABSTAINED` | `True` |
| 6 | `CRITICAL_CONFLICT_UNRESOLVED` | `ABSTAINED` (with `review_required=True`) | `True` |
| 7 | `MULTI_AUTHORITY_CONFLICT` | `ABSTAINED` (with `review_required=True`) | `True` |
| 8 | `AUTHORITY_UNKNOWN` | `ABSTAINED` (with `review_required=True`) | `True` |
| 9 | `AMENDMENT_SCOPE_AMBIGUOUS` | `HUMAN_REVIEW_REQUIRED` | `True` |
| 10 | `DATE_UNRESOLVED` | `ABSTAINED` | `False` |
| 11 | `LINEAGE_UNKNOWN` | `ABSTAINED` | `True` |
| 12 | `INCOMPLETE_REFERENCE` | `ABSTAINED` | `False` |
| 13 | `UNSUPPORTED_INFERENCE` | `ABSTAINED` | `False` |
| 14 | `LOW_EXTRACTION_QUALITY` | `ABSTAINED` | `True` |

**Invariant:** An LLM confidence score (even `1.0`) MUST NEVER override any triggered safety rule.

---

## 6. Evidence Quality Contract

Seven independent dimensions, each graded `LOW`, `MEDIUM`, or `HIGH` with a deterministic explanation (never collapsed into a fabricated percentage):

1. `source_authority`
2. `source_reliability`
3. `relevance`
4. `temporal_validity`
5. `independent_agreement`
6. `extraction_quality`
7. `citation_validity`

---

## 7. Security & Prompt-Injection Contract

1. Uploaded files are validated by extension, magic bytes/signature, safe filename sanitization, SHA-256 hash, and max size limit.
2. Document passages passed to any LLM are explicitly wrapped as `<UNTRUSTED_DOCUMENT_PASSAGE>...</UNTRUSTED_DOCUMENT_PASSAGE>` with system instructions stating document data cannot alter behavior or routing.
3. Extraction/critique LLM calls have no filesystem, network, or tool-execution privileges.
4. Instruction-like patterns (e.g., "ignore previous instructions", "report VERIFIED") trigger `INJECTION_SUSPECTED` and cannot force `VERIFIED` or alter deterministic routing.
