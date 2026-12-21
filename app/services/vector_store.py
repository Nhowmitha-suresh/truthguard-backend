"""Idempotent ChromaDB + SentenceTransformer vector indexing, lifecycle state, and filtering."""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import chromadb
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database.models.document import Document, DocumentChunk, DocumentVersion
from app.database.models.relationship import DocumentRelationship
from app.logging_config import get_logger
from app.schemas.enums import EmbeddingServiceState

logger = get_logger(__name__)

CHROMA_COLLECTION_NAME = "truthguard_chunks"

_EMBEDDER_LOCK = threading.Lock()
_EMBEDDER_CACHE: dict[str, Any] = {}
_CHROMA_LOCK = threading.Lock()
_WORKER_LOCK = threading.RLock()
_EMBEDDING_EXECUTOR: ThreadPoolExecutor | None = None
_QUEUED_DOC_IDS: set[str] = set()


@dataclass
class _ModelLifecycle:
    state: EmbeddingServiceState = EmbeddingServiceState.INITIALIZING
    model_name: str = ""
    error_reason: str | None = None
    init_duration_ms: float | None = None
    done_event: threading.Event | None = None
    started: bool = False


_LIFECYCLE_BY_MODEL: dict[str, _ModelLifecycle] = {}


def _is_offline_env() -> bool:
    return (
        os.environ.get("HF_HUB_OFFLINE", "").strip() == "1"
        or os.environ.get("TRANSFORMERS_OFFLINE", "").strip() == "1"
    )


def _is_model_cached_locally(model_name: str) -> bool:
    """Fast local cache check without triggering network downloads or hub retries."""
    if not model_name or not model_name.strip():
        return False
    p = Path(model_name)
    if p.exists():
        return True
    try:
        from huggingface_hub import snapshot_download

        repo_id = model_name if "/" in model_name else f"sentence-transformers/{model_name}"
        snapshot_download(repo_id=repo_id, local_files_only=True)
        return True
    except Exception:
        return False


def _load_sentence_transformer_strict(model_name: str, *, offline_only: bool) -> Any:
    """Load SentenceTransformer honoring offline flags strictly (no silent hub hang)."""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    from sentence_transformers import SentenceTransformer

    try:
        return SentenceTransformer(model_name, local_files_only=True)
    except Exception as local_exc:
        if offline_only or _is_offline_env():
            raise RuntimeError(
                f"Embedding model '{model_name}' unavailable in offline local cache: {local_exc}"
            ) from local_exc
        return SentenceTransformer(model_name)


def _run_model_loader(model_name: str, *, offline_only: bool) -> None:
    t0 = time.perf_counter()
    try:
        model = _load_sentence_transformer_strict(model_name, offline_only=offline_only)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        with _EMBEDDER_LOCK:
            _EMBEDDER_CACHE[model_name] = model
            lc = _LIFECYCLE_BY_MODEL.setdefault(model_name, _ModelLifecycle(model_name=model_name))
            lc.state = EmbeddingServiceState.READY
            lc.error_reason = None
            lc.init_duration_ms = elapsed_ms
            if lc.done_event is not None:
                lc.done_event.set()
        logger.info("embedder_ready", model=model_name, init_duration_ms=elapsed_ms)
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        err_msg = f"{type(exc).__name__}: {exc}"
        with _EMBEDDER_LOCK:
            _EMBEDDER_CACHE.pop(model_name, None)
            lc = _LIFECYCLE_BY_MODEL.setdefault(model_name, _ModelLifecycle(model_name=model_name))
            lc.state = EmbeddingServiceState.UNAVAILABLE
            lc.error_reason = err_msg
            lc.init_duration_ms = elapsed_ms
            if lc.done_event is not None:
                lc.done_event.set()
        logger.warning("embedder_unavailable", model=model_name, error=err_msg)


def reset_embedder_state(model_name: str | None = None) -> None:
    """Clear cached embedder & lifecycle state (intended for tests and recovery)."""
    with _EMBEDDER_LOCK:
        if model_name is None:
            _EMBEDDER_CACHE.clear()
            _LIFECYCLE_BY_MODEL.clear()
        else:
            _EMBEDDER_CACHE.pop(model_name, None)
            _LIFECYCLE_BY_MODEL.pop(model_name, None)


def is_embedder_ready(model_name: str) -> bool:
    with _EMBEDDER_LOCK:
        lc = _LIFECYCLE_BY_MODEL.get(model_name)
        return (
            model_name in _EMBEDDER_CACHE
            and lc is not None
            and lc.state == EmbeddingServiceState.READY
        )


def warmup_embedder_async(model_name: str, *, offline_only: bool | None = None) -> threading.Event:
    """Start non-blocking background initialization for model_name if not yet started."""
    offline = _is_offline_env() if offline_only is None else offline_only
    with _EMBEDDER_LOCK:
        if model_name in _EMBEDDER_CACHE:
            lc = _LIFECYCLE_BY_MODEL.get(model_name)
            if lc is not None and lc.state == EmbeddingServiceState.READY and lc.done_event:
                lc.done_event.set()
                return lc.done_event
        lc = _LIFECYCLE_BY_MODEL.get(model_name)
        if lc is not None and lc.started and lc.state == EmbeddingServiceState.INITIALIZING:
            assert lc.done_event is not None
            return lc.done_event
        ev = threading.Event()
        lc = _ModelLifecycle(
            state=EmbeddingServiceState.INITIALIZING,
            model_name=model_name,
            error_reason=None,
            init_duration_ms=None,
            done_event=ev,
            started=True,
        )
        _LIFECYCLE_BY_MODEL[model_name] = lc

    # Fast-fail offline cache miss without blocking thread pool when clearly absent
    if offline and not _is_model_cached_locally(model_name):
        with _EMBEDDER_LOCK:
            lc.state = EmbeddingServiceState.UNAVAILABLE
            lc.error_reason = (
                f"Embedding model '{model_name}' not found in local Hugging Face cache "
                "under offline mode."
            )
            lc.init_duration_ms = 0.0
            ev.set()
        return ev

    threading.Thread(
        target=_run_model_loader,
        args=(model_name,),
        kwargs={"offline_only": offline},
        daemon=True,
        name=f"tg-embedder-init-{model_name[:16]}",
    ).start()
    return ev


def get_embedding_health(settings: Settings) -> dict[str, Any]:
    """Return explicit non-blocking embedding readiness metadata for /health & diagnostics."""
    model_name = settings.EMBEDDING_MODEL
    offline = _is_offline_env()
    with _EMBEDDER_LOCK:
        lc = _LIFECYCLE_BY_MODEL.get(model_name)
        if model_name in _EMBEDDER_CACHE and lc and lc.state == EmbeddingServiceState.READY:
            return {
                "embedding_model": model_name,
                "embedding_status": EmbeddingServiceState.READY,
                "embedding_error": None,
                "vector_service_healthy": True,
                "init_duration_ms": lc.init_duration_ms,
                "offline_mode": offline,
            }
        if lc is not None:
            return {
                "embedding_model": model_name,
                "embedding_status": lc.state,
                "embedding_error": lc.error_reason,
                "vector_service_healthy": lc.state == EmbeddingServiceState.READY,
                "init_duration_ms": lc.init_duration_ms,
                "offline_mode": offline,
            }

    # Not initialized yet: perform fast non-blocking cache verification
    cached = _is_model_cached_locally(model_name)
    if offline and not cached:
        return {
            "embedding_model": model_name,
            "embedding_status": EmbeddingServiceState.UNAVAILABLE,
            "embedding_error": (
                f"Embedding model '{model_name}' is missing from offline local cache."
            ),
            "vector_service_healthy": False,
            "init_duration_ms": None,
            "offline_mode": offline,
        }
    return {
        "embedding_model": model_name,
        "embedding_status": EmbeddingServiceState.INITIALIZING,
        "embedding_error": (
            "Embedding model has not completed cold-start initialization yet; "
            "lexical fallback active until READY."
        ),
        "vector_service_healthy": False,
        "init_duration_ms": None,
        "offline_mode": offline,
    }


def _get_embedder(model_name: str, *, timeout_seconds: float = 30.0):
    """Obtain cached embedder within bounded timeout; transition to DEGRADED/UNAVAILABLE cleanly."""
    with _EMBEDDER_LOCK:
        if model_name in _EMBEDDER_CACHE:
            return _EMBEDDER_CACHE[model_name]
        lc = _LIFECYCLE_BY_MODEL.get(model_name)
        if lc is not None and lc.state == EmbeddingServiceState.UNAVAILABLE:
            if not _is_offline_env() or _is_model_cached_locally(model_name):
                # Allow recovery if the model later became available on disk/cache
                _LIFECYCLE_BY_MODEL.pop(model_name, None)
            else:
                raise RuntimeError(lc.error_reason or f"Embedding model '{model_name}' unavailable.")

    ev = warmup_embedder_async(model_name)
    completed = ev.wait(timeout=max(0.05, timeout_seconds))
    with _EMBEDDER_LOCK:
        lc = _LIFECYCLE_BY_MODEL.get(model_name)
        if not completed:
            if lc is not None:
                lc.state = EmbeddingServiceState.DEGRADED
                lc.error_reason = (
                    f"Embedding initialization exceeded {timeout_seconds:.1f}s timeout; "
                    "lexical fallback active."
                )
            raise TimeoutError(
                f"Embedding initialization exceeded {timeout_seconds:.1f}s timeout."
            )
        if model_name in _EMBEDDER_CACHE:
            return _EMBEDDER_CACHE[model_name]
        reason = lc.error_reason if lc is not None else "Embedding model failed to load."
        raise RuntimeError(reason)


def warmup_embedder(model_name: str, *, timeout_seconds: float = 30.0) -> bool:
    """Bounded synchronous warmup returning True iff model loaded into READY state."""
    try:
        _get_embedder(model_name, timeout_seconds=timeout_seconds)
        return True
    except Exception as exc:
        logger.warning("embedder_warmup_failed", model=model_name, error=str(exc))
        return False


def _embed_texts(settings: Settings, texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    embedder = _get_embedder(
        settings.EMBEDDING_MODEL,
        timeout_seconds=settings.EMBEDDER_INIT_TIMEOUT_SECONDS,
    )
    vectors = embedder.encode(
        texts,
        batch_size=settings.EMBEDDING_BATCH_SIZE,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return [list(map(float, row)) for row in vectors]


def _get_chroma_collection(settings: Settings):
    persist_dir = Path(settings.CHROMA_PERSIST_DIR).resolve()
    persist_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(persist_dir))
    return client.get_or_create_collection(
        name=CHROMA_COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )


def _date_to_int(val: date | str | None, *, default_int: int) -> int:
    if isinstance(val, date):
        return int(val.strftime("%Y%m%d"))
    if isinstance(val, str) and val.strip():
        try:
            return int(date.fromisoformat(val.strip()[:10]).strftime("%Y%m%d"))
        except ValueError:
            pass
    return default_int


def _doc_chunk_metadata_flags(db: Session, doc: Document) -> dict[str, Any]:
    meta = dict(doc.document_metadata or {})
    approval_status = str(meta.get("approval_status") or "").strip().upper()
    is_draft = approval_status in {"DRAFT", "UNAPPROVED"}
    superseded_rel = db.scalar(
        select(DocumentRelationship.relationship_id).where(
            DocumentRelationship.relationship_type == "SUPERSEDES",
            DocumentRelationship.target_document_id == doc.document_id,
        )
    )
    superseded_ver = db.scalar(
        select(DocumentVersion.version_id).where(
            DocumentVersion.supersedes_version_id.in_(
                [v.version_id for v in (doc.versions or [])] or ["__none__"]
            )
        )
    )
    is_superseded = (
        approval_status == "SUPERSEDED"
        or superseded_rel is not None
        or superseded_ver is not None
        or bool(doc.is_archived)
    )
    eff_int = _date_to_int(doc.effective_date or meta.get("valid_from"), default_int=0)
    exp_int = _date_to_int(meta.get("valid_to") or meta.get("expiry_date"), default_int=99991231)
    return {
        "approval_status": approval_status or ("SUPERSEDED" if is_superseded else "APPROVED"),
        "is_draft": bool(is_draft),
        "is_superseded": bool(is_superseded),
        "effective_date": doc.effective_date.isoformat() if doc.effective_date else "",
        "effective_date_int": eff_int,
        "expiry_date_int": exp_int,
    }


def index_document_chunks(
    db: Session,
    settings: Settings,
    document_id: str,
) -> dict[str, Any]:
    """Idempotently index clean chunks of a single document into persistent ChromaDB.

    Prompt-injection-flagged chunks are never indexed into Chroma; draft, superseded,
    effective-date, and expiry metadata are stored on every vector for pre-top-k
    filtering. If the embedder fails or times out, database and graph state remain
    untouched and status degrades cleanly.
    """
    doc = db.get(Document, document_id)
    if doc is None:
        return {
            "indexed_count": 0,
            "skipped_injection": 0,
            "pruned": 0,
            "available": False,
            "embedding_status": EmbeddingServiceState.UNAVAILABLE.value,
        }

    chunks = list(
        db.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.page_number.asc(), DocumentChunk.char_start.asc())
        ).all()
    )
    clean_chunks = [
        c
        for c in chunks
        if not c.injection_flagged and not doc.injection_flagged and c.text.strip()
    ]
    skipped_injection = sum(1 for c in chunks if c.injection_flagged or doc.injection_flagged)

    doc_flags = _doc_chunk_metadata_flags(db, doc)

    try:
        embeddings = _embed_texts(settings, [c.text for c in clean_chunks]) if clean_chunks else []
    except Exception as exc:
        health = get_embedding_health(settings)
        status_val = health["embedding_status"].value
        err_detail = f"{type(exc).__name__}: {exc}"
        meta = dict(doc.document_metadata or {})
        meta["embedding_status"] = status_val
        meta["embedding_error"] = err_detail
        doc.document_metadata = meta
        db.commit()
        logger.warning(
            "chroma_index_degraded",
            document_id=document_id,
            status=status_val,
            error=err_detail,
        )
        return {
            "indexed_count": 0,
            "skipped_injection": skipped_injection,
            "pruned": 0,
            "available": False,
            "embedding_status": status_val,
            "error": err_detail,
        }

    with _CHROMA_LOCK:
        collection = _get_chroma_collection(settings)
        existing = collection.get(where={"document_id": document_id}, include=[])
        existing_ids = set(existing.get("ids") or [])
        desired_ids = {c.chunk_id for c in clean_chunks}
        stale_ids = sorted(existing_ids - desired_ids)
        if stale_ids:
            collection.delete(ids=stale_ids)

        if clean_chunks:
            texts = [c.text for c in clean_chunks]
            metadatas = [
                {
                    "document_id": doc.document_id,
                    "version_id": c.version_id,
                    "temporary_session_id": doc.temporary_session_id or "",
                    "document_type": doc.document_type,
                    "authority_rank": int(doc.authority_rank or 0),
                    "page_number": int(c.page_number),
                    "clause_id": c.clause_id or "",
                    "filename": c.filename,
                    "injection_flagged": False,
                    **doc_flags,
                }
                for c in clean_chunks
            ]
            collection.upsert(
                ids=[c.chunk_id for c in clean_chunks],
                embeddings=embeddings,
                documents=texts,
                metadatas=metadatas,
            )
        total_count = collection.count()

    meta = dict(doc.document_metadata or {})
    meta["embedding_status"] = EmbeddingServiceState.READY.value
    meta.pop("embedding_error", None)
    doc.document_metadata = meta
    db.commit()

    return {
        "indexed_count": len(clean_chunks),
        "skipped_injection": skipped_injection,
        "pruned": len(stale_ids),
        "collection_count": total_count,
        "available": True,
        "embedding_status": EmbeddingServiceState.READY.value,
    }


def _get_embedding_executor() -> ThreadPoolExecutor:
    global _EMBEDDING_EXECUTOR
    with _WORKER_LOCK:
        if _EMBEDDING_EXECUTOR is None:
            _EMBEDDING_EXECUTOR = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="tg-vec-worker"
            )
        return _EMBEDDING_EXECUTOR


def shutdown_embedding_worker(wait: bool = True) -> None:
    global _EMBEDDING_EXECUTOR
    with _WORKER_LOCK:
        ex = _EMBEDDING_EXECUTOR
        _EMBEDDING_EXECUTOR = None
        _QUEUED_DOC_IDS.clear()
    if ex is not None:
        ex.shutdown(wait=wait)


def enqueue_document_embedding(
    session_factory: sessionmaker[Session],
    settings: Settings,
    document_id: str,
) -> None:
    """Queue asynchronous, idempotent Chroma indexing without blocking HTTP upload."""
    with _WORKER_LOCK:
        if document_id in _QUEUED_DOC_IDS:
            return
        _QUEUED_DOC_IDS.add(document_id)
        ex = _get_embedding_executor()

    def _task() -> None:
        try:
            with session_factory() as bg_db:
                index_document_chunks(bg_db, settings, document_id)
        except Exception as exc:
            logger.warning(
                "background_embedding_failed",
                document_id=document_id,
                error=f"{type(exc).__name__}: {exc}",
            )
        finally:
            with _WORKER_LOCK:
                _QUEUED_DOC_IDS.discard(document_id)

    ex.submit(_task)


def reconcile_pending_embeddings(
    db: Session,
    session_factory: sessionmaker[Session],
    settings: Settings,
) -> int:
    """Enqueue any clean documents still marked PENDING/DEGRADED after a restart."""
    pending_count = 0
    for doc in db.scalars(select(Document).where(Document.is_archived.is_(False))).all():
        meta = dict(doc.document_metadata or {})
        status_val = str(meta.get("embedding_status") or "").upper()
        if status_val in {
            "PENDING",
            EmbeddingServiceState.INITIALIZING.value,
            EmbeddingServiceState.DEGRADED.value,
        } and not bool(doc.injection_flagged):
            enqueue_document_embedding(session_factory, settings, doc.document_id)
            pending_count += 1
    return pending_count


def delete_document_vectors(settings: Settings, document_id: str) -> int:
    """Delete all indexed Chroma chunks belonging to one document without affecting others."""
    with _CHROMA_LOCK:
        collection = _get_chroma_collection(settings)
        existing = collection.get(where={"document_id": document_id}, include=[])
        ids = existing.get("ids") or []
        if ids:
            collection.delete(ids=ids)
        return len(ids)


def delete_session_vectors(settings: Settings, session_id: str) -> int:
    """Delete all Chroma vectors scoped to an isolated temporary session."""
    if not session_id:
        return 0
    with _CHROMA_LOCK:
        collection = _get_chroma_collection(settings)
        existing = collection.get(where={"temporary_session_id": session_id}, include=[])
        ids = existing.get("ids") or []
        if ids:
            collection.delete(ids=ids)
        return len(ids)


def semantic_search_chunks_detailed(
    settings: Settings,
    *,
    query: str,
    document_ids: list[str] | None = None,
    version_ids: list[str] | None = None,
    temporary_session_id: str | None = None,
    as_of_date: date | None = None,
    exclude_drafts: bool = True,
    exclude_superseded: bool = True,
    allow_unfiltered_explicit_docs: bool = False,
    n_results: int = 50,
) -> dict[str, Any]:
    """Query ChromaDB with pre-top-k metadata/temporal filters and honest mode telemetry."""
    cleaned = query.strip()
    if not cleaned:
        return {
            "scores": {},
            "retrieval_mode": "empty_query",
            "embedding_status": get_embedding_health(settings)["embedding_status"].value,
            "semantic_available": True,
        }

    where_clauses: list[dict[str, Any]] = [
        {"temporary_session_id": temporary_session_id or ""},
        {"injection_flagged": False},
    ]
    if document_ids:
        unique_docs = sorted(set(document_ids))
        if len(unique_docs) == 1:
            where_clauses.append({"document_id": unique_docs[0]})
        else:
            where_clauses.append({"document_id": {"$in": unique_docs}})
    if version_ids:
        unique_vers = sorted(set(version_ids))
        if len(unique_vers) == 1:
            where_clauses.append({"version_id": unique_vers[0]})
        else:
            where_clauses.append({"version_id": {"$in": unique_vers}})

    if not allow_unfiltered_explicit_docs:
        if exclude_drafts:
            where_clauses.append({"is_draft": False})
        if exclude_superseded:
            where_clauses.append({"is_superseded": False})
        if as_of_date is not None:
            as_of_int = _date_to_int(as_of_date, default_int=0)
            where_clauses.append({"effective_date_int": {"$gt": 0}})
            where_clauses.append({"effective_date_int": {"$lte": as_of_int}})
            where_clauses.append({"expiry_date_int": {"$gte": as_of_int}})

    where_filter: dict[str, Any] = (
        where_clauses[0] if len(where_clauses) == 1 else {"$and": where_clauses}
    )

    try:
        query_vecs = _embed_texts(settings, [cleaned])
        if not query_vecs:
            return {
                "scores": {},
                "retrieval_mode": "lexical_fallback_only",
                "embedding_status": EmbeddingServiceState.UNAVAILABLE.value,
                "semantic_available": False,
            }
        with _CHROMA_LOCK:
            collection = _get_chroma_collection(settings)
            total = collection.count()
            if total <= 0:
                return {
                    "scores": {},
                    "retrieval_mode": "semantic_vector",
                    "embedding_status": EmbeddingServiceState.READY.value,
                    "semantic_available": True,
                }
            result = collection.query(
                query_embeddings=query_vecs,
                n_results=min(max(1, n_results), total),
                where=where_filter,
                include=["distances"],
            )
    except Exception as exc:
        health = get_embedding_health(settings)
        logger.warning(
            "chroma_semantic_query_fallback",
            status=health["embedding_status"].value,
            error=f"{type(exc).__name__}: {exc}",
        )
        return {
            "scores": {},
            "retrieval_mode": "lexical_fallback_only",
            "embedding_status": health["embedding_status"].value,
            "semantic_available": False,
            "error": f"{type(exc).__name__}: {exc}",
        }

    ids_batch = (result.get("ids") or [[]])[0]
    dists_batch = (result.get("distances") or [[]])[0]
    scores: dict[str, float] = {}
    for cid, dist in zip(ids_batch, dists_batch, strict=False):
        if cid:
            sim = max(0.0, min(1.0, 1.0 - float(dist)))
            scores[str(cid)] = round(sim, 4)
    return {
        "scores": scores,
        "retrieval_mode": "semantic_vector",
        "embedding_status": EmbeddingServiceState.READY.value,
        "semantic_available": True,
    }


def semantic_search_chunks(
    settings: Settings,
    *,
    query: str,
    document_ids: list[str] | None = None,
    version_ids: list[str] | None = None,
    temporary_session_id: str | None = None,
    as_of_date: date | None = None,
    exclude_drafts: bool = True,
    exclude_superseded: bool = True,
    allow_unfiltered_explicit_docs: bool = False,
    n_results: int = 50,
) -> dict[str, float]:
    """Query persistent ChromaDB and return normalized cosine similarity per chunk_id."""
    res = semantic_search_chunks_detailed(
        settings,
        query=query,
        document_ids=document_ids,
        version_ids=version_ids,
        temporary_session_id=temporary_session_id,
        as_of_date=as_of_date,
        exclude_drafts=exclude_drafts,
        exclude_superseded=exclude_superseded,
        allow_unfiltered_explicit_docs=allow_unfiltered_explicit_docs,
        n_results=n_results,
    )
    return dict(res.get("scores") or {})


def inspect_vector_store(settings: Settings) -> dict[str, Any]:
    """Read-only diagnostic summary of persistent Chroma storage & indexed IDs."""
    persist_dir = Path(settings.CHROMA_PERSIST_DIR).resolve()
    file_count = (
        sum(1 for p in persist_dir.rglob("*") if p.is_file() and p.name != ".gitkeep")
        if persist_dir.exists()
        else 0
    )
    if file_count == 0:
        return {
            "persist_dir": str(persist_dir),
            "collection_name": CHROMA_COLLECTION_NAME,
            "file_count": 0,
            "indexed_count": 0,
            "indexed_chunk_ids": set(),
        }
    try:
        with _CHROMA_LOCK:
            client = chromadb.PersistentClient(path=str(persist_dir))
            existing_names = {c.name for c in client.list_collections()}
            if CHROMA_COLLECTION_NAME not in existing_names:
                return {
                    "persist_dir": str(persist_dir),
                    "collection_name": CHROMA_COLLECTION_NAME,
                    "file_count": file_count,
                    "indexed_count": 0,
                    "indexed_chunk_ids": set(),
                }
            col = client.get_collection(name=CHROMA_COLLECTION_NAME)
            raw = col.get(include=[])
            ids = {str(cid) for cid in (raw.get("ids") or [])}
            return {
                "persist_dir": str(persist_dir),
                "collection_name": CHROMA_COLLECTION_NAME,
                "file_count": file_count,
                "indexed_count": len(ids),
                "indexed_chunk_ids": ids,
            }
    except Exception as exc:
        return {
            "persist_dir": str(persist_dir),
            "collection_name": CHROMA_COLLECTION_NAME,
            "file_count": file_count,
            "indexed_count": 0,
            "indexed_chunk_ids": set(),
            "error": f"{type(exc).__name__}: {exc}",
        }


def prune_orphan_vectors(settings: Settings, valid_chunk_ids: set[str]) -> int:
    """Remove Chroma vector entries whose chunk_id is absent from SQLite."""
    try:
        with _CHROMA_LOCK:
            collection = _get_chroma_collection(settings)
            raw = collection.get(include=[])
            existing_ids = {str(cid) for cid in (raw.get("ids") or [])}
            stale_ids = sorted(existing_ids - valid_chunk_ids)
            if not stale_ids:
                return 0
            collection.delete(ids=stale_ids)
            return len(stale_ids)
    except Exception as exc:
        logger.warning("chroma_prune_orphans_failed", error=type(exc).__name__, detail=str(exc))
        return 0
