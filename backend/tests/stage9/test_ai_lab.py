"""Stage 9 tests for AI Fine-Tuning Studio, Registry, Evaluation & Explainability Lab."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.base import Base
from app.database.models import (
    Document,
    DocumentChunk,
    DocumentVersion,
    EvidenceRecord,
    ExtractedClaim,
    HumanReviewCase,
    ModelArtifact,
    ModelRegistryEntry,
    User,
    VerificationRecord,
)
from app.database.session import get_db
from app.main import create_app
from app.security.passwords import hash_password
from app.security.tokens import create_access_token


@pytest.fixture
def ai_lab_ctx(
    tmp_path: Path,
) -> Generator[tuple[TestClient, sessionmaker[Session], Settings], None, None]:
    settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{tmp_path / 'ai_lab.db'}",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "processed" / "graph.json",
        UPLOAD_DIR=tmp_path / "uploads",
        PROCESSED_DIR=tmp_path / "processed",
        REPORTS_DIR=tmp_path / "reports",
        AI_LAB_DIR=tmp_path / "ai_lab",
        LLM_MODE="deterministic",
    )
    settings.ensure_directories()

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_connection, _record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app(settings)
    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        app.state.session_factory = TestingSessionLocal
        yield client, TestingSessionLocal, settings

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _make_sample_line(
    category: str,
    user_text: str,
    assistant_obj: dict[str, object],
    *,
    scenario_group: str = "group_1",
    benchmark_split: str | None = None,
) -> str:
    row: dict[str, object] = {
        "category": category,
        "scenario_group": scenario_group,
        "messages": [
            {"role": "system", "content": "You are TruthGuard."},
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": json.dumps(assistant_obj)},
        ],
    }
    if benchmark_split is not None:
        row["benchmark_split"] = benchmark_split
    return json.dumps(row)


def test_environment_diagnostic_reports_honest_values(
    ai_lab_ctx: tuple[TestClient, sessionmaker[Session], Settings],
):
    client, _sf, _settings = ai_lab_ctx
    res = client.get("/api/v1/ai-lab/environment")
    assert res.status_code == 200
    body = res.json()
    assert body["readiness_status"] in {"READY", "WARNING", "NOT_READY"}
    assert body["python_version"]
    assert body["configured_base_model"]
    assert isinstance(body["peft_available"], bool)
    assert isinstance(body["trl_available"], bool)
    if not body["cuda_available"]:
        assert body["gpu_name"] is None
        assert body["readiness_status"] == "NOT_READY"


def test_synthetic_dataset_and_leakage_validation(
    ai_lab_ctx: tuple[TestClient, sessionmaker[Session], Settings],
):
    client, _sf, _settings = ai_lab_ctx
    syn_res = client.post(
        "/api/v1/ai-lab/datasets/synthetic-sample",
        json={
            "name": "TruthGuard Starter Corpus",
            "version": "v1.0",
            "samples_per_category": 3,
            "seed": 42,
        },
    )
    assert syn_res.status_code == 200
    dataset = syn_res.json()
    assert dataset["total_records"] == 27
    assert dataset["valid_records"] == 27
    assert dataset["invalid_records"] == 0
    assert len(dataset["category_counts"]) == 9
    assert (
        dataset["train_count"] + dataset["val_count"] + dataset["test_count"]
        == dataset["valid_records"]
    )
    assert dataset["validation_status"] == "VALID"

    # Org data upload without explicit consent must be rejected
    org_jsonl = _make_sample_line(
        "CONFLICT_CLASSIFICATION",
        "Org policy A vs B",
        {"relationship": "CONTRADICTION"},
        scenario_group="org_doc_1",
    )
    blocked_res = client.post(
        "/api/v1/ai-lab/datasets",
        files={"file": ("org.jsonl", org_jsonl.encode("utf-8"), "application/jsonl")},
        data={
            "name": "Blocked Org",
            "version": "v1.0",
            "source_type": "ORG_APPROVED",
            "org_data_approved": "false",
        },
    )
    assert blocked_res.status_code == 422

    # Benchmark test leakage must be flagged/rejected
    leak_jsonl = _make_sample_line(
        "ABSTENTION",
        "Leak test prompt",
        {"abstain": True, "reason": "NO_EVIDENCE"},
        scenario_group="bench_group",
        benchmark_split="test",
    )
    leak_res = client.post(
        "/api/v1/ai-lab/datasets/validate",
        json={"jsonl_content": leak_jsonl, "org_data_approved": False},
    )
    assert leak_res.status_code == 200
    leak_body = leak_res.json()
    assert leak_body["validation_status"] == "INVALID"
    assert leak_body["valid_records"] == 0
    assert any(
        "benchmark held-out test" in str(err).lower() for err in leak_body["validation_errors"]
    )

    # Duplicate and malformed JSON lines counted accurately
    dup_line = _make_sample_line(
        "ABSTENTION",
        "Abstain on missing date",
        {"abstain": True, "reason": "DATE_UNRESOLVED"},
        scenario_group="dup_grp",
    )
    mixed_jsonl = "\n".join(
        [
            dup_line,
            dup_line,
            "{broken-json",
            _make_sample_line(
                "CLAIM_EXTRACTION",
                "Extract payment days",
                {"subject": "Payment", "predicate": "due_days", "object": "30"},
                scenario_group="grp_2",
            ),
            _make_sample_line(
                "TEMPORAL_REASONING",
                "Check effective window",
                {"valid_from": "2026-01-01", "valid_to": None},
                scenario_group="grp_3",
            ),
        ]
    )
    val_res = client.post(
        "/api/v1/ai-lab/datasets/validate",
        json={"jsonl_content": mixed_jsonl, "org_data_approved": False},
    )
    assert val_res.status_code == 200
    vbody = val_res.json()
    assert vbody["duplicate_records"] == 1
    assert vbody["invalid_records"] == 1
    assert vbody["valid_records"] == 3


def test_benchmark_corpus_dataset_integration_and_test_leakage_block(
    ai_lab_ctx: tuple[TestClient, sessionmaker[Session], Settings],
):
    client, _sf, _settings = ai_lab_ctx
    built = client.post(
        "/api/v1/ai-lab/datasets/benchmark-corpus",
        json={
            "profile": "smoke",
            "name": "Smoke Benchmark Training Corpus",
            "version": "v1.0",
            "max_per_category": 15,
            "include_complex_travel": True,
            "seed": 42,
        },
    )
    assert built.status_code == 200, built.text
    d = built.json()
    assert d["validation_status"] == "VALID"
    assert d["valid_records"] >= 30
    assert d["duplicate_records"] == 0
    assert d["invalid_records"] == 0
    audit = (d.get("split_manifest") or {}).get("leakage_audit") or {}
    assert audit.get("leakage_clean") is True
    assert audit.get("leakage_violations_blocked") == 0

    # Inject a held-out benchmark test document reference & verify cross-corpus leakage blocks it
    from pathlib import Path

    smoke_gold = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "benchmark"
            / "datasets"
            / "smoke"
            / "gold_labels.json"
        ).read_text(encoding="utf-8")
    )
    heldout_case = next(c for c in smoke_gold["cases"] if c.get("split") == "test")
    leaked_doc_id = heldout_case["document_ids"][0]
    leak_line = json.dumps(
        {
            "category": "CLAIM_EXTRACTION",
            "group_id": heldout_case["case_family_id"],
            "document_id": leaked_doc_id,
            "messages": [
                {"role": "user", "content": f"Extract claims from {leaked_doc_id}."},
                {"role": "assistant", "content": json.dumps({"claims": []})},
            ],
        }
    )
    val = client.post(
        "/api/v1/ai-lab/datasets/validate",
        json={"jsonl_content": leak_line, "org_data_approved": False},
    )
    assert val.status_code == 200, val.text
    vbody = val.json()
    assert vbody["invalid_records"] == 1
    assert vbody["valid_records"] == 0
    assert vbody["split_manifest"]["leakage_audit"]["leakage_clean"] is False
    assert vbody["split_manifest"]["leakage_audit"]["leakage_violations_blocked"] >= 1


def test_training_dry_run_vs_honest_no_gpu_fail_and_cloud_export(
    ai_lab_ctx: tuple[TestClient, sessionmaker[Session], Settings],
):
    client, _sf, _settings = ai_lab_ctx
    syn = client.post(
        "/api/v1/ai-lab/datasets/synthetic-sample",
        json={"name": "DryRun DS", "version": "v1.0", "samples_per_category": 2, "seed": 7},
    ).json()

    # Dry-run succeeds cleanly without fabricating model artifacts
    dry = client.post(
        "/api/v1/ai-lab/training/jobs",
        json={
            "dataset_id": syn["dataset_id"],
            "base_model": "qwen3:8b",
            "output_model_name": "truthguard-qwen3-dryrun",
            "training_method": "QLoRA",
            "dry_run": True,
            "hyperparameters": {"num_epochs": 1, "lora_rank": 16},
        },
    )
    assert dry.status_code == 200
    dry_job = dry.json()
    assert dry_job["dry_run"] is True
    assert dry_job["status"] == "COMPLETED"
    assert any(
        "No weights were trained during dry-run" in entry["message"] for entry in dry_job["logs"]
    )

    # Cloud script export is always available
    bundle = client.get(f"/api/v1/ai-lab/training/jobs/{dry_job['job_id']}/cloud-bundle")
    assert bundle.status_code == 200
    bbody = bundle.json()
    assert "SFTTrainer" in bbody["script_content"]
    assert "peft" in bbody["requirements"]

    # Non-dry-run on non-GPU host fails closed honestly without faking training loss
    from app.schemas.ai_lab import EnvironmentDiagnosticResponse

    fake_cpu_env = EnvironmentDiagnosticResponse(
        readiness_status="NOT_READY",
        summary="No CUDA GPU detected on host.",
        python_version="3.11.9",
        os_platform="Windows",
        cpu_count=8,
        system_ram_gb=16.0,
        cuda_available=False,
        gpu_name=None,
        gpu_memory_gb=None,
        torch_version="2.5.0",
        transformers_version="4.46.0",
        peft_available=False,
        trl_available=False,
        bitsandbytes_available=False,
        unsloth_available=False,
        datasets_available=False,
        accelerate_available=False,
        ollama_cli_available=False,
        ollama_reachable=False,
        ollama_models=[],
        configured_base_url="http://localhost:11434/v1",
        configured_base_model="qwen3:8b",
        configured_execution_mode="deterministic",
        missing_requirements=["No CUDA GPU detected on host.", "Missing peft/trl/bitsandbytes."],
        install_guidance=["Use Cloud GPU QLoRA Training Bundle."],
        cloud_workflow_recommended=True,
    )
    with patch("training.job_manager.diagnose_training_environment", return_value=fake_cpu_env):
        live_attempt = client.post(
            "/api/v1/ai-lab/training/jobs",
            json={
                "dataset_id": syn["dataset_id"],
                "base_model": "qwen3:8b",
                "output_model_name": "truthguard-qwen3-v1",
                "training_method": "QLoRA",
                "dry_run": False,
            },
        )
        assert live_attempt.status_code == 200
        failed_job = live_attempt.json()
        assert failed_job["status"] == "FAILED"
        assert "CUDA GPU" in (failed_job["error_message"] or "")
        assert failed_job["metrics"] == []


def test_model_registry_evaluation_gate_deploy_and_rollback(
    ai_lab_ctx: tuple[TestClient, sessionmaker[Session], Settings],
):
    client, sf, settings = ai_lab_ctx
    syn = client.post(
        "/api/v1/ai-lab/datasets/synthetic-sample",
        json={"name": "Eval Corpus", "version": "v1.0", "samples_per_category": 3, "seed": 11},
    ).json()

    models_res = client.get("/api/v1/ai-lab/models")
    assert models_res.status_code == 200
    models_body = models_res.json()
    baseline = next(m for m in models_body["items"] if m["is_pretrained_baseline"])
    assert baseline["status"] == "PRETRAINED"
    assert baseline["deployment_status"] == "ACTIVE"

    # Seed a candidate fine-tuned model with a dummy safetensors artifact directory
    cand_dir = settings.AI_LAB_DIR / "artifacts" / "cand_v1"
    cand_dir.mkdir(parents=True, exist_ok=True)
    (cand_dir / "model-00001.safetensors").write_text("stub", encoding="utf-8")

    with sf() as db:
        cand_id = "model-cand-v1"
        art_id = "art-cand-v1"
        art = ModelArtifact(
            artifact_id=art_id,
            job_id=None,
            artifact_type="MERGED_MODEL",
            local_path=str(cand_dir),
            checksum_sha256="abc123",
            size_bytes=4,
        )
        cand = ModelRegistryEntry(
            model_id=cand_id,
            model_name="truthguard-qwen3-lora",
            model_version="v1.0",
            base_model="qwen3:8b",
            training_method="QLoRA",
            dataset_id=syn["dataset_id"],
            dataset_version=syn["version"],
            artifact_id=art_id,
            is_pretrained_baseline=False,
            deployment_status="STANDBY",
            status="REGISTERED",
        )
        db.add(art)
        db.flush()
        db.add(cand)
        db.commit()

    # Cannot deploy before evaluation
    pre_deploy = client.post(f"/api/v1/ai-lab/models/{cand_id}/deploy")
    assert pre_deploy.status_code == 422

    # Run held-out evaluation
    eval_res = client.post(
        "/api/v1/ai-lab/evaluations",
        json={
            "dataset_id": syn["dataset_id"],
            "baseline_model_id": baseline["model_id"],
            "candidate_model_id": cand_id,
        },
    )
    assert eval_res.status_code == 200
    eval_body = eval_res.json()
    assert eval_body["status"] == "COMPLETED"
    assert eval_body["sample_count"] > 0
    assert isinstance(eval_body["metrics_baseline"], dict)
    assert isinstance(eval_body["metrics_candidate"], dict)
    assert "claim_classification_accuracy" in eval_body["metrics_baseline"]
    assert isinstance(eval_body["per_category"], list)
    assert len(eval_body["per_category"]) > 0

    # Mock Ollama export CLI success to verify controlled deploy & rollback
    modelfile_stub = cand_dir / "Modelfile"
    modelfile_stub.write_text("FROM ./model.safetensors\n", encoding="utf-8")
    with patch(
        "training.model_registry.prepare_ollama_export",
        return_value=(modelfile_stub, True, "Exported to Ollama."),
    ):
        dep_res = client.post(f"/api/v1/ai-lab/models/{cand_id}/deploy")
        assert dep_res.status_code == 200
        assert dep_res.json()["deployment_status"] == "ACTIVE"

    rb_res = client.post(f"/api/v1/ai-lab/models/{cand_id}/rollback")
    assert rb_res.status_code == 200
    assert rb_res.json()["is_pretrained_baseline"] is True
    assert rb_res.json()["deployment_status"] == "ACTIVE"


def test_explainable_decision_trace_13_stages_and_evidence_grounding(
    ai_lab_ctx: tuple[TestClient, sessionmaker[Session], Settings],
):
    client, sf, _settings = ai_lab_ctx

    with sf() as db:
        d1 = Document(
            document_id="doc-policy-a",
            filename="policy_a.txt",
            file_format="txt",
            file_size_bytes=120,
            sha256="hash-a-123",
            document_type="COMPANY_POLICY",
            classification_confidence=0.95,
            classification_method="RULE",
            authority_rank=4,
            status="COMPLETED",
        )
        d2 = Document(
            document_id="doc-policy-b",
            filename="policy_b.txt",
            file_format="txt",
            file_size_bytes=120,
            sha256="hash-b-456",
            document_type="INTERNAL_GUIDELINE",
            classification_confidence=0.91,
            classification_method="RULE",
            authority_rank=2,
            status="COMPLETED",
            injection_flagged=False,
        )
        v1 = DocumentVersion(version_id="ver-a", document_id=d1.document_id, version_label="v1.0")
        v2 = DocumentVersion(version_id="ver-b", document_id=d2.document_id, version_label="v1.0")
        t1 = "Remote work is limited to 2 days per week for permanent staff."
        t2 = "Remote work is allowed 4 days per week for permanent staff."
        ch1 = DocumentChunk(
            chunk_id="chunk-a1",
            document_id=d1.document_id,
            version_id=v1.version_id,
            filename="policy_a.txt",
            page_number=1,
            clause_id="Section 4.1",
            char_start=0,
            char_end=len(t1),
            text=t1,
        )
        ch2 = DocumentChunk(
            chunk_id="chunk-b1",
            document_id=d2.document_id,
            version_id=v2.version_id,
            filename="policy_b.txt",
            page_number=2,
            clause_id="Section 2.3",
            char_start=0,
            char_end=len(t2),
            text=t2,
        )
        ev1 = EvidenceRecord(
            evidence_id="ev-a1",
            document_id=d1.document_id,
            version_id=v1.version_id,
            chunk_id=ch1.chunk_id,
            evidence_text=t1,
            evidence_sha256=hashlib.sha256(t1.encode()).hexdigest(),
            evidence_category="POLICY_RULE",
            page_number=1,
            start_offset=0,
            end_offset=len(t1),
            extraction_method="RULE",
            confidence_score=0.92,
        )
        ev2 = EvidenceRecord(
            evidence_id="ev-b1",
            document_id=d2.document_id,
            version_id=v2.version_id,
            chunk_id=ch2.chunk_id,
            evidence_text=t2,
            evidence_sha256=hashlib.sha256(t2.encode()).hexdigest(),
            evidence_category="POLICY_RULE",
            page_number=2,
            start_offset=0,
            end_offset=len(t2),
            extraction_method="RULE",
            confidence_score=0.88,
        )
        c1 = ExtractedClaim(
            claim_id="claim-a1",
            document_id=d1.document_id,
            document_version_id=v1.version_id,
            evidence_id=ev1.evidence_id,
            subject="remote work",
            predicate="max_days_per_week",
            object_value="2 days",
            claim_text="Remote work is limited to 2 days per week.",
            claim_sha256=hashlib.sha256(b"claim-a1").hexdigest(),
            claim_type="OBLIGATION",
            normalized_value="2",
            normalized_unit="days",
            confidence=0.9,
            extraction_method="RULE",
        )
        c2 = ExtractedClaim(
            claim_id="claim-b1",
            document_id=d2.document_id,
            document_version_id=v2.version_id,
            evidence_id=ev2.evidence_id,
            subject="remote work",
            predicate="max_days_per_week",
            object_value="4 days",
            claim_text="Remote work is allowed 4 days per week.",
            claim_sha256=hashlib.sha256(b"claim-b1").hexdigest(),
            claim_type="PERMISSION",
            normalized_value="4",
            normalized_unit="days",
            confidence=0.87,
            extraction_method="RULE",
        )
        vr = VerificationRecord(
            verification_id="verif-trace-1",
            query="How many remote work days per week are permitted?",
            execution_mode="deterministic",
            status="COMPLETED",
            decision="CONTRADICTED",
            primary_abstention_reason=None,
            reason_codes=[],
            review_required=True,
            injection_flagged=False,
            explanation=(
                "Direct numeric policy contradiction between corporate policy (2 days) and "
                "guideline (4 days)."
            ),
        )
        hr = HumanReviewCase(
            review_id="hr-trace-1",
            verification_id=vr.verification_id,
            query=vr.query,
            ai_recommendation="CONTRADICTED",
            status="PENDING",
            reason_codes=["CONTRADICTED"],
        )
        db.add_all([d1, d2, v1, v2, ch1, ch2, ev1, ev2, c1, c2, vr, hr])
        db.commit()

    list_res = client.get("/api/v1/ai-lab/explanations")
    assert list_res.status_code == 200
    items = list_res.json()["items"]
    assert any(item["execution_id"] == "verif-trace-1" for item in items)

    trace_res = client.get("/api/v1/ai-lab/explanations/verif-trace-1/trace")
    assert trace_res.status_code == 200
    trace = trace_res.json()
    assert trace["decision"] == "CONTRADICTED"
    assert trace["human_review_required"] is True
    assert trace["model_version_used"]
    assert len(trace["steps"]) == 13
    stage_keys = [s["stage_key"] for s in trace["steps"]]
    assert stage_keys[0] == "USER_QUERY"
    assert stage_keys[-1] == "HUMAN_REVIEW"
    for s in trace["steps"]:
        assert s["simple_explanation"]
        assert s["technical_explanation"]

    assert len(trace["verification_checks"]) >= 3


def test_rbac_protects_model_deployment_and_mutations(tmp_path: Path):
    sec_settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=True,
        AUTH_SECRET_KEY="ai-lab-secret-key-at-least-32-chars-long",
        DATABASE_URL=f"sqlite:///{tmp_path / 'rbac.db'}",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "processed" / "graph.json",
        UPLOAD_DIR=tmp_path / "uploads",
        PROCESSED_DIR=tmp_path / "processed",
        REPORTS_DIR=tmp_path / "reports",
        AI_LAB_DIR=tmp_path / "ai_lab",
        LLM_MODE="deterministic",
    )
    sec_settings.ensure_directories()
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine, class_=Session, autoflush=False, expire_on_commit=False
    )

    def _override_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app(sec_settings)
    app.dependency_overrides[get_db] = _override_db
    with TestingSessionLocal() as db:
        pw_hash = hash_password("StrongPass123!")
        db.add_all(
            [
                User(
                    user_id="v1",
                    email="viewer@example.com",
                    username="viewer1",
                    role="VIEWER",
                    password_hash=pw_hash,
                    is_active=True,
                ),
                User(
                    user_id="a1",
                    email="analyst@example.com",
                    username="analyst1",
                    role="ANALYST",
                    password_hash=pw_hash,
                    is_active=True,
                ),
                User(
                    user_id="ad1",
                    email="admin@example.com",
                    username="admin1",
                    role="ADMIN",
                    password_hash=pw_hash,
                    is_active=True,
                ),
            ]
        )
        db.commit()

    with TestClient(app) as client:
        viewer_tok, _ = create_access_token(
            subject="v1",
            username="viewer1",
            email="viewer@example.com",
            role="VIEWER",
            secret_key=sec_settings.AUTH_SECRET_KEY,
            expires_minutes=15,
        )
        analyst_tok, _ = create_access_token(
            subject="a1",
            username="analyst1",
            email="analyst@example.com",
            role="ANALYST",
            secret_key=sec_settings.AUTH_SECRET_KEY,
            expires_minutes=15,
        )
        admin_tok, _ = create_access_token(
            subject="ad1",
            username="admin1",
            email="admin@example.com",
            role="ADMIN",
            secret_key=sec_settings.AUTH_SECRET_KEY,
            expires_minutes=15,
        )

        # Unauthenticated rejected
        assert client.get("/api/v1/ai-lab/environment").status_code == 401
        # VIEWER cannot generate synthetic training datasets
        v_post = client.post(
            "/api/v1/ai-lab/datasets/synthetic-sample",
            headers={"Authorization": f"Bearer {viewer_tok}"},
            json={"name": "v", "version": "v1", "samples_per_category": 2, "seed": 1},
        )
        assert v_post.status_code == 403

        # ANALYST can generate synthetic datasets & read models, but cannot deploy models
        a_syn = client.post(
            "/api/v1/ai-lab/datasets/synthetic-sample",
            headers={"Authorization": f"Bearer {analyst_tok}"},
            json={"name": "a", "version": "v1", "samples_per_category": 2, "seed": 1},
        )
        assert a_syn.status_code == 200
        models = client.get(
            "/api/v1/ai-lab/models",
            headers={"Authorization": f"Bearer {analyst_tok}"},
        ).json()
        baseline_id = models["baseline_model_id"]
        a_dep = client.post(
            f"/api/v1/ai-lab/models/{baseline_id}/deploy",
            headers={"Authorization": f"Bearer {analyst_tok}"},
        )
        assert a_dep.status_code == 403

        # ADMIN can deploy baseline cleanly
        ad_dep = client.post(
            f"/api/v1/ai-lab/models/{baseline_id}/deploy",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert ad_dep.status_code == 200
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
