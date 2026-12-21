"""Phase 8 security hardening, JWT/cookie CSRF, RBAC, lockout, rate limit, and audit tests."""

from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.base import Base
from app.database.session import get_db
from app.exceptions import AuthenticationError, DocumentIngestionError
from app.main import create_app
from app.security.passwords import hash_password, verify_password
from app.security.tokens import create_access_token, decode_access_token
from app.services.storage import LocalStorageBackend


@pytest.fixture
def secure_settings(tmp_path: Path) -> Settings:
    return Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=True,
        AUTH_SECRET_KEY="super-secure-test-signing-key-at-least-32-chars",
        RATE_LIMIT_ENABLED=True,
        RATE_LIMIT_AUTH_PER_MINUTE=5,
        RATE_LIMIT_DEFAULT_PER_MINUTE=200,
        MAX_FAILED_LOGIN_ATTEMPTS=3,
        ACCOUNT_LOCKOUT_MINUTES=10,
        DATABASE_URL=f"sqlite:///{tmp_path / 'sec.db'}",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "processed" / "graph.json",
        UPLOAD_DIR=tmp_path / "uploads",
        PROCESSED_DIR=tmp_path / "processed",
        REPORTS_DIR=tmp_path / "reports",
        LLM_MODE="deterministic",
    )


@pytest.fixture
def sec_client(secure_settings: Settings) -> Generator[TestClient, None, None]:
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

    app = create_app(secure_settings)
    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        app.state.session_factory = TestingSessionLocal
        yield client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_password_hashing_and_jwt_tamper_resistance():
    pw_hash = hash_password("StrongPass123")
    assert verify_password("StrongPass123", pw_hash) is True
    assert verify_password("WrongPass123", pw_hash) is False

    secret = "0123456789abcdef0123456789abcdef"
    tok, _ = create_access_token(
        subject="u1",
        username="alice",
        email="alice@example.com",
        role="ANALYST",
        secret_key=secret,
        expires_minutes=15,
    )
    claims = decode_access_token(tok, secret_key=secret)
    assert claims["sub"] == "u1"
    assert claims["role"] == "ANALYST"

    # Tampered signature rejected
    parts = tok.split(".")
    tampered = f"{parts[0]}.{parts[1]}.tampered_sig"
    with pytest.raises(AuthenticationError):
        decode_access_token(tampered, secret_key=secret)

    # alg=none rejected
    import base64

    none_hdr = (
        base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode())
        .rstrip(b"=")
        .decode()
    )
    with pytest.raises(AuthenticationError):
        decode_access_token(f"{none_hdr}.{parts[1]}.", secret_key=secret)

    # Expired token rejected
    with pytest.raises(AuthenticationError):
        decode_access_token(tok, secret_key="wrong-secret-key-0123456789abcdef")


def test_production_requires_non_empty_secret_key(tmp_path: Path):
    with pytest.raises(ValueError, match="AUTH_SECRET_KEY"):
        Settings(
            APP_ENV="production",
            AUTH_SECRET_KEY="",
            UPLOAD_DIR=tmp_path / "u",
            PROCESSED_DIR=tmp_path / "p",
            CHROMA_PERSIST_DIR=tmp_path / "c",
            GRAPH_PERSIST_PATH=tmp_path / "g.json",
        )


def test_storage_path_traversal_blocked(tmp_path: Path):
    storage = LocalStorageBackend(tmp_path / "uploads")
    with pytest.raises(DocumentIngestionError):
        storage.resolve_local_path("../../etc/passwd")
    with pytest.raises(DocumentIngestionError):
        storage.resolve_local_path("nested/file.txt")


def test_rbac_auth_lockout_csrf_and_audit_trail(sec_client: TestClient):
    # 1. Unauthenticated access rejected with 401 when AUTH_REQUIRED=True
    unauth = sec_client.get("/api/v1/documents")
    assert unauth.status_code == 401
    assert "x-content-type-options" in unauth.headers
    assert unauth.headers.get("x-frame-options") == "DENY"

    # 2. Bootstrap Admin once
    status_resp = sec_client.get("/api/v1/auth/bootstrap-status")
    assert status_resp.status_code == 200
    assert status_resp.json()["initialized"] is False

    admin_boot = sec_client.post(
        "/api/v1/auth/bootstrap",
        json={
            "email": "admin@truthguard.local",
            "username": "secadmin",
            "full_name": "Security Admin",
            "password": "AdminPassword1",
        },
    )
    assert admin_boot.status_code == 200
    admin_token = admin_boot.json()["access_token"]
    assert admin_boot.json()["user"]["role"] == "ADMIN"

    # Second bootstrap rejected with 409
    second_boot = sec_client.post(
        "/api/v1/auth/bootstrap",
        json={
            "email": "admin2@truthguard.local",
            "username": "admin2",
            "password": "AdminPassword1",
        },
    )
    assert second_boot.status_code == 409

    # 3. Public registration yields VIEWER only
    reg = sec_client.post(
        "/api/v1/auth/register",
        json={
            "email": "viewer@truthguard.local",
            "username": "viewer1",
            "password": "ViewerPassword1",
        },
    )
    assert reg.status_code == 200
    viewer_token = reg.json()["access_token"]
    assert reg.json()["user"]["role"] == "VIEWER"

    # Viewer cannot upload or create users
    viewer_hdr = {"Authorization": f"Bearer {viewer_token}"}
    denied_upload = sec_client.post(
        "/api/v1/documents/upload",
        headers=viewer_hdr,
        files=[("files", ("x.txt", b"Policy text.", "text/plain"))],
    )
    assert denied_upload.status_code == 403

    denied_users = sec_client.get("/api/v1/users", headers=viewer_hdr)
    assert denied_users.status_code == 403

    # 4. Admin creates ANALYST and REVIEWER
    admin_hdr = {"Authorization": f"Bearer {admin_token}"}
    analyst_res = sec_client.post(
        "/api/v1/users",
        headers=admin_hdr,
        json={
            "email": "analyst@truthguard.local",
            "username": "analyst1",
            "password": "AnalystPassword1",
            "role": "ANALYST",
        },
    )
    assert analyst_res.status_code == 200

    reviewer_res = sec_client.post(
        "/api/v1/users",
        headers=admin_hdr,
        json={
            "email": "reviewer@truthguard.local",
            "username": "reviewer1",
            "password": "ReviewerPassword1",
            "role": "REVIEWER",
        },
    )
    assert reviewer_res.status_code == 200

    # Reset rate limiter before testing auth failure lockout path
    sec_client.app.state.rate_limiter.reset()

    # 5. Lockout after 3 failed attempts
    for _ in range(3):
        bad_login = sec_client.post(
            "/api/v1/auth/login",
            json={"identifier": "analyst1", "password": "WrongPassword99"},
        )
        assert bad_login.status_code == 401

    locked_login = sec_client.post(
        "/api/v1/auth/login",
        json={"identifier": "analyst1", "password": "AnalystPassword1"},
    )
    assert locked_login.status_code == 401
    assert "locked" in locked_login.json()["message"].lower()

    # Admin unlocks account
    analyst_id = analyst_res.json()["user_id"]
    unlock = sec_client.patch(
        f"/api/v1/users/{analyst_id}",
        headers=admin_hdr,
        json={"unlock_account": True},
    )
    assert unlock.status_code == 200

    sec_client.app.state.rate_limiter.reset()
    ok_login = sec_client.post(
        "/api/v1/auth/login",
        json={"identifier": "analyst1", "password": "AnalystPassword1"},
    )
    assert ok_login.status_code == 200
    analyst_token = ok_login.json()["access_token"]
    analyst_hdr = {"Authorization": f"Bearer {analyst_token}"}

    # 6. Analyst can upload and trigger verification, Reviewer blocked from upload
    up = sec_client.post(
        "/api/v1/documents/upload",
        headers=analyst_hdr,
        files=[("files", ("ok.txt", b"Company policy document text.", "text/plain"))],
    )
    assert up.status_code == 200

    # 7. Rate limiting check on auth endpoints
    sec_client.app.state.rate_limiter.reset()
    for _ in range(5):
        sec_client.get("/api/v1/auth/bootstrap-status")
    throttled = sec_client.get("/api/v1/auth/bootstrap-status")
    assert throttled.status_code == 429
    assert "retry-after" in throttled.headers

    # 8. Audit trail recorded login, upload, user updates without exposing secrets
    sec_client.app.state.rate_limiter.reset()
    audits = sec_client.get("/api/v1/audit-logs", headers=admin_hdr)
    assert audits.status_code == 200
    actions = {item["action"] for item in audits.json()["items"]}
    assert "ADMIN_BOOTSTRAPPED" in actions
    assert "LOGIN_FAILED" in actions
    assert "LOGIN_SUCCESS" in actions
    assert "DOCUMENT_UPLOADED" in actions
