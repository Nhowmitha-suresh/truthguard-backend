import type {
  AmendmentRecordItem,
  DocumentRelationshipItem,
  DocumentSummary,
  GraphResponseSchema,
  HumanReviewCaseItem,
  VerificationRecordResponse,
} from "@/types/api";
import type {
  AdaptedExplorerGraph,
  ConflictSeverity,
  DocumentGroupCluster,
  ExplorerEdgeData,
  ExplorerFilterState,
  ExplorerNodeData,
  ExplorerNodeType,
} from "@/types/graphExplorer";

export interface GraphExplorerSources {
  graph: GraphResponseSchema;
  documents: DocumentSummary[];
  amendments: AmendmentRecordItem[];
  relationships: DocumentRelationshipItem[];
  verifications: VerificationRecordResponse[];
  reviews: HumanReviewCaseItem[];
}

const MAX_RENDERED_NODES = 160;
const MAX_RENDERED_EDGES = 320;

const LANE_ORDER: ExplorerNodeType[] = [
  "DOCUMENT_GROUP",
  "DOCUMENT",
  "DOCUMENT_VERSION",
  "AMENDMENT",
  "CLAUSE",
  "CLAIM",
  "CONFLICT",
  "EVIDENCE",
  "ENTITY",
];

function mapBackendNodeType(rawType: string): ExplorerNodeType {
  switch (rawType) {
    case "DOCUMENT":
      return "DOCUMENT";
    case "VERSION":
    case "DOCUMENT_VERSION":
      return "DOCUMENT_VERSION";
    case "CLAUSE":
      return "CLAUSE";
    case "CLAIM":
      return "CLAIM";
    case "EVIDENCE":
      return "EVIDENCE";
    case "AMENDMENT":
      return "AMENDMENT";
    case "VERIFICATION_RESULT":
    case "CONFLICT":
      return "CONFLICT";
    case "ENTITY":
      return "ENTITY";
    default:
      return "ENTITY";
  }
}

function asIsoDate(value: unknown): string | null {
  if (typeof value !== "string" || !value.trim()) return null;
  const match = value.trim().match(/^(\d{4}-\d{2}-\d{2})/);
  return match ? match[1] : null;
}

function asIsoTimestamp(value: unknown): string | null {
  if (typeof value !== "string" || !value.trim()) return null;
  return value.trim();
}

function isValidOnDate(validFrom: string | null, validTo: string | null, validAt: string): boolean {
  if (!validAt) return true;
  if (validFrom && validAt < validFrom) return false;
  if (validTo && validAt > validTo) return false;
  return true;
}

function isRecordedByTime(recordedAt: string | null, transactionAt: string): boolean {
  if (!transactionAt || !recordedAt) return true;
  const recMs = Date.parse(recordedAt);
  const cutoffMs = Date.parse(transactionAt.length === 10 ? `${transactionAt}T23:59:59Z` : transactionAt);
  if (Number.isNaN(recMs) || Number.isNaN(cutoffMs)) return true;
  return recMs <= cutoffMs;
}

function resolveDocumentFamilies(
  documents: DocumentSummary[],
  amendments: AmendmentRecordItem[],
  relationships: DocumentRelationshipItem[]
): { docToGroupId: Map<string, string>; docGroupBasis: Map<string, string> } {
  const parent = new Map<string, string>();
  const basisReasons = new Map<string, Set<string>>();

  const ensure = (id: string) => {
    if (!parent.has(id)) parent.set(id, id);
  };
  const find = (id: string): string => {
    ensure(id);
    let root = id;
    while (parent.get(root) !== root) {
      root = parent.get(root)!;
    }
    let cur = id;
    while (cur !== root) {
      const next = parent.get(cur)!;
      parent.set(cur, root);
      cur = next;
    }
    return root;
  };
  const union = (a: string | null | undefined, b: string | null | undefined, reason: string) => {
    if (!a || !b || a === b) return;
    const ra = find(a);
    const rb = find(b);
    if (ra !== rb) {
      const merged = ra < rb ? ra : rb;
      const other = ra < rb ? rb : ra;
      parent.set(other, merged);
    }
    const bucket = basisReasons.get(find(a)) ?? new Set<string>();
    bucket.add(reason);
    basisReasons.set(find(a), bucket);
  };

  documents.forEach((d) => {
    ensure(d.document_id);
    if (d.is_duplicate_of) {
      union(d.document_id, d.is_duplicate_of, "Explicit SHA-256 duplicate link");
    }
  });

  amendments.forEach((am) => {
    if (am.target_document_id) {
      union(
        am.amendment_document_id,
        am.target_document_id,
        `Amendment lineage (${am.operation})`
      );
    }
  });

  relationships.forEach((rel) => {
    const srcDocId = rel.resolved_source_document_id || rel.source_document_id;
    const tgtDocId = rel.resolved_target_document_id || rel.target_document_id;
    if (srcDocId && tgtDocId) {
      union(
        srcDocId,
        tgtDocId,
        `Validated ${rel.relationship_type} relationship`
      );
    }
  });

  const docToGroupId = new Map<string, string>();
  const docGroupBasis = new Map<string, string>();
  const rootMembers = new Map<string, string[]>();

  Array.from(parent.keys())
    .sort()
    .forEach((docId) => {
      const root = find(docId);
      const list = rootMembers.get(root) ?? [];
      list.push(docId);
      rootMembers.set(root, list);
    });

  rootMembers.forEach((members, root) => {
    const groupId = `group:${root}`;
    const reasons = Array.from(basisReasons.get(root) ?? []).sort();
    const basisText =
      members.length > 1
        ? reasons.join(" · ") || "Linked by verified document records"
        : "Single standalone document";
    members.forEach((docId) => {
      docToGroupId.set(docId, groupId);
      docGroupBasis.set(docId, basisText);
    });
  });

  return { docToGroupId, docGroupBasis };
}

export function buildExplorerGraph(
  sources: GraphExplorerSources,
  filters: ExplorerFilterState
): AdaptedExplorerGraph {
  const docMap = new Map<string, DocumentSummary>();
  sources.documents.forEach((d) => docMap.set(d.document_id, d));

  const amendmentById = new Map<string, AmendmentRecordItem>();
  sources.amendments.forEach((a) => amendmentById.set(a.amendment_id, a));

  const relationshipById = new Map<string, DocumentRelationshipItem>();
  sources.relationships.forEach((r) => relationshipById.set(r.relationship_id, r));

  // Track which nodes are superseded targets via explicit SUPERSEDES edges
  const supersededNodeIds = new Set<string>();
  const supersededDocIds = new Set<string>();
  sources.graph.edges.forEach((edge) => {
    if (edge.relationship_type === "SUPERSEDES") {
      supersededNodeIds.add(edge.target_id);
      if (edge.target_id.startsWith("doc:")) {
        supersededDocIds.add(edge.target_id.replace(/^doc:/, ""));
      }
    }
  });

  const { docToGroupId, docGroupBasis } = resolveDocumentFamilies(
    sources.documents,
    sources.amendments,
    sources.relationships
  );

  // Build map from raw backend nodes
  const rawNodeById = new Map<string, ExplorerNodeData>();
  const validDateSet = new Set<string>();
  const txnDateSet = new Set<string>();
  const evidenceLinksBySourceNode = new Set<string>();

  sources.graph.edges.forEach((e) => {
    if (
      (e.relationship_type === "DERIVED_FROM" || e.relationship_type === "SUPPORTS") &&
      (e.source_id.startsWith("ev:") || e.target_id.startsWith("ev:"))
    ) {
      evidenceLinksBySourceNode.add(e.source_id);
      evidenceLinksBySourceNode.add(e.target_id);
    }
    const tsDate = asIsoDate(e.timestamp);
    if (tsDate) txnDateSet.add(tsDate);
  });

  sources.graph.nodes.forEach((n) => {
    const meta = n.metadata || {};
    const explorerType = mapBackendNodeType(n.node_type);
    const documentId =
      typeof meta.document_id === "string"
        ? meta.document_id
        : typeof meta.amendment_document_id === "string"
          ? meta.amendment_document_id
          : null;
    const doc = documentId ? docMap.get(documentId) : undefined;
    const amendmentId = typeof meta.amendment_id === "string" ? meta.amendment_id : null;
    const amendmentRec = amendmentId ? amendmentById.get(amendmentId) : undefined;

    const effectiveDate =
      asIsoDate(meta.valid_from) ||
      asIsoDate(meta.effective_date) ||
      asIsoDate(amendmentRec?.effective_date) ||
      asIsoDate(doc?.effective_date);
    const expiryDate =
      asIsoDate(meta.valid_to) ||
      asIsoDate(meta.expiry_date) ||
      asIsoDate(amendmentRec?.expiry_date);
    const transactionDate =
      asIsoTimestamp(meta.transaction_from) || asIsoTimestamp(doc?.created_at);

    if (effectiveDate) validDateSet.add(effectiveDate);
    if (expiryDate) validDateSet.add(expiryDate);
    const txnDay = asIsoDate(transactionDate);
    if (txnDay) txnDateSet.add(txnDay);

    const flags = (
      Array.isArray(meta.flags) && meta.flags.length > 0
        ? meta.flags
        : amendmentRec?.flags ?? []
    ).map(String);

    const authorityRank =
      typeof meta.authority_rank === "number"
        ? meta.authority_rank
        : doc?.authority_rank ?? null;

    const resolutionState =
      typeof meta.resolution_state === "string" ? meta.resolution_state : null;

    const sourceReference =
      typeof meta.document_ref === "string"
        ? meta.document_ref
        : amendmentRec?.source_reference ||
          (typeof meta.page_number === "number"
            ? `${doc?.filename || documentId || "Document"} · p.${meta.page_number}`
            : doc?.filename || null);

    rawNodeById.set(n.node_id, {
      nodeId: n.node_id,
      rawNodeType: n.node_type,
      explorerType,
      label: n.label,
      documentId,
      documentFilename: doc?.filename ?? null,
      versionLabel: typeof meta.version_label === "string" ? meta.version_label : doc?.version_label ?? null,
      status: typeof meta.status === "string" ? meta.status : resolutionState || doc?.status || null,
      effectiveDate,
      expiryDate,
      transactionDate,
      authorityRank,
      sourceReference,
      clauseId: typeof meta.clause_id === "string" ? meta.clause_id : amendmentRec?.target_clause ?? null,
      claimId: typeof meta.claim_id === "string" ? meta.claim_id : null,
      evidenceId: typeof meta.evidence_id === "string" ? meta.evidence_id : null,
      amendmentId,
      verificationId: typeof meta.latest_verification_id === "string" ? meta.latest_verification_id : null,
      reviewId: null,
      operation: typeof meta.operation === "string" ? meta.operation : amendmentRec?.operation ?? null,
      amendmentFlags: flags,
      isPartialSupersession: Boolean(amendmentRec && amendmentRec.scope === "clause"),
      isSuperseded:
        supersededNodeIds.has(n.node_id) ||
        Boolean(documentId && explorerType === "DOCUMENT" && supersededDocIds.has(documentId)),
      conflictSeverity: null,
      verificationDecision: resolutionState,
      reasonCodes: [],
      groupId: documentId ? docToGroupId.get(documentId) ?? null : null,
      groupCluster: null,
      isExpanded: false,
      isDimmed: false,
      isSelected: filters.selectedNodeId === n.node_id,
      evidenceExpanded: filters.expandedEvidenceIds.includes(n.node_id),
      hasEvidenceLinks:
        evidenceLinksBySourceNode.has(n.node_id) || typeof meta.evidence_id === "string",
      metadata: meta,
    });
  });

  // Base backend edges converted deterministically
  const baseEdges: ExplorerEdgeData[] = sources.graph.edges.map((e, idx) => {
    const srcMeta = rawNodeById.get(e.source_id);
    const tgtMeta = rawNodeById.get(e.target_id);
    const isAmendEdge = e.relationship_type === "AMENDS" || e.relationship_type === "SUPERSEDES";
    const evIdFromRef = e.evidence_reference.startsWith("evidence:")
      ? e.evidence_reference.slice("evidence:".length)
      : null;
    const validFrom = isAmendEdge ? srcMeta?.effectiveDate ?? null : null;
    const validTo = isAmendEdge ? srcMeta?.expiryDate ?? null : null;

    return {
      edgeId: `edge:${idx}:${e.source_id}->${e.target_id}:${e.relationship_type}`,
      sourceId: e.source_id,
      targetId: e.target_id,
      relationshipType: e.relationship_type,
      relationshipBasis: e.relationship_basis,
      confidence: e.confidence,
      evidenceReference: e.evidence_reference,
      evidenceId: evIdFromRef,
      timestamp: e.timestamp,
      validFrom,
      validTo,
      isPartialSupersession: Boolean(isAmendEdge && srcMeta?.isPartialSupersession),
      isAnimated: e.relationship_type === "CONTRADICTS" || e.relationship_type === "AMENDS" || e.relationship_type === "SUPERSEDES",
      isHighlighted: false,
      isDimmed: false,
      conflictSeverity: e.relationship_type === "CONTRADICTS" ? "VERIFIED_CONTRADICTION" : null,
      metadata: {
        sourceLabel: srcMeta?.label ?? e.source_id,
        targetLabel: tgtMeta?.label ?? e.target_id,
      },
    };
  });

  // Project dedicated CONFLICT nodes strictly from actual VerificationRecords, CONTRADICTS relationships, and HumanReviewCases
  const conflictNodes: ExplorerNodeData[] = [];
  const conflictEdges: ExplorerEdgeData[] = [];
  const seenConflictIds = new Set<string>();

  const reviewByVerificationId = new Map<string, HumanReviewCaseItem>();
  sources.reviews.forEach((r) => {
    if (r.verification_id) reviewByVerificationId.set(r.verification_id, r);
  });

  sources.verifications.forEach((ver) => {
    const hasConflictReason = ver.reason_codes.some((code) =>
      ["CRITICAL_CONFLICT_UNRESOLVED", "MULTI_AUTHORITY_CONFLICT", "AMENDMENT_SCOPE_AMBIGUOUS"].includes(code)
    );
    const isVerifiedConflict = ver.decision === "CONTRADICTED" && !ver.injection_flagged;
    const isUnresolvedConflict =
      ver.decision === "HUMAN_REVIEW_REQUIRED" ||
      (ver.decision === "ABSTAINED" && hasConflictReason);
    const isPotentialConflict =
      !isVerifiedConflict &&
      !isUnresolvedConflict &&
      (ver.decision === "UNRESOLVED" || ver.decision === "PARTIALLY_SUPPORTED") &&
      (hasConflictReason || ver.claim_links.length > 1);

    if (!isVerifiedConflict && !isUnresolvedConflict && !isPotentialConflict) return;

    const severity: ConflictSeverity = isVerifiedConflict
      ? "VERIFIED_CONTRADICTION"
      : isUnresolvedConflict
        ? "UNRESOLVED_CONFLICT"
        : "POTENTIAL_CONFLICT";

    const nodeId = `conflict:ver:${ver.verification_id}`;
    if (seenConflictIds.has(nodeId)) return;
    seenConflictIds.add(nodeId);

    const linkedReview = reviewByVerificationId.get(ver.verification_id);
    const firstDocId = ver.document_links[0]?.document_id ?? null;
    const firstDoc = firstDocId ? docMap.get(firstDocId) : undefined;
    const txnTs = ver.created_at;
    const txnDay = asIsoDate(txnTs);
    if (txnDay) txnDateSet.add(txnDay);
    if (ver.as_of_date) validDateSet.add(ver.as_of_date);

    conflictNodes.push({
      nodeId,
      rawNodeType: "CONFLICT",
      explorerType: "CONFLICT",
      label: ver.query.length > 72 ? `${ver.query.slice(0, 69)}...` : ver.query,
      documentId: firstDocId,
      documentFilename: firstDoc?.filename ?? null,
      versionLabel: null,
      status: ver.decision,
      effectiveDate: ver.as_of_date,
      expiryDate: null,
      transactionDate: txnTs,
      authorityRank: firstDoc?.authority_rank ?? null,
      sourceReference: `Verification ${ver.verification_id.slice(0, 8)}`,
      clauseId: null,
      claimId: ver.claim_links[0]?.claim_id ?? null,
      evidenceId: ver.evidence_links[0]?.evidence_id ?? null,
      amendmentId: null,
      verificationId: ver.verification_id,
      reviewId: linkedReview?.review_id ?? null,
      operation: null,
      amendmentFlags: [],
      isPartialSupersession: false,
      isSuperseded: false,
      conflictSeverity: severity,
      verificationDecision: ver.decision,
      reasonCodes: ver.reason_codes,
      groupId: firstDocId ? docToGroupId.get(firstDocId) ?? null : null,
      groupCluster: null,
      isExpanded: false,
      isDimmed: false,
      isSelected: filters.selectedNodeId === nodeId,
      evidenceExpanded: filters.expandedEvidenceIds.includes(nodeId),
      hasEvidenceLinks: ver.evidence_links.length > 0,
      metadata: {
        explanation: ver.explanation,
        review_required: ver.review_required,
        injection_flagged: ver.injection_flagged,
        reviewer_decision: linkedReview?.reviewer_decision ?? null,
        evidence_ids: ver.evidence_links.map((e) => e.evidence_id),
        claim_ids: ver.claim_links.map((c) => c.claim_id),
        document_ids: ver.document_links.map((d) => d.document_id),
      },
    });

    // Connect conflict node to actual claims (or documents if no claims linked) present in graph
    let connectedToClaim = false;
    ver.claim_links.forEach((clink) => {
      const targetClaimNode = `claim:${clink.claim_id}`;
      if (rawNodeById.has(targetClaimNode)) {
        connectedToClaim = true;
        conflictEdges.push({
          edgeId: `conflict-edge:${ver.verification_id}:${targetClaimNode}`,
          sourceId: nodeId,
          targetId: targetClaimNode,
          relationshipType: "CONTRADICTS",
          relationshipBasis: "validated_evidence",
          confidence: null,
          evidenceReference: `verification:${ver.verification_id}`,
          evidenceId: clink.evidence_id,
          timestamp: ver.created_at,
          validFrom: ver.as_of_date,
          validTo: null,
          isPartialSupersession: false,
          isAnimated: severity === "VERIFIED_CONTRADICTION",
          isHighlighted: false,
          isDimmed: false,
          conflictSeverity: severity,
          metadata: { role: clink.role },
        });
      }
    });

    if (!connectedToClaim) {
      ver.document_links.forEach((dlink) => {
        const targetDocNode = `doc:${dlink.document_id}`;
        if (rawNodeById.has(targetDocNode)) {
          conflictEdges.push({
            edgeId: `conflict-edge:${ver.verification_id}:${targetDocNode}`,
            sourceId: nodeId,
            targetId: targetDocNode,
            relationshipType: "CONTRADICTS",
            relationshipBasis: "validated_evidence",
            confidence: null,
            evidenceReference: `verification:${ver.verification_id}`,
            evidenceId: ver.evidence_links[0]?.evidence_id ?? null,
            timestamp: ver.created_at,
            validFrom: ver.as_of_date,
            validTo: null,
            isPartialSupersession: false,
            isAnimated: severity === "VERIFIED_CONTRADICTION",
            isHighlighted: false,
            isDimmed: false,
            conflictSeverity: severity,
            metadata: { role: dlink.role },
          });
        }
      });
    }
  });

  // Also ensure validated CONTRADICTS DocumentRelationships without an existing verification conflict node get surfaced
  sources.relationships
    .filter((rel) => rel.relationship_type === "CONTRADICTS")
    .forEach((rel) => {
      const nodeId = `conflict:rel:${rel.relationship_id}`;
      const docId = rel.source_document_id || rel.target_document_id;
      const doc = docId ? docMap.get(docId) : undefined;
      const txnDay = asIsoDate(rel.created_at);
      if (txnDay) txnDateSet.add(txnDay);

      conflictNodes.push({
        nodeId,
        rawNodeType: "CONFLICT",
        explorerType: "CONFLICT",
        label: rel.relationship_basis || "Validated Contradiction",
        documentId: docId,
        documentFilename: doc?.filename ?? null,
        versionLabel: null,
        status: "CONTRADICTED",
        effectiveDate: doc?.effective_date ?? null,
        expiryDate: null,
        transactionDate: rel.created_at,
        authorityRank: doc?.authority_rank ?? null,
        sourceReference: rel.evidence_reference,
        clauseId: rel.target_clause_id || rel.source_clause_id,
        claimId: rel.source_claim_id || rel.target_claim_id,
        evidenceId: rel.evidence_id,
        amendmentId: null,
        verificationId: null,
        reviewId: null,
        operation: null,
        amendmentFlags: [],
        isPartialSupersession: false,
        isSuperseded: false,
        conflictSeverity: "VERIFIED_CONTRADICTION",
        verificationDecision: "CONTRADICTED",
        reasonCodes: [],
        groupId: docId ? docToGroupId.get(docId) ?? null : null,
        groupCluster: null,
        isExpanded: false,
        isDimmed: false,
        isSelected: filters.selectedNodeId === nodeId,
        evidenceExpanded: filters.expandedEvidenceIds.includes(nodeId),
        hasEvidenceLinks: true,
        metadata: {
          relationship_id: rel.relationship_id,
          evidence_id: rel.evidence_id,
          evidence_reference: rel.evidence_reference,
          confidence: rel.confidence,
        },
      });

      const endpoints = [
        rel.source_claim_id ? `claim:${rel.source_claim_id}` : rel.source_document_id ? `doc:${rel.source_document_id}` : null,
        rel.target_claim_id ? `claim:${rel.target_claim_id}` : rel.target_document_id ? `doc:${rel.target_document_id}` : null,
      ].filter((x): x is string => Boolean(x && rawNodeById.has(x)));

      endpoints.forEach((ep) => {
        conflictEdges.push({
          edgeId: `conflict-rel-edge:${rel.relationship_id}:${ep}`,
          sourceId: nodeId,
          targetId: ep,
          relationshipType: "CONTRADICTS",
          relationshipBasis: rel.relationship_basis,
          confidence: rel.confidence,
          evidenceReference: rel.evidence_reference,
          evidenceId: rel.evidence_id,
          timestamp: rel.created_at,
          validFrom: null,
          validTo: null,
          isPartialSupersession: false,
          isAnimated: true,
          isHighlighted: false,
          isDimmed: false,
          conflictSeverity: "VERIFIED_CONTRADICTION",
          metadata: {},
        });
      });
    });

  // Compute DocumentGroupClusters from real grouped nodes
  const allNodesList = [...Array.from(rawNodeById.values()), ...conflictNodes];
  const allEdgesList = [...baseEdges, ...conflictEdges];

  const groupBuckets = new Map<string, string[]>();
  docToGroupId.forEach((gid, docId) => {
    if (!rawNodeById.has(`doc:${docId}`)) return;
    const arr = groupBuckets.get(gid) ?? [];
    arr.push(docId);
    groupBuckets.set(gid, arr);
  });

  const groups: DocumentGroupCluster[] = [];
  const groupNodeMap = new Map<string, ExplorerNodeData>();

  groupBuckets.forEach((memberDocIds, groupId) => {
    const memberDocs = memberDocIds
      .map((id) => docMap.get(id))
      .filter((d): d is DocumentSummary => Boolean(d));
    const filenames = memberDocs.map((d) => d.filename).sort();
    const childNodes = allNodesList.filter((n) => n.groupId === groupId);

    const effDates = childNodes
      .map((n) => n.effectiveDate)
      .filter((d): d is string => Boolean(d))
      .sort();
    const txnDates = childNodes
      .map((n) => n.transactionDate)
      .filter((d): d is string => Boolean(d))
      .sort();

    const cluster: DocumentGroupCluster = {
      groupId,
      title: filenames.length > 1 ? `${filenames[0]} (+${filenames.length - 1} linked)` : filenames[0] || groupId,
      groupBasis: docGroupBasis.get(memberDocIds[0]) || "Linked document family",
      documentIds: memberDocIds,
      documentFilenames: filenames,
      memberCount: memberDocIds.length,
      versionCount: childNodes.filter((n) => n.explorerType === "DOCUMENT_VERSION").length,
      supersededCount: childNodes.filter((n) => n.isSuperseded).length,
      amendmentCount: childNodes.filter((n) => n.explorerType === "AMENDMENT").length,
      verifiedConflictCount: childNodes.filter((n) => n.conflictSeverity === "VERIFIED_CONTRADICTION").length,
      unresolvedConflictCount: childNodes.filter(
        (n) => n.conflictSeverity === "UNRESOLVED_CONFLICT" || n.conflictSeverity === "POTENTIAL_CONFLICT"
      ).length,
      unresolvedFlagCount: childNodes.reduce((acc, n) => acc + n.amendmentFlags.length, 0),
      earliestEffectiveDate: effDates[0] ?? null,
      latestEffectiveDate: effDates[effDates.length - 1] ?? null,
      latestTransactionDate: txnDates[txnDates.length - 1] ?? null,
    };
    groups.push(cluster);

    const isExpanded = filters.expandedGroupIds.includes(groupId);
    groupNodeMap.set(groupId, {
      nodeId: groupId,
      rawNodeType: "DOCUMENT_GROUP",
      explorerType: "DOCUMENT_GROUP",
      label: cluster.title,
      documentId: memberDocIds[0] ?? null,
      documentFilename: filenames.join(", "),
      versionLabel: `${cluster.versionCount} version(s)`,
      status:
        cluster.verifiedConflictCount > 0
          ? "CONTRADICTED"
          : cluster.unresolvedConflictCount > 0
            ? "HUMAN_REVIEW_REQUIRED"
            : cluster.supersededCount > 0
              ? "SUPERSEDED_IN_FAMILY"
              : "LINKED_GROUP",
      effectiveDate: cluster.latestEffectiveDate,
      expiryDate: null,
      transactionDate: cluster.latestTransactionDate,
      authorityRank: Math.max(...memberDocs.map((d) => d.authority_rank), 0) || null,
      sourceReference: cluster.groupBasis,
      clauseId: null,
      claimId: null,
      evidenceId: null,
      amendmentId: null,
      verificationId: null,
      reviewId: null,
      operation: null,
      amendmentFlags: [],
      isPartialSupersession: false,
      isSuperseded: cluster.supersededCount > 0 && cluster.supersededCount === cluster.memberCount,
      conflictSeverity:
        cluster.verifiedConflictCount > 0
          ? "VERIFIED_CONTRADICTION"
          : cluster.unresolvedConflictCount > 0
            ? "UNRESOLVED_CONFLICT"
            : null,
      verificationDecision: null,
      reasonCodes: [],
      groupId,
      groupCluster: cluster,
      isExpanded,
      isDimmed: false,
      isSelected: filters.selectedNodeId === groupId,
      evidenceExpanded: false,
      hasEvidenceLinks: false,
      metadata: {
        documentIds: memberDocIds,
        documentFilenames: filenames,
        groupBasis: cluster.groupBasis,
      },
    });
  });

  // 1. Apply temporal filters across all nodes cleanly
  const tempFilteredIds = new Set<string>();
  allNodesList.forEach((n) => {
    if (!isRecordedByTime(n.transactionDate, filters.transactionAt)) return;
    if (
      ["DOCUMENT", "DOCUMENT_VERSION", "CLAIM", "AMENDMENT", "CONFLICT"].includes(n.explorerType) &&
      !isValidOnDate(n.effectiveDate, n.expiryDate, filters.validAt)
    ) {
      return;
    }
    tempFilteredIds.add(n.nodeId);
  });

  // 2. Apply viewMode (overview / conflicts / amendments / all) + nodeType + search
  const q = filters.search.trim().toLowerCase();
  const useGroups = filters.groupByDocumentFamily && !filters.docScope && filters.viewMode !== "all";
  const expandedGroups = new Set(filters.expandedGroupIds);
  const expandedEvParents = new Set(filters.expandedEvidenceIds);

  // When conflict-only or amendment-only is active, identify relevant subgraphs cleanly
  const conflictRelevantIds = new Set<string>();
  const amendmentRelevantIds = new Set<string>();

  allEdgesList.forEach((edge) => {
    if (edge.relationshipType === "CONTRADICTS") {
      conflictRelevantIds.add(edge.sourceId);
      conflictRelevantIds.add(edge.targetId);
    }
    if (edge.relationshipType === "AMENDS" || edge.relationshipType === "SUPERSEDES") {
      amendmentRelevantIds.add(edge.sourceId);
      amendmentRelevantIds.add(edge.targetId);
    }
  });
  allNodesList.forEach((n) => {
    if (n.explorerType === "CONFLICT" || n.conflictSeverity) {
      conflictRelevantIds.add(n.nodeId);
    }
    if (n.explorerType === "AMENDMENT" || n.isSuperseded || n.amendmentFlags.length > 0) {
      amendmentRelevantIds.add(n.nodeId);
    }
  });

  // Include supporting evidence of selected/expanded nodes cleanly on demand
  const unlockedEvidenceIds = new Set<string>();
  if (filters.showEvidenceLayer) {
    allNodesList.forEach((n) => {
      if (n.explorerType === "EVIDENCE") unlockedEvidenceIds.add(n.nodeId);
    });
  } else {
    allEdgesList.forEach((e) => {
      if (expandedEvParents.has(e.sourceId) && e.targetId.startsWith("ev:")) {
        unlockedEvidenceIds.add(e.targetId);
      }
      if (expandedEvParents.has(e.targetId) && e.sourceId.startsWith("ev:")) {
        unlockedEvidenceIds.add(e.sourceId);
      }
    });
    // Include evidence directly connected to a focused conflict or node
    if (filters.selectedNodeId) {
      allEdgesList.forEach((e) => {
        if (e.sourceId === filters.selectedNodeId && e.targetId.startsWith("ev:")) {
          unlockedEvidenceIds.add(e.targetId);
        }
        if (e.targetId === filters.selectedNodeId && e.sourceId.startsWith("ev:")) {
          unlockedEvidenceIds.add(e.sourceId);
        }
      });
    }
  }

  let candidateNodes: ExplorerNodeData[] = [];

  if (useGroups) {
    // Emit collapsed DocumentGroupNode cards for multi-doc or collapsed families,
    // and emit member nodes ONLY for explicitly expanded groups, plus ungrouped cross-node items (Conflicts, Entities if not hidden)
    groups.forEach((grp) => {
      const grpNode = groupNodeMap.get(grp.groupId)!;
      const isExpanded = expandedGroups.has(grp.groupId);
      const matchesMode =
        filters.viewMode === "overview" ||
        (filters.viewMode === "conflicts" &&
          (grp.verifiedConflictCount > 0 || grp.unresolvedConflictCount > 0)) ||
        (filters.viewMode === "amendments" &&
          (grp.amendmentCount > 0 || grp.supersededCount > 0));
      const matchesQuery =
        !q ||
        grp.title.toLowerCase().includes(q) ||
        grp.documentFilenames.some((f) => f.toLowerCase().includes(q));

      if (!isExpanded) {
        if (matchesMode && matchesQuery) {
          candidateNodes.push(grpNode);
        }
      } else {
        // Show expanded group's concrete members (excluding bulk Evidence unless unlocked)
        allNodesList.forEach((n) => {
          if (n.groupId !== grp.groupId) return;
          if (!tempFilteredIds.has(n.nodeId)) return;
          if (n.explorerType === "EVIDENCE" && !unlockedEvidenceIds.has(n.nodeId)) return;
          if (filters.nodeType && n.explorerType !== mapBackendNodeType(filters.nodeType)) return;
          if (filters.viewMode === "conflicts" && !conflictRelevantIds.has(n.nodeId)) return;
          if (filters.viewMode === "amendments" && !amendmentRelevantIds.has(n.nodeId)) return;
          if (q && !`${n.label} ${n.documentFilename ?? ""} ${n.nodeId}`.toLowerCase().includes(q)) return;
          candidateNodes.push(n);
        });
      }
    });

    // Also render top-level CONFLICT nodes + any ungrouped nodes (e.g. Entities or nodes not inside a DocumentGroupCluster)
    allNodesList.forEach((n) => {
      if (!tempFilteredIds.has(n.nodeId)) return;
      const inRenderedGroup = Boolean(n.groupId && groupNodeMap.has(n.groupId));
      const inExpandedGroup = Boolean(n.groupId && expandedGroups.has(n.groupId));
      if (inExpandedGroup) return; // already processed above
      if (inRenderedGroup && n.explorerType !== "CONFLICT") {
        // Unlocked on-demand Evidence for a collapsed group member still renders cleanly
        if (n.explorerType === "EVIDENCE" && unlockedEvidenceIds.has(n.nodeId)) {
          candidateNodes.push(n);
        }
        return;
      }
      if (n.explorerType === "EVIDENCE" && !unlockedEvidenceIds.has(n.nodeId)) return;
      if (filters.nodeType && n.explorerType !== mapBackendNodeType(filters.nodeType)) return;
      if (filters.viewMode === "conflicts" && !conflictRelevantIds.has(n.nodeId)) return;
      if (filters.viewMode === "amendments" && !amendmentRelevantIds.has(n.nodeId)) return;
      if (
        q &&
        !`${n.label} ${n.documentFilename ?? ""} ${n.nodeId}`.toLowerCase().includes(q)
      ) {
        return;
      }
      candidateNodes.push(n);
    });
  } else {
    // Flat / Document-scoped / Full-view mode: filter cleanly with performance cap on bulk Evidence
    allNodesList.forEach((n) => {
      if (!tempFilteredIds.has(n.nodeId)) return;
      if (n.explorerType === "EVIDENCE" && !unlockedEvidenceIds.has(n.nodeId) && !filters.docScope) {
        return;
      }
      if (filters.nodeType && n.explorerType !== mapBackendNodeType(filters.nodeType)) return;
      if (filters.viewMode === "conflicts" && !conflictRelevantIds.has(n.nodeId)) return;
      if (filters.viewMode === "amendments" && !amendmentRelevantIds.has(n.nodeId)) return;
      if (
        q &&
        !`${n.label} ${n.nodeId} ${n.documentFilename ?? ""} ${n.clauseId ?? ""}`
          .toLowerCase()
          .includes(q)
      ) {
        return;
      }
      candidateNodes.push(n);
    });
  }

  // Optional 2-hop neighborhood focus filter around focusedNodeId
  if (filters.focusedNodeId) {
    const hopSet = new Set<string>([filters.focusedNodeId]);
    for (let hop = 0; hop < 2; hop += 1) {
      allEdgesList.forEach((e) => {
        if (hopSet.has(e.sourceId)) hopSet.add(e.targetId);
        if (hopSet.has(e.targetId)) hopSet.add(e.sourceId);
      });
    }
    const focused = candidateNodes.filter((n) => hopSet.has(n.nodeId));
    if (focused.length > 0) candidateNodes = focused;
  }

  const truncatedForPerformance = candidateNodes.length > MAX_RENDERED_NODES;
  const visibleNodes = candidateNodes.slice(0, MAX_RENDERED_NODES);
  const visibleIdSet = new Set(visibleNodes.map((n) => n.nodeId));

  // Map collapsed-group endpoints cleanly so inter-group AMENDS / SUPERSEDES / CONTRADICTS edges remain visible!
  const remapToVisible = (nodeId: string): string | null => {
    if (visibleIdSet.has(nodeId)) return nodeId;
    const node = rawNodeById.get(nodeId) ?? conflictNodes.find((c) => c.nodeId === nodeId);
    if (node?.groupId && visibleIdSet.has(node.groupId)) {
      return node.groupId;
    }
    return null;
  };

  const edgeMap = new Map<string, ExplorerEdgeData>();
  allEdgesList.forEach((e) => {
    if (!isRecordedByTime(e.timestamp, filters.transactionAt)) return;
    if (filters.relationshipType && e.relationshipType !== filters.relationshipType) return;
    if (filters.viewMode === "conflicts" && e.relationshipType !== "CONTRADICTS" && e.relationshipType !== "SUPPORTS" && e.relationshipType !== "DERIVED_FROM") {
      return;
    }
    if (filters.viewMode === "amendments" && !["AMENDS", "SUPERSEDES", "CONTAINS"].includes(e.relationshipType)) {
      return;
    }

    const src = remapToVisible(e.sourceId);
    const tgt = remapToVisible(e.targetId);
    if (!src || !tgt || src === tgt) return;

    const dedupKey = `${src}->${tgt}:${e.relationshipType}`;
    if (edgeMap.has(dedupKey)) return;

    const touchesSelected =
      Boolean(filters.selectedNodeId) &&
      (src === filters.selectedNodeId || tgt === filters.selectedNodeId);

    edgeMap.set(dedupKey, {
      ...e,
      edgeId: `vis:${dedupKey}`,
      sourceId: src,
      targetId: tgt,
      isHighlighted: touchesSelected,
      isDimmed: Boolean(filters.selectedNodeId && !touchesSelected),
    });
  });

  const visibleEdges = Array.from(edgeMap.values()).slice(0, MAX_RENDERED_EDGES);

  // Highlight selected node neighborhood cleanly
  if (filters.selectedNodeId) {
    const directNeighbors = new Set<string>([filters.selectedNodeId]);
    visibleEdges.forEach((e) => {
      if (e.sourceId === filters.selectedNodeId) directNeighbors.add(e.targetId);
      if (e.targetId === filters.selectedNodeId) directNeighbors.add(e.sourceId);
    });
    visibleNodes.forEach((n) => {
      n.isDimmed = !directNeighbors.has(n.nodeId);
    });
  }

  return {
    allNodes: [...Array.from(groupNodeMap.values()), ...allNodesList],
    allEdges: allEdgesList,
    visibleNodes,
    visibleEdges,
    groups,
    timeline: {
      validDates: Array.from(validDateSet).sort(),
      transactionDates: Array.from(txnDateSet).sort(),
    },
    stats: {
      backendNodeCount: sources.graph.node_count,
      backendEdgeCount: sources.graph.edge_count,
      renderedNodeCount: visibleNodes.length,
      renderedEdgeCount: visibleEdges.length,
      truncatedForPerformance,
      verifiedConflictCount: conflictNodes.filter(
        (c) => c.conflictSeverity === "VERIFIED_CONTRADICTION"
      ).length,
      unresolvedConflictCount: conflictNodes.filter(
        (c) =>
          c.conflictSeverity === "UNRESOLVED_CONFLICT" ||
          c.conflictSeverity === "POTENTIAL_CONFLICT"
      ).length,
      amendmentCount: allNodesList.filter((n) => n.explorerType === "AMENDMENT").length,
      supersededCount: allNodesList.filter((n) => n.isSuperseded).length,
    },
  };
}

export function computeDeterministicNodePosition(
  node: ExplorerNodeData,
  laneCounts: Map<string, number>
): { x: number; y: number } {
  const laneIdx = Math.max(0, LANE_ORDER.indexOf(node.explorerType));
  const idx = laneCounts.get(node.explorerType) ?? 0;
  laneCounts.set(node.explorerType, idx + 1);
  const cols = node.explorerType === "DOCUMENT_GROUP" ? 4 : 5;
  const row = Math.floor(idx / cols);
  const col = idx % cols;
  return {
    x: col * 290 + (row % 2) * 24,
    y: laneIdx * 175 + row * 128,
  };
}
