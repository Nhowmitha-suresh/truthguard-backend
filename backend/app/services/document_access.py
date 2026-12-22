"""Server-side document-level IAM access enforcement and policy management."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import inspect, or_, select
from sqlalchemy.orm import Session

from app.database.models.access import DocumentAccessPolicy
from app.database.models.document import Document, utc_now
from app.database.models.user import User
from app.exceptions import AuthorizationError, NotFoundError
from app.repositories.audit import record_audit_event
from app.schemas.access import (
    DocumentAccessGrantRequest,
    DocumentAccessListResponse,
    DocumentAccessPolicyResponse,
)
from app.schemas.enums import UserRole
from app.schemas.graph import GraphResponseSchema
from app.security.auth import AuthenticatedUser


def ensure_access_table(db: Session) -> None:
    """Create document_access_policies table if running against an un-migrated SQLite file."""
    bind = db.get_bind()
    DocumentAccessPolicy.__table__.create(bind=bind, checkfirst=True)


def get_accessible_document_ids(
    db: Session,
    user: AuthenticatedUser,
) -> set[str] | None:
    """Return allowed permanent document IDs for user, or None when unrestricted (ADMIN)."""
    if user.role == UserRole.ADMIN:
        return None
    ensure_access_table(db)
    stmt = select(DocumentAccessPolicy.document_id).where(
        DocumentAccessPolicy.revoked_at.is_(None),
        or_(
            DocumentAccessPolicy.user_id == user.user_id,
            DocumentAccessPolicy.role == user.role.value,
        ),
    )
    return {str(doc_id) for doc_id in db.scalars(stmt).all()}


def assert_document_access(
    db: Session,
    user: AuthenticatedUser,
    document_id: str,
) -> None:
    """Raise AuthorizationError (403) if user is not permitted to access document_id."""
    allowed = get_accessible_document_ids(db, user)
    if allowed is None:
        return
    if document_id not in allowed:
        record_audit_event(
            db,
            entity_type="document",
            entity_id=document_id,
            action="DOCUMENT_ACCESS_DENIED",
            actor=user.username,
            actor_role=user.role.value,
            payload={
                "result": "DENIED",
                "document_id": document_id,
                "user_id": user.user_id,
            },
            commit=True,
        )
        raise AuthorizationError(
            "You do not have permission to access this document.",
            details={"document_id": document_id, "role": user.role.value},
        )


def _to_policy_response(
    db: Session,
    policy: DocumentAccessPolicy,
) -> DocumentAccessPolicyResponse:
    doc = db.get(Document, policy.document_id)
    usr = db.get(User, policy.user_id) if policy.user_id else None
    return DocumentAccessPolicyResponse(
        policy_id=policy.policy_id,
        document_id=policy.document_id,
        filename=doc.filename if doc else None,
        user_id=policy.user_id,
        username=usr.username if usr else None,
        user_email=usr.email if usr else None,
        role=policy.role,
        access_level=policy.access_level,
        granted_by=policy.granted_by,
        created_at=policy.created_at,
        revoked_at=policy.revoked_at,
    )


def grant_document_access(
    db: Session,
    *,
    document_id: str,
    payload: DocumentAccessGrantRequest,
    actor: AuthenticatedUser,
    request_id: str | None = None,
    ip_address: str | None = None,
) -> DocumentAccessPolicyResponse:
    """Grant explicit user- or role-level access to a permanent document."""
    ensure_access_table(db)
    doc = db.get(Document, document_id)
    if doc is None or doc.temporary_session_id is not None:
        raise NotFoundError("Document not found.", details={"document_id": document_id})

    uid_str = str(payload.user_id) if payload.user_id is not None else None
    role_str = payload.role.value if payload.role is not None else None

    if uid_str is not None and db.get(User, uid_str) is None:
        raise NotFoundError("Target user not found.", details={"user_id": uid_str})

    existing = db.scalar(
        select(DocumentAccessPolicy).where(
            DocumentAccessPolicy.document_id == document_id,
            DocumentAccessPolicy.revoked_at.is_(None),
            DocumentAccessPolicy.user_id == uid_str
            if uid_str is not None
            else DocumentAccessPolicy.role == role_str,
        )
    )
    if existing is not None:
        existing.access_level = payload.access_level
        existing.granted_by = actor.username
        db.commit()
        db.refresh(existing)
        row = existing
    else:
        row = DocumentAccessPolicy(
            policy_id=str(uuid4()),
            document_id=document_id,
            user_id=uid_str,
            role=role_str,
            access_level=payload.access_level,
            granted_by=actor.username,
        )
        db.add(row)
        db.commit()
        db.refresh(row)

    if inspect(db.connection()).has_table("audit_events"):
        record_audit_event(
            db,
            entity_type="document_access_policy",
            entity_id=row.policy_id,
            action="DOCUMENT_ACCESS_GRANTED",
            actor=actor.username,
            actor_role=actor.role.value,
            request_id=request_id,
            ip_address=ip_address,
            payload={
                "document_id": document_id,
                "user_id": uid_str,
                "role": role_str,
                "access_level": payload.access_level,
            },
        )
    return _to_policy_response(db, row)


def revoke_document_access(
    db: Session,
    *,
    document_id: str,
    policy_id: str,
    actor: AuthenticatedUser,
    request_id: str | None = None,
    ip_address: str | None = None,
) -> DocumentAccessPolicyResponse:
    """Revoke an existing document access policy while preserving audit history."""
    ensure_access_table(db)
    row = db.get(DocumentAccessPolicy, policy_id)
    if row is None or row.document_id != document_id:
        raise NotFoundError("Access policy not found.", details={"policy_id": policy_id})

    if row.revoked_at is None:
        row.revoked_at = utc_now()
        db.commit()
        db.refresh(row)

    if inspect(db.connection()).has_table("audit_events"):
        record_audit_event(
            db,
            entity_type="document_access_policy",
            entity_id=row.policy_id,
            action="DOCUMENT_ACCESS_REVOKED",
            actor=actor.username,
            actor_role=actor.role.value,
            request_id=request_id,
            ip_address=ip_address,
            payload={
                "document_id": document_id,
                "user_id": row.user_id,
                "role": row.role,
            },
        )
    return _to_policy_response(db, row)


def list_document_access_policies(
    db: Session,
    *,
    document_id: str | None = None,
    include_revoked: bool = False,
) -> DocumentAccessListResponse:
    """List access policies globally or for a single document."""
    ensure_access_table(db)
    stmt = select(DocumentAccessPolicy)
    if document_id is not None:
        stmt = stmt.where(DocumentAccessPolicy.document_id == document_id)
    if not include_revoked:
        stmt = stmt.where(DocumentAccessPolicy.revoked_at.is_(None))
    rows = list(db.scalars(stmt.order_by(DocumentAccessPolicy.created_at.desc())).all())
    items = [_to_policy_response(db, r) for r in rows]
    return DocumentAccessListResponse(items=items, total=len(items))


def filter_graph_for_allowed_documents(
    graph_resp: GraphResponseSchema,
    allowed_doc_ids: set[str] | None,
) -> GraphResponseSchema:
    """Filter graph nodes and edges strictly to authorized document IDs."""
    if allowed_doc_ids is None:
        return graph_resp

    allowed_node_ids: set[str] = set()
    filtered_nodes = []
    for node in graph_resp.nodes:
        meta = node.metadata if isinstance(node.metadata, dict) else {}
        doc_id = meta.get("document_id") or (
            node.node_id if str(node.node_type) in {"DOCUMENT", "GraphNodeType.DOCUMENT"} else None
        )
        if doc_id is not None and str(doc_id) in allowed_doc_ids:
            filtered_nodes.append(node)
            allowed_node_ids.add(node.node_id)

    filtered_edges = [
        edge
        for edge in graph_resp.edges
        if edge.source_id in allowed_node_ids and edge.target_id in allowed_node_ids
    ]
    return graph_resp.model_copy(
        update={
            "nodes": filtered_nodes,
            "edges": filtered_edges,
            "node_count": len(filtered_nodes),
            "edge_count": len(filtered_edges),
        }
    )
