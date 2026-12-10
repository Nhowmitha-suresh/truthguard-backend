import { DocumentGroupNode } from "@/components/graph/nodes/DocumentGroupNode";
import { EntityNodeCard } from "@/components/graph/nodes/EntityNodeCard";
import { SemanticEdge } from "@/components/graph/edges/SemanticEdge";

export const graphNodeTypes = {
  documentGroupNode: DocumentGroupNode,
  entityNodeCard: EntityNodeCard,
};

export const graphEdgeTypes = {
  semanticEdge: SemanticEdge,
};
