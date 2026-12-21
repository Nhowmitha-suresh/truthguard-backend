"""Stage 9 regression tests: Temporary sessions, permanent KB isolation, canonical counts,
honest model evaluation metrics, noise filtering, and Amendment A/date fixes."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.base import Base
from app.database.models import User
from app.database.session import get_db
from app.main import create_app
from app.security.passwords import hash_password
from app.security.tokens import create_access_token


def _build_ctx(
    tmp_path: Path, *, auth_required: bool
) -> tuple[
    TestClient,
    sessionmaker[Session],
    Settings,
    object,
]:
    settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=auth_required,
        AUTH_SECRET_KEY="test-secret-key-for-unit-tests-only-32-chars",
        DATABASE_URL=f"sqlite:///{tmp_path / 'temp_sessions.db'}",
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
    def _fk_on(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )

    def _override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app(settings)
    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)
    client.__enter__()
    return client, TestingSessionLocal, settings, engine


def test_temporary_session_strict_isolation_and_cleanup(tmp_path: Path) -> None:
    client, _sf, settings, engine = _build_ctx(tmp_path, auth_required=False)
    try:
        # 1. Seed 1 permanent document in Permanent KB
        perm_res = client.post(
            "/api/v1/documents/upload",
            files={
                "files": (
                    "master_travel_policy.txt",
                    b"Document ID: TRV-001\nEffective Date: 2025-01-01\n"
                    b"Authority: Global Policy Committee\n"
                    b"Clause 3.1: Hotel lodging limit is 220 USD per night.\n",
                    "text/plain",
                )
            },
        )
        assert perm_res.status_code == 200
        perm_doc_id = perm_res.json()["items"][0]["document_id"]
        assert client.post(f"/api/v1/documents/{perm_doc_id}/evidence/extract").status_code == 200
        assert (
            client.post(
                f"/api/v1/documents/{perm_doc_id}/claims/extract", json={"use_llm": False}
            ).status_code
            == 200
        )

        # 2. Create isolated temporary session & upload conflicting files
        sess_res = client.post("/api/v1/temp-sessions", json={"title": "Ad-hoc Contract Review"})
        assert sess_res.status_code == 200
        sid = sess_res.json()["session_id"]

        up_res = client.post(
            f"/api/v1/temp-sessions/{sid}/upload",
            files=[
                (
                    "files",
                    (
                        "vendor_sla_v1.txt",
                        b"Document ID: SLA-100\nEffective Date: 2025-01-01\n"
                        b"Vendor escalation response SLA is 12 hours.\n",
                        "text/plain",
                    ),
                ),
                (
                    "files",
                    (
                        "vendor_sla_amendment.txt",
                        b"Document ID: SLA-101\nEffective Date: 2025-09-01\n"
                        b"Amendment Notice to SLA-100: Vendor escalation response SLA "
                        b"is 4 hours.\n",
                        "text/plain",
                    ),
                ),
            ],
        )
        assert up_res.status_code == 200
        up_json = up_res.json()
        assert up_json["uploaded_count"] == 2
        assert len(up_json["session"]["documents"]) == 2
        temp_doc_ids = {d["document_id"] for d in up_json["session"]["documents"]}

        # 3. Verify Permanent KB, Dashboard, Search, Evidence, Claims, Graph remain 100% isolated!
        perm_docs = client.get("/api/v1/documents").json()
        assert perm_docs["total"] == 1
        assert {d["document_id"] for d in perm_docs["items"]}.isdisjoint(temp_doc_ids)

        dash = client.get("/api/v1/dashboard/summary").json()
        assert dash["total_documents"] == 1
        assert "canonical_counts" in dash

        graph = client.get("/api/v1/graph?refresh=true").json()
        assert "canonical_counts" in graph
        assert (
            dash["canonical_counts"]["detected_conflicts"]
            == graph["canonical_counts"]["detected_conflicts"]
        )
        graph_doc_ids = {
            n["metadata"].get("document_id") for n in graph["nodes"] if n["node_type"] == "DOCUMENT"
        }
        assert graph_doc_ids == {perm_doc_id}

        search_res = client.get("/api/v1/search?q=escalation").json()
        assert search_res["total"] == 0

        # Temporary session evidence & claims are inspectable via temp-session API,
        # while permanent /evidence and /claims strictly exclude temporary documents.
        temp_evs = client.get(f"/api/v1/temp-sessions/{sid}/evidence")
        assert temp_evs.status_code == 200
        assert temp_evs.json()["total"] >= 2
        temp_cls = client.get(f"/api/v1/temp-sessions/{sid}/claims")
        assert temp_cls.status_code == 200
        assert temp_cls.json()["total"] >= 2
        perm_cls = client.get("/api/v1/claims?limit=100").json()
        assert all(c["document_id"] == perm_doc_id for c in perm_cls["items"])
        perm_evs = client.get("/api/v1/evidence?limit=100").json()
        assert all(e["document_id"] == perm_doc_id for e in perm_evs["items"])

        for tdid in temp_doc_ids:
            assert client.get(f"/api/v1/documents/{tdid}").status_code == 404

        # 4. Ask TruthGuard point-in-time within session (both historical & current)
        ask_hist = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={
                "question": "What is the vendor escalation response SLA?",
                "as_of_date": "2025-05-01",
            },
        )
        assert ask_hist.status_code == 200
        hist_data = ask_hist.json()
        assert hist_data["temporal_mode"] == "HISTORICAL"
        assert "12 hours" in hist_data["answer"]
        assert "SLA-101" not in hist_data["answer"]

        ask_curr = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={
                "question": "What is the vendor escalation response SLA?",
                "as_of_date": "2025-10-01",
            },
        )
        assert ask_curr.status_code == 200
        assert len(ask_curr.json()["supporting_evidence"]) >= 1
        assert len(ask_curr.json()["reasoning_trace"]) >= 3

        # 5. Uploading duplicate inside temp session skips duplicate cleanly
        dup_temp = client.post(
            f"/api/v1/temp-sessions/{sid}/upload",
            files=[
                (
                    "files",
                    (
                        "vendor_sla_v1_copy.txt",
                        b"Document ID: SLA-100\nEffective Date: 2025-01-01\n"
                        b"Vendor escalation response SLA is 12 hours.\n",
                        "text/plain",
                    ),
                )
            ],
        )
        assert dup_temp.status_code == 200
        assert dup_temp.json()["duplicate_count"] == 1

        # Same file CAN still be uploaded cleanly to a second independent session
        sess2 = client.post("/api/v1/temp-sessions", json={"title": "Second Session"}).json()
        sid2 = sess2["session_id"]
        up2 = client.post(
            f"/api/v1/temp-sessions/{sid2}/upload",
            files=[
                (
                    "files",
                    (
                        "vendor_sla_v1.txt",
                        b"Document ID: SLA-100\nEffective Date: 2025-01-01\n"
                        b"Vendor escalation response SLA is 12 hours.\n",
                        "text/plain",
                    ),
                )
            ],
        )
        assert up2.status_code == 200
        assert up2.json()["uploaded_count"] == 1
        assert up2.json()["duplicate_count"] == 0

        # 6. Clear temp session 1 -> deletes files and temp DB rows cleanly, Permanent KB untouched
        del_res = client.delete(f"/api/v1/temp-sessions/{sid}")
        assert del_res.status_code == 200
        assert del_res.json()["deleted_documents"] == 2
        assert del_res.json()["deleted_files"] >= 2
        assert not (Path(settings.UPLOAD_DIR) / "temp_sessions" / sid).exists()
        assert client.get(f"/api/v1/temp-sessions/{sid}").status_code == 404
        assert client.get("/api/v1/documents").json()["total"] == 1
    finally:
        client.__exit__(None, None, None)
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_temporary_session_cross_user_isolation(tmp_path: Path) -> None:
    client, sf, settings, engine = _build_ctx(tmp_path, auth_required=True)
    try:
        with sf() as db:
            u1 = User(
                user_id=str(uuid4()),
                email="alice@truthguard.local",
                username="alice",
                full_name="Alice Analyst",
                role="ANALYST",
                password_hash=hash_password("StrongPass123!"),
                is_active=True,
            )
            u2 = User(
                user_id=str(uuid4()),
                email="bob@truthguard.local",
                username="bob",
                full_name="Bob Analyst",
                role="ANALYST",
                password_hash=hash_password("StrongPass123!"),
                is_active=True,
            )
            db.add_all([u1, u2])
            db.commit()
            tok_a, _ = create_access_token(
                subject=u1.user_id,
                username=u1.username,
                email=u1.email,
                role=u1.role,
                secret_key=settings.effective_auth_secret,
                expires_minutes=30,
            )
            tok_b, _ = create_access_token(
                subject=u2.user_id,
                username=u2.username,
                email=u2.email,
                role=u2.role,
                secret_key=settings.effective_auth_secret,
                expires_minutes=30,
            )

        h_a = {"Authorization": f"Bearer {tok_a}"}
        h_b = {"Authorization": f"Bearer {tok_b}"}

        sess = client.post("/api/v1/temp-sessions", json={"title": "Alice Private"}, headers=h_a)
        assert sess.status_code == 200
        sid = sess.json()["session_id"]

        # Bob cannot view, upload to, ask, compare, or delete Alice's session
        assert client.get(f"/api/v1/temp-sessions/{sid}", headers=h_b).status_code == 403
        assert (
            client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                json={"question": "test"},
                headers=h_b,
            ).status_code
            == 403
        )
        assert client.get(f"/api/v1/temp-sessions/{sid}/evidence", headers=h_b).status_code == 403
        assert client.get(f"/api/v1/temp-sessions/{sid}/claims", headers=h_b).status_code == 403
        assert client.delete(f"/api/v1/temp-sessions/{sid}", headers=h_b).status_code == 403

        # Bob's session list does not contain Alice's session
        bob_list = client.get("/api/v1/temp-sessions", headers=h_b).json()
        assert bob_list["total"] == 0
    finally:
        client.__exit__(None, None, None)
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_noise_filter_single_letter_amendment_and_honest_evaluation(tmp_path: Path) -> None:
    client, _sf, _settings, engine = _build_ctx(tmp_path, auth_required=False)
    try:
        # 1. Noise filter rejects README / lock / temp uploads cleanly without polluting DB
        noise = client.post(
            "/api/v1/documents/upload",
            files=[
                ("files", ("README.txt", b"Dataset instructions only", "text/plain")),
                ("files", ("~$master.docx", b"temp lock bytes", "application/octet-stream")),
                ("files", ("backup.tmp", b"temporary buffer", "text/plain")),
            ],
        )
        assert noise.status_code == 200
        noise_body = noise.json()
        assert noise_body["uploaded_count"] == 0
        assert noise_body["failed_count"] == 3
        assert client.get("/api/v1/documents").json()["total"] == 0

        # 2. Amendment B referencing "Amendment A" + "Effective 1 December 2025:" resolves cleanly
        am_a_res = client.post(
            "/api/v1/documents/upload",
            files={
                "files": (
                    "Amendment A - Hotel Cap Update.txt",
                    b"Amendment A\nEffective 1 July 2025:\n"
                    b"Clause 3.1: Lodging allowance is capped at 260 USD per night.\n",
                    "text/plain",
                )
            },
        ).json()
        am_a_id = am_a_res["items"][0]["document_id"]
        assert client.post(f"/api/v1/documents/{am_a_id}/evidence/extract").status_code == 200

        am_b_res = client.post(
            "/api/v1/documents/upload",
            files={
                "files": (
                    "Amendment B - Hotel Cap Revision.txt",
                    b"Amendment B\nEffective 1 December 2025:\n"
                    b"Clause 3.1 of Amendment A is hereby replaced to allow 310 USD per night.\n",
                    "text/plain",
                )
            },
        ).json()
        am_b_id = am_b_res["items"][0]["document_id"]
        assert am_b_res["items"][0]["status"] == "COMPLETED"
        detail_b = client.get(f"/api/v1/documents/{am_b_id}").json()
        assert detail_b["effective_date"] == "2025-12-01"

        assert client.post(f"/api/v1/documents/{am_b_id}/evidence/extract").status_code == 200
        extract_b = client.post(
            f"/api/v1/documents/{am_b_id}/claims/extract", json={"use_llm": False}
        )
        assert extract_b.status_code == 200
        am_extract = client.post(
            f"/api/v1/documents/{am_b_id}/amendments/extract",
            json={"create_relationships": True},
        )
        assert am_extract.status_code == 200
        am_items = am_extract.json()["amendments"]
        assert len(am_items) >= 1
        assert am_items[0]["target_document_id"] == am_a_id
        assert am_items[0]["effective_date"] == "2025-12-01"

        # 3. Honest evaluation emits UI-aligned keys without category-name hardcoded 100%
        syn = client.post(
            "/api/v1/ai-lab/datasets/synthetic-sample",
            json={"name": "Honest Eval", "version": "v1.0", "samples_per_category": 10, "seed": 7},
        ).json()
        models = client.get("/api/v1/ai-lab/models").json()["items"]
        base_id = next(m["model_id"] for m in models if m["is_pretrained_baseline"])
        ev = client.post(
            "/api/v1/ai-lab/evaluations",
            json={"dataset_id": syn["dataset_id"], "baseline_model_id": base_id},
        )
        assert ev.status_code == 200
        metrics = ev.json()["metrics_baseline"]
        assert "temporal_validity_accuracy" in metrics
        assert "json_format_accuracy" in metrics
        assert "fabricated_citation_rate" in metrics
        assert "evidence_citation_validity" in metrics
        # Offline deterministic mode must never fabricate live generative QA validity
        assert metrics["evidence_citation_validity"] == 0.0
    finally:
        client.__exit__(None, None, None)
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
