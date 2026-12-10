export type ExplorerNodeType =
  | "DOCUMENT_GROUP"
  | "DOCUMENT"
  | "DOCUMENT_VERSION"
  | "CLAUSE"
  | "CLAIM"
  | "EVIDENCE"
  | "AMENDMENT"
  | "CONFLICT"
  | "ENTITY";

export type ExplorerEdgeType =
  | "CONTAINS"
  | "AMENDS"
  | "SUPERSEDES"
  | "CONTRADICTS"
  | "SUPPORTS"
  | "DERIVED_FROM"
  | "VALID_DURING"
  | "APPLIES_TO"
  | "SAME_ENTITY_AS"
  | "REFERENCES";

export type ConflictSeverity =
  | "VERIFIED_CONTRADICTION"
  | "UNRESOLVED_CONFLICT"
  | "POTENTIAL_CONFLICT";

export type ExplorerViewMode = "overview" | "conflicts" | "amendments" | "all";

export interface DocumentGroupCluster {
  groupId: string;
  title: string;
  groupBasis: string;
  documentIds: string[];
  documentFilenames: string[];
  memberCount: number;
  versionCount: number;
  supersededCount: number;
  amendmentCount: number;
  verifiedConflictCount: number;
  unresolvedConflictCount: number;
  unresolvedFlagCount: number;
  earliestEffectiveDate: string | null;
  latestEffectiveDate: string | null;
  latestTransactionDate: string | null;
}

export interface ExplorerNodeData extends Record<string, unknown> {
  nodeId: string;
  rawNodeType: string;
  explorerType: ExplorerNodeType;
  label: string;
  documentId: string | null;
  documentFilename: string | null;
  versionLabel: string | null;
  status: string | null;
  effectiveDate: string | null;
  expiryDate: string | null;
  transactionDate: string | null;
  authorityRank: number | null;
  sourceReference: string | null;
  clauseId: string | null;
  claimId: string | null;
  evidenceId: string | null;
  amendmentId: string | null;
  verificationId: string | null;
  reviewId: string | null;
  operation: string | null;
  amendmentFlags: string[];
  isPartialSupersession: boolean;
  isSuperseded: boolean;
  conflictSeverity: ConflictSeverity | null;
  verificationDecision: string | null;
  reasonCodes: string[];
  groupId: string | null;
  groupCluster: DocumentGroupCluster | null;
  isExpanded: boolean;
  isDimmed: boolean;
  isSelected: boolean;
  evidenceExpanded: boolean;
  hasEvidenceLinks: boolean;
  metadata: Record<string, unknown>;
}

export interface ExplorerEdgeData extends Record<string, unknown> {
  edgeId: string;
  sourceId: string;
  targetId: string;
  relationshipType: ExplorerEdgeType | string;
  relationshipBasis: string;
  confidence: number | null;
  evidenceReference: string;
  evidenceId: string | null;
  timestamp: string;
  validFrom: string | null;
  validTo: string | null;
  isPartialSupersession: boolean;
  isAnimated: boolean;
  isHighlighted: boolean;
  isDimmed: boolean;
  conflictSeverity: ConflictSeverity | null;
  metadata: Record<string, unknown>;
}

export interface ExplorerFilterState {
  search: string;
  viewMode: ExplorerViewMode;
  nodeType: string;
  relationshipType: string;
  docScope: string;
  validAt: string;
  transactionAt: string;
  groupByDocumentFamily: boolean;
  showEvidenceLayer: boolean;
  expandedGroupIds: string[];
  expandedEvidenceIds: string[];
  focusedNodeId: string | null;
  selectedNodeId: string | null;
  selectedEdgeId: string | null;
}

export interface ExplorerTimelineBounds {
  validDates: string[];
  transactionDates: string[];
}

export interface AdaptedExplorerGraph {
  allNodes: ExplorerNodeData[];
  allEdges: ExplorerEdgeData[];
  visibleNodes: ExplorerNodeData[];
  visibleEdges: ExplorerEdgeData[];
  groups: DocumentGroupCluster[];
  timeline: ExplorerTimelineBounds;
  stats: {
    backendNodeCount: number;
    backendEdgeCount: number;
    renderedNodeCount: number;
    renderedEdgeCount: number;
    truncatedForPerformance: boolean;
    verifiedConflictCount: number;
    unresolvedConflictCount: number;
    amendmentCount: number;
    supersededCount: number;
  };
}
