import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowDown, Clock, GitCompare } from "lucide-react";
import { extractApiErrorMessage } from "@/lib/api";
import { documentsApi, temporalApi } from "@/services/api";
import { useAuth } from "@/contexts/AuthContext";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Select,
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

export function AmendmentsPage() {
  const { hasRole } = useAuth();
  const canResolve = hasRole("ADMIN", "ANALYST", "REVIEWER");

  const [entity, setEntity] = useState("");
  const [attribute, setAttribute] = useState("");
  const [clauseId, setClauseId] = useState("");
  const [asOfDate, setAsOfDate] = useState(new Date().toISOString().slice(0, 10));
  const [compareDateB, setCompareDateB] = useState("");
  const [targetDocId, setTargetDocId] = useState("");
  const [lineageDocId, setLineageDocId] = useState("");
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const amendmentsQuery = useQuery({
    queryKey: ["amendments"],
    queryFn: ({ signal }) => temporalApi.listAmendments({ limit: 100 }, signal),
  });

  const docsQuery = useQuery({
    queryKey: ["documents-select"],
    queryFn: ({ signal }) => documentsApi.list({ limit: 100 }, signal),
  });

  const lineageQuery = useQuery({
    queryKey: ["doc-chronological-lineage", lineageDocId, asOfDate],
    queryFn: ({ signal }) =>
      temporalApi.getDocumentLineage(lineageDocId, { as_of_date: asOfDate || undefined }, signal),
    enabled: Boolean(lineageDocId),
  });

  const resolveMutation = useMutation({
    mutationFn: async () => {
      const primary = await temporalApi.resolvePolicy(
        {
          entity: entity.trim(),
          attribute: attribute.trim(),
          as_of_date: asOfDate,
          target_document_id: targetDocId || null,
        },
        clauseId.trim() || undefined
      );
      let secondary = null;
      if (compareDateB) {
        secondary = await temporalApi.resolvePolicy(
          {
            entity: entity.trim(),
            attribute: attribute.trim(),
            as_of_date: compareDateB,
            target_document_id: targetDocId || null,
          },
          clauseId.trim() || undefined
        );
      }
      return { primary, secondary };
    },
    onSuccess: () => setErrMsg(null),
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl sm:text-2xl font-bold tracking-tight">Temporal Reasoning &amp; Amendment Lineage</h1>
        <p className="text-xs sm:text-sm text-muted-foreground">
          Trace chronological policy evolution, resolve historical as-of-date states, and compare policy versions across dates
        </p>
      </div>

      {/* Policy Evolution Timeline & Document Lineage */}
      <Card>
        <CardHeader>
          <CardTitle>Document Amendment Lineage Chain</CardTitle>
          <CardDescription>
            Chronological chain from original policy through validated amendments to superseding state (`GET /api/v1/amendments/documents/{'{id}'}/lineage`)
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-3">
            <Select
              value={lineageDocId}
              onChange={(e) => setLineageDocId(e.target.value)}
              className="max-w-md"
              aria-label="Select document to inspect chronological lineage"
            >
              <option value="">Select a document to view evolution chain...</option>
              {(docsQuery.data?.items ?? []).map((d) => (
                <option key={d.document_id} value={d.document_id}>
                  {d.filename} ({d.document_type} · Eff: {d.effective_date || "—"})
                </option>
              ))}
            </Select>
            <Input
              type="date"
              value={asOfDate}
              onChange={(e) => setAsOfDate(e.target.value)}
              className="w-44"
              aria-label="Evaluation date for lineage"
            />
          </div>

          {lineageQuery.isLoading && <LoadingPanel label="Loading backend chronological lineage..." />}
          {lineageQuery.error && <ErrorBanner error={lineageQuery.error} />}
          {lineageQuery.data && (() => {
            const lineage = lineageQuery.data;
            const steps = lineage.lineage_steps ?? [];
            const lineageFlags = lineage.flags ?? [];
            return (
              <div className="space-y-3 text-xs">
                <div className="flex flex-wrap items-center gap-2 rounded-lg border bg-secondary/30 p-3">
                  <span className="font-semibold text-sm">{lineage.filename}</span>
                  <Badge variant="cyan">
                    Effective: {lineage.document_effective_date || "Unresolved"}
                  </Badge>
                  <Badge variant="neutral">
                    Steps: {lineage.total_steps ?? steps.length}
                  </Badge>
                  <Badge variant="verified">
                    Authoritative: {lineage.authoritative_count ?? 0}
                  </Badge>
                  {(lineage.unresolved_count ?? 0) > 0 && (
                    <Badge variant="partial">Unresolved: {lineage.unresolved_count}</Badge>
                  )}
                  {lineageFlags.map((f) => (
                    <Badge key={f} variant="partial">{f}</Badge>
                  ))}
                </div>

                {steps.length === 0 ? (
                  <p className="text-muted-foreground" data-testid="empty-lineage-message">
                    No amendments or supersessions target this document.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {steps.map((step, idx) => (
                      <div key={`${step.step_order}-${step.amendment_id || step.relationship_id || idx}-${step.source_document_id}`}>
                        {idx > 0 && (
                          <div className="flex justify-center py-1 text-muted-foreground">
                            <ArrowDown className="h-4 w-4" />
                          </div>
                        )}
                        <div className="rounded-lg border p-3.5 space-y-1.5 bg-card">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="font-mono text-[11px] text-muted-foreground">
                                Step {step.step_order + 1}
                              </span>
                              <Link
                                to={`/documents/${step.source_document_id}`}
                                className="font-semibold text-[#7E3AF2] dark:text-[#B299EB] hover:underline"
                              >
                                {step.source_filename}
                              </Link>
                              <Badge variant="violet">
                                {step.operation || step.relationship_type || step.source_kind}
                              </Badge>
                            </div>
                            <div className="flex items-center gap-1.5">
                              <StatusBadge
                                value={step.is_authoritative ? "VERIFIED" : "ABSTAINED"}
                              />
                              <Badge variant="neutral">{step.resolution_status}</Badge>
                              {step.effective_date && (
                                <Badge variant="neutral">Eff: {step.effective_date}</Badge>
                              )}
                              {step.expiry_date && (
                                <Badge variant="partial">Exp: {step.expiry_date}</Badge>
                              )}
                            </div>
                          </div>
                          <div className="flex flex-wrap gap-4 text-muted-foreground">
                            <span>Clause: {step.target_clause || "Full Document"}</span>
                            <span>
                              Change: <code>{String(step.original_value ?? "—")}</code> →{" "}
                              <strong className="text-foreground">
                                {String(step.new_value ?? "—")} {step.unit || ""}
                              </strong>
                            </span>
                          </div>
                          {step.rationale && (
                            <p className="text-muted-foreground">{step.rationale}</p>
                          )}
                          {(step.flags ?? []).length > 0 && (
                            <div className="flex flex-wrap gap-1.5">
                              {(step.flags ?? []).map((f) => (
                                <Badge key={f} variant="contradicted">{f}</Badge>
                              ))}
                            </div>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })()}
        </CardContent>
      </Card>

      {/* Temporal Policy Simulator & Version Comparison */}
      {canResolve && (
        <Card>
          <CardHeader>
            <CardTitle>Time-Travel Policy Resolution &amp; Date Comparison</CardTitle>
            <CardDescription>
              Evaluate effective obligations as of a historical date and optionally compare against a second date
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
              <Input
                value={entity}
                onChange={(e) => setEntity(e.target.value)}
                placeholder="Actor / Entity (e.g. employees)"
              />
              <Input
                value={attribute}
                onChange={(e) => setAttribute(e.target.value)}
                placeholder="Attribute (e.g. annual_leave)"
              />
              <Input
                value={clauseId}
                onChange={(e) => setClauseId(e.target.value)}
                placeholder="Clause ID (optional)"
              />
              <Input
                type="date"
                value={asOfDate}
                onChange={(e) => setAsOfDate(e.target.value)}
                title="Primary as-of date"
                aria-label="Primary as-of date"
              />
              <Input
                type="date"
                value={compareDateB}
                onChange={(e) => setCompareDateB(e.target.value)}
                title="Optional second date for comparison"
                aria-label="Comparison date B"
              />
              <Select
                value={targetDocId}
                onChange={(e) => setTargetDocId(e.target.value)}
                aria-label="Target Document"
              >
                <option value="">All Documents</option>
                {(docsQuery.data?.items ?? []).map((doc) => (
                  <option key={doc.document_id} value={doc.document_id}>
                    {doc.filename}
                  </option>
                ))}
              </Select>
            </div>

            <Button
              disabled={!entity.trim() || !attribute.trim() || !asOfDate || resolveMutation.isPending}
              onClick={() => resolveMutation.mutate()}
            >
              <Clock className="h-4 w-4" />
              {resolveMutation.isPending ? "Resolving..." : compareDateB ? "Resolve & Compare Dates" : "Resolve Policy State"}
            </Button>

            {errMsg && <ErrorBanner error={new Error(errMsg)} />}

            {resolveMutation.data && (
              <div className="grid gap-4 lg:grid-cols-2 text-xs">
                {[resolveMutation.data.primary, resolveMutation.data.secondary]
                  .filter((r): r is NonNullable<typeof r> => Boolean(r))
                  .map((res, idx) => (
                    <div key={`${res.as_of_date}-${idx}`} className="rounded-lg border bg-muted/30 p-4 space-y-2.5">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-sm flex items-center gap-1.5">
                          <GitCompare className="h-3.5 w-3.5 text-[#AB6CE8]" /> State as of {res.as_of_date}
                        </span>
                        <StatusBadge value={res.resolved ? "VERIFIED" : "ABSTAINED"} />
                      </div>
                      <div className="text-base font-bold text-[#0F766E] dark:text-[#03FF5A]">
                        {res.effective_value !== null && res.effective_value !== undefined
                          ? `${String(res.effective_value)} ${res.unit || ""}`
                          : "Unresolved / Flagged"}
                      </div>
                      <p className="text-muted-foreground">{res.rationale}</p>
                      {(res.flags ?? []).length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {(res.flags ?? []).map((f) => (
                            <Badge key={f} variant="partial">{f}</Badge>
                          ))}
                        </div>
                      )}
                      {(res.lineage ?? []).length > 0 && (
                        <div className="border-t pt-2 space-y-1">
                          <div className="font-semibold">Resolution Trace</div>
                          {(res.lineage ?? []).map((step, i) => (
                            <div key={i} className="text-[11px] flex justify-between gap-2">
                              <span>
                                {step.operation} · {step.source_filename} ({step.clause_id || "Full"})
                              </span>
                              <span className="font-mono">
                                {String(step.value ?? "—")} {step.unit || ""} {step.applied ? "✓" : "✕"}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* Extracted Amendments Ledger */}
      <Card>
        <CardHeader>
          <CardTitle>Persisted Amendment Records ({amendmentsQuery.data?.total ?? 0})</CardTitle>
          <CardDescription>All extracted, validated, and flagged amendments in SQLite</CardDescription>
        </CardHeader>
        <CardContent>
          {amendmentsQuery.isLoading ? (
            <LoadingPanel />
          ) : amendmentsQuery.error ? (
            <ErrorBanner error={amendmentsQuery.error} />
          ) : !(amendmentsQuery.data?.items ?? []).length ? (
            <EmptyState title="No amendments extracted" description="Upload amendment documents to inspect supersession tracking." />
          ) : (
            <div className="space-y-3">
              {(amendmentsQuery.data?.items ?? []).map((am) => (
                <div key={am.amendment_id} className="rounded-lg border p-3.5 space-y-2 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant="violet">{am.operation}</Badge>
                      <span className="font-semibold">{am.amendment_filename}</span>
                      <span className="text-muted-foreground">→ {am.target_document_ref || "Unresolved Target"}</span>
                      <Badge variant="neutral">Scope: {am.scope}</Badge>
                      {am.target_clause && <Badge variant="cyan">Clause {am.target_clause}</Badge>}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {am.flags.length === 0 ? (
                        <StatusBadge value="VERIFIED" />
                      ) : (
                        am.flags.map((f) => <Badge key={f} variant="partial">{f}</Badge>)
                      )}
                    </div>
                  </div>
                  <p className="text-muted-foreground italic">“{am.source_reference}”</p>
                  <div className="flex flex-wrap gap-4 text-[11px] text-muted-foreground">
                    <span>Effective: {am.effective_date || "MISSING"}</span>
                    <span>Expiry: {am.expiry_date || "None"}</span>
                    <span>
                      Value: {String(am.original_value ?? "—")} → {String(am.new_value ?? "—")} {am.unit || ""}
                    </span>
                    <span>Confidence: {Math.round(am.confidence * 100)}%</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
