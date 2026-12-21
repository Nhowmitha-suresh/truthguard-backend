"""Isolated Vanguard 4-PDF ingestion & deterministic /reasoning/run answer-key test."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.database.base import Base
from app.database.models.document import Document
from app.database.models.workflow import WorkflowRun
from app.database.session import create_engine_for_url, create_session_factory, get_db
from app.main import create_app
from app.services.workflow_engine import execute_workflow_run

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


@pytest.mark.skipif(
    not all((_UPLOAD_SRC / src).exists() for src, _ in _VANGUARD_PDFS),
    reason="Vanguard evaluation PDFs not present in local workspace.",
)
def test_vanguard_four_pdf_ingestion_and_reasoning_pipeline(tmp_path: Path) -> None:
    settings = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{(tmp_path / 'vanguard_test.db').as_posix()}",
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

    doc_ids: list[str] = []
    wf_ids: list[str] = []

    with TestClient(app) as client:
        for src_name, display_name in _VANGUARD_PDFS:
            with (_UPLOAD_SRC / src_name).open("rb") as fh:
                resp = client.post(
                    "/api/v1/documents/upload?auto_process=true",
                    files={"files": (display_name, fh, "application/pdf")},
                )
            assert resp.status_code == 200
            item = resp.json()["items"][0]
            doc_ids.append(item["document_id"])
            if item.get("workflow_id"):
                wf_ids.append(item["workflow_id"])

        for wf_id in wf_ids:
            for _ in range(40):
                with session_local() as db:
                    wf = db.get(WorkflowRun, wf_id)
                    if wf is None or wf.status in ("COMPLETED", "FAILED"):
                        break
                    if wf.status in ("PENDING", "QUEUED"):
                        execute_workflow_run(db, settings, wf_id)
                        break
                time.sleep(0.25)

        with session_local() as db:
            by_name = {
                d.filename: d
                for d in (db.get(Document, did) for did in doc_ids)
                if d is not None
            }
            v21 = by_name["HR-POL-2024-001_Handbook_v2.1.pdf"]
            v30 = by_name["HR-POL-2025-004_Handbook_v3.0.pdf"]
            ed = by_name["ED-2026-07_Executive_Directive.pdf"]
            draft = by_name["HR-POL-2026-DRAFT_Handbook_v4.0.pdf"]

            assert v21.document_type == "ORIGINAL_POLICY"
            assert v21.authority_rank == 50
            assert v30.document_type == "AMENDMENT"
            assert v30.authority_rank == 60
            assert ed.document_type == "REGULATORY"
            assert ed.authority_rank == 70
            assert str(ed.effective_date) == "2026-08-10"
            assert draft.authority_rank == 10
            assert (draft.document_metadata or {}).get("is_draft") is True
            assert draft.effective_date is None

        # Q2: Principal AI Researcher carve-out must remain ABSTAINED / not exempt
        q2 = client.post(
            "/api/v1/reasoning/run",
            json={
                "query": (
                    "I'm a Principal AI Researcher in the Core RAG / Truth Guard division "
                    "living 20 km from the office. Does the 4-day RTO mandate apply to me?"
                ),
                "document_ids": doc_ids,
                "as_of_date": "2026-12-18",
            },
        )
        assert q2.status_code == 200
        q2_body = q2.json()
        assert q2_body["abstained"] is True
        summary = q2_body["explanation"]["reasoning_summary"]
        assert summary.strip()
        assert "you are exempt" not in summary.lower()
        assert "D-1.1" not in summary

        # Q1, Q3, Q4, Q5 + reworded variants: verify HTTP 200, non-empty answer,
        # real persisted citations, and draft v4.0 never governs.
        other_queries = [
            (
                "I live 55 km from the Kolkata office and I am a Senior Software Engineer (Band 3)."
                " How many days per week do I need to come into the office right now?"
            ),
            (
                "What is the weekly in-office attendance requirement today for a Band 3 Senior"
                " Software Engineer residing 55 km away from the Kolkata office?"
            ),
            (
                "As a Principal AI Researcher in Core RAG / Truth Guard living 20 km away,"
                " am I subject to the 4-day return-to-office rule or exempt?"
            ),
            (
                "I am booking a 7-hour international flight for business next week."
                " Can I book Business Class?"
            ),
            (
                "For an upcoming 7-hour overseas business flight, is Business Class travel"
                " permitted under current policy?"
            ),
            (
                "If I refer a friend for a Senior AI/ML Engineer role today (December 18, 2026),"
                " what referral bonus will I get and when is it paid?"
            ),
            (
                "What is the employee referral reward amount and payout timeline if I refer a"
                " candidate for a Senior AI/ML Engineer opening on December 18, 2026?"
            ),
            (
                "I work at the Kolkata office and have 18 unused PTO/Privilege Leave days at the"
                " end of December 2026. How many days can I carry over to 2027?"
            ),
            (
                "How many of my 18 remaining PTO or Privilege Leave days at the Kolkata location"
                " can roll over from December 2026 into 2027?"
            ),
        ]
        doc_id_set = set(doc_ids)
        for q in other_queries:
            resp = client.post(
                "/api/v1/reasoning/run",
                json={"query": q, "document_ids": doc_ids, "as_of_date": "2026-12-18"},
            )
            assert resp.status_code == 200
            body = resp.json()
            text = body["explanation"]["reasoning_summary"]
            assert text.strip()
            assert "D-1.1" not in text
            for ev_link in body["evidence_links"]:
                assert str(ev_link["document_id"]) in doc_id_set

    engine.dispose()
    get_settings.cache_clear()
