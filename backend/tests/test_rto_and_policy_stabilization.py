"""Phase 11 regression tests for RTO exception resolution, filtering, deduplication, and UI data."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.database.base import Base
from app.database.session import create_engine_for_url, create_session_factory, get_db
from app.main import create_app
from app.schemas.temp_sessions import TempSessionSourceEvidenceItem
from app.services.policy_resolution import (
    deduplicate_evidence_items,
    derive_answer_first_response,
    evaluate_provision_applicability,
    extract_query_policy_context,
    is_boilerplate_or_header,
)


def _make_doc(
    doc_id: str,
    *,
    doc_type: str = "EXECUTIVE_DIRECTIVE",
    authority_rank: int = 70,
    is_draft: bool = False,
    status: str = "APPROVED",
    filename: str = "ED-2026-07.txt",
):
    return SimpleNamespace(
        document_id=doc_id,
        document_type=doc_type,
        authority_rank=authority_rank,
        is_draft=is_draft,
        approval_status=status,
        filename=filename,
        document_metadata={},
        classification_evidence_span="",
    )


def _isolated_client(tmp_path: Path) -> TestClient:
    db_path = tmp_path / "rto_test.db"
    settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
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
    app = create_app(settings=settings)

    def _override_get_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app)


def test_rto_query_context_extracts_division_without_inferring_band_from_principal() -> None:
    q = (
        "I'm a Principal AI Researcher in the Core RAG / Truth Guard division "
        "living 20 km from the office. Does the 4-day RTO mandate apply to me?"
    )
    ctx = extract_query_policy_context(q)
    assert ctx.topic == "in_office_attendance"
    assert ctx.distance_km == 20.0
    assert ctx.division == "core rag / truth guard"
    assert ctx.band is None  # Never infer Band 6+ from "Principal"
    assert ctx.employment_category is None
    assert ctx.has_cto_approval is False


def test_rto_exception_fragment_is_retained_as_conditional_context_not_granted() -> None:
    q = (
        "I'm a Principal AI Researcher in the Core RAG / Truth Guard division "
        "living 20 km from the office. Does the 4-day RTO mandate apply to me?"
    )
    ctx = extract_query_policy_context(q)
    doc = _make_doc("ed1", authority_rank=70)
    exc_text = (
        "and Band 6+ executives in the Core RAG & Truth Guard division may retain a "
        "2-day per week in-office schedule upon written approval by the CTO."
    )
    app = evaluate_provision_applicability(
        exc_text,
        doc=doc,
        eff_date=date(2026, 8, 10),
        as_of_date=date(2026, 12, 21),
        query_ctx=ctx,
    )
    assert app.applicable is False
    assert app.role == "EXCEPTION"
    assert app.include_as_exception_context is True
    assert app.prerequisite_statuses["division_match"] == "SATISFIED"
    assert app.prerequisite_statuses["band_6_plus"] == "UNKNOWN"
    assert app.prerequisite_statuses["written_cto_approval"] == "UNKNOWN"


def test_rto_exception_granted_only_when_all_prerequisites_satisfied() -> None:
    q = (
        "I'm a full-time Band 6 executive in the Core RAG / Truth Guard division "
        "living 20 km from the office with written approval by the CTO. "
        "Can I retain the 2-day per week in-office schedule?"
    )
    ctx = extract_query_policy_context(q)
    doc = _make_doc("ed1", authority_rank=70)
    exc_text = (
        "[ED-1.2] Carve-Out Exception: Full-time Band 6+ executives in the "
        "Core RAG & Truth Guard division may retain a 2-day per week in-office "
        "schedule upon written approval by the CTO."
    )
    app = evaluate_provision_applicability(
        exc_text,
        doc=doc,
        eff_date=date(2026, 8, 10),
        as_of_date=date(2026, 12, 21),
        query_ctx=ctx,
    )
    assert app.applicable is True
    assert app.role == "EXCEPTION"
    assert app.prerequisite_statuses["band_6_plus"] == "SATISFIED"
    assert app.prerequisite_statuses["written_cto_approval"] == "SATISFIED"
    assert app.prerequisite_statuses["division_match"] == "SATISFIED"


def test_rto_outside_60km_and_unrelated_clauses_are_excluded() -> None:
    ctx_far = extract_query_policy_context(
        "I am a full-time employee living 65 km from the office. Does the 4-day RTO mandate apply?"
    )
    doc = _make_doc("ed1", authority_rank=70)
    general_rule = (
        "All full-time employees residing within 60 km of an office hub must attend "
        "the office 4 days per week (Monday-Thursday)."
    )
    app_far = evaluate_provision_applicability(
        general_rule,
        doc=doc,
        eff_date=date(2026, 8, 10),
        as_of_date=date(2026, 12, 21),
        query_ctx=ctx_far,
    )
    assert app_far.applicable is False

    ctx_rto = extract_query_policy_context("Does the 4-day RTO mandate apply to me?")
    for noise in (
        "Page 3 of 3",
        "DOCUMENT ID: ED-2026-07 | EFFECTIVE: 2026-08-10",
        "Section 5: Recruitment & Onboarding",
        "[2.1.2] All external hires require Bar Raiser sign-off.",
        "[5.3.1] Employees receive 10 paid sick days per year.",
        "[8.1] Approved AI tools include Enterprise Gemini.",
    ):
        if is_boilerplate_or_header(noise):
            assert True
        app_noise = evaluate_provision_applicability(
            noise,
            doc=doc,
            eff_date=date(2026, 8, 10),
            as_of_date=date(2026, 12, 21),
            query_ctx=ctx_rto,
        )
        assert app_noise.applicable is False, f"Noise clause leaked through: {noise}"


def test_deduplicate_evidence_items_prefers_prose_over_table_duplicate() -> None:
    items = [
        TempSessionSourceEvidenceItem(
            evidence_id="ev1",
            document_id="doc1",
            filename="policy.pdf",
            page_number=1,
            quote="In-Office Attendance | 4 days per week | Monday-Thursday",
            stance="SUPPORTS",
            effective_date=date(2026, 8, 10),
            authority_rank=70,
        ),
        TempSessionSourceEvidenceItem(
            evidence_id="ev2",
            document_id="doc1",
            filename="policy.pdf",
            page_number=1,
            quote="In-Office Attendance 4 days per week Monday-Thursday",
            stance="SUPPORTS",
            effective_date=date(2026, 8, 10),
            authority_rank=70,
        ),
    ]
    deduped = deduplicate_evidence_items(items)
    assert len(deduped) == 1
    assert "|" not in deduped[0].quote


def test_derive_answer_first_communicates_both_general_rule_and_exception() -> None:
    decision, short_answer = derive_answer_first_response(
        question="I'm a Principal AI Researcher in Core RAG / Truth Guard living 20 km away.",
        classification="UNRESOLVED",
        abstention_reason="MISSING_EMPLOYMENT_CATEGORY",
        lead_quote=(
            "All full-time employees residing within 60 km of an office hub must attend "
            "the office 4 days per week (Monday-Thursday)."
        ),
        exception_quote=(
            "Band 6+ executives in the Core RAG & Truth Guard division may retain a "
            "2-day per week in-office schedule upon written approval by the CTO."
        ),
        has_unresolved_exception=True,
    )
    assert decision == "UNRESOLVED"
    assert "4 days per week" in short_answer
    assert "2-day per week" in short_answer
    assert "Band 6+" in short_answer
    assert "CTO approval" in short_answer


def test_temp_session_end_to_end_rto_scenario_and_claim_count(tmp_path: Path) -> None:
    with _isolated_client(tmp_path) as client:
        s_resp = client.post("/api/v1/temp-sessions", json={"title": "RTO Phase 11 Test"})
        assert s_resp.status_code == 200
        sid = s_resp.json()["session_id"]

        hb_text = (
            b"DOCUMENT ID: HR-POL-2025-004\n"
            b"EFFECTIVE: 2025-02-01\n"
            b"AUTHORITY: Executive HR Committee (Rank 50)\n\n"
            b"1.1 In-Office Attendance: Full-time employees within 50 km must attend "
            b"the office 3 days per week.\n"
            b"2.1.2 Recruitment: All external hires require Bar Raiser sign-off.\n"
            b"5.3.1 Sick Leave: Employees receive 10 paid sick days per year.\n"
        )
        ed_text = (
            b"DOCUMENT ID: ED-2026-07\n"
            b"EFFECTIVE: 2026-08-10\n"
            b"AUTHORITY: Chief Executive Officer (Rank 70)\n\n"
            b"ED-1.1 In-Office Mandate: Effective 2026-08-10, all full-time employees "
            b"residing within 60 km of an office hub must attend the office 4 days per week "
            b"(Monday-Thursday).\n"
            b"ED-1.2 Carve-Out Exception: Band 6+ executives in the Core RAG & Truth Guard "
            b"division may retain a 2-day per week in-office schedule upon written approval "
            b"by the CTO.\n"
        )

        up_resp = client.post(
            f"/api/v1/temp-sessions/{sid}/upload",
            files=[
                ("files", ("HR_Handbook_v3.txt", hb_text, "text/plain")),
                ("files", ("ED-2026-07.txt", ed_text, "text/plain")),
            ],
        )
        assert up_resp.status_code == 200
        up_data = up_resp.json()
        assert up_data["uploaded_count"] == 2
        assert all(d["claim_count"] > 0 for d in up_data["session"]["documents"])

        ask_resp = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={
                "question": (
                    "I'm a Principal AI Researcher in the Core RAG / Truth Guard division "
                    "living 20 km from the office. Does the 4-day RTO mandate apply to me?"
                ),
                "as_of_date": "2026-12-21",
            },
        )
        assert ask_resp.status_code == 200
        data = ask_resp.json()
        assert data["classification"] == "UNRESOLVED"
        assert data["abstention_reason"] == "MISSING_EMPLOYMENT_CATEGORY"
        assert data["decision"] == "UNRESOLVED"
        assert "4 days per week" in data["short_answer"]
        assert "2-day per week" in data["short_answer"]

        quotes_joined = " ".join(e["quote"] for e in data["supporting_evidence"])
        assert "Bar Raiser" not in quotes_joined
        assert "sick days" not in quotes_joined

        groups = {e.get("evidence_group") for e in data["supporting_evidence"]}
        assert "CONDITIONAL_EXCEPTIONS" in groups
        sa = data["structured_analysis"]
        assert sa is not None
        assert any("20 km" in a for a in sa["confirmed_attributes"])
        assert any("Band 6+" in u for u in sa["unknown_attributes"])
        assert any("CTO approval" in u for u in sa["unknown_attributes"])


def test_table_wrap_duplicate_collapses_to_clean_row() -> None:
    items = [
        TempSessionSourceEvidenceItem(
            evidence_id="ev_wrap",
            document_id="doc1",
            filename="ed.pdf",
            page_number=2,
            quote=(
                "In-Office Attendance        3 days/week (within 50      "
                "4 days/week (Mon-Thu, within     Binding km)                     "
                "60 km)                             Override"
            ),
            stance="SUPPORTS",
            effective_date=date(2026, 8, 10),
            authority_rank=70,
        ),
        TempSessionSourceEvidenceItem(
            evidence_id="ev_pipe",
            document_id="doc1",
            filename="ed.pdf",
            page_number=2,
            quote=(
                "In-Office Attendance | 3 days/week (within 50 km) | "
                "4 days/week (Mon-Thu, within 60 km) | Binding Override"
            ),
            stance="SUPPORTS",
            effective_date=date(2026, 8, 10),
            authority_rank=70,
        ),
    ]
    deduped = deduplicate_evidence_items(items)
    assert len(deduped) == 1
    assert deduped[0].evidence_id == "ev_pipe"


def test_historical_vs_current_date_and_draft_exclusion(tmp_path: Path) -> None:
    with _isolated_client(tmp_path) as client:
        sid = client.post("/api/v1/temp-sessions", json={"title": "Temporal Test"}).json()[
            "session_id"
        ]
        hb_text = (
            b"DOCUMENT ID: HR-POL-2025-004\n"
            b"EFFECTIVE: 2025-02-01\n"
            b"AUTHORITY: Executive HR Committee (Rank 50)\n\n"
            b"1.1 In-Office Attendance: Full-time employees within 50 km must attend "
            b"the office 3 days per week.\n"
        )
        ed_text = (
            b"DOCUMENT ID: ED-2026-07\n"
            b"EFFECTIVE: 2026-08-10\n"
            b"AUTHORITY: Chief Executive Officer (Rank 70)\n\n"
            b"ED-1.1 In-Office Mandate: Effective 2026-08-10, all full-time employees "
            b"residing within 60 km of an office hub must attend the office 4 days per week "
            b"(Monday-Thursday).\n"
        )
        draft_text = (
            b"DOCUMENT ID: HR-POL-2027-DRAFT\n"
            b"STATUS: DRAFT (NOT RATIFIED)\n"
            b"EFFECTIVE: 2027-01-01\n\n"
            b"Draft proposal: Full-time employees must attend 5 days per week.\n"
        )
        up = client.post(
            f"/api/v1/temp-sessions/{sid}/upload",
            files=[
                ("files", ("HR_Handbook_v3.txt", hb_text, "text/plain")),
                ("files", ("ED-2026-07.txt", ed_text, "text/plain")),
                ("files", ("HR_Handbook_v4_DRAFT.txt", draft_text, "text/plain")),
            ],
        )
        assert up.status_code == 200

        # Historical query before 2026-08-10 uses Handbook v3.0 (3 days/week)
        hist = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={
                "question": "I am a full-time employee living 20 km away. How many days per week?",
                "as_of_date": "2025-06-01",
            },
        )
        assert hist.status_code == 200
        assert "3 days per week" in hist.json()["short_answer"]
        assert "5 days per week" not in hist.json()["short_answer"]

        # Current query after 2026-08-10 uses ED-2026-07 (4 days/week) and excludes draft
        curr = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={
                "question": "I am a full-time employee living 20 km away. How many days per week?",
                "as_of_date": "2026-12-21",
            },
        )
        assert curr.status_code == 200
        assert "4 days per week" in curr.json()["short_answer"]
        assert "5 days per week" not in curr.json()["short_answer"]


def test_live_llm_receives_unresolved_verdict_and_cannot_override_decision(
    tmp_path: Path, monkeypatch
) -> None:
    from app.schemas.enums import VerificationDecision

    captured: dict[str, object] = {}

    class _FakeLiveClient:
        model_name = "gemini-fake-test"

        def generate_explanation(self, question, verdict, verified_facts):
            captured["verdict"] = verdict
            captured["verified_facts"] = verified_facts
            return SimpleNamespace(
                explanation="Mocked explanation: general rule 4 days; exception requires CTO.",
                cited_evidence=[],
            )

    db_path = tmp_path / "live_mock.db"
    settings = Settings(
        APP_ENV="development",
        AUTH_REQUIRED=False,
        LLM_MODE="live",
        USE_DETERMINISTIC_LLM=False,
        GEMINI_API_KEY="fake-test-key",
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
    app = create_app(settings=settings)

    def _override_get_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    monkeypatch.setattr(
        "app.services.temp_sessions.create_llm_client", lambda _s: _FakeLiveClient()
    )

    with TestClient(app) as client:
        sid = client.post("/api/v1/temp-sessions", json={"title": "Live Mock"}).json()[
            "session_id"
        ]
        ed_text = (
            b"DOCUMENT ID: ED-2026-07\nEFFECTIVE: 2026-08-10\n"
            b"ED-1.1 All full-time employees within 60 km must attend 4 days per week.\n"
            b"ED-1.2 Carve-Out Exception: Band 6+ executives in Core RAG & Truth Guard "
            b"division may retain 2 days per week upon written approval by the CTO.\n"
        )
        assert (
            client.post(
                f"/api/v1/temp-sessions/{sid}/upload",
                files={"files": ("ED-2026-07.txt", ed_text, "text/plain")},
            ).status_code
            == 200
        )
        res = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={
                "question": (
                    "I'm a Principal AI Researcher in Core RAG / Truth Guard division "
                    "living 20 km away. Does the 4-day RTO mandate apply to me?"
                ),
                "as_of_date": "2026-12-21",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["decision"] == "UNRESOLVED"
        assert body["classification"] == "UNRESOLVED"
        assert captured["verdict"] == VerificationDecision.UNRESOLVED
        vf = captured["verified_facts"]
        assert isinstance(vf, dict)
        assert "structured_analysis" in vf
        assert vf["decision"] == "UNRESOLVED"


def test_band_3_distance_55km_partial_verification_excludes_cto_prompt(tmp_path: Path) -> None:
    """Task 6: Distance 55km SATISFIED, Band 3 outside Band 6+ (NOT_APPLICABLE), FT UNKNOWN."""
    with _isolated_client(tmp_path) as client:
        sid = client.post("/api/v1/temp-sessions", json={"title": "Band 3 Kolkata"}).json()[
            "session_id"
        ]
        ed_text = (
            b"DOCUMENT ID: ED-2026-07\n"
            b"EFFECTIVE: 2026-08-10\n"
            b"AUTHORITY: Chief Executive Officer (Rank 70)\n\n"
            b"ED-1.1 In-Office Mandate: Effective 2026-08-10, all full-time employees "
            b"living within 60 km of a Vanguard office hub must work on-site 4 days per week "
            b"(Monday through Thursday).\n"
            b"ED-1.2 Carve-Out Exception: Band 6+ executives in the Core RAG & Truth Guard "
            b"division may retain a 2-day per week in-office schedule upon written approval "
            b"by the CTO.\n"
        )
        assert (
            client.post(
                f"/api/v1/temp-sessions/{sid}/upload",
                files={"files": ("ED-2026-07.txt", ed_text, "text/plain")},
            ).status_code
            == 200
        )

        res = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={
                "question": (
                    "I live 55 km from the Kolkata office and I am a Senior Software Engineer "
                    "(Band 3). How many days per week do I need to come into the office right now?"
                ),
                "as_of_date": "2026-12-21",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["decision"] == "UNRESOLVED"
        assert data["answer_completeness"] == "PARTIALLY_VERIFIED"
        assert data["abstention_reason"] == "MISSING_EMPLOYMENT_CATEGORY"

        sa = data["structured_analysis"]
        assert sa["exception_status"] == "NOT_APPLICABLE"
        assert sa["exception_prerequisites"]["band_6_plus"] == "NOT_SATISFIED"
        assert "written_cto_approval" not in sa["exception_prerequisites"]
        assert any("55 km" in c and "60 km" in c for c in sa["satisfied_conditions"])
        assert any("Band 3" in c for c in sa["not_satisfied_conditions"])
        assert not any("CTO" in u for u in sa["unknown_attributes"])
        assert any("Employment category" in u for u in sa["unknown_attributes"])
        assert "55 km" in data["short_answer"]
        assert "Band 3" in data["short_answer"]
        assert "4 days per week" in data["short_answer"]
        assert "CTO" not in data["short_answer"]


def test_full_time_vs_part_time_condition_evaluation() -> None:
    doc = _make_doc("ed1", authority_rank=70)
    rule = (
        "All full-time employees living within 60 km of an office hub must work on-site "
        "4 days per week (Monday through Thursday)."
    )
    ctx_ft = extract_query_policy_context(
        "I am a full-time employee living 55 km from the office. How many days per week?"
    )
    app_ft = evaluate_provision_applicability(
        rule,
        doc=doc,
        eff_date=date(2026, 8, 10),
        as_of_date=date(2026, 12, 21),
        query_ctx=ctx_ft,
    )
    assert app_ft.applicable is True
    assert app_ft.missing_employment_category is False
    assert any("55 km" in c for c in app_ft.satisfied_conditions)

    ctx_pt = extract_query_policy_context(
        "I am a part-time employee living 55 km from the office. Does the 4-day rule apply?"
    )
    app_pt = evaluate_provision_applicability(
        rule,
        doc=doc,
        eff_date=date(2026, 8, 10),
        as_of_date=date(2026, 12, 21),
        query_ctx=ctx_pt,
    )
    assert app_pt.applicable is False
    assert any("full-time" in c.lower() for c in app_pt.not_satisfied_conditions)


def test_ask_and_chat_return_independent_non_negative_response_time_ms(tmp_path: Path) -> None:
    with _isolated_client(tmp_path) as client:
        sid = client.post("/api/v1/temp-sessions", json={"title": "Response Time Test"}).json()[
            "session_id"
        ]
        ed_text = (
            b"DOCUMENT ID: ED-2026-07\nEFFECTIVE: 2026-08-10\n"
            b"ED-1.1 All full-time employees within 60 km must attend 4 days per week.\n"
        )
        assert (
            client.post(
                f"/api/v1/temp-sessions/{sid}/upload",
                files={"files": ("ED-2026-07.txt", ed_text, "text/plain")},
            ).status_code
            == 200
        )

        r1 = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={"question": "How many days per week for full-time employees within 60 km?"},
        )
        r2 = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={"question": "What is the office distance threshold?"},
        )
        assert r1.status_code == 200 and r2.status_code == 200
        rt1 = r1.json().get("response_time_ms")
        rt2 = r2.json().get("response_time_ms")
        assert isinstance(rt1, int) and rt1 >= 0
        assert isinstance(rt2, int) and rt2 >= 0

        c1 = client.post(
            "/api/v1/llm/chat",
            json={
                "messages": [{"role": "user", "content": "Explain Graph RAG briefly."}],
            },
        )
        assert c1.status_code == 200
        c_rt = c1.json().get("response_time_ms")
        assert isinstance(c_rt, int) and c_rt >= 0

        # Failed request (non-existent session) does not return response_time_ms
        err = client.post(
            "/api/v1/temp-sessions/00000000-0000-0000-0000-000000000000/ask",
            json={"question": "Test failure"},
        )
        assert err.status_code == 404
        assert "response_time_ms" not in err.json()


def test_expired_session_excluded_from_list_and_viewer_temp_upload_works(tmp_path: Path) -> None:
    from datetime import timedelta

    from app.database.models.document import utc_now
    from app.database.models.temp_session import TemporarySession
    from app.schemas.enums import UserRole
    from app.security.auth import AuthenticatedUser, get_current_user

    db_path = tmp_path / "viewer_temp.db"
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
    app = create_app(settings=settings)

    viewer_user = AuthenticatedUser(
        user_id="viewer-u1",
        username="Nhowmitha_Suresh",
        email="nhowmithasuresh@gmail.com",
        role=UserRole.VIEWER,
        is_anonymous=False,
    )

    def _override_get_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = lambda: viewer_user

    # Seed an already-expired session still marked ACTIVE
    with session_local() as db:
        db.add(
            TemporarySession(
                session_id="00000000-0000-0000-0000-000000000999",
                owner_user_id=None,
                owner_username=viewer_user.username,
                title="Expired Session",
                status="ACTIVE",
                expires_at=utc_now() - timedelta(hours=2),
            )
        )
        db.commit()

    with TestClient(app) as client:
        # 1. Permanent KB upload remains forbidden for VIEWER
        perm = client.post(
            "/api/v1/documents/upload",
            files={"files": ("perm.txt", b"Permanent policy", "text/plain")},
        )
        assert perm.status_code == 403

        # 2. Expired session is excluded from list_temp_sessions_for_user
        listed = client.get("/api/v1/temp-sessions")
        assert listed.status_code == 200
        assert listed.json()["total"] == 0

        # 3. VIEWER can create a fresh temp session, upload, and ask
        created = client.post("/api/v1/temp-sessions", json={"title": "Viewer Session"})
        assert created.status_code == 200
        sid = created.json()["session_id"]

        up = client.post(
            f"/api/v1/temp-sessions/{sid}/upload",
            files={
                "files": (
                    "remote.txt",
                    b"DOCUMENT ID: POL-1\nEFFECTIVE: 2026-01-01\n"
                    b"Full-time employees may work remotely 2 days per week.\n",
                    "text/plain",
                )
            },
        )
        assert up.status_code == 200
        assert up.json()["uploaded_count"] == 1

        ask = client.post(
            f"/api/v1/temp-sessions/{sid}/ask",
            json={"question": "I am a full-time employee. How many days may I work remotely?"},
        )
        assert ask.status_code == 200
        assert "2 days per week" in ask.json()["short_answer"]
