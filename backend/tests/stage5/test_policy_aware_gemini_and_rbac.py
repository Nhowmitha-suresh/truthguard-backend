"""End-to-end tests for Policy-Aware Gemini 3.5 Flash Lite & Document Intelligence RBAC."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.database.base import Base
from app.database.models.document import Document
from app.database.session import create_engine_for_url, create_session_factory, get_db
from app.main import create_app
from app.schemas.enums import GraphEdgeType, ProcessingStatus


def _make_ctx(
    tmp_path: Path,
    *,
    auth_required: bool = False,
    gemini_key: str | None = None,
) -> Generator[tuple[TestClient, sessionmaker[Session], Settings], None, None]:
    real_cfg = get_settings()
    key = gemini_key if gemini_key is not None else real_cfg.GEMINI_API_KEY
    cfg = Settings(
        APP_ENV="development",
        AUTH_REQUIRED=auth_required,
        DATABASE_URL=f"sqlite:///{tmp_path / 'policy_chat.db'}",
        UPLOAD_DIR=tmp_path / "uploads",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "knowledge_graph.json",
        AI_LAB_DIR=tmp_path / "ai_lab",
        USE_DETERMINISTIC_LLM=False,
        LLM_MODE="live",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY=key,
        GEMINI_MODEL=real_cfg.GEMINI_MODEL or "gemini-3.5-flash-lite",
        LLM_MAX_RETRIES=3,
    )
    cfg.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    cfg.CHROMA_PERSIST_DIR.mkdir(parents=True, exist_ok=True)
    engine = create_engine_for_url(cfg.DATABASE_URL)
    Base.metadata.create_all(bind=engine)
    session_local = create_session_factory(engine)

    def override_db() -> Generator[Session, None, None]:
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app = create_app(cfg)
    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        yield client, session_local, cfg
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _bootstrap_and_register_employee(
    client: TestClient, username: str
) -> tuple[dict[str, str], dict[str, str]]:
    admin_reg = client.post(
        "/api/v1/auth/bootstrap",
        json={
            "username": "admin_user",
            "email": "admin@truthguard.local",
            "password": "AdminPassword123!",
            "full_name": "Admin User",
        },
    )
    assert admin_reg.status_code in {200, 201}, admin_reg.text
    admin_tok = admin_reg.json()["access_token"]

    emp_reg = client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "email": f"{username}@truthguard.local",
            "password": "EmpPassword123!",
            "full_name": "Employee User",
        },
    )
    assert emp_reg.status_code in {200, 201}, emp_reg.text
    emp_tok = emp_reg.json()["access_token"]
    assert emp_reg.json()["user"]["role"] == "VIEWER"
    return {"Authorization": f"Bearer {admin_tok}"}, {"Authorization": f"Bearer {emp_tok}"}


def test_scenarios_1_to_7_live_gemini_policy_kb_temporal_conflict_and_abstention(
    tmp_path: Path,
) -> None:
    real_key = get_settings().GEMINI_API_KEY
    assert real_key.strip(), "GEMINI_API_KEY must be set for live verification"

    for client, session_local, _cfg in _make_ctx(tmp_path, auth_required=False):
        # Seed permanent KB with Remote Work Policy v1 (2025-01-01: 2 days/week)
        # and Amendment 01 (2026-01-01: 3 days/week) + contradictory memo
        up = client.post(
            "/api/v1/documents/upload",
            files=[
                (
                    "files",
                    (
                        "remote_work_v1.txt",
                        (
                            b"Document ID: POL-WFH-001\n"
                            b"Effective Date: 2025-01-01\n"
                            b"Authority: Corporate Policy\n\n"
                            b"1. Work From Home Allowance\n"
                            b"Employees have a maximum work-from-home allowance of 2 days per week."
                        ),
                        "text/plain",
                    ),
                ),
                (
                    "files",
                    (
                        "remote_work_amendment_2026.txt",
                        (
                            b"Document ID: POL-WFH-001-AMD1\n"
                            b"Effective Date: 2026-01-01\n"
                            b"Authority: Corporate Amendment\n\n"
                            b"1. Amendment to POL-WFH-001\n"
                            b"This amendment supersedes POL-WFH-001 and increases the maximum "
                            b"work-from-home allowance to 3 days per week."
                        ),
                        "text/plain",
                    ),
                ),
                (
                    "files",
                    (
                        "travel_policy_base.txt",
                        (
                            b"Document ID: POL-TRV-100\n"
                            b"Effective Date: 2025-03-01\n"
                            b"Authority: Corporate Policy\n\n"
                            b"1. Hotel Cap\n"
                            b"Domestic hotel reimbursement cap is USD 200 per night."
                        ),
                        "text/plain",
                    ),
                ),
                (
                    "files",
                    (
                        "travel_exception_memo.txt",
                        (
                            b"Document ID: MEMO-TRV-999\n"
                            b"Effective Date: 2025-03-01\n"
                            b"Authority: Employee Record\n\n"
                            b"1. Hotel Override\n"
                            b"Domestic hotel reimbursement cap is USD 350 per night."
                        ),
                        "text/plain",
                    ),
                ),
            ],
        )
        assert up.status_code == 200, up.text
        items = up.json()["items"]
        v1_id = items[0]["document_id"]
        amd_id = items[1]["document_id"]
        trv_id = items[2]["document_id"]
        memo_id = items[3]["document_id"]

        # Extract evidence & claims and persist explicit SUPERSEDES + CONTRADICTS relationships
        from uuid import uuid4

        from app.database.models.relationship import DocumentRelationship
        from app.repositories.evidence import list_evidence
        from app.services.claim_extraction import extract_and_persist_document_claims
        from app.services.evidence_management import extract_and_store_document_evidence

        with session_local() as db:
            for did in (v1_id, amd_id, trv_id, memo_id):
                extract_and_store_document_evidence(db, did)
                extract_and_persist_document_claims(db, did)
            amd_ev = list_evidence(db, document_id=amd_id, limit=1)[0]
            memo_ev = list_evidence(db, document_id=memo_id, limit=1)[0]
            db.add(
                DocumentRelationship(
                    relationship_id=str(uuid4()),
                    source_document_id=amd_id,
                    target_document_id=v1_id,
                    evidence_id=amd_ev.evidence_id,
                    evidence_reference="POL-WFH-001-AMD1 supersedes POL-WFH-001 on 2026-01-01.",
                    relationship_type=GraphEdgeType.SUPERSEDES.value,
                    relationship_basis="explicit_reference",
                    relationship_sha256="a" * 64,
                    confidence=0.95,
                    relationship_metadata={
                        "explanation": "POL-WFH-001-AMD1 supersedes POL-WFH-001 on 2026-01-01."
                    },
                )
            )
            db.add(
                DocumentRelationship(
                    relationship_id=str(uuid4()),
                    source_document_id=memo_id,
                    target_document_id=trv_id,
                    evidence_id=memo_ev.evidence_id,
                    evidence_reference="Hotel cap USD 350 contradicts USD 200 in POL-TRV-100.",
                    relationship_type=GraphEdgeType.CONTRADICTS.value,
                    relationship_basis="validated_evidence",
                    relationship_sha256="b" * 64,
                    confidence=0.92,
                    relationship_metadata={
                        "explanation": "Hotel cap USD 350 contradicts USD 200 in POL-TRV-100."
                    },
                )
            )
            db.commit()

        # Scenario 1: General technical question goes directly to Gemini
        gen = client.post(
            "/api/v1/llm/chat",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "What is the difference between semantic search and keyword search?"
                        ),
                    }
                ]
            },
        )
        assert gen.status_code == 200, gen.text
        gbody = gen.json()
        assert gbody["mode_used"] == "GENERAL_CHAT"
        assert gbody["provider"] == "gemini"
        assert "gemini-3.5-flash-lite" in gbody["model"]
        assert gbody["citations"] == []

        # Scenario 2: Policy question retrieves permanent KB & invokes Gemini 3.5 Flash Lite
        pol = client.post(
            "/api/v1/llm/chat",
            json={
                "messages": [
                    {"role": "user", "content": "What is the maximum work-from-home allowance?"}
                ],
                "as_of_date": "2026-06-01",
            },
        )
        assert pol.status_code == 200, pol.text
        pbody = pol.json()
        assert pbody["mode_used"] == "POLICY_KB_GROUNDED"
        assert pbody["provider"] == "gemini"
        assert pbody["classification"] == "SUPPORTED"
        assert len(pbody["citations"]) >= 1
        assert "3" in pbody["reply"]

        # Scenario 4: Historical as_of_date retrieves v1 (2 days/week), not 2026 amendment
        hist = client.post(
            "/api/v1/llm/chat",
            json={
                "messages": [
                    {"role": "user", "content": "What is the maximum work-from-home allowance?"}
                ],
                "as_of_date": "2025-06-01",
            },
        )
        assert hist.status_code == 200, hist.text
        hbody = hist.json()
        assert hbody["mode_used"] == "POLICY_KB_GROUNDED"
        assert any(c["filename"] == "remote_work_v1.txt" for c in hbody["citations"])
        assert "2" in hbody["reply"]

        # Scenario 5: Contradictory policies surface CONTRADICTED + conflict info to Gemini
        conf = client.post(
            "/api/v1/llm/chat",
            json={
                "messages": [
                    {"role": "user", "content": "What is the domestic hotel reimbursement cap?"}
                ],
                "as_of_date": "2025-06-01",
            },
        )
        assert conf.status_code == 200, conf.text
        cbody = conf.json()
        assert cbody["mode_used"] == "POLICY_KB_GROUNDED"
        assert cbody["classification"] == "CONTRADICTED"
        assert len(cbody["detected_conflicts"]) >= 1

        # Scenario 6: Unsupported policy question abstains cleanly without fabricating policy
        unsup = client.post(
            "/api/v1/llm/chat",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": "What is our corporate yacht charter allowance policy?",
                    }
                ]
            },
        )
        assert unsup.status_code == 200, unsup.text
        ubody = unsup.json()
        assert ubody["mode_used"] == "POLICY_KB_ABSTAINED"
        assert ubody["classification"] == "INSUFFICIENT_EVIDENCE"
        assert "could not find sufficient supporting evidence" in ubody["reply"].lower()
        assert ubody["citations"] == []

        # Scenario 3 & 7: Temporary session upload + grounded answer + unprocessed abstention
        sess = client.post("/api/v1/temp-sessions", json={"title": "Temp Live Test"}).json()
        sid = sess["session_id"]
        sup = client.post(
            f"/api/v1/temp-sessions/{sid}/upload",
            files={
                "files": (
                    "temp_bonus.txt",
                    (
                        b"Document ID: POL-BON-01\n"
                        b"Effective Date: 2026-01-01\n"
                        b"Annual referral bonus cap is USD 1500 per hire."
                    ),
                    "text/plain",
                )
            },
        )
        assert sup.status_code == 200, sup.text
        tdoc_id = sup.json()["items"][0]["document_id"]

        task_ok = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={"question": "What is the annual referral bonus cap?"},
        )
        assert task_ok.status_code == 200, task_ok.text
        assert task_ok.json()["llm_status"] == "LIVE_SYNTHESIS"
        assert "1500" in task_ok.json()["answer"] or "1,500" in task_ok.json()["answer"]

        # Scenario 7: Unprocessed (PROCESSING) temporary document blocks synthesis
        with session_local() as db:
            doc = db.get(Document, tdoc_id)
            assert doc is not None
            doc.status = ProcessingStatus.PROCESSING.value
            db.commit()
        task_proc = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={"question": "What is the annual referral bonus cap?"},
        )
        assert task_proc.status_code == 200
        assert task_proc.json()["abstention_reason"] == "PROCESSING"


def test_scenarios_8_9_10_rbac_employee_session_isolation_and_permissions(tmp_path: Path) -> None:
    for client, _session_local, _cfg in _make_ctx(tmp_path, auth_required=True):
        # Scenario 9: Unauthenticated request fails (401)
        assert client.post("/api/v1/temp-sessions", json={}).status_code == 401

        _admin_hdr, emp_a_hdr = _bootstrap_and_register_employee(client, "employee_a")
        emp_b_reg = client.post(
            "/api/v1/auth/register",
            json={
                "username": "employee_b",
                "email": "employee_b@truthguard.local",
                "password": "EmpPassword123!",
                "full_name": "Employee B",
            },
        )
        emp_b_hdr = {"Authorization": f"Bearer {emp_b_reg.json()['access_token']}"}

        # Scenario 9b: VIEWER cannot upload to permanent KB (RBAC preserved)
        perm_up = client.post(
            "/api/v1/documents/upload",
            headers=emp_a_hdr,
            files={"files": ("kb.txt", b"Permanent KB rule.", "text/plain")},
        )
        assert perm_up.status_code == 403

        # Scenario 10: Authorized employee (VIEWER) CAN create temp session, upload, and ask
        cs = client.post("/api/v1/temp-sessions", headers=emp_a_hdr, json={"title": "Emp A"})
        assert cs.status_code == 200, cs.text
        sid = cs.json()["session_id"]

        up = client.post(
            f"/api/v1/temp-sessions/{sid}/upload",
            headers=emp_a_hdr,
            files={
                "files": (
                    "emp_policy.txt",
                    (
                        b"Document ID: POL-EMP-1\nEffective Date: 2026-01-01\n"
                        b"Equipment stipend is USD 500."
                    ),
                    "text/plain",
                )
            },
        )
        assert up.status_code == 200, up.text
        assert up.json()["uploaded_count"] == 1

        ask_a = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            headers=emp_a_hdr,
            json={"question": "What is the equipment stipend?"},
        )
        assert ask_a.status_code == 200, ask_a.text
        assert "500" in ask_a.json()["answer"]

        # Scenario 8: Employee B cannot access or query Employee A's session (403)
        assert client.get(f"/api/v1/temp-sessions/{sid}", headers=emp_b_hdr).status_code == 403
        assert (
            client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                headers=emp_b_hdr,
                json={"question": "What is the equipment stipend?"},
            ).status_code
            == 403
        )
        # KB chat with Employee A's session_id passed by Employee B is rejected with 403
        assert (
            client.post(
                "/api/v1/llm/chat",
                headers=emp_b_hdr,
                json={
                    "messages": [
                        {"role": "user", "content": "What is the equipment stipend policy?"}
                    ],
                    "session_id": sid,
                },
            ).status_code
            == 403
        )


def test_scenario_11_gemini_failure_on_policy_chat_returns_502(tmp_path: Path) -> None:
    bad_key = "invalid-secret-key-test"
    for client, _session_local, _cfg in _make_ctx(
        tmp_path, auth_required=False, gemini_key=bad_key
    ):
        up = client.post(
            "/api/v1/documents/upload",
            files={
                "files": (
                    "wfh.txt",
                    (
                        b"Document ID: POL-WFH-9\nEffective Date: 2026-01-01\n"
                        b"Maximum work-from-home allowance is 2 days per week."
                    ),
                    "text/plain",
                )
            },
        )
        assert up.status_code == 200

        res = client.post(
            "/api/v1/llm/chat",
            json={
                "messages": [
                    {"role": "user", "content": "What is the maximum work-from-home allowance?"}
                ]
            },
        )
        assert res.status_code == 502
        assert bad_key not in res.json()["detail"]
