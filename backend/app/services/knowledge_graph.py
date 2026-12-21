"""Evidence-backed NetworkX knowledge graph constructed from relational SQLite records."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database.models import (
    AmendmentRecord,
    Document,
    DocumentChunk,
    DocumentRelationship,
    DocumentVersion,
    EvidenceRecord,
    ExtractedClaim,
    VerificationRecord,
)
from app.exceptions import NotFoundError
from app.repositories.amendments import list_all_amendments
from app.repositories.claims import count_claims, list_claims
from app.repositories.documents import (
    count_documents,
    get_document_by_id,
    get_document_chunks,
    list_documents,
)
from app.repositories.evidence import count_evidence, list_evidence
from app.repositories.relationships import list_all_relationships
from app.schemas.enums import (
    AmendmentFlag,
    AmendmentOperation,
    GraphEdgeType,
    GraphNodeType,
    RelationshipBasis,
    VerificationDecision,
)
from app.schemas.graph import GraphEdgeSchema, GraphNodeSchema, GraphResponseSchema


def doc_node_id(document_id: str) -> str:
    return f"doc:{document_id}"


def version_node_id(version_id: str) -> str:
    return f"ver:{version_id}"


def clause_node_id(document_id: str, clause_id: str) -> str:
    return f"clause:{document_id}:{clause_id}"


def evidence_node_id(evidence_id: str) -> str:
    return f"ev:{evidence_id}"


def claim_node_id(claim_id: str) -> str:
    return f"claim:{claim_id}"


def entity_node_id(entity_id: str) -> str:
    return f"ent:{entity_id}"


def amendment_node_id(amendment_id: str) -> str:
    return f"amend:{amendment_id}"


def _add_node(
    graph: nx.MultiDiGraph,
    node_id: str,
    node_type: GraphNodeType,
    label: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    graph.add_node(
        node_id,
        node_type=node_type.value,
        label=label,
        metadata=metadata or {},
    )


def _add_validated_edge(
    graph: nx.MultiDiGraph,
    source_id: str,
    target_id: str,
    *,
    relationship_type: GraphEdgeType,
    relationship_basis: RelationshipBasis,
    evidence_reference: str,
    timestamp: datetime,
    confidence: float | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    if not evidence_reference or not evidence_reference.strip():
        raise ValueError("Every graph edge requires a non-empty evidence_reference")
    if source_id not in graph or target_id not in graph:
        raise ValueError(
            f"Graph endpoints must exist before adding edge: {source_id} -> {target_id}"
        )
    if (
        relationship_type in {GraphEdgeType.AMENDS, GraphEdgeType.SUPERSEDES}
        and relationship_basis == RelationshipBasis.ENTITY_MATCH
    ):
        raise ValueError("AMENDS and SUPERSEDES edges cannot rely on entity_match basis alone")

    edge_key = f"{relationship_type.value}:{evidence_reference}"
    if graph.has_edge(source_id, target_id, key=edge_key):
        return
    graph.add_edge(
        source_id,
        target_id,
        key=edge_key,
        relationship_type=relationship_type.value,
        relationship_basis=relationship_basis.value,
        evidence_reference=evidence_reference,
        timestamp=timestamp.isoformat(),
        confidence=confidence,
        metadata=metadata or {},
    )


def _load_all_documents(db: Session):
    total = count_documents(db)
    docs = []
    offset = 0
    while offset < total:
        batch = list_documents(db, offset=offset, limit=100)
        if not batch:
            break
        docs.extend(batch)
        offset += len(batch)
    return docs


def _load_all_evidence(db: Session):
    total = count_evidence(db)
    rows = []
    offset = 0
    while offset < total:
        batch = list_evidence(db, offset=offset, limit=100)
        if not batch:
            break
        rows.extend(batch)
        offset += len(batch)
    return rows


def _load_all_claims(db: Session):
    total = count_claims(db)
    rows = []
    offset = 0
    while offset < total:
        batch = list_claims(db, offset=offset, limit=100)
        if not batch:
            break
        rows.extend(batch)
        offset += len(batch)
    return rows


def build_graph_from_db(db: Session) -> nx.MultiDiGraph:
    """Deterministically reconstruct the entire NetworkX knowledge graph from SQLite."""
    source_fingerprint = _compute_graph_source_fingerprint(db)
    graph = nx.MultiDiGraph(source_fingerprint=source_fingerprint)
    docs = _load_all_documents(db)
    evidence_rows = _load_all_evidence(db)
    claim_rows = _load_all_claims(db)
    relationships = list_all_relationships(db)
    amendments = list_all_amendments(db)

    chunk_clause_map: dict[str, tuple[str, str]] = {}

    for doc in docs:
        d_node = doc_node_id(doc.document_id)
        doc_meta = dict(doc.document_metadata or {})
        doc_valid_from = (
            doc.effective_date.isoformat()
            if doc.effective_date
            else doc_meta.get("extracted_effective_date")
        )
        _add_node(
            graph,
            d_node,
            GraphNodeType.DOCUMENT,
            doc.filename,
            {
                "document_id": doc.document_id,
                "document_type": doc.document_type,
                "authority_rank": doc.authority_rank,
                "status": doc.status,
                "effective_date": doc.effective_date.isoformat() if doc.effective_date else None,
                "valid_from": doc_valid_from,
                "valid_to": doc_meta.get("expiry_date"),
                "transaction_from": doc.created_at.isoformat(),
                "document_ref": doc_meta.get("document_ref"),
            },
        )
        for ver in doc.versions:
            v_node = version_node_id(ver.version_id)
            _add_node(
                graph,
                v_node,
                GraphNodeType.VERSION,
                f"{doc.filename} ({ver.version_label})",
                {
                    "version_id": ver.version_id,
                    "document_id": doc.document_id,
                    "version_label": ver.version_label,
                    "effective_date": ver.effective_date.isoformat()
                    if ver.effective_date
                    else None,
                    "valid_from": ver.effective_date.isoformat() if ver.effective_date else None,
                    "transaction_from": ver.created_at.isoformat(),
                },
            )
            _add_validated_edge(
                graph,
                d_node,
                v_node,
                relationship_type=GraphEdgeType.CONTAINS,
                relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE,
                evidence_reference=f"document_version:{ver.version_id}",
                timestamp=ver.created_at,
            )

        for chunk in get_document_chunks(db, doc.document_id):
            if chunk.clause_id:
                chunk_clause_map[chunk.chunk_id] = (doc.document_id, chunk.clause_id)
                c_node = clause_node_id(doc.document_id, chunk.clause_id)
                if c_node not in graph:
                    _add_node(
                        graph,
                        c_node,
                        GraphNodeType.CLAUSE,
                        f"{doc.filename} Clause {chunk.clause_id}",
                        {
                            "document_id": doc.document_id,
                            "clause_id": chunk.clause_id,
                            "page_number": chunk.page_number,
                            "transaction_from": doc.created_at.isoformat(),
                        },
                    )
                    _add_validated_edge(
                        graph,
                        d_node,
                        c_node,
                        relationship_type=GraphEdgeType.CONTAINS,
                        relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE,
                        evidence_reference=f"chunk:{chunk.chunk_id}:p{chunk.page_number}",
                        timestamp=doc.created_at,
                    )

    # Version supersession edges where explicitly recorded in relational DB
    for doc in docs:
        for ver in doc.versions:
            if ver.supersedes_version_id:
                src_v = version_node_id(ver.version_id)
                tgt_v = version_node_id(ver.supersedes_version_id)
                if src_v in graph and tgt_v in graph:
                    _add_validated_edge(
                        graph,
                        src_v,
                        tgt_v,
                        relationship_type=GraphEdgeType.SUPERSEDES,
                        relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE,
                        evidence_reference=f"version_supersession:{ver.version_id}",
                        timestamp=ver.created_at,
                    )

    for ev in evidence_rows:
        e_node = evidence_node_id(ev.evidence_id)
        snippet = ev.evidence_text[:80] + ("..." if len(ev.evidence_text) > 80 else "")
        _add_node(
            graph,
            e_node,
            GraphNodeType.EVIDENCE,
            snippet,
            {
                "evidence_id": ev.evidence_id,
                "document_id": ev.document_id,
                "version_id": ev.version_id,
                "chunk_id": ev.chunk_id,
                "category": ev.evidence_category,
                "page_number": ev.page_number,
                "transaction_from": ev.created_at.isoformat(),
            },
        )
        target_parent = doc_node_id(ev.document_id)
        if ev.chunk_id in chunk_clause_map:
            doc_id_for_clause, clause_id = chunk_clause_map[ev.chunk_id]
            target_parent = clause_node_id(doc_id_for_clause, clause_id)
        if target_parent in graph:
            _add_validated_edge(
                graph,
                e_node,
                target_parent,
                relationship_type=GraphEdgeType.DERIVED_FROM,
                relationship_basis=RelationshipBasis.VALIDATED_EVIDENCE,
                evidence_reference=f"evidence:{ev.evidence_id}",
                timestamp=ev.created_at,
                confidence=ev.confidence_score,
            )

    entity_claims_map: dict[str, list[tuple[str, datetime]]] = {}

    for claim in claim_rows:
        cl_node = claim_node_id(claim.claim_id)
        c_meta = dict(claim.claim_metadata or {})
        _add_node(
            graph,
            cl_node,
            GraphNodeType.CLAIM,
            f"{claim.subject} {claim.predicate} {claim.object_value}"[:120],
            {
                "claim_id": claim.claim_id,
                "document_id": claim.document_id,
                "document_version_id": claim.document_version_id,
                "evidence_id": claim.evidence_id,
                "claim_type": claim.claim_type,
                "normalized_value": claim.normalized_value,
                "normalized_unit": claim.normalized_unit,
                "normalized_date": (
                    claim.normalized_date.isoformat() if claim.normalized_date else None
                ),
                "valid_from": c_meta.get("valid_from") or c_meta.get("effective_from"),
                "valid_to": c_meta.get("valid_to") or c_meta.get("effective_to"),
                "transaction_from": claim.created_at.isoformat(),
                "clause_id": c_meta.get("clause_id"),
            },
        )
        ev_node = evidence_node_id(claim.evidence_id)
        if ev_node in graph:
            _add_validated_edge(
                graph,
                cl_node,
                ev_node,
                relationship_type=GraphEdgeType.DERIVED_FROM,
                relationship_basis=RelationshipBasis.VALIDATED_EVIDENCE,
                evidence_reference=f"evidence:{claim.evidence_id}",
                timestamp=claim.created_at,
                confidence=claim.confidence,
            )
            _add_validated_edge(
                graph,
                ev_node,
                cl_node,
                relationship_type=GraphEdgeType.SUPPORTS,
                relationship_basis=RelationshipBasis.VALIDATED_EVIDENCE,
                evidence_reference=f"evidence:{claim.evidence_id}",
                timestamp=claim.created_at,
                confidence=claim.confidence,
            )

        for ent in claim.entities or []:
            ent_node = entity_node_id(ent.entity_id)
            if ent_node not in graph:
                _add_node(
                    graph,
                    ent_node,
                    GraphNodeType.ENTITY,
                    ent.original_name,
                    {
                        "entity_id": ent.entity_id,
                        "entity_type": ent.entity_type,
                        "normalized_name": ent.normalized_name,
                        "transaction_from": claim.created_at.isoformat(),
                    },
                )
            _add_validated_edge(
                graph,
                cl_node,
                ent_node,
                relationship_type=GraphEdgeType.APPLIES_TO,
                relationship_basis=RelationshipBasis.ENTITY_MATCH,
                evidence_reference=f"claim_entity:{claim.claim_id}:{ent.entity_id}",
                timestamp=claim.created_at,
            )
            entity_claims_map.setdefault(ent.entity_id, []).append((cl_node, claim.created_at))

    # Connect claims sharing canonical entities (deterministic sorted order)
    for ent_id, linked in entity_claims_map.items():
        if len(linked) < 2:
            continue
        sorted_claims = sorted(linked, key=lambda item: item[0])
        for idx in range(len(sorted_claims)):
            for jdx in range(idx + 1, len(sorted_claims)):
                c_a, ts_a = sorted_claims[idx]
                c_b, _ = sorted_claims[jdx]
                if c_a != c_b:
                    _add_validated_edge(
                        graph,
                        c_a,
                        c_b,
                        relationship_type=GraphEdgeType.SAME_ENTITY_AS,
                        relationship_basis=RelationshipBasis.ENTITY_MATCH,
                        evidence_reference=f"shared_entity:{ent_id}",
                        timestamp=ts_a,
                    )

    # Project validated semantic/legal relationships from document_relationships table
    for rel in relationships:
        src_node = _resolve_relationship_endpoint(
            graph,
            document_id=rel.source_document_id,
            version_id=rel.source_version_id,
            claim_id=rel.source_claim_id,
            clause_id=rel.source_clause_id,
            timestamp=rel.created_at,
        )
        tgt_node = _resolve_relationship_endpoint(
            graph,
            document_id=rel.target_document_id,
            version_id=rel.target_version_id,
            claim_id=rel.target_claim_id,
            clause_id=rel.target_clause_id,
            timestamp=rel.created_at,
        )
        if src_node in graph and tgt_node in graph:
            _add_validated_edge(
                graph,
                src_node,
                tgt_node,
                relationship_type=GraphEdgeType(rel.relationship_type),
                relationship_basis=RelationshipBasis(rel.relationship_basis),
                evidence_reference=rel.evidence_reference,
                timestamp=rel.created_at,
                confidence=rel.confidence,
                metadata={
                    "relationship_id": rel.relationship_id,
                    "evidence_id": rel.evidence_id,
                    **dict(rel.relationship_metadata or {}),
                },
            )

    # Project persisted AmendmentRecord nodes and validated AMENDS/SUPERSEDES edges.
    blocking_flags = {flag.value for flag in AmendmentFlag}
    for am in amendments:
        am_node = amendment_node_id(am.amendment_id)
        _add_node(
            graph,
            am_node,
            GraphNodeType.AMENDMENT,
            f"Amendment ({am.operation}) {am.target_clause or am.target_document_ref}".strip(),
            {
                "amendment_id": am.amendment_id,
                "amendment_document_id": am.amendment_document_id,
                "target_document_id": am.target_document_id,
                "target_clause": am.target_clause,
                "operation": am.operation,
                "effective_date": am.effective_date.isoformat() if am.effective_date else None,
                "valid_from": am.effective_date.isoformat() if am.effective_date else None,
                "valid_to": am.expiry_date.isoformat() if am.expiry_date else None,
                "transaction_from": am.created_at.isoformat(),
                "flags": list(am.flags or []),
            },
        )
        am_doc_node = doc_node_id(am.amendment_document_id)
        if am_doc_node in graph:
            _add_validated_edge(
                graph,
                am_doc_node,
                am_node,
                relationship_type=GraphEdgeType.CONTAINS,
                relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE,
                evidence_reference=f"evidence:{am.evidence_id}",
                timestamp=am.created_at,
                confidence=am.confidence,
            )
        flags_set = set(am.flags or [])
        if (
            am.target_document_id
            and am.effective_date is not None
            and not (flags_set & blocking_flags)
        ):
            if am.target_clause:
                tgt_node = clause_node_id(am.target_document_id, am.target_clause)
                if tgt_node not in graph and doc_node_id(am.target_document_id) in graph:
                    _add_node(
                        graph,
                        tgt_node,
                        GraphNodeType.CLAUSE,
                        f"Clause {am.target_clause}",
                        {
                            "document_id": am.target_document_id,
                            "clause_id": am.target_clause,
                        },
                    )
                    _add_validated_edge(
                        graph,
                        doc_node_id(am.target_document_id),
                        tgt_node,
                        relationship_type=GraphEdgeType.CONTAINS,
                        relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE,
                        evidence_reference=f"amendment_target:{am.amendment_id}",
                        timestamp=am.created_at,
                    )
            else:
                tgt_node = doc_node_id(am.target_document_id)

            if tgt_node in graph:
                edge_type = (
                    GraphEdgeType.SUPERSEDES
                    if am.operation == AmendmentOperation.SUPERSEDE.value
                    and am.scope in {"full_document", "clause"}
                    else GraphEdgeType.AMENDS
                )
                _add_validated_edge(
                    graph,
                    am_node,
                    tgt_node,
                    relationship_type=edge_type,
                    relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE,
                    evidence_reference=f"evidence:{am.evidence_id}",
                    timestamp=am.created_at,
                    confidence=am.confidence,
                    metadata={
                        "valid_from": am.effective_date.isoformat(),
                        "valid_to": am.expiry_date.isoformat() if am.expiry_date else None,
                        "transaction_from": am.created_at.isoformat(),
                        "partial_supersession": am.scope == "clause",
                    },
                )

    # Project confirmed verification resolution states & verified CONTRADICTS edges cleanly
    ver_rows = list(
        db.scalars(
            select(VerificationRecord)
            .options(
                selectinload(VerificationRecord.document_links),
                selectinload(VerificationRecord.claim_links),
            )
            .order_by(VerificationRecord.created_at.asc(), VerificationRecord.verification_id.asc())
        ).all()
    )
    claim_doc_map = {c.claim_id: c.document_id for c in claim_rows}
    for ver in ver_rows:
        for dlink in ver.document_links:
            dn = doc_node_id(dlink.document_id)
            if dn in graph:
                graph.nodes[dn]["metadata"]["resolution_state"] = ver.decision
                graph.nodes[dn]["metadata"]["latest_verification_id"] = ver.verification_id
        for clink in ver.claim_links:
            cn = claim_node_id(clink.claim_id)
            if cn in graph:
                graph.nodes[cn]["metadata"]["resolution_state"] = ver.decision
        if ver.decision == VerificationDecision.CONTRADICTED.value and not ver.injection_flagged:
            clean_cids = sorted(
                {
                    clink.claim_id
                    for clink in ver.claim_links
                    if claim_node_id(clink.claim_id) in graph
                }
            )
            for idx in range(len(clean_cids)):
                for jdx in range(idx + 1, len(clean_cids)):
                    ca, cb = clean_cids[idx], clean_cids[jdx]
                    if claim_doc_map.get(ca) != claim_doc_map.get(cb):
                        _add_validated_edge(
                            graph,
                            claim_node_id(ca),
                            claim_node_id(cb),
                            relationship_type=GraphEdgeType.CONTRADICTS,
                            relationship_basis=RelationshipBasis.VALIDATED_EVIDENCE,
                            evidence_reference=f"verification:{ver.verification_id}",
                            timestamp=ver.created_at,
                            metadata={"transaction_from": ver.created_at.isoformat()},
                        )

    return graph


def _resolve_relationship_endpoint(
    graph: nx.MultiDiGraph,
    *,
    document_id: str | None,
    version_id: str | None,
    claim_id: str | None,
    clause_id: str | None,
    timestamp: datetime,
) -> str:
    if document_id is not None:
        if clause_id:
            c_node = clause_node_id(document_id, clause_id)
            d_node = doc_node_id(document_id)
            if c_node not in graph and d_node in graph:
                _add_node(
                    graph,
                    c_node,
                    GraphNodeType.CLAUSE,
                    f"Clause {clause_id}",
                    {
                        "document_id": document_id,
                        "clause_id": clause_id,
                        "transaction_from": timestamp.isoformat(),
                    },
                )
                _add_validated_edge(
                    graph,
                    d_node,
                    c_node,
                    relationship_type=GraphEdgeType.CONTAINS,
                    relationship_basis=RelationshipBasis.EXPLICIT_REFERENCE,
                    evidence_reference=f"clause_ref:{document_id}:{clause_id}",
                    timestamp=timestamp,
                )
            return c_node
        return doc_node_id(document_id)
    if version_id is not None:
        return version_node_id(version_id)
    if claim_id is not None:
        return claim_node_id(claim_id)
    raise ValueError("Relationship endpoint cannot be resolved")


_GRAPH_LOCKS_GUARD = threading.Lock()
_GRAPH_LOCKS: dict[Path, threading.Lock] = {}


def _get_graph_lock(path: Path) -> threading.Lock:
    resolved = path.resolve()
    with _GRAPH_LOCKS_GUARD:
        lock = _GRAPH_LOCKS.get(resolved)
        if lock is None:
            lock = threading.Lock()
            _GRAPH_LOCKS[resolved] = lock
        return lock


def _compute_graph_source_fingerprint(db: Session) -> str:
    """Compute a deterministic SHA-256 fingerprint of all SQLite tables backing the graph."""
    hasher = hashlib.sha256()

    def _feed_rows(label: str, rows: list[tuple[Any, ...]]) -> None:
        hasher.update(label.encode("utf-8"))
        for row in rows:
            serialized = "|".join(
                v.isoformat()
                if hasattr(v, "isoformat")
                else json.dumps(v, sort_keys=True)
                if isinstance(v, (list, dict))
                else str(v if v is not None else "")
                for v in row
            )
            hasher.update(serialized.encode("utf-8"))
            hasher.update(b"\n")

    _feed_rows(
        "documents",
        list(
            db.execute(
                select(
                    Document.document_id,
                    Document.document_type,
                    Document.authority_rank,
                    Document.status,
                    Document.effective_date,
                    Document.injection_flagged,
                    Document.created_at,
                ).order_by(Document.document_id.asc())
            ).all()
        ),
    )
    _feed_rows(
        "versions",
        list(
            db.execute(
                select(
                    DocumentVersion.version_id,
                    DocumentVersion.supersedes_version_id,
                    DocumentVersion.effective_date,
                ).order_by(DocumentVersion.version_id.asc())
            ).all()
        ),
    )
    _feed_rows(
        "chunks",
        list(
            db.execute(
                select(
                    DocumentChunk.chunk_id,
                    DocumentChunk.clause_id,
                    DocumentChunk.injection_flagged,
                ).order_by(DocumentChunk.chunk_id.asc())
            ).all()
        ),
    )
    _feed_rows(
        "evidence",
        list(
            db.execute(
                select(
                    EvidenceRecord.evidence_id,
                    EvidenceRecord.evidence_sha256,
                ).order_by(EvidenceRecord.evidence_id.asc())
            ).all()
        ),
    )
    _feed_rows(
        "claims",
        list(
            db.execute(
                select(
                    ExtractedClaim.claim_id,
                    ExtractedClaim.claim_sha256,
                    ExtractedClaim.normalized_value,
                ).order_by(ExtractedClaim.claim_id.asc())
            ).all()
        ),
    )
    _feed_rows(
        "relationships",
        list(
            db.execute(
                select(
                    DocumentRelationship.relationship_id,
                    DocumentRelationship.relationship_sha256,
                    DocumentRelationship.relationship_type,
                    DocumentRelationship.target_clause_id,
                ).order_by(DocumentRelationship.relationship_id.asc())
            ).all()
        ),
    )
    _feed_rows(
        "amendments",
        list(
            db.execute(
                select(
                    AmendmentRecord.amendment_id,
                    AmendmentRecord.amendment_sha256,
                    AmendmentRecord.target_document_id,
                    AmendmentRecord.target_clause,
                    AmendmentRecord.effective_date,
                    AmendmentRecord.flags,
                    AmendmentRecord.updated_at,
                ).order_by(AmendmentRecord.amendment_id.asc())
            ).all()
        ),
    )
    _feed_rows(
        "verifications",
        list(
            db.execute(
                select(
                    VerificationRecord.verification_id,
                    VerificationRecord.decision,
                    VerificationRecord.injection_flagged,
                    VerificationRecord.created_at,
                ).order_by(VerificationRecord.verification_id.asc())
            ).all()
        ),
    )
    return hasher.hexdigest()


def _validate_loaded_graph(graph: nx.MultiDiGraph) -> None:
    """Verify node and edge attributes conform to GraphResponseSchema expectations."""
    for _node_id, attrs in graph.nodes(data=True):
        GraphNodeType(attrs["node_type"])
        label = attrs["label"]
        if not isinstance(label, str) or not label:
            raise ValueError("Invalid node label in cached graph")
    for _src, _tgt, _key, attrs in graph.edges(keys=True, data=True):
        GraphEdgeType(attrs["relationship_type"])
        RelationshipBasis(attrs["relationship_basis"])
        ev_ref = attrs["evidence_reference"]
        if not isinstance(ev_ref, str) or not ev_ref.strip():
            raise ValueError("Invalid edge evidence_reference in cached graph")


def persist_graph_json(graph: nx.MultiDiGraph, path: Path) -> Path:
    """Serialize the NetworkX graph to deterministic node-link JSON on disk atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = nx.node_link_data(graph, edges="edges")
    serialized = json.dumps(payload, indent=2, sort_keys=True)
    tmp_path = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        tmp_path.write_text(serialized, encoding="utf-8")
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return path


def load_graph_json(path: Path) -> nx.MultiDiGraph:
    """Load a persisted node-link JSON graph into NetworkX."""
    if not path.exists():
        raise NotFoundError(
            "Persisted knowledge graph file not found.", details={"path": str(path)}
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Cached graph JSON payload must be an object.")
    return nx.node_link_graph(data, directed=True, multigraph=True, edges="edges")


def load_or_build_graph(
    db: Session,
    persist_path: Path,
    *,
    refresh: bool = False,
) -> nx.MultiDiGraph:
    """Return an up-to-date NetworkX graph, rebuilding from SQLite when stale or invalid."""
    lock = _get_graph_lock(persist_path)
    with lock:
        current_fp = _compute_graph_source_fingerprint(db)
        if not refresh and persist_path.exists():
            try:
                cached = load_graph_json(persist_path)
                _validate_loaded_graph(cached)
                if cached.graph.get("source_fingerprint") == current_fp:
                    return cached
            except (OSError, ValueError, KeyError, TypeError, nx.NetworkXError):
                pass

        graph = build_graph_from_db(db)
        persist_graph_json(graph, persist_path)
        return graph


def _parse_iso_dt_utc_naive(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip())
    except ValueError:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def _parse_iso_date(raw: Any) -> date | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError:
        return None


def _is_valid_at(meta: dict[str, Any], valid_at: date) -> bool:
    v_from = _parse_iso_date(meta.get("valid_from") or meta.get("effective_date"))
    v_to = _parse_iso_date(meta.get("valid_to") or meta.get("expiry_date"))
    if v_from is not None and valid_at < v_from:
        return False
    if v_to is not None and valid_at > v_to:
        return False
    return True


def to_graph_response(
    graph: nx.MultiDiGraph,
    *,
    node_type: GraphNodeType | None = None,
    relationship_type: GraphEdgeType | None = None,
    valid_at: date | None = None,
    transaction_at: datetime | None = None,
) -> GraphResponseSchema:
    """Convert NetworkX MultiDiGraph to canonical GraphResponseSchema with bitemporal filters."""
    txn_cutoff = (
        transaction_at.astimezone(UTC).replace(tzinfo=None)
        if transaction_at is not None and transaction_at.tzinfo is not None
        else transaction_at
    )
    nodes: list[GraphNodeSchema] = []
    allowed_node_ids: set[str] = set()

    for node_id, attrs in sorted(graph.nodes(data=True), key=lambda item: item[0]):
        n_type = GraphNodeType(attrs["node_type"])
        if node_type is not None and n_type != node_type:
            continue
        meta = dict(attrs.get("metadata") or {})
        if txn_cutoff is not None:
            t_from = _parse_iso_dt_utc_naive(meta.get("transaction_from"))
            if t_from is not None and t_from > txn_cutoff:
                continue
        if valid_at is not None and n_type in {
            GraphNodeType.DOCUMENT,
            GraphNodeType.VERSION,
            GraphNodeType.CLAIM,
            GraphNodeType.AMENDMENT,
        }:
            if not _is_valid_at(meta, valid_at):
                continue
        allowed_node_ids.add(node_id)
        nodes.append(
            GraphNodeSchema(
                node_id=node_id,
                node_type=n_type,
                label=attrs["label"],
                metadata=meta,
            )
        )

    edges: list[GraphEdgeSchema] = []
    for src, tgt, _key, attrs in sorted(
        graph.edges(keys=True, data=True), key=lambda item: (item[0], item[1], item[2])
    ):
        if src not in allowed_node_ids or tgt not in allowed_node_ids:
            continue
        r_type = GraphEdgeType(attrs["relationship_type"])
        if relationship_type is not None and r_type != relationship_type:
            continue
        ts_raw = attrs.get("timestamp")
        ts = datetime.fromisoformat(ts_raw) if isinstance(ts_raw, str) else datetime.now(UTC)
        if txn_cutoff is not None:
            ts_naive = ts.astimezone(UTC).replace(tzinfo=None) if ts.tzinfo else ts
            if ts_naive > txn_cutoff:
                continue
        e_meta = dict(attrs.get("metadata") or {})
        if valid_at is not None and not _is_valid_at(e_meta, valid_at):
            continue
        edges.append(
            GraphEdgeSchema(
                source_id=src,
                target_id=tgt,
                relationship_type=r_type,
                relationship_basis=RelationshipBasis(attrs["relationship_basis"]),
                evidence_reference=attrs["evidence_reference"],
                timestamp=ts,
                confidence=attrs.get("confidence"),
            )
        )

    return GraphResponseSchema(
        node_count=len(nodes),
        edge_count=len(edges),
        nodes=nodes,
        edges=edges,
    )


def rebuild_and_persist_graph(db: Session, persist_path: Path) -> GraphResponseSchema:
    """Rebuild the full graph from SQLite and persist node-link JSON atomically."""
    lock = _get_graph_lock(persist_path)
    with lock:
        graph = build_graph_from_db(db)
        persist_graph_json(graph, persist_path)
    return to_graph_response(graph)


def get_document_subgraph(
    db: Session,
    graph: nx.MultiDiGraph,
    document_id: str,
) -> GraphResponseSchema:
    """Return the document-centered subgraph including versions, clauses, claims, and neighbors."""
    if get_document_by_id(db, document_id) is None:
        raise NotFoundError("Document not found.", details={"document_id": document_id})

    root = doc_node_id(document_id)
    if root not in graph:
        return GraphResponseSchema(node_count=0, edge_count=0, nodes=[], edges=[])

    selected: set[str] = {root}
    # Expand 2 hops outward/inward from the document node to capture clauses, claims, entities,
    # evidence, and direct cross-document amendments/contradictions.
    frontier: set[str] = {root}
    for _ in range(3):
        next_frontier: set[str] = set()
        for node in frontier:
            for neighbor in graph.successors(node):
                if neighbor not in selected:
                    selected.add(neighbor)
                    next_frontier.add(neighbor)
            for neighbor in graph.predecessors(node):
                if neighbor not in selected:
                    selected.add(neighbor)
                    next_frontier.add(neighbor)
        frontier = next_frontier

    subgraph = graph.subgraph(selected).copy()
    return to_graph_response(subgraph)


def trace_amendment_lineage(
    graph: nx.MultiDiGraph,
    target_document_id: str,
    target_clause: str | None = None,
) -> list[dict[str, Any]]:
    """Trace validated AMENDS and SUPERSEDES edges for a document or clause without duplicates."""
    targets: list[tuple[str, set[str], bool]] = []
    if target_clause:
        targets.append(
            (
                clause_node_id(target_document_id, target_clause),
                {
                    GraphEdgeType.AMENDS.value,
                    GraphEdgeType.SUPERSEDES.value,
                    GraphEdgeType.PARTIALLY_SUPERSEDES.value,
                },
                False,
            )
        )
        # Include document-level SUPERSEDES edges when filtering by clause.
        targets.append(
            (
                doc_node_id(target_document_id),
                {GraphEdgeType.SUPERSEDES.value, GraphEdgeType.PARTIALLY_SUPERSEDES.value},
                True,
            )
        )
    else:
        targets.append(
            (
                doc_node_id(target_document_id),
                {
                    GraphEdgeType.AMENDS.value,
                    GraphEdgeType.SUPERSEDES.value,
                    GraphEdgeType.PARTIALLY_SUPERSEDES.value,
                },
                False,
            )
        )

    raw_entries: list[dict[str, Any]] = []
    for target_id, allowed_types, is_doc_supersedes_fallback in targets:
        if target_id not in graph:
            continue
        for src, _tgt, _key, attrs in sorted(
            graph.in_edges(target_id, keys=True, data=True),
            key=lambda item: (item[0], item[2]),
        ):
            rel_type = attrs["relationship_type"]
            if rel_type not in allowed_types:
                continue
            src_attrs = graph.nodes[src]
            node_meta = dict(src_attrs.get("metadata") or {})
            edge_meta = dict(attrs.get("metadata") or {})
            is_amendment_node = src_attrs.get("node_type") == GraphNodeType.AMENDMENT.value
            entry_kind = "amendment_record" if is_amendment_node else "document_relationship"
            merged_meta = {
                **node_meta,
                **edge_meta,
                "entry_kind": entry_kind,
                "target_node_id": target_id,
            }
            if is_doc_supersedes_fallback:
                merged_meta["applies_via_document_supersession"] = True
            raw_entries.append(
                {
                    "source_node_id": src,
                    "source_type": src_attrs.get("node_type"),
                    "source_label": src_attrs.get("label"),
                    "relationship_type": rel_type,
                    "relationship_basis": attrs["relationship_basis"],
                    "evidence_reference": attrs["evidence_reference"],
                    "metadata": merged_meta,
                }
            )

    # Deduplicate DocumentRelationship projections linked to an already-present AmendmentRecord,
    # while keeping standalone DocumentRelationship entries and preserving entry_kind distinction.
    amendment_entries_by_id: dict[str, dict[str, Any]] = {}
    amendment_ev_keys: set[tuple[str, str, str]] = set()
    for entry in raw_entries:
        meta = entry["metadata"]
        if meta.get("entry_kind") == "amendment_record":
            am_id = meta.get("amendment_id")
            if isinstance(am_id, str) and am_id:
                amendment_entries_by_id[am_id] = entry
            ev_ref = entry["evidence_reference"]
            if ev_ref.startswith("evidence:"):
                ev_id = ev_ref.split(":", 1)[1]
                amendment_ev_keys.add((ev_id, entry["relationship_type"], meta["target_node_id"]))

    deduped: list[dict[str, Any]] = []
    seen_entry_keys: set[tuple[str, str, str, str]] = set()
    for entry in raw_entries:
        meta = entry["metadata"]
        if meta.get("entry_kind") == "document_relationship":
            linked_am_id = meta.get("amendment_id")
            linked_ev_id = meta.get("evidence_id")
            if isinstance(linked_am_id, str) and linked_am_id in amendment_entries_by_id:
                rel_id = meta.get("relationship_id")
                if rel_id:
                    amendment_entries_by_id[linked_am_id]["metadata"]["linked_relationship_id"] = (
                        rel_id
                    )
                continue
            if (
                isinstance(linked_ev_id, str)
                and (linked_ev_id, entry["relationship_type"], meta["target_node_id"])
                in amendment_ev_keys
            ):
                continue

        dedup_key = (
            entry["source_node_id"],
            meta["target_node_id"],
            entry["relationship_type"],
            entry["evidence_reference"],
        )
        if dedup_key in seen_entry_keys:
            continue
        seen_entry_keys.add(dedup_key)
        deduped.append(entry)
    return deduped


def find_contradiction_edges(graph: nx.MultiDiGraph) -> list[GraphEdgeSchema]:
    """Return all validated CONTRADICTS edges present in the graph."""
    return to_graph_response(graph, relationship_type=GraphEdgeType.CONTRADICTS).edges
