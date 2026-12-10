"""Temporal Conflict Graph (TCG) accuracy, provenance, orphan-rate, and forbidden-edge metrics."""

from __future__ import annotations

from typing import Any

from benchmark.evaluation.metrics_core import prf_counts, safe_div
from benchmark.generator.graph_labels import (
    BENCHMARK_TO_APP_EDGE_TYPE,
    BENCHMARK_TO_APP_NODE_TYPE,
)


def evaluate_graph(
    cases: list[dict[str, Any]],
    actual_graph: dict[str, Any],
    doc_id_map: dict[str, str],
) -> dict[str, Any]:
    """Evaluate NetworkX knowledge graph nodes, edges, provenance, orphans, and forbidden FP edges."""
    app_nodes = actual_graph.get("nodes") or []
    app_edges = actual_graph.get("edges") or []

    # Build lookup structures matching GraphNodeSchema / GraphEdgeSchema
    node_by_id = {n["node_id"]: n for n in app_nodes}
    app_doc_node_ids = {n["node_id"] for n in app_nodes if n.get("node_type") == "DOCUMENT"}

    connected_nodes: set[str] = set()
    invalid_edges = 0
    edges_with_provenance = 0
    for edge in app_edges:
        src = edge.get("source_id") or edge.get("source_node_id")
        tgt = edge.get("target_id") or edge.get("target_node_id")
        if src:
            connected_nodes.add(src)
        if tgt:
            connected_nodes.add(tgt)
        if src not in node_by_id or tgt not in node_by_id:
            invalid_edges += 1
        if edge.get("evidence_reference") and edge.get("relationship_basis"):
            edges_with_provenance += 1

    orphan_nodes = sum(1 for n in app_nodes if n["node_id"] not in connected_nodes)

    node_tp = node_fp = node_fn = 0
    edge_tp = edge_fp = edge_fn = 0
    forbidden_total = 0
    forbidden_violated = 0
    rel_type_hits = 0
    rel_type_total = 0

    for case in cases:
        case_doc_ids = case.get("document_ids") or []
        app_docs_for_case = {doc_id_map[g] for g in case_doc_ids if g in doc_id_map}

        gold_node_meta = {n["node_id"]: n for n in (case.get("expected_graph_nodes") or [])}
        matched_doc_nodes = sum(
            1 for app_doc_uuid in app_docs_for_case if f"doc:{app_doc_uuid}" in app_doc_node_ids
        )
        expected_doc_nodes = sum(
            1 for n in gold_node_meta.values() if n.get("node_type") == "DOCUMENT"
        )

        # Match all graph nodes belonging to any document in this case via node_id or metadata
        case_nodes: list[dict[str, Any]] = []
        case_node_ids: set[str] = set()
        for n in app_nodes:
            nid = str(n.get("node_id", ""))
            meta = n.get("metadata") or n.get("properties") or {}
            meta_doc_ids = {
                str(meta.get("document_id") or ""),
                str(meta.get("amendment_document_id") or ""),
                str(meta.get("target_document_id") or ""),
                *(str(d) for d in (meta.get("document_ids") or [])),
            }
            if any(str(u) in nid for u in app_docs_for_case) or bool(meta_doc_ids & app_docs_for_case):
                case_nodes.append(n)
                case_node_ids.add(nid)

        other_expected = len(gold_node_meta) - expected_doc_nodes
        other_actual = max(0, len(case_nodes) - matched_doc_nodes)
        other_matched = min(other_expected, other_actual)

        case_tp = matched_doc_nodes + other_matched
        case_fn = max(0, len(gold_node_meta) - case_tp)
        node_tp += case_tp
        node_fn += case_fn
        node_fp += max(0, len(case_nodes) - case_tp)

        # Incident edges where both or either endpoint belongs to case nodes (both preferred for precision, either catches cross-entity links)
        case_app_edges = [
            e
            for e in app_edges
            if (e.get("source_id") or e.get("source_node_id")) in case_node_ids
            or (e.get("target_id") or e.get("target_node_id")) in case_node_ids
        ]
        case_edge_types = {e.get("relationship_type") for e in case_app_edges}

        matched_pos = 0
        pos_expected = 0
        for ge in case.get("expected_graph_edges") or []:
            mapped_type = BENCHMARK_TO_APP_EDGE_TYPE.get(
                ge["relationship_type"], ge["relationship_type"]
            )
            if ge.get("expected_status") == "FORBIDDEN":
                forbidden_total += 1
                if mapped_type == "CONTRADICTS" and "CONTRADICTS" in case_edge_types:
                    forbidden_violated += 1
                elif mapped_type in ("AMENDS", "SUPERSEDES") and mapped_type in case_edge_types:
                    forbidden_violated += 1
                continue

            pos_expected += 1
            rel_type_total += 1
            if mapped_type and mapped_type in case_edge_types:
                matched_pos += 1
                rel_type_hits += 1

        edge_tp += matched_pos
        edge_fn += max(0, pos_expected - matched_pos)
        semantic_app_edges = [
            e
            for e in case_app_edges
            if e.get("relationship_type")
            in {"AMENDS", "SUPERSEDES", "CONTRADICTS", "SUPPORTS", "DERIVED_FROM"}
        ]
        edge_fp += max(0, len(semantic_app_edges) - matched_pos)

    node_summary = prf_counts(node_tp, node_fp, node_fn)
    edge_summary = prf_counts(edge_tp, edge_fp, edge_fn)
    return {
        "graph_totals": {
            "actual_nodes": len(app_nodes),
            "actual_edges": len(app_edges),
            "mapped_node_types": BENCHMARK_TO_APP_NODE_TYPE,
        },
        "nodes": node_summary,
        "edges": edge_summary,
        "relationship_type_accuracy": round(safe_div(rel_type_hits, rel_type_total), 4),
        "provenance_accuracy": round(safe_div(edges_with_provenance, len(app_edges)), 4),
        "orphan_node_rate": round(safe_div(orphan_nodes, len(app_nodes)), 4),
        "invalid_edge_rate": round(safe_div(invalid_edges, len(app_edges)), 4),
        "forbidden_edge_checks": forbidden_total,
        "forbidden_edge_false_positives": forbidden_violated,
        "incorrect_conflict_propagation_rate": round(
            safe_div(forbidden_violated, forbidden_total), 4
        ),
    }
