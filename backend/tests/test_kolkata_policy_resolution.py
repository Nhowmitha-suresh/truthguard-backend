"""Regression tests for general policy resolution, applicability, and conflict semantics."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.database.base import Base
from app.database.session import create_engine_for_url, create_session_factory, get_db
from app.main import create_app

_UPLOAD_SRC = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "uploads"
    / "temp_sessions"
    / "dfc467c3-792d-4631-aeee-3758775433c4"
)

_VANGUARD_PDFS = [
    ("ecbed9edfc0b4d388f6f6a35182cb57b.pdf", "HR-POL-2024-001_Handbook_v2.1.pdf"),
    ("59956dd35506464f920e82930c80d17b.pdf", "HR-POL-2025-004_Handbook_v3.0.pdf"),
    ("1b3d65e59d724c53b18574e3be118a82.pdf", "ED-2026-07_Executive_Directive.pdf"),
    ("bee0562cbd544fcdbec6b997b3315d56.pdf", "HR-POL-2026-DRAFT_Handbook_v4.0.pdf"),
]


def _build_isolated_app(tmp_path: Path):
    settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{(tmp_path / 'kolkata_test.db').as_posix()}",
        UPLOAD_DIR=tmp_path / "uploads",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "graph" / "knowledge_graph.json",
        AI_LAB_DIR=tmp_path / "ai_lab",
        USE_DETERMINISTIC_LLM=True,
        LLM_MODE="deterministic",
    )
    get_settings.cache_clear()
    engine = create_engine_for_url(settings.DATABASE_URL)
    session_local = create_session_factory(engine)
    Base.metadata.create_all(engine)
    app = create_app(settings)

    def _override_get_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return app, engine, session_local


@pytest.mark.skipif(
    not all((_UPLOAD_SRC / src).exists() for src, _ in _VANGUARD_PDFS),
    reason="Vanguard evaluation PDFs not present in local workspace.",
)
def test_kolkata_policy_resolution_scenarios(tmp_path: Path) -> None:
    """Verify scenarios 1-5 and 7-10 against real ingested Vanguard HR PDFs."""
    app, engine, _ = _build_isolated_app(tmp_path)
    try:
        with TestClient(app) as client:
            sess = client.post("/api/v1/temp-sessions", json={"title": "kolkata"}).json()
            sid = sess["session_id"]
            for src_name, display_name in _VANGUARD_PDFS:
                with (_UPLOAD_SRC / src_name).open("rb") as fh:
                    up = client.post(
                        f"/api/v1/temp-sessions/{sid}/upload",
                        files={"files": (display_name, fh, "application/pdf")},
                    )
                assert up.status_code == 200

            # 1. 55 km, Band 3, full-time -> 4 days (ED-1.1), SUPPORTED, no conflicts
            r1 = client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                json={
                    "question": (
                        "I live 55 km from the Kolkata office and I am a full-time "
                        "Senior Software Engineer (Band 3). How many days per week do I "
                        "need to come into the office right now?"
                    ),
                    "as_of_date": "2026-12-18",
                },
            )
            assert r1.status_code == 200
            b1 = r1.json()
            assert b1["classification"] == "SUPPORTED"
            assert b1["detected_conflicts"] == []
            assert b1["decision"] == "4 DAYS PER WEEK"
            assert b1["short_answer"]
            assert "ED-2026-07" not in b1["short_answer"]
            assert b1["detailed_explanation"]
            assert "4 days per week" in b1["answer"]
            assert "ED-2026-07" in b1["answer"]

            # Also verify /api/v1/llm/chat on the same session agrees
            c1 = client.post(
                "/api/v1/llm/chat",
                json={
                    "messages": [
                        {
                            "role": "user",
                            "content": (
                                "I live 55 km from the Kolkata office and I am a full-time "
                                "Senior Software Engineer (Band 3). How many days per week do "
                                "I need to come into the office right now?"
                            ),
                        }
                    ],
                    "as_of_date": "2026-12-18",
                    "session_id": sid,
                },
            )
            assert c1.status_code == 200
            cb1 = c1.json()
            assert cb1["classification"] == "SUPPORTED"
            assert cb1["detected_conflicts"] == []
            assert cb1["decision"] == "4 DAYS PER WEEK"
            assert cb1["short_answer"]
            assert "ED-2026-07_Executive_Directive.pdf" not in cb1["short_answer"]
            assert cb1["detailed_explanation"]
            assert cb1["citations"][0]["filename"] == "ED-2026-07_Executive_Directive.pdf"

            # Test A: 7-hour international flight -> Answer-First decision NO
            c_flight = client.post(
                "/api/v1/llm/chat",
                json={
                    "messages": [
                        {
                            "role": "user",
                            "content": (
                                "Can I book Business Class for my 7-hour international flight?"
                            ),
                        }
                    ],
                    "as_of_date": "2026-12-18",
                    "session_id": sid,
                },
            )
            assert c_flight.status_code == 200
            cbf = c_flight.json()
            assert cbf["decision"] == "NO"
            assert cbf["short_answer"]
            assert "10" in cbf["short_answer"]
            assert cbf["detailed_explanation"]

            # 2. 45 km, full-time -> ED-2026-07 (rank 70) supersedes v3.0 (50 km, rank 60)
            r2 = client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                json={
                    "question": (
                        "I live 45 km from the Kolkata office and I am a full-time "
                        "Senior Software Engineer (Band 3). How many days per week must I "
                        "work in the office?"
                    ),
                    "as_of_date": "2026-12-18",
                },
            )
            assert r2.status_code == 200
            b2 = r2.json()
            assert b2["classification"] == "SUPPORTED"
            assert b2["detected_conflicts"] == []
            assert "4 days per week" in b2["answer"]

            # 3. Qualifying exception with documented CTO approval -> 2 days/week
            r3 = client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                json={
                    "question": (
                        "I am a full-time Principal Engineer in the Core RAG & Truth Guard "
                        "division living 45 km away with written CTO approval. How many "
                        "days per week do I need to come into the office?"
                    ),
                    "as_of_date": "2026-12-18",
                },
            )
            assert r3.status_code == 200
            b3 = r3.json()
            assert b3["classification"] == "SUPPORTED"
            assert b3["detected_conflicts"] == []
            assert "2-day per week" in b3["answer"]

            # 4. Similar role WITHOUT documented CTO approval -> does not grant 2-day carve-out
            r4 = client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                json={
                    "question": (
                        "I am a full-time Principal Engineer in the Core RAG & Truth Guard "
                        "division living 45 km from the office. How many days per week do I "
                        "need to come into the office?"
                    ),
                    "as_of_date": "2026-12-18",
                },
            )
            assert r4.status_code == 200
            b4 = r4.json()
            assert b4["classification"] == "SUPPORTED"
            assert "4 days per week" in b4["answer"]
            assert "written cto approval" in b4["answer"].lower()

            # 5 & 8. Draft v4.0 (2027-01-01) and unrelated leave/travel claims never appear
            all_cites = [c["filename"] for c in b1["supporting_evidence"]]
            assert "HR-POL-2026-DRAFT_Handbook_v4.0.pdf" not in all_cites
            for c in b1["supporting_evidence"]:
                q_low = c["quote"].lower()
                assert "calendar days" not in q_low
                assert "business class" not in q_low
                assert "parental leave" not in q_low

            # 7. Missing employment category -> UNRESOLVED + explicit clarification
            r7 = client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                json={
                    "question": (
                        "I live 55 km from the Kolkata office and I am a Senior Software "
                        "Engineer (Band 3). How many days per week do I need to come into "
                        "the office right now?"
                    ),
                    "as_of_date": "2026-12-18",
                },
            )
            assert r7.status_code == 200
            b7 = r7.json()
            assert b7["classification"] == "UNRESOLVED"
            assert b7["abstention_reason"] == "MISSING_EMPLOYMENT_CATEGORY"
            assert "full-time" in b7["answer"].lower()
            assert b7["detected_conflicts"] == []

            # 9. Historical date query (2025-06-01, before ED-2026-07 2026-08-10)
            r9 = client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                json={
                    "question": (
                        "I live 45 km from the Kolkata office and I am a full-time "
                        "employee. How many days per week must I come into the office?"
                    ),
                    "as_of_date": "2025-06-01",
                },
            )
            assert r9.status_code == 200
            b9 = r9.json()
            assert b9["classification"] == "SUPPORTED"
            assert "3 days per week" in b9["answer"]
            assert "HR-POL-2025-004" in b9["answer"]

            # 10. Reworded version of scenario 1 yields consistent SUPPORTED 4-day answer
            r10 = client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                json={
                    "question": (
                        "For a full-time Band 3 Senior Software Engineer commuting 55 km "
                        "to the Kolkata office, what is the current weekly in-office "
                        "attendance requirement?"
                    ),
                    "as_of_date": "2026-12-18",
                },
            )
            assert r10.status_code == 200
            b10 = r10.json()
            assert b10["classification"] == "SUPPORTED"
            assert b10["detected_conflicts"] == []
            assert "4 days per week" in b10["answer"]
    finally:
        engine.dispose()
        get_settings.cache_clear()


def test_genuine_active_conflict_returns_contradicted(tmp_path: Path) -> None:
    """Scenario 6: Two equal-rank active applicable policies with no precedence -> CONTRADICTED."""
    app, engine, _ = _build_isolated_app(tmp_path)
    try:
        with TestClient(app) as client:
            sess = client.post("/api/v1/temp-sessions", json={"title": "conflict-test"}).json()
            sid = sess["session_id"]

            policy_a = (
                b"Document ID: HR-ATT-A\n"
                b"Document Type: ORIGINAL_POLICY\n"
                b"Effective Date: 2026-01-01\n"
                b"Authority: HR Policy Committee\n\n"
                b"1. Attendance\n"
                b"Full-time employees must work on-site 4 days per week.\n"
            )
            policy_b = (
                b"Document ID: HR-ATT-B\n"
                b"Document Type: ORIGINAL_POLICY\n"
                b"Effective Date: 2026-01-01\n"
                b"Authority: HR Policy Committee\n\n"
                b"1. Attendance\n"
                b"Full-time employees must work on-site 2 days per week.\n"
            )

            up = client.post(
                f"/api/v1/temp-sessions/{sid}/upload",
                files=[
                    ("files", ("Policy_A.txt", policy_a, "text/plain")),
                    ("files", ("Policy_B.txt", policy_b, "text/plain")),
                ],
            )
            assert up.status_code == 200

            resp = client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                json={
                    "question": (
                        "How many days per week must full-time employees work in the office?"
                    ),
                    "as_of_date": "2026-12-18",
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["classification"] == "CONTRADICTED"
            assert len(body["detected_conflicts"]) >= 1
            assert len(body["contradicting_evidence"]) >= 2
    finally:
        engine.dispose()
        get_settings.cache_clear()


def test_custom_domain_amendment_and_unrelated_conflict_not_contradicted(tmp_path: Path) -> None:
    """Uploading custom-domain policy + higher-rank amendment + draft must not false-contradict."""
    app, engine, _ = _build_isolated_app(tmp_path)
    try:
        with TestClient(app) as client:
            sess = client.post("/api/v1/temp-sessions", json={"title": "custom-domain"}).json()
            sid = sess["session_id"]

            base_pol = (
                b"Document ID: SEC-2024-01\n"
                b"Document Type: ORIGINAL_POLICY\n"
                b"Effective Date: 2024-01-01\n"
                b"Authority: IT Security Team\n\n"
                b"1. Laptop Refresh\n"
                b"Full-time engineers may request a laptop refresh every 48 months.\n"
                b"2. Vendor Onboarding\n"
                b"Vendor onboarding requires 2 security questionnaires.\n"
            )
            amend_pol = (
                b"Document ID: SEC-2026-02\n"
                b"Document Type: AMENDMENT\n"
                b"Effective Date: 2026-03-01\n"
                b"Authority: Chief Information Security Officer\n\n"
                b"1. Laptop Refresh\n"
                b"Amends SEC-2024-01: Full-time engineers may request a laptop refresh "
                b"every 36 months.\n"
            )
            draft_pol = (
                b"Document ID: SEC-2027-DRAFT\n"
                b"Status: DRAFT - Not Ratified\n"
                b"Proposed Effective Date: 2027-06-01\n\n"
                b"1. Vendor Onboarding\n"
                b"Vendor onboarding requires 5 security questionnaires.\n"
            )

            up = client.post(
                f"/api/v1/temp-sessions/{sid}/upload",
                files=[
                    ("files", ("SEC_Base.txt", base_pol, "text/plain")),
                    ("files", ("SEC_Amendment.txt", amend_pol, "text/plain")),
                    ("files", ("SEC_Draft.txt", draft_pol, "text/plain")),
                ],
            )
            assert up.status_code == 200

            resp = client.post(
                f"/api/v1/temp-sessions/{sid}/ask",
                json={
                    "question": "How often can a full-time engineer request a laptop refresh?",
                    "as_of_date": "2026-12-18",
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["classification"] == "SUPPORTED"
            assert body["detected_conflicts"] == []
            assert "36 months" in body["answer"]
    finally:
        engine.dispose()
        get_settings.cache_clear()
