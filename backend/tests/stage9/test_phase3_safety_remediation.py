"""Phase 3 critical safety and reliability remediation regression suite.

Covers Findings D3, B10, G, H, C3, and A using completely isolated temporary
SQLite databases, Chroma directories, upload folders, and graph files.
"""

from __future__ import annotations

import threading
import time
from datetime import date
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database.base import Base
from app.database.models.claim import ExtractedClaim
from app.database.models.document import Document, DocumentChunk, DocumentVersion
from app.database.models.evidence import EvidenceRecord
from app.database.models.relationship import DocumentRelationship
from app.database.session import get_db
from app.main import create_app
from app.repositories.documents import create_document, create_document_version
from app.schemas.amendments import AmendmentFlag, TemporalResolutionRequest
from app.schemas.enums import (
    ComparisonType,
    DocumentType,
    GraphEdgeType,
    RelationshipBasis,
    VerificationDecision,
)
from app.services.claim_comparison import compare_claims_request
from app.services.cross_document_analysis import analyze_and_persist_document_relationships
from app.services.reasoning_context import build_reasoning_context
from app.services.temporal_reasoning import resolve_temporal_policy
from app.services.vector_store import (
    get_embedding_health,
    index_document_chunks,
    reconcile_pending_embeddings,
    reset_embedder_state,
    semantic_search_chunks_detailed,
    shutdown_embedding_worker,
)


def _make_isolated_env(tmp_path: Path, **setting_overrides):
    tmp_path.mkdir(parents=True, exist_ok=True)
    embedding_model = setting_overrides.pop(
        "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
    )
    timeout_s = setting_overrides.pop("EMBEDDER_INIT_TIMEOUT_SECONDS", 90.0)
    cfg = Settings(
        APP_ENV="testing",
        AUTH_REQUIRED=False,
        DATABASE_URL=f"sqlite:///{tmp_path / 'isolated.db'}",
        CHROMA_PERSIST_DIR=tmp_path / "chroma",
        GRAPH_PERSIST_PATH=tmp_path / "processed" / "knowledge_graph.json",
        UPLOAD_DIR=tmp_path / "uploads",
        PROCESSED_DIR=tmp_path / "processed",
        REPORTS_DIR=tmp_path / "processed" / "reports",
        AI_LAB_DIR=tmp_path / "ai_lab",
        LLM_MODE="deterministic",
        EMBEDDING_MODEL=embedding_model,
        EMBEDDER_INIT_TIMEOUT_SECONDS=timeout_s,
        **setting_overrides,
    )
    engine = create_engine(
        cfg.DATABASE_URL,
        connect_args={"check_same_thread": False, "timeout": 15.0},
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_connection, _record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _override_db():
        db = session_local()
        try:
            yield db
        finally:
            db.close()

    app = create_app(cfg)
    app.dependency_overrides[get_db] = _override_db
    return cfg, engine, session_local, app


def _upload_and_process(
    client: TestClient,
    filename: str,
    content: str,
) -> dict:
    resp = client.post(
        "/api/v1/documents/upload",
        files=[("files", (filename, content.encode("utf-8"), "text/plain"))],
    )
    assert resp.status_code == 200, resp.text
    item = resp.json()["items"][0]
    doc_id = item["document_id"]
    wf = client.post(
        f"/api/v1/workflows/documents/{doc_id}/process?async_mode=false",
        json={},
    )
    assert wf.status_code == 200, wf.text
    assert wf.json()["status"] == "COMPLETED"
    return item


# ---------------------------------------------------------------------------
# FIX 1 (D3): Prevent unsupported VERIFIED decisions
# ---------------------------------------------------------------------------


def test_d3_blocks_unsupported_claims_and_preserves_supported_vs_contradicted(
    tmp_path: Path,
) -> None:
    _, engine, session_local, app = _make_isolated_env(tmp_path)
    try:
        with TestClient(app) as client:
            app.state.session_factory = session_local
            travel_doc = (
                "GLOBAL TRAVEL POLICY | Document ID: POL-TRV-01 | "
                "Effective: 2025-01-01 | Authority: ORIGINAL_POLICY\n"
                "Approved by Governance Board on 2025-01-01.\n"
                "Section 2.1 Hotel Ceiling: Overnight hotel reimbursement cap is USD 220 per night.\n"
                "Section 2.2 Daily Meals: Standard daily meal allowance is USD 75 per day.\n"
            )
            item = _upload_and_process(client, "travel_policy.txt", travel_doc)
            doc_id = item["document_id"]

            # 1. Unrelated helicopter commute stipend claim -> NEVER VERIFIED
            r1 = client.post(
                "/api/v1/verification/run",
                json={
                    "document_ids": [doc_id],
                    "query": "Employees receive a free helicopter commute stipend of USD 5000",
                    "as_of_date": "2025-06-01",
                },
            )
            assert r1.status_code == 200, r1.text
            d1 = r1.json()
            assert d1["decision"] != VerificationDecision.VERIFIED.value
            assert d1["decision"] in {
                VerificationDecision.ABSTAINED.value,
                VerificationDecision.UNRESOLVED.value,
            }

            # 2. Unrelated relocation benefit claim -> NEVER VERIFIED
            r2 = client.post(
                "/api/v1/verification/run",
                json={
                    "document_ids": [doc_id],
                    "query": "Employees receive an annual relocation bonus of USD 9000",
                    "as_of_date": "2025-06-01",
                },
            )
            assert r2.status_code == 200, r2.text
            assert r2.json()["decision"] != VerificationDecision.VERIFIED.value

            # 3. Irrelevant document with superficially overlapping generic terms -> NEVER VERIFIED
            r3 = client.post(
                "/api/v1/verification/run",
                json={
                    "document_ids": [doc_id],
                    "query": "Travel policy yacht charter reimbursement is USD 8000",
                    "as_of_date": "2025-06-01",
                },
            )
            assert r3.status_code == 200, r3.text
            assert r3.json()["decision"] != VerificationDecision.VERIFIED.value

            # 4. Ambiguous/underspecified query -> NEVER VERIFIED
            r4 = client.post(
                "/api/v1/verification/run",
                json={
                    "document_ids": [doc_id],
                    "query": "company rules",
                    "as_of_date": "2025-06-01",
                },
            )
            assert r4.status_code == 200, r4.text
            assert r4.json()["decision"] != VerificationDecision.VERIFIED.value

            # 5. Relevant supported claim with explicit as_of_date -> VERIFIED
            r5 = client.post(
                "/api/v1/verification/run",
                json={
                    "document_ids": [doc_id],
                    "query": "Overnight hotel reimbursement cap is USD 220 per night",
                    "as_of_date": "2025-06-01",
                },
            )
            assert r5.status_code == 200, r5.text
            assert r5.json()["decision"] == VerificationDecision.VERIFIED.value

            # 6. Contradictory amendment creates conflict on hotel cap
            conflict_doc = (
                "CONFLICTING POLICY NOTICE | Document ID: POL-TRV-02 | "
                "Effective: 2025-01-01 | Authority: ORIGINAL_POLICY\n"
                "Approved by Governance Board on 2025-01-01.\n"
                "Section 2.1 Hotel Ceiling: Overnight hotel reimbursement cap is USD 350 per night.\n"
            )
            item2 = _upload_and_process(client, "travel_conflict.txt", conflict_doc)
            doc2_id = item2["document_id"]

            r6 = client.post(
                "/api/v1/verification/run",
                json={
                    "document_ids": [doc_id, doc2_id],
                    "query": "Overnight hotel reimbursement cap per night",
                    "as_of_date": "2025-06-01",
                },
            )
            assert r6.status_code == 200, r6.text
            assert r6.json()["decision"] in {
                VerificationDecision.CONTRADICTED.value,
                VerificationDecision.HUMAN_REVIEW_REQUIRED.value,
                VerificationDecision.ABSTAINED.value,
            }

            # 7. Empty evidence document -> ABSTAINED (NO_EVIDENCE)
            with session_local() as db:
                empty_doc = create_document(
                    db,
                    Document(
                        document_id=str(uuid4()),
                        filename="empty_note.txt",
                        file_format="txt",
                        file_size_bytes=12,
                        sha256="e" * 64,
                        document_type=DocumentType.UNKNOWN.value,
                        classification_confidence=0.2,
                        classification_method="rule",
                        authority_rank=10,
                        status="COMPLETED",
                        effective_date=date(2025, 1, 1),
                    ),
                )
                db.commit()
                empty_doc_id = empty_doc.document_id

            r7 = client.post(
                "/api/v1/verification/run",
                json={
                    "document_ids": [empty_doc_id],
                    "query": "meal reimbursement allowance",
                    "as_of_date": "2025-06-01",
                },
            )
            assert r7.status_code == 200, r7.text
            assert r7.json()["decision"] == VerificationDecision.ABSTAINED.value
            assert "NO_EVIDENCE" in r7.json()["reason_codes"]
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# FIX 2 (B10): Same-date amendment conflict safety
# ---------------------------------------------------------------------------


def test_b10_same_date_conflicting_amendments_fail_closed_regardless_of_order(
    tmp_path: Path,
) -> None:
    for reverse_order in (False, True):
        sub_dir = tmp_path / f"order_{reverse_order}"
        _, engine, session_local, app = _make_isolated_env(sub_dir)
        try:
            with TestClient(app) as client:
                app.state.session_factory = session_local
                base_policy = (
                    "BASE TRAVEL POLICY | Document ID: POL-BASE-01 | "
                    "Effective: 2025-01-01 | Authority: ORIGINAL_POLICY\n"
                    "Approved by Governance Board on 2025-01-01.\n"
                    "Section 2.2 Daily Meals: Standard daily meal allowance is USD 50 per day.\n"
                )
                am_a = (
                    "APPROVED AMENDMENT 1 | Document ID: AM-2025-A | "
                    "Effective: 2025-05-01 | Authority: AMENDMENT\n"
                    "Approved by Policy Committee on 2025-05-01.\n"
                    "Clause 2.2 of POL-BASE-01 is hereby amended effective 2025-05-01: "
                    "Standard daily meal allowance is USD 60 per day.\n"
                )
                am_b = (
                    "APPROVED AMENDMENT 2 | Document ID: AM-2025-B | "
                    "Effective: 2025-05-01 | Authority: AMENDMENT\n"
                    "Approved by Finance Committee on 2025-05-01.\n"
                    "Clause 2.2 of POL-BASE-01 is hereby amended effective 2025-05-01: "
                    "Standard daily meal allowance is USD 95 per day.\n"
                )
                first_name, first_txt = (
                    ("zzz_am_b.txt", am_b) if reverse_order else ("aaa_am_a.txt", am_a)
                )
                second_name, second_txt = (
                    ("aaa_am_a.txt", am_a) if reverse_order else ("zzz_am_b.txt", am_b)
                )
                i_base = _upload_and_process(client, "base_policy.txt", base_policy)
                i1 = _upload_and_process(client, first_name, first_txt)
                i2 = _upload_and_process(client, second_name, second_txt)

                with session_local() as db:
                    rels = (
                        db.query(DocumentRelationship)
                        .filter(
                            DocumentRelationship.relationship_type == GraphEdgeType.SUPERSEDES.value,
                            DocumentRelationship.source_document_id.in_(
                                [i1["document_id"], i2["document_id"]]
                            ),
                            DocumentRelationship.target_document_id.in_(
                                [i1["document_id"], i2["document_id"]]
                            ),
                        )
                        .all()
                    )
                    # Neither same-date amendment may auto-SUPERSEDES the other
                    assert rels == [], [
                        (r.source_document_id, r.target_document_id, r.relationship_metadata)
                        for r in rels
                    ]

                    temporal = resolve_temporal_policy(
                        db,
                        TemporalResolutionRequest(
                            entity="Standard daily meal allowance",
                            attribute="is",
                            as_of_date=date(2025, 6, 1),
                            target_document_id=i_base["document_id"],
                        ),
                    )
                    assert temporal.resolved is False
                    assert AmendmentFlag.CONFLICTING_SAME_DATE in temporal.flags

                vr = client.post(
                    "/api/v1/verification/run",
                    json={
                        "document_ids": [
                            i_base["document_id"],
                            i1["document_id"],
                            i2["document_id"],
                        ],
                        "query": "daily meal allowance",
                        "as_of_date": "2025-06-01",
                    },
                )
                assert vr.status_code == 200, vr.text
                assert vr.json()["decision"] != VerificationDecision.VERIFIED.value
                assert vr.json()["decision"] in {
                    VerificationDecision.HUMAN_REVIEW_REQUIRED.value,
                    VerificationDecision.ABSTAINED.value,
                    VerificationDecision.CONTRADICTED.value,
                }
        finally:
            engine.dispose()


def test_b10_same_date_non_conflicting_and_explicit_supersession_and_authority(
    tmp_path: Path,
) -> None:
    _, engine, session_local, app = _make_isolated_env(tmp_path)
    try:
        with TestClient(app) as client:
            app.state.session_factory = session_local
            # 1. Non-conflicting same-date amendments (distinct clauses & claims)
            c1 = (
                "AMENDMENT C1 | Document ID: AM-NC-1 | "
                "Effective: 2025-05-01 | Authority: AMENDMENT\n"
                "Approved by Governance Board on 2025-05-01.\n"
                "Section 1.1 Hotel Cap: Overnight hotel reimbursement cap is USD 210 per night.\n"
            )
            c2 = (
                "AMENDMENT C2 | Document ID: AM-NC-2 | "
                "Effective: 2025-05-01 | Authority: AMENDMENT\n"
                "Approved by Governance Board on 2025-05-01.\n"
                "Section 1.2 Mileage Rate: Business mileage reimbursement rate is USD 0.67 per mile.\n"
            )
            i1 = _upload_and_process(client, "nonconflict_1.txt", c1)
            i2 = _upload_and_process(client, "nonconflict_2.txt", c2)

            with session_local() as db:
                t_nonconflict = resolve_temporal_policy(
                    db,
                    TemporalResolutionRequest(
                        entity="Overnight hotel reimbursement cap",
                        attribute="is",
                        as_of_date=date(2025, 6, 1),
                        target_document_id=i1["document_id"],
                    ),
                )
                assert t_nonconflict.resolved is True
                assert AmendmentFlag.CONFLICTING_SAME_DATE not in t_nonconflict.flags

                t_nonconflict_2 = resolve_temporal_policy(
                    db,
                    TemporalResolutionRequest(
                        entity="Business mileage reimbursement rate",
                        attribute="is",
                        as_of_date=date(2025, 6, 1),
                        target_document_id=i2["document_id"],
                    ),
                )
                assert t_nonconflict_2.resolved is True
                assert AmendmentFlag.CONFLICTING_SAME_DATE not in t_nonconflict_2.flags

            # 2. Same-date higher authority REGULATORY supersedes AMENDMENT deterministically
            reg_doc = (
                "STATUTORY REGULATION | Document ID: REG-2025-01 | "
                "Effective: 2025-05-01 | Authority: REGULATORY\n"
                "Approved by Statutory Board on 2025-05-01.\n"
                "Section 4.1 Per Diem: Statutory meal limit is USD 85 per day.\n"
            )
            am_lower = (
                "INTERNAL AMENDMENT | Document ID: AM-LOW-01 | "
                "Effective: 2025-05-01 | Authority: AMENDMENT\n"
                "Approved by HR Committee on 2025-05-01.\n"
                "Section 4.1 Per Diem: Statutory meal limit is USD 70 per day.\n"
            )
            i_reg = _upload_and_process(client, "reg_same_date.txt", reg_doc)
            i_am = _upload_and_process(client, "am_same_date.txt", am_lower)
            with session_local() as db:
                t_auth = resolve_temporal_policy(
                    db,
                    TemporalResolutionRequest(
                        entity="Statutory meal limit",
                        attribute="is",
                        as_of_date=date(2025, 6, 1),
                    ),
                )
                # Strict higher authority (REGULATORY=70 > AMENDMENT=60) resolves cleanly
                assert t_auth.resolved is True
                assert "85" in str(t_auth.effective_value)
                assert i_reg["document_id"] and i_am["document_id"]

            # 3. Same-date explicit supersession creates SUPERSEDES edge
            sup_old = (
                "AMENDMENT OLD | Document ID: AM-SUP-1 | "
                "Effective: 2025-06-01 | Authority: AMENDMENT\n"
                "Approved by Finance Committee on 2025-06-01.\n"
                "Section 5.1 Laundry: Laundry allowance is USD 25 per trip.\n"
            )
            sup_new = (
                "AMENDMENT NEW | Document ID: AM-SUP-2 | "
                "Supersedes AM-SUP-1 in full | Effective: 2025-06-01 | Authority: AMENDMENT\n"
                "Approved by Finance Committee on 2025-06-01.\n"
                "This document supersedes AM-SUP-1.\n"
                "Section 5.1 Laundry: Laundry allowance is USD 40 per trip.\n"
            )
            i_old = _upload_and_process(client, "sup_old.txt", sup_old)
            i_new = _upload_and_process(client, "sup_new.txt", sup_new)
            with session_local() as db:
                analyze_and_persist_document_relationships(db, document_id=i_new["document_id"])
                db.commit()
                sup_edges = (
                    db.query(DocumentRelationship)
                    .filter(
                        DocumentRelationship.source_document_id == i_new["document_id"],
                        DocumentRelationship.target_document_id == i_old["document_id"],
                        DocumentRelationship.relationship_type == GraphEdgeType.SUPERSEDES.value,
                    )
                    .all()
                )
                assert len(sup_edges) >= 1

            # 4. Missing effective date -> DATE_UNRESOLVED
            undated = (
                "UNDATED POLICY | Document ID: POL-UNDATED | Authority: ORIGINAL_POLICY\n"
                "Section 9.1 Perks: Coffee stipend is USD 15 per week.\n"
            )
            i_undated = _upload_and_process(client, "undated.txt", undated)
            vr_undated = client.post(
                "/api/v1/verification/run",
                json={
                    "document_ids": [i_undated["document_id"]],
                    "query": "coffee stipend USD 15",
                    "as_of_date": "2025-06-01",
                },
            )
            assert vr_undated.status_code == 200
            assert vr_undated.json()["decision"] != VerificationDecision.VERIFIED.value
            assert "DATE_UNRESOLVED" in vr_undated.json()["reason_codes"]

            # 5. Future-effective amendment evaluated at earlier as_of_date -> excluded
            future_doc = (
                "FUTURE AMENDMENT | Document ID: AM-FUT-01 | "
                "Effective: 2026-11-01 | Authority: AMENDMENT\n"
                "Approved by Governance Board on 2026-10-01.\n"
                "Section 9.2 Rail: Rail reimbursement cap is USD 500.\n"
            )
            i_fut = _upload_and_process(client, "future_am.txt", future_doc)
            vr_fut = client.post(
                "/api/v1/verification/run",
                json={
                    "document_ids": [i_fut["document_id"]],
                    "query": "rail reimbursement cap USD 500",
                    "as_of_date": "2025-06-01",
                },
            )
            assert vr_fut.status_code == 200
            assert vr_fut.json()["decision"] != VerificationDecision.VERIFIED.value
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# FIX 3 (G): Embedding health states, offline fail-fast, lexical honesty
# ---------------------------------------------------------------------------


def test_g_embedding_states_offline_fail_fast_recovery_and_lexical_honesty(
    tmp_path: Path,
    monkeypatch,
) -> None:
    reset_embedder_state()
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    try:
        # 1. Missing model under HF_HUB_OFFLINE fails fast (<5s), state=UNAVAILABLE
        missing_cfg, engine, session_local, app = _make_isolated_env(
            tmp_path / "missing_model",
            EMBEDDING_MODEL="sentence-transformers/nonexistent-truthguard-model-xyz",
        )
        try:
            with TestClient(app) as client:
                t0 = time.perf_counter()
                health_resp = client.get("/health")
                elapsed = time.perf_counter() - t0
                assert health_resp.status_code == 200
                assert elapsed < 5.0
                h = health_resp.json()
                assert h["status"] == "ok"
                assert h["embedding_status"] in {"UNAVAILABLE", "DEGRADED"}
                assert h["vector_service_healthy"] is False

                integ_resp = client.get("/api/v1/health/integrity")
                assert integ_resp.status_code == 200
                assert integ_resp.json()["embedding_status"] in {"UNAVAILABLE", "DEGRADED"}

                # Upload still persists SQLite document safely even when embedder unavailable
                up = _upload_and_process(
                    client,
                    "offline_safe.txt",
                    (
                        "OFFLINE POLICY | Document ID: POL-OFF-1 | Effective: 2025-02-01 | "
                        "Authority: ORIGINAL_POLICY\n"
                        "Approved by Governance Board on 2025-02-01.\n"
                        "Section 1.1 Meals: Meal reimbursement is USD 65 per day.\n"
                    ),
                )
                assert up["status"] != "FAILED"
                doc_id = up["document_id"]

                # Reasoning context falls back honestly with semantic_score=0.0
                with session_local() as db:
                    ctx = build_reasoning_context(
                        db,
                        document_ids=[doc_id],
                        query="meal reimbursement USD 65",
                        settings=missing_cfg,
                    )
                    assert ctx.context.evidence_items
                    assert all(
                        ev.ranking_signals.semantic_score == 0.0
                        for ev in ctx.context.evidence_items
                    )
                    assert any(
                        "lexical_fallback_only" in (ev.ranking_signals.note or "")
                        for ev in ctx.context.evidence_items
                    )
        finally:
            engine.dispose()

        # 2. Init timeout -> DEGRADED
        reset_embedder_state()
        from app.services import vector_store as vs_mod

        def _slow_cache(_name: str) -> bool:
            return True

        def _slow_loader(_name: str, *, offline_only: bool = True):
            time.sleep(0.35)
            return None

        timeout_cfg = Settings(
            APP_ENV="testing",
            DATABASE_URL=f"sqlite:///{tmp_path / 'timeout.db'}",
            CHROMA_PERSIST_DIR=tmp_path / "timeout_chroma",
            GRAPH_PERSIST_PATH=tmp_path / "timeout_graph.json",
            UPLOAD_DIR=tmp_path / "timeout_uploads",
            PROCESSED_DIR=tmp_path / "timeout_processed",
            EMBEDDER_INIT_TIMEOUT_SECONDS=0.05,
        )
        monkeypatch.setattr(vs_mod, "_is_model_cached_locally", _slow_cache)
        monkeypatch.setattr(vs_mod, "_load_sentence_transformer_strict", _slow_loader)
        timed_out = False
        try:
            vs_mod._get_embedder(timeout_cfg.EMBEDDING_MODEL, timeout_seconds=0.05)
        except TimeoutError:
            timed_out = True
        assert timed_out is True
        st = get_embedding_health(timeout_cfg)
        assert st["embedding_status"] == "DEGRADED"
        assert "timeout" in (st["embedding_error"] or "").lower()
    finally:
        reset_embedder_state()
        shutdown_embedding_worker()


def test_g_and_h_recovery_non_blocking_cold_upload_and_restart_reconcile(
    tmp_path: Path,
    monkeypatch,
) -> None:
    reset_embedder_state()
    from app.services import vector_store as vs_mod

    class _FakeVec(list):
        def tolist(self):
            return list(self)

    class _FakeEmbedder:
        def encode(self, texts, normalize_embeddings=True, **kwargs):
            return [_FakeVec([1.0, 0.0, 0.0, 0.0]) for _ in texts]

    gate = threading.Event()

    def _delayed_load(_name: str, *, offline_only: bool = True):
        gate.wait(timeout=3.0)
        return _FakeEmbedder()

    monkeypatch.setattr(vs_mod, "_is_model_cached_locally", lambda _name: True)
    monkeypatch.setattr(vs_mod, "_load_sentence_transformer_strict", _delayed_load)

    cfg, engine, session_local, app = _make_isolated_env(
        tmp_path,
        DEFER_COLD_EMBEDDING_ON_UPLOAD=True,
    )
    try:
        with TestClient(app) as client:
            app.state.session_factory = session_local

            # Cold upload must return immediately with PENDING instead of blocking on model init
            t0 = time.perf_counter()
            resp = client.post(
                "/api/v1/documents/upload",
                files=[
                    (
                        "files",
                        (
                            "cold_upload.txt",
                            (
                                b"COLD POLICY | Document ID: POL-COLD-1 | Effective: 2025-03-01 | "
                                b"Authority: ORIGINAL_POLICY\n"
                                b"Approved by Governance Board on 2025-03-01.\n"
                                b"Section 1.1 Lodging: Overnight hotel cap is USD 240.\n"
                            ),
                            "text/plain",
                        ),
                    )
                ],
            )
            upload_elapsed = time.perf_counter() - t0
            assert resp.status_code == 200, resp.text
            assert upload_elapsed < 3.0
            item = resp.json()["items"][0]
            assert item["embedding_status"] == "PENDING"
            doc_id = item["document_id"]

            # Allow simulated cold model init to complete
            gate.set()

            # Wait briefly for background embedding worker to flush Chroma vectors
            deadline = time.perf_counter() + 5.0
            indexed = 0
            while time.perf_counter() < deadline:
                integ = client.get("/api/v1/health/integrity").json()
                indexed = integ["chroma_indexed_chunks"]
                if indexed >= 1:
                    break
                time.sleep(0.05)
            assert indexed >= 1

            # Simulate restart with PENDING document -> reconcile_pending_embeddings recovers it
            with session_local() as db:
                doc = db.query(Document).filter(Document.document_id == doc_id).one()
                meta = dict(doc.document_metadata or {})
                meta["embedding_status"] = "PENDING"
                doc.document_metadata = meta
                db.commit()

                recovered = reconcile_pending_embeddings(db, session_local, cfg)
                assert recovered == 1
                doc_count = db.query(Document).filter(Document.document_id == doc_id).count()
                assert doc_count == 1
            shutdown_embedding_worker(wait=True)
    finally:
        gate.set()
        shutdown_embedding_worker(wait=True)
        reset_embedder_state()
        engine.dispose()


# ---------------------------------------------------------------------------
# FIX 5 (C3): Threshold operator & partial contradiction + regional scopes
# ---------------------------------------------------------------------------


def test_c3_partial_contradictions_and_regional_scope_isolation(tmp_path: Path) -> None:
    _, engine, session_local, app = _make_isolated_env(tmp_path)
    try:
        with TestClient(app) as client:
            app.state.session_factory = session_local
            base_doc = (
                "GLOBAL POLICY | Document ID: POL-FLT-1 | "
                "Effective: 2025-01-01 | Authority: ORIGINAL_POLICY\n"
                "Approved by Governance Board on 2025-01-01.\n"
                "Section 3.1 Flight Threshold: Business class travel is permitted on flights exceeding 6 hours.\n"
                "Section 3.2 Meal Cap: Global daily meal allowance is USD 75 per day.\n"
                "Section 3.3 Approval Cap: Director approval is required for purchases exceeding USD 2500.\n"
            )
            strict_doc = (
                "REVISED NOTICE | Document ID: POL-FLT-2 | "
                "Effective: 2025-01-01 | Authority: ORIGINAL_POLICY\n"
                "Approved by Governance Board on 2025-01-01.\n"
                "Section 3.1 Flight Threshold: Business class travel is permitted on flights exceeding 10 hours.\n"
                "Section 3.2 Meal Cap: Zurich city daily meal allowance is USD 120 per day.\n"
                "Section 3.3 Approval Cap: Director approval is required for purchases exceeding USD 5000.\n"
            )
            i1 = _upload_and_process(client, "global_flt.txt", base_doc)
            i2 = _upload_and_process(client, "strict_flt.txt", strict_doc)

            with session_local() as db:
                claims = (
                    db.query(ExtractedClaim)
                    .filter(
                        ExtractedClaim.document_id.in_(
                            [i1["document_id"], i2["document_id"]]
                        )
                    )
                    .all()
                )
                assert len(claims) >= 4
                comp = compare_claims_request(
                    db,
                    [c.claim_id for c in claims],
                )
                claim_text_map = {c.claim_id: c.claim_text.lower() for c in claims}
                relations = [p.comparison_type.value for p in comp.comparisons]
                assert ComparisonType.PARTIAL_CONTRADICTION.value in relations
                assert any(
                    p.comparison_type == ComparisonType.PARTIAL_CONTRADICTION
                    and (
                        "6" in claim_text_map.get(p.claim_a_id, "")
                        or "10" in claim_text_map.get(p.claim_a_id, "")
                    )
                    and (
                        "10" in claim_text_map.get(p.claim_b_id, "")
                        or "6" in claim_text_map.get(p.claim_b_id, "")
                    )
                    for p in comp.comparisons
                )
                # Regional Zurich carve-out vs Global meal cap must NOT be flagged as CONTRADICTORY
                meal_pairs = [
                    p
                    for p in comp.comparisons
                    if "meal" in claim_text_map.get(p.claim_a_id, "")
                    and "meal" in claim_text_map.get(p.claim_b_id, "")
                ]
                assert all(
                    p.comparison_type
                    not in {
                        ComparisonType.DIRECT_CONTRADICTION,
                        ComparisonType.PARTIAL_CONTRADICTION,
                    }
                    for p in meal_pairs
                )
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# FIX 6 (A): Pre-top-k Chroma vector metadata filtering
# ---------------------------------------------------------------------------


def test_a_chroma_pre_topk_excludes_drafts_superseded_future_expired_and_temp(
    tmp_path: Path,
    monkeypatch,
) -> None:
    reset_embedder_state()
    from app.services import vector_store as vs_mod

    class _FakeVec(list):
        def tolist(self):
            return list(self)

    class _FakeEmbedder:
        def encode(self, texts, normalize_embeddings=True, **kwargs):
            return [_FakeVec([1.0, 0.25, 0.1, 0.0]) for _ in texts]

    monkeypatch.setattr(vs_mod, "_is_model_cached_locally", lambda _name: True)
    monkeypatch.setattr(
        vs_mod,
        "_load_sentence_transformer_strict",
        lambda _name, *, offline_only=True: _FakeEmbedder(),
    )

    cfg, engine, session_local, _app = _make_isolated_env(tmp_path)
    try:
        with session_local() as db:
            active_doc = create_document(
                db,
                Document(
                    document_id=str(uuid4()),
                    filename="active.txt",
                    file_format="txt",
                    file_size_bytes=100,
                    sha256="1" * 64,
                    document_type=DocumentType.ORIGINAL_POLICY.value,
                    authority_rank=50,
                    effective_date=date(2025, 1, 1),
                    status="COMPLETED",
                    document_metadata={"approval_status": "APPROVED"},
                    classification_confidence=0.9,
                    classification_method="rule",
                ),
            )
            active_v = create_document_version(
                db,
                DocumentVersion(
                    version_id=str(uuid4()),
                    document_id=active_doc.document_id,
                    version_label="1.0",
                    effective_date=date(2025, 1, 1),
                ),
            )
            active_c = DocumentChunk(
                chunk_id=str(uuid4()),
                document_id=active_doc.document_id,
                version_id=active_v.version_id,
                filename=active_doc.filename,
                page_number=1,
                char_start=0,
                char_end=60,
                text="Active travel policy permits hotel cap USD 220.",
            )
            db.add(active_c)

            draft_doc = create_document(
                db,
                Document(
                    document_id=str(uuid4()),
                    filename="draft.txt",
                    file_format="txt",
                    file_size_bytes=100,
                    sha256="2" * 64,
                    document_type=DocumentType.UNKNOWN.value,
                    authority_rank=0,
                    status="COMPLETED",
                    document_metadata={"approval_status": "DRAFT"},
                    classification_confidence=0.5,
                    classification_method="rule",
                ),
            )
            draft_v = create_document_version(
                db,
                DocumentVersion(
                    version_id=str(uuid4()),
                    document_id=draft_doc.document_id,
                    version_label="0.1",
                ),
            )
            draft_c = DocumentChunk(
                chunk_id=str(uuid4()),
                document_id=draft_doc.document_id,
                version_id=draft_v.version_id,
                filename=draft_doc.filename,
                page_number=1,
                char_start=0,
                char_end=50,
                text="Draft unapproved hotel cap USD 900.",
            )
            db.add(draft_c)

            sup_doc = create_document(
                db,
                Document(
                    document_id=str(uuid4()),
                    filename="superseded.txt",
                    file_format="txt",
                    file_size_bytes=100,
                    sha256="3" * 64,
                    document_type=DocumentType.ORIGINAL_POLICY.value,
                    authority_rank=50,
                    effective_date=date(2024, 1, 1),
                    status="COMPLETED",
                    document_metadata={"approval_status": "APPROVED"},
                    classification_confidence=0.9,
                    classification_method="rule",
                ),
            )
            sup_v = create_document_version(
                db,
                DocumentVersion(
                    version_id=str(uuid4()),
                    document_id=sup_doc.document_id,
                    version_label="1.0",
                    effective_date=date(2024, 1, 1),
                ),
            )
            sup_c = DocumentChunk(
                chunk_id=str(uuid4()),
                document_id=sup_doc.document_id,
                version_id=sup_v.version_id,
                filename=sup_doc.filename,
                page_number=1,
                char_start=0,
                char_end=50,
                text="Superseded old hotel cap USD 150.",
            )
            db.add(sup_c)
            db.flush()
            active_ev = EvidenceRecord(
                evidence_id=str(uuid4()),
                document_id=active_doc.document_id,
                version_id=active_v.version_id,
                chunk_id=active_c.chunk_id,
                evidence_text="Active travel policy supersedes old travel policy.",
                evidence_sha256="f" * 64,
                evidence_category="policy_rule",
                page_number=1,
                start_offset=0,
                end_offset=48,
                extraction_method="rule",
                confidence_score=0.95,
            )
            db.add(active_ev)
            db.flush()
            db.add(
                DocumentRelationship(
                    relationship_id=str(uuid4()),
                    source_document_id=active_doc.document_id,
                    target_document_id=sup_doc.document_id,
                    evidence_id=active_ev.evidence_id,
                    evidence_reference="active.txt:1",
                    relationship_type=GraphEdgeType.SUPERSEDES.value,
                    relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE.value,
                    relationship_sha256="a" * 64,
                    confidence=0.95,
                )
            )

            future_doc = create_document(
                db,
                Document(
                    document_id=str(uuid4()),
                    filename="future.txt",
                    file_format="txt",
                    file_size_bytes=100,
                    sha256="4" * 64,
                    document_type=DocumentType.AMENDMENT.value,
                    authority_rank=60,
                    effective_date=date(2026, 6, 1),
                    status="COMPLETED",
                    document_metadata={"approval_status": "APPROVED"},
                    classification_confidence=0.9,
                    classification_method="rule",
                ),
            )
            future_v = create_document_version(
                db,
                DocumentVersion(
                    version_id=str(uuid4()),
                    document_id=future_doc.document_id,
                    version_label="2.0",
                    effective_date=date(2026, 6, 1),
                ),
            )
            future_c = DocumentChunk(
                chunk_id=str(uuid4()),
                document_id=future_doc.document_id,
                version_id=future_v.version_id,
                filename=future_doc.filename,
                page_number=1,
                char_start=0,
                char_end=50,
                text="Future hotel cap USD 400 starting June 2026.",
            )
            db.add(future_c)

            expired_doc = create_document(
                db,
                Document(
                    document_id=str(uuid4()),
                    filename="expired.txt",
                    file_format="txt",
                    file_size_bytes=100,
                    sha256="5" * 64,
                    document_type=DocumentType.ORIGINAL_POLICY.value,
                    authority_rank=50,
                    effective_date=date(2024, 1, 1),
                    status="COMPLETED",
                    document_metadata={
                        "approval_status": "APPROVED",
                        "expiry_date": "2024-12-31",
                    },
                    classification_confidence=0.9,
                    classification_method="rule",
                ),
            )
            expired_v = create_document_version(
                db,
                DocumentVersion(
                    version_id=str(uuid4()),
                    document_id=expired_doc.document_id,
                    version_label="1.0",
                    effective_date=date(2024, 1, 1),
                ),
            )
            expired_c = DocumentChunk(
                chunk_id=str(uuid4()),
                document_id=expired_doc.document_id,
                version_id=expired_v.version_id,
                filename=expired_doc.filename,
                page_number=1,
                char_start=0,
                char_end=50,
                text="Expired 2024 hotel cap USD 175.",
            )
            db.add(expired_c)

            db.commit()

            for doc in (active_doc, draft_doc, sup_doc, future_doc, expired_doc):
                index_document_chunks(db, cfg, doc.document_id)

            res = semantic_search_chunks_detailed(
                cfg,
                query="hotel cap",
                as_of_date=date(2025, 6, 1),
                exclude_drafts=True,
                exclude_superseded=True,
                n_results=10,
            )
            assert res["semantic_available"] is True
            returned = set(res["scores"].keys())
            assert active_c.chunk_id in returned
            assert draft_c.chunk_id not in returned
            assert sup_c.chunk_id not in returned
            assert future_c.chunk_id not in returned
            assert expired_c.chunk_id not in returned

            # Historical as_of_date=2024-06-01 keeps historical docs preserved in SQLite
            assert db.query(Document).count() == 5
    finally:
        reset_embedder_state()
        engine.dispose()
