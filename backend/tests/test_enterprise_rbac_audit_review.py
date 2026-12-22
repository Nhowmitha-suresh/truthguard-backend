"""Enterprise RBAC, role-specific dashboards, document audit, and human review queue tests."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.database.base import Base
from app.database.models.user import User
from app.database.models.verification import VerificationRecord
from app.database.session import create_engine_for_url, create_session_factory, get_db
from app.main import create_app
from app.schemas.enums import UserRole
from app.security.auth import AuthenticatedUser, get_current_user


@pytest.fixture()
def rbac_env(tmp_path: Path):
    db_path = tmp_path / "rbac_enterprise.db"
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
            user_id="00000000-0000-0000-0000-000000000011",
            username="admin_user",
            email="admin@truthguard.local",
            role=UserRole.ADMIN,
            is_anonymous=False,
        ),
        "analyst": AuthenticatedUser(
            user_id="00000000-0000-0000-0000-000000000012",
            username="analyst_user",
            email="analyst@truthguard.local",
            role=UserRole.ANALYST,
            is_anonymous=False,
        ),
        "reviewer": AuthenticatedUser(
            user_id="00000000-0000-0000-0000-000000000013",
            username="reviewer_user",
            email="reviewer@truthguard.local",
            role=UserRole.REVIEWER,
            is_anonymous=False,
        ),
        "viewer": AuthenticatedUser(
            user_id="00000000-0000-0000-0000-000000000014",
            username="viewer_user",
            email="viewer@truthguard.local",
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
                    password_hash="not-used",
                    full_name=u.username,
                    role=u.role.value,
                    is_active=True,
                )
            )
        db.commit()

    active = {"user": users["admin"]}
    app = create_app(settings=settings)

    def _override_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: active["user"]

    with TestClient(app) as client:
        yield client, users, active, session_local


def test_role_auth_dashboards_scoped_search_and_audit(rbac_env) -> None:
    """Verify /auth/me permissions, role dashboards, scoped search, and admin-only audit."""
    client, users, active, _session_local = rbac_env

    # 1. /auth/me returns role, dashboard_persona, effective_permissions
    active["user"] = users["admin"]
    me_admin = client.get("/api/v1/auth/me").json()
    assert me_admin["role"] == "ADMIN"
    assert me_admin["dashboard_persona"] == "ADMIN"
    assert "users:manage" in me_admin["effective_permissions"]

    active["user"] = users["reviewer"]
    me_rev = client.get("/api/v1/auth/me").json()
    assert me_rev["role"] == "REVIEWER"
    assert me_rev["dashboard_persona"] == "MANAGER"
    assert "review:decide" in me_rev["effective_permissions"]
    assert "users:manage" not in me_rev["effective_permissions"]

    active["user"] = users["viewer"]
    me_emp = client.get("/api/v1/auth/me").json()
    assert me_emp["role"] == "VIEWER"
    assert me_emp["dashboard_persona"] == "EMPLOYEE"

    # 2. Admin uploads a document; viewer tries unauthorized view & search
    active["user"] = users["admin"]
    up = client.post(
        "/api/v1/documents/upload?auto_process=true",
        files={"files": ("secret_budget.txt", b"Annual budget cap is 50000 USD.", "text/plain")},
    )
    assert up.status_code in (200, 201)
    doc_id = up.json()["items"][0]["document_id"]

    active["user"] = users["viewer"]
    assert client.get(f"/api/v1/documents/{doc_id}").status_code == 403
    assert client.get("/api/v1/search?q=secret_budget").json()["total"] == 0
    assert client.get("/api/v1/audit-logs").status_code == 403
    assert (
        client.post(f"/api/v1/users/{users['viewer'].user_id}/revoke-sessions").status_code == 403
    )

    # Reviewer also cannot read global audit logs
    active["user"] = users["reviewer"]
    assert client.get("/api/v1/audit-logs").status_code == 403

    # 3. Admin grants access, viewer views doc, admin audits SUCCESS & DENIED events
    active["user"] = users["admin"]
    assert (
        client.post(
            f"/api/v1/documents/{doc_id}/access",
            json={"user_id": users["viewer"].user_id, "access_level": "READ"},
        ).status_code
        == 200
    )

    active["user"] = users["viewer"]
    assert client.get(f"/api/v1/documents/{doc_id}").status_code == 200
    assert client.get("/api/v1/search?q=secret_budget").json()["total"] >= 1

    # Role-specific dashboard overview
    emp_dash = client.get("/api/v1/dashboard/role-overview").json()
    assert emp_dash["persona"] == "EMPLOYEE"
    assert emp_dash["authorized_document_count"] == 1

    active["user"] = users["admin"]
    adm_dash = client.get("/api/v1/dashboard/role-overview").json()
    assert adm_dash["persona"] == "ADMIN"
    assert adm_dash["users"]["total"] == 4

    # Admin audit filtering by document_id and result
    denied_logs = client.get(
        f"/api/v1/audit-logs?document_id={doc_id}&result=DENIED"
    ).json()
    assert denied_logs["total"] >= 1
    assert any(item["action"] == "DOCUMENT_ACCESS_DENIED" for item in denied_logs["items"])

    success_logs = client.get(
        f"/api/v1/audit-logs?document_id={doc_id}&result=SUCCESS"
    ).json()
    assert any(item["action"] == "DOCUMENT_VIEWED" for item in success_logs["items"])

    # Admin session revocation & user access inspection
    assert (
        client.post(f"/api/v1/users/{users['viewer'].user_id}/revoke-sessions").status_code == 200
    )
    user_acc = client.get(f"/api/v1/users/{users['viewer'].user_id}/access").json()
    assert user_acc["total"] == 1


def test_human_review_rbac_assignment_and_decision_history(rbac_env) -> None:
    """Verify unresolved verification creates review case, employee is 403, assign+decide work."""
    client, users, active, session_local = rbac_env

    ver_id = str(uuid4())
    with session_local() as db:
        db.add(
            VerificationRecord(
                verification_id=ver_id,
                query="Can contractor claim relocation stipend?",
                execution_mode="DETERMINISTIC",
                status="COMPLETED",
                decision="HUMAN_REVIEW_REQUIRED",
                primary_abstention_reason="CRITICAL_CONFLICT_UNRESOLVED",
                reason_codes=["CRITICAL_CONFLICT_UNRESOLVED"],
                review_required=True,
                explanation="Conflicting authority between handbook and contractor memo.",
            )
        )
        db.commit()

    # Admin enqueues review case
    active["user"] = users["admin"]
    enq = client.post("/api/v1/reviews", json={"verification_id": ver_id})
    assert enq.status_code in (200, 201), enq.text
    review_id = enq.json()["review_id"]
    assert enq.json()["workflow_status"] == "PENDING"

    # Employee (VIEWER / ANALYST) cannot list or view internal review cases
    for emp_key in ("viewer", "analyst"):
        active["user"] = users[emp_key]
        assert client.get("/api/v1/reviews").status_code == 403
        assert client.get(f"/api/v1/reviews/{review_id}").status_code == 403

    # Admin cannot assign to VIEWER (403)
    active["user"] = users["admin"]
    bad_assign = client.post(
        f"/api/v1/reviews/{review_id}/assign",
        json={"reviewer_user_id": users["viewer"].user_id},
    )
    assert bad_assign.status_code == 403

    # Admin assigns to REVIEWER -> IN_REVIEW
    good_assign = client.post(
        f"/api/v1/reviews/{review_id}/assign",
        json={"reviewer_user_id": users["reviewer"].user_id},
    )
    assert good_assign.status_code == 200, good_assign.text
    assert good_assign.json()["workflow_status"] == "IN_REVIEW"
    assert good_assign.json()["assigned_reviewer_username"] == "reviewer_user"

    # Reviewer submits decision -> RESOLVED, AI recommendation preserved, history has 2 entries
    active["user"] = users["reviewer"]
    dec = client.post(
        f"/api/v1/reviews/{review_id}/decision",
        json={
            "decision": "APPROVE",
            "explanation": "Confirmed with Legal that contractor memo supersedes prior draft.",
        },
    )
    assert dec.status_code == 200, dec.text
    body = dec.json()
    assert body["workflow_status"] == "RESOLVED"
    assert body["ai_recommendation"] == "HUMAN_REVIEW_REQUIRED"
    assert body["reviewer_decision"] == "APPROVE"
    assert len(body["decision_history"]) == 2
    assert [h["action"] for h in body["decision_history"]] == ["ASSIGNED", "DECISION_SUBMITTED"]
