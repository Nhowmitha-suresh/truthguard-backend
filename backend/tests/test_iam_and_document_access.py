"""Comprehensive regression tests for Multi-User IAM, Document Access Control, and Chat Scoping."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.database.base import Base
from app.database.models.audit import AuditEvent
from app.database.models.user import User
from app.database.session import create_engine_for_url, create_session_factory, get_db
from app.main import create_app
from app.schemas.enums import UserRole
from app.security.auth import AuthenticatedUser, get_current_user


@pytest.fixture()
def iam_env(tmp_path: Path):
    """Create an isolated TruthGuard app with AUTH_REQUIRED=True and switchable active user."""
    db_path = tmp_path / "iam_test.db"
    settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=True,
        LLM_MODE="deterministic",
        USE_DETERMINISTIC_LLM=True,
        DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
        UPLOAD_DIR=tmp_path / "uploads",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "graph" / "kg.json",
        AI_LAB_DIR=tmp_path / "ai_lab",
    )
    get_settings.cache_clear()
    engine = create_engine_for_url(settings.DATABASE_URL)
    session_local = create_session_factory(engine)
    Base.metadata.create_all(engine)

    users = {
        "admin": AuthenticatedUser(
            user_id="00000000-0000-0000-0000-000000000001",
            username="admin_user",
            email="admin@truthguard.local",
            role=UserRole.ADMIN,
            is_anonymous=False,
        ),
        "analyst": AuthenticatedUser(
            user_id="00000000-0000-0000-0000-000000000002",
            username="analyst_user",
            email="analyst@truthguard.local",
            role=UserRole.ANALYST,
            is_anonymous=False,
        ),
        "reviewer": AuthenticatedUser(
            user_id="00000000-0000-0000-0000-000000000003",
            username="reviewer_user",
            email="reviewer@truthguard.local",
            role=UserRole.REVIEWER,
            is_anonymous=False,
        ),
        "viewer": AuthenticatedUser(
            user_id="00000000-0000-0000-0000-000000000004",
            username="viewer_user",
            email="viewer@truthguard.local",
            role=UserRole.VIEWER,
            is_anonymous=False,
        ),
        "viewer2": AuthenticatedUser(
            user_id="00000000-0000-0000-0000-000000000005",
            username="viewer2_user",
            email="viewer2@truthguard.local",
            role=UserRole.VIEWER,
            is_anonymous=False,
        ),
    }

    with session_local() as db:
        for u in users.values():
            db.add(
                User(
                    user_id=u.user_id,
                    username=u.username,
                    email=u.email,
                    password_hash="not-used-in-override",
                    full_name=u.username,
                    role=u.role.value,
                    is_active=True,
                )
            )
        db.commit()

    active_holder = {"user": users["admin"]}
    app = create_app(settings=settings)

    def _override_get_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = lambda: active_holder["user"]

    with TestClient(app) as client:
        yield client, users, active_holder, session_local


def test_upload_role_separation_and_temp_session_isolation(iam_env) -> None:
    """ADMIN/ANALYST can upload permanent KB docs; VIEWER/REVIEWER get 403 on KB but 200 on temp."""
    client, users, active, _session_local = iam_env

    # 1. ADMIN uploads permanent doc -> allowed
    active["user"] = users["admin"]
    r_admin = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files={
            "files": (
                "admin_policy.txt",
                b"Employees must submit receipts within 14 days.",
                "text/plain",
            )
        },
    )
    assert r_admin.status_code in (200, 201), r_admin.text
    assert r_admin.json()["uploaded_count"] == 1

    # 2. ANALYST uploads permanent doc -> allowed & auto-granted MANAGE access
    active["user"] = users["analyst"]
    r_analyst = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files={
            "files": (
                "analyst_policy.txt",
                b"Remote stipend is 500 USD per year.",
                "text/plain",
            )
        },
    )
    assert r_analyst.status_code in (200, 201), r_analyst.text
    analyst_doc_id = r_analyst.json()["items"][0]["document_id"]

    # Analyst sees their own upload in /documents
    list_analyst = client.get("/api/v1/documents")
    assert list_analyst.status_code == 200
    assert [d["document_id"] for d in list_analyst.json()["items"]] == [analyst_doc_id]

    # 3. VIEWER and REVIEWER blocked from permanent KB upload (403)
    for role_key in ("viewer", "reviewer"):
        active["user"] = users[role_key]
        r_perm = client.post(
            "/api/v1/documents/upload",
            files={"files": ("forbidden.txt", b"Unauthorized permanent doc.", "text/plain")},
        )
        assert r_perm.status_code == 403

    # 4. VIEWER can create & upload to their own temporary session; viewer2 cannot access it
    active["user"] = users["viewer"]
    sess_resp = client.post("/api/v1/temp-sessions", json={"title": "Viewer Private Session"})
    assert sess_resp.status_code in (200, 201), sess_resp.text
    session_id = sess_resp.json()["session_id"]

    temp_up = client.post(
        f"/api/v1/temp-sessions/{session_id}/upload",
        files={"files": ("temp_note.txt", b"Temporary policy note: 3 days WFH.", "text/plain")},
    )
    assert temp_up.status_code in (200, 201), temp_up.text
    assert temp_up.json()["uploaded_count"] == 1

    # Temp doc must NOT appear in permanent /api/v1/documents
    active["user"] = users["admin"]
    admin_docs = client.get("/api/v1/documents").json()["items"]
    assert all(d["filename"] != "temp_note.txt" for d in admin_docs)

    # Another viewer cannot read or upload to viewer's temporary session
    active["user"] = users["viewer2"]
    other_get = client.get(f"/api/v1/temp-sessions/{session_id}")
    assert other_get.status_code in (403, 404)


def test_least_privilege_grant_revoke_and_audit_trail(iam_env) -> None:
    """Non-ADMIN users start with zero permanent doc access; Admin grant/revoke controls access."""
    client, users, active, session_local = iam_env

    # Admin uploads two permanent documents
    active["user"] = users["admin"]
    up1 = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files={
            "files": (
                "hr_leave_policy.txt",
                b"Full-time employees receive 20 days of annual paid leave per calendar year.",
                "text/plain",
            )
        },
    )
    assert up1.status_code in (200, 201)
    doc1_id = up1.json()["items"][0]["document_id"]

    up2 = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files={
            "files": (
                "exec_comp_secret.txt",
                b"Executive bonus pool is 15% of net operating margin.",
                "text/plain",
            )
        },
    )
    assert up2.status_code in (200, 201)
    doc2_id = up2.json()["items"][0]["document_id"]

    # VIEWER starts with least-privilege: 0 docs/claims/evidence/graph, 403 on direct IDs
    active["user"] = users["viewer"]
    assert client.get("/api/v1/documents").json()["total"] == 0
    assert client.get("/api/v1/claims").json()["total"] == 0
    assert client.get("/api/v1/evidence").json()["total"] == 0
    assert client.get("/api/v1/relationships").json()["total"] == 0
    assert client.get("/api/v1/graph").json()["nodes"] == []

    assert client.get(f"/api/v1/documents/{doc1_id}").status_code == 403
    assert client.get(f"/api/v1/documents/{doc1_id}/claims").status_code == 403
    assert client.get(f"/api/v1/documents/{doc1_id}/evidence").status_code == 403
    assert client.get(f"/api/v1/graph/documents/{doc1_id}").status_code == 403
    assert (
        client.post(
            "/api/v1/llm/chat",
            json={
                "messages": [{"role": "user", "content": "What is the leave policy?"}],
                "selected_document_ids": [doc1_id],
            },
        ).status_code
        == 403
    )

    # Admin grants READ access to viewer_user on doc1_id ONLY
    active["user"] = users["admin"]
    grant_resp = client.post(
        f"/api/v1/documents/{doc1_id}/access",
        json={"user_id": users["viewer"].user_id, "access_level": "READ"},
    )
    assert grant_resp.status_code in (200, 201), grant_resp.text
    policy_id = grant_resp.json()["policy_id"]

    # Admin can also grant role-based access (REVIEWER -> doc2_id)
    role_grant = client.post(
        f"/api/v1/documents/{doc2_id}/access",
        json={"role": "REVIEWER", "access_level": "READ"},
    )
    assert role_grant.status_code in (200, 201), role_grant.text

    # Viewer now sees ONLY doc1_id across documents, claims, graph, and chat; doc2_id remains 403
    active["user"] = users["viewer"]
    docs_v = client.get("/api/v1/documents").json()
    assert [d["document_id"] for d in docs_v["items"]] == [doc1_id]
    assert client.get(f"/api/v1/documents/{doc1_id}").status_code == 200
    assert client.get(f"/api/v1/documents/{doc2_id}").status_code == 403

    graph_v = client.get("/api/v1/graph").json()
    graph_doc_ids = {n["document_id"] for n in graph_v["nodes"] if n.get("document_id")}
    assert doc2_id not in graph_doc_ids

    # Chat scoped to doc1_id returns grounded answer + claims + versions + inline_graph
    chat_resp = client.post(
        "/api/v1/llm/chat",
        json={
            "messages": [{"role": "user", "content": "How many days of annual paid leave?"}],
            "selected_document_ids": [doc1_id],
        },
    )
    assert chat_resp.status_code == 200, chat_resp.text
    chat_body = chat_resp.json()
    assert chat_body["selected_document_ids"] == [doc1_id]
    assert len(chat_body["citations"]) >= 1
    assert all(c["document_id"] == doc1_id for c in chat_body["citations"])
    assert len(chat_body["document_versions"]) >= 1
    assert all(v["document_id"] == doc1_id for v in chat_body["document_versions"])
    assert all(cl["document_id"] == doc1_id for cl in chat_body["related_claims"])
    if chat_body.get("inline_graph"):
        ig_docs = {
            n["document_id"] for n in chat_body["inline_graph"]["nodes"] if n.get("document_id")
        }
        assert doc2_id not in ig_docs

    # Reviewer sees doc2_id via role grant, not doc1_id
    active["user"] = users["reviewer"]
    docs_rev = client.get("/api/v1/documents").json()
    assert [d["document_id"] for d in docs_rev["items"]] == [doc2_id]

    # Admin revokes viewer's access -> viewer immediately loses access
    active["user"] = users["admin"]
    rev_resp = client.delete(f"/api/v1/documents/{doc1_id}/access/{policy_id}")
    assert rev_resp.status_code in (200, 204)

    active["user"] = users["viewer"]
    assert client.get("/api/v1/documents").json()["total"] == 0
    assert client.get(f"/api/v1/documents/{doc1_id}").status_code == 403

    # Verify AuditEvents were recorded for grant & revoke
    with session_local() as db:
        events = db.query(AuditEvent).all()
        actions = {e.action for e in events}
        assert "DOCUMENT_ACCESS_GRANTED" in actions
        assert "DOCUMENT_ACCESS_REVOKED" in actions
