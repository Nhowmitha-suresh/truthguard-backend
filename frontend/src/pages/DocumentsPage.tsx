import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArchiveRestore,
  ArrowUpDown,
  Download,
  FileWarning,
  Play,
  ShieldAlert,
  Upload,
} from "lucide-react";
import { apiClient, extractApiErrorMessage } from "@/lib/api";
import { documentsApi, relationshipsApi, reportsApi } from "@/services/api";
import { useAuth } from "@/contexts/AuthContext";
import { useNotifications } from "@/contexts/NotificationContext";
import { useDebounce } from "@/hooks/useDebounce";
import { formatBytes, formatDateTime } from "@/lib/utils";
import type { DocumentSummary, DocumentUploadResponse } from "@/types/api";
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

const ACCEPTED_EXT = [".pdf", ".docx", ".txt"];
const REJECTED_BINARY_EXT = [
  ".png",
  ".jpg",
  ".jpeg",
  ".gif",
  ".exe",
  ".dll",
  ".zip",
  ".rar",
  ".7z",
  ".xlsx",
  ".pptx",
];

export function DocumentsPage() {
  const queryClient = useQueryClient();
  const { hasRole } = useAuth();
  const { notify } = useNotifications();
  const canMutate = hasRole("ADMIN", "ANALYST");

  const [searchInput, setSearchInput] = useState("");
  const debouncedSearch = useDebounce(searchInput, 250);
  const [docType, setDocType] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [minRank, setMinRank] = useState("");
  const [uploadedAfter, setUploadedAfter] = useState("");
  const [sortBy, setSortBy] = useState<"created_at" | "filename" | "authority_rank" | "file_size_bytes">("created_at");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [includeArchived, setIncludeArchived] = useState(false);
  const [offset, setOffset] = useState(0);
  const pageSize = 20;

  const [autoProcess, setAutoProcess] = useState(true);
  const [dragActive, setDragActive] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [actionError, setActionError] = useState<string | null>(null);
  const [uploadNotice, setUploadNotice] = useState<{
    tone: "warning" | "success";
    title: string;
    message: string;
  } | null>(null);
  const [bulkStatus, setBulkStatus] = useState<string | null>(null);

  const docsQuery = useQuery({
    queryKey: [
      "documents",
      {
        search: debouncedSearch,
        docType,
        statusFilter,
        sortBy,
        sortOrder,
        includeArchived,
        offset,
      },
    ],
    queryFn: ({ signal }) =>
      documentsApi.list(
        {
          offset,
          limit: pageSize,
          search: debouncedSearch.trim() || undefined,
          document_type: docType || undefined,
          status: statusFilter || undefined,
          sort_by: sortBy,
          sort_order: sortOrder,
          include_archived: includeArchived,
        },
        signal
      ),
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      const hasInFlight = items.some(
        (d) => d.status === "PENDING" || d.status === "PROCESSING"
      );
      return hasInFlight ? 2000 : false;
    },
  });

  const conflictsQuery = useQuery({
    queryKey: ["document-conflict-counts"],
    queryFn: ({ signal }) => relationshipsApi.list({ limit: 100 }, signal),
  });

  const analyzeMutation = useMutation({
    mutationFn: () => relationshipsApi.analyze(),
    onSuccess: (res) => {
      notify({
        title: "Cross-document analysis complete",
        message: `${res.total} persisted semantic relationship(s) across corpus.`,
        tone: "success",
      });
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
      void queryClient.invalidateQueries({ queryKey: ["document-conflict-counts"] });
      void queryClient.invalidateQueries({ queryKey: ["conflict-rels"] });
      void queryClient.invalidateQueries({ queryKey: ["knowledge-graph"] });
    },
    onError: (err) => setActionError(extractApiErrorMessage(err)),
  });

  const conflictCountByDoc = useMemo(() => {
    const counts = new Map<string, number>();
    const seenPairs = new Set<string>();
    (conflictsQuery.data?.items ?? []).forEach((rel) => {
      if (rel.relationship_type !== "CONTRADICTS" && rel.relationship_type !== "TEMPORALLY_CONFLICTS") {
        return;
      }
      const src =
        rel.resolved_source_document_id ||
        rel.source_document_id ||
        (rel.metadata?.source_document_id as string | undefined) ||
        null;
      const tgt =
        rel.resolved_target_document_id ||
        rel.target_document_id ||
        (rel.metadata?.target_document_id as string | undefined) ||
        null;
      const pairKey = `${rel.relationship_type}:${src || ""}:${tgt || ""}`;
      if (seenPairs.has(pairKey)) return;
      seenPairs.add(pairKey);
      if (src) counts.set(src, (counts.get(src) ?? 0) + 1);
      if (tgt && tgt !== src) counts.set(tgt, (counts.get(tgt) ?? 0) + 1);
    });
    return counts;
  }, [conflictsQuery.data]);

  const filteredDocs = useMemo(() => {
    const items = docsQuery.data?.items ?? [];
    return items.filter((doc) => {
      if (minRank && doc.authority_rank < Number(minRank)) return false;
      if (uploadedAfter && doc.created_at.slice(0, 10) < uploadedAfter) return false;
      return true;
    });
  }, [docsQuery.data, minRank, uploadedAfter]);

  const validateAndQueueFiles = (files: File[]) => {
    const invalid = files.filter((f) => {
      const lower = f.name.toLowerCase();
      if (ACCEPTED_EXT.some((ext) => lower.endsWith(ext))) return false;
      // Allow extensionless files so backend content-based magic-byte detection can identify them,
      // while rejecting known binary/unsupported extensions immediately.
      if (!lower.includes(".")) return false;
      return REJECTED_BINARY_EXT.some((ext) => lower.endsWith(ext)) || !lower.endsWith(".md");
    });
    if (invalid.length > 0) {
      setActionError(
        `Unsupported format(s): ${invalid.map((f) => f.name).join(", ")}. Backend accepts only PDF, DOCX, and TXT.`
      );
      return;
    }
    setActionError(null);
    setSelectedFiles(files);
  };

  const uploadMutation = useMutation({
    mutationFn: async (files: File[]) => {
      const formData = new FormData();
      files.forEach((f) => formData.append("files", f));
      const res = await apiClient.post(
        `/api/v1/documents/upload?auto_process=${autoProcess}`,
        formData,
        {
          onUploadProgress: (evt) => {
            if (evt.total) {
              setUploadProgress(Math.round((evt.loaded / evt.total) * 100));
            }
          },
        }
      );
      return res.data as DocumentUploadResponse;
    },
    onSuccess: (res) => {
      setSelectedFiles([]);
      setUploadProgress(null);
      setActionError(null);
      const dupItems = res.items.filter((i) => i.status !== "FAILED" && i.is_duplicate);
      const dupes = res.duplicate_count ?? dupItems.length;
      const newlyIngested = res.items.filter(
        (i) => i.status !== "FAILED" && !i.is_duplicate
      ).length;
      const wfs = res.items.filter((i) => Boolean(i.workflow_id)).length;
      const pendingEmb = res.items.filter(
        (i) => i.status !== "FAILED" && !i.is_duplicate && i.embedding_status === "PENDING"
      ).length;
      const degradedEmb = res.items.filter(
        (i) =>
          i.status !== "FAILED" &&
          !i.is_duplicate &&
          (i.embedding_status === "DEGRADED" || i.embedding_status === "UNAVAILABLE")
      ).length;
      const tone: "warning" | "success" =
        dupes > 0 || res.failed_count > 0 || degradedEmb > 0 ? "warning" : "success";
      const dupNames = dupItems.map((i) => i.filename).join(", ");
      const embNote =
        pendingEmb > 0
          ? ` · ${pendingEmb} vector indexing queued`
          : degradedEmb > 0
            ? ` · ${degradedEmb} lexical-only (embeddings unavailable)`
            : "";
      const failedItems = res.items.filter((i) => i.status === "FAILED");
      const failedSummary = failedItems
        .map((i) => `${i.filename}: ${i.error_message || "Ingestion failed"}`)
        .join("; ");
      const title =
        res.failed_count > 0 && newlyIngested === 0 && dupes === 0
          ? `Upload failed (${res.failed_count} unsupported or corrupted file(s))`
          : res.failed_count > 0
            ? `Partially processed: ${newlyIngested} queued, ${res.failed_count} failed`
            : dupes > 0 && newlyIngested === 0
              ? `Duplicate upload skipped (${dupes})`
              : dupes > 0
                ? `Ingested ${newlyIngested} new document(s); ${dupes} duplicate(s) skipped`
                : `Queued ${newlyIngested} document(s) for processing`;
      const message =
        res.failed_count > 0
          ? `${newlyIngested} queued · ${dupes} duplicate(s) · ${res.failed_count} failed (${failedSummary})${embNote}`
          : dupes > 0
            ? `${newlyIngested} newly ingested · ${dupes} duplicate skipped (${dupNames}) · ${res.failed_count} failed · ${wfs} workflow(s) started${embNote}`
            : `${newlyIngested} newly ingested · ${res.failed_count} failed · 0 duplicate(s) · ${wfs} pipeline(s) started${embNote}`;
      setUploadNotice(dupes > 0 || res.failed_count > 0 ? { tone: "warning", title, message } : null);
      notify({
        title,
        message,
        tone,
      });
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
      void queryClient.invalidateQueries({ queryKey: ["workflows"] });
    },
    onError: (err) => {
      setUploadProgress(null);
      setActionError(extractApiErrorMessage(err));
    },
  });

  const archiveMutation = useMutation({
    mutationFn: ({ id, archived }: { id: string; archived: boolean }) =>
      documentsApi.setArchive(id, archived),
    onSuccess: (_res, vars) => {
      notify({
        title: vars.archived ? "Document archived" : "Document restored",
        tone: "info",
      });
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
    },
    onError: (err) => setActionError(extractApiErrorMessage(err)),
  });

  const triggerPipelineMutation = useMutation({
    mutationFn: (docId: string) => documentsApi.processWorkflow(docId, true),
    onSuccess: () => {
      notify({ title: "Full pipeline queued", message: "Extraction, graph sync & verification running.", tone: "success" });
      void queryClient.invalidateQueries({ queryKey: ["workflows"] });
    },
    onError: (err) => setActionError(extractApiErrorMessage(err)),
  });

  const runBulkAction = async (kind: "process" | "archive" | "restore") => {
    if (!selectedDocIds.length) return;
    setActionError(null);
    let ok = 0;
    let fail = 0;
    for (let i = 0; i < selectedDocIds.length; i += 1) {
      const id = selectedDocIds[i];
      setBulkStatus(`Executing ${kind} (${i + 1}/${selectedDocIds.length})...`);
      try {
        if (kind === "process") await documentsApi.processWorkflow(id, true);
        if (kind === "archive") await documentsApi.setArchive(id, true);
        if (kind === "restore") await documentsApi.setArchive(id, false);
        ok += 1;
      } catch {
        fail += 1;
      }
    }
    setBulkStatus(null);
    setSelectedDocIds([]);
    notify({
      title: `Bulk ${kind} completed`,
      message: `${ok} succeeded, ${fail} failed`,
      tone: fail > 0 ? "warning" : "success",
    });
    void queryClient.invalidateQueries({ queryKey: ["documents"] });
    void queryClient.invalidateQueries({ queryKey: ["workflows"] });
  };

  const toggleSelectAll = (items: DocumentSummary[]) => {
    if (selectedDocIds.length === items.length) {
      setSelectedDocIds([]);
    } else {
      setSelectedDocIds(items.map((d) => d.document_id));
    }
  };

  const toggleSort = (field: typeof sortBy) => {
    if (sortBy === field) {
      setSortOrder((o) => (o === "desc" ? "asc" : "desc"));
    } else {
      setSortBy(field);
      setSortOrder("desc");
    }
    setOffset(0);
  };

  const total = docsQuery.data?.total ?? 0;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight">Document Intelligence</h1>
          <p className="text-xs sm:text-sm text-muted-foreground">
            Ingest policies, contracts, amendments, and supporting records with SHA-256 deduplication and injection checks
          </p>
        </div>
        <div className="text-xs text-muted-foreground">
          Accepted formats: <span className="font-mono font-semibold text-foreground">.pdf · .docx · .txt</span>
        </div>
      </div>

      {canMutate && (
        <Card>
          <CardHeader>
            <CardTitle>Document Upload &amp; Ingestion Pipeline</CardTitle>
            <CardDescription>
              Files are hash-verified, scanned for prompt injections, classified by authority tier, and queued for evidence &amp; claim extraction
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <label
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragActive(false);
                const files = Array.from(e.dataTransfer.files || []);
                if (files.length) validateAndQueueFiles(files);
              }}
              className={`flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-4 py-6 cursor-pointer transition-colors ${
                dragActive
                  ? "border-primary bg-primary/10"
                  : "border-border hover:border-primary/50 hover:bg-muted/30"
              }`}
            >
              <Upload className="h-6 w-6 text-[#AB6CE8] mb-2" />
              <span className="text-sm font-medium">
                {selectedFiles.length > 0
                  ? `${selectedFiles.length} file(s) ready for ingestion: ${selectedFiles.map((f) => f.name).join(", ")}`
                  : "Drag & drop PDF, DOCX, or TXT files here, or click to browse"}
              </span>
              <span className="text-[11px] text-muted-foreground mt-1">
                Duplicate SHA-256 files are detected automatically without corrupting history
              </span>
              <input
                type="file"
                multiple
                accept=".pdf,.docx,.txt"
                onChange={(e) => validateAndQueueFiles(Array.from(e.target.files || []))}
                className="hidden"
                aria-label="Choose documents to upload"
              />
            </label>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <label className="inline-flex items-center gap-2 text-xs cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoProcess}
                  onChange={(e) => setAutoProcess(e.target.checked)}
                  className="rounded border-input"
                />
                <span>Auto-trigger full intelligence pipeline (evidence → claims → amendments → graph → reasoning)</span>
              </label>
              <div className="flex items-center gap-2">
                {selectedFiles.length > 0 && (
                  <Button variant="ghost" size="sm" onClick={() => setSelectedFiles([])}>
                    Clear
                  </Button>
                )}
                <Button
                  disabled={selectedFiles.length === 0 || uploadMutation.isPending}
                  onClick={() => uploadMutation.mutate(selectedFiles)}
                >
                  <Upload className="h-4 w-4" />
                  {uploadMutation.isPending ? `Uploading ${uploadProgress ?? 0}%` : "Upload & Ingest"}
                </Button>
              </div>
            </div>

            {uploadProgress !== null && (
              <div className="h-1.5 w-full rounded-full bg-muted overflow-hidden">
                <div
                  className="h-full bg-[#03FF5A] transition-all"
                  style={{ width: `${uploadProgress}%` }}
                />
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {actionError && <ErrorBanner error={new Error(actionError)} />}
      {uploadNotice && (
        <div
          role="alert"
          data-testid="upload-warning-banner"
          className="flex items-start justify-between gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-xs text-amber-300"
        >
          <div className="flex items-start gap-2.5">
            <FileWarning className="h-4 w-4 shrink-0 text-amber-400 mt-0.5" />
            <div>
              <div className="font-semibold text-amber-200">{uploadNotice.title}</div>
              <div className="text-amber-300/90 mt-0.5">{uploadNotice.message}</div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setUploadNotice(null)}
            className="text-amber-300 hover:text-amber-100 font-medium"
          >
            Dismiss
          </button>
        </div>
      )}

      <Card>
        <CardHeader className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <CardTitle>Document Repository ({total})</CardTitle>
              <CardDescription>Server-paginated documents with authority hierarchy, claims, and conflict metrics</CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {canMutate && (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={analyzeMutation.isPending}
                  onClick={() => analyzeMutation.mutate()}
                >
                  <ShieldAlert className="h-3.5 w-3.5" />
                  {analyzeMutation.isPending ? "Analyzing..." : "Analyze Conflicts"}
                </Button>
              )}
              {canMutate && selectedDocIds.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 rounded-md border border-primary/35 bg-primary/10 px-3 py-1.5 text-xs">
                  <span className="font-semibold">{selectedDocIds.length} selected</span>
                  <Button size="sm" variant="outline" onClick={() => void runBulkAction("process")}>
                    <Play className="h-3.5 w-3.5" /> Process Selected
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => void runBulkAction("archive")}>
                    <Archive className="h-3.5 w-3.5" /> Archive
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => void runBulkAction("restore")}>
                    <ArchiveRestore className="h-3.5 w-3.5" /> Restore
                  </Button>
                </div>
              )}
            </div>
          </div>

          {bulkStatus && <div className="text-xs text-[#7E3AF2] dark:text-[#B299EB] font-medium">{bulkStatus}</div>}

          {(docsQuery.data?.items?.length ?? 0) > 0 && (() => {
            const setItems = docsQuery.data?.items ?? [];
            const completed = setItems.filter((d) => d.status === "COMPLETED").length;
            const processing = setItems.filter((d) => d.status === "PENDING" || d.status === "PROCESSING").length;
            const failed = setItems.filter((d) => d.status === "FAILED").length;
            const duplicates = setItems.filter((d) => Boolean(d.is_duplicate_of)).length;
            const totalChunks = setItems.reduce((acc, d) => acc + (d.chunk_count ?? 0), 0);
            const totalClaims = setItems.reduce((acc, d) => acc + (d.claim_count ?? 0), 0);
            const setLabel =
              processing > 0
                ? "Processing"
                : failed > 0 && completed > 0
                  ? "Partially Processed"
                  : failed > 0
                    ? "Failed"
                    : "Ready for Questions";
            return (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/70 bg-muted/30 px-3 py-2 text-xs">
                <div className="flex items-center gap-2">
                  <span className="font-semibold">Document Set:</span>
                  <Badge variant={processing > 0 || failed > 0 ? "partial" : "verified"}>{setLabel}</Badge>
                </div>
                <div className="flex flex-wrap items-center gap-3 text-muted-foreground tabular-nums">
                  <span>{setItems.length} docs</span>
                  <span>{completed} completed</span>
                  {processing > 0 && <span>{processing} processing</span>}
                  {failed > 0 && <span className="text-amber-500 font-medium">{failed} failed</span>}
                  {duplicates > 0 && <span>{duplicates} duplicates</span>}
                  <span>{totalChunks} chunks</span>
                  <span>{totalClaims} claims</span>
                </div>
              </div>
            );
          })()}

          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-6">
            <Input
              value={searchInput}
              onChange={(e) => {
                setSearchInput(e.target.value);
                setOffset(0);
              }}
              placeholder="Search filename..."
              className="lg:col-span-2"
            />
            <Select
              value={docType}
              onChange={(e) => {
                setDocType(e.target.value);
                setOffset(0);
              }}
              aria-label="Filter by document type"
            >
              <option value="">All Types</option>
              <option value="ORIGINAL_POLICY">ORIGINAL_POLICY</option>
              <option value="AMENDMENT">AMENDMENT</option>
              <option value="CONTRACT">CONTRACT</option>
              <option value="REGULATORY">REGULATORY</option>
              <option value="COMPLIANCE_REPORT">COMPLIANCE_REPORT</option>
              <option value="EMPLOYEE_RECORD">EMPLOYEE_RECORD</option>
              <option value="SUPPORTING_EVIDENCE">SUPPORTING_EVIDENCE</option>
              <option value="UNKNOWN">UNKNOWN</option>
            </Select>
            <Select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setOffset(0);
              }}
              aria-label="Filter by status"
            >
              <option value="">All Statuses</option>
              <option value="COMPLETED">COMPLETED</option>
              <option value="PROCESSING">PROCESSING</option>
              <option value="PENDING">PENDING</option>
              <option value="FAILED">FAILED</option>
            </Select>
            <Select
              value={minRank}
              onChange={(e) => setMinRank(e.target.value)}
              aria-label="Filter by authority level"
            >
              <option value="">Any Authority</option>
              <option value="70">Regulatory (≥ 70)</option>
              <option value="60">Amendment (≥ 60)</option>
              <option value="50">Policy (≥ 50)</option>
              <option value="40">Contract (≥ 40)</option>
              <option value="20">Employee / Report (≥ 20)</option>
            </Select>
            <div className="flex items-center gap-2">
              <Input
                type="date"
                value={uploadedAfter}
                onChange={(e) => setUploadedAfter(e.target.value)}
                title="Uploaded on or after"
                aria-label="Uploaded after date"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <label className="inline-flex items-center gap-2 text-muted-foreground cursor-pointer">
              <input
                type="checkbox"
                checked={includeArchived}
                onChange={(e) => {
                  setIncludeArchived(e.target.checked);
                  setOffset(0);
                }}
              />
              Include archived documents
            </label>
            <div className="flex items-center gap-1.5 text-muted-foreground">
              <span>Sort:</span>
              <button type="button" onClick={() => toggleSort("created_at")} className="inline-flex items-center gap-1 rounded px-2 py-1 hover:bg-accent">
                Date <ArrowUpDown className="h-3 w-3" />
              </button>
              <button type="button" onClick={() => toggleSort("filename")} className="inline-flex items-center gap-1 rounded px-2 py-1 hover:bg-accent">
                Name <ArrowUpDown className="h-3 w-3" />
              </button>
              <button type="button" onClick={() => toggleSort("authority_rank")} className="inline-flex items-center gap-1 rounded px-2 py-1 hover:bg-accent">
                Authority <ArrowUpDown className="h-3 w-3" />
              </button>
            </div>
          </div>
        </CardHeader>

        <CardContent>
          {docsQuery.isLoading ? (
            <LoadingPanel />
          ) : docsQuery.error ? (
            <ErrorBanner error={docsQuery.error} onRetry={() => void docsQuery.refetch()} />
          ) : !filteredDocs.length ? (
            <EmptyState
              title="No matching documents"
              description="Upload PDF, DOCX, or TXT files or broaden your filter criteria."
            />
          ) : (
            <div className="space-y-4">
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                      {canMutate && (
                        <th className="py-2.5 pr-2 w-8">
                          <input
                            type="checkbox"
                            checked={selectedDocIds.length === filteredDocs.length && filteredDocs.length > 0}
                            onChange={() => toggleSelectAll(filteredDocs)}
                            aria-label="Select all documents"
                          />
                        </th>
                      )}
                      <th className="py-2.5 pr-3">Document</th>
                      <th className="py-2.5 px-3">Type</th>
                      <th className="py-2.5 px-3">Authority</th>
                      <th className="py-2.5 px-3">Version</th>
                      <th className="py-2.5 px-3">Effective</th>
                      <th className="py-2.5 px-3">Uploaded</th>
                      <th className="py-2.5 px-3">Status</th>
                      <th className="py-2.5 px-3 text-right">Claims</th>
                      <th className="py-2.5 px-3 text-right">Conflicts</th>
                      <th className="py-2.5 pl-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/70">
                    {filteredDocs.map((doc) => {
                      const conflicts = Math.max(
                        doc.conflict_count ?? 0,
                        conflictCountByDoc.get(doc.document_id) ?? 0
                      );
                      const agreements = doc.agreement_count ?? 0;
                      const supersessions = doc.supersession_count ?? 0;
                      const duplicates = doc.duplicate_count ?? 0;
                      const temporal = doc.temporal_conflict_count ?? 0;
                      const checked = selectedDocIds.includes(doc.document_id);
                      return (
                        <tr key={doc.document_id} className="hover:bg-muted/30 transition-colors">
                          {canMutate && (
                            <td className="py-2.5 pr-2">
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() =>
                                  setSelectedDocIds((prev) =>
                                    prev.includes(doc.document_id)
                                      ? prev.filter((x) => x !== doc.document_id)
                                      : [...prev, doc.document_id]
                                  )
                                }
                                aria-label={`Select ${doc.filename}`}
                              />
                            </td>
                          )}
                          <td className="py-2.5 pr-3 max-w-[260px]">
                            <Link
                              to={`/documents/${doc.document_id}`}
                              className="font-semibold text-[#7E3AF2] dark:text-[#B299EB] hover:underline block truncate"
                            >
                              {doc.filename}
                            </Link>
                            <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-muted-foreground mt-0.5">
                              <span className="font-mono">{doc.document_id.slice(0, 8)}</span>
                              <span>· {doc.file_format.toUpperCase()}</span>
                              <span>· {formatBytes(doc.file_size_bytes)}</span>
                              {doc.injection_flagged && (
                                <Badge variant="contradicted" className="py-0 text-[9px]">
                                  <ShieldAlert className="h-2.5 w-2.5" /> INJECTION
                                </Badge>
                              )}
                              {doc.is_duplicate_of && (
                                <Badge variant="partial" className="py-0 text-[9px]">
                                  <FileWarning className="h-2.5 w-2.5" /> DUPLICATE
                                </Badge>
                              )}
                            </div>
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px]">{doc.document_type}</td>
                          <td className="py-2.5 px-3 tabular-nums font-medium">
                            {doc.authority_rank}
                          </td>
                          <td className="py-2.5 px-3">{doc.version_label}</td>
                          <td className="py-2.5 px-3 tabular-nums">{doc.effective_date || "—"}</td>
                          <td className="py-2.5 px-3 text-muted-foreground whitespace-nowrap">
                            {formatDateTime(doc.created_at)}
                          </td>
                          <td className="py-2.5 px-3">
                            <StatusBadge value={doc.status} />
                          </td>
                          <td className="py-2.5 px-3 text-right tabular-nums font-medium">
                            {doc.claim_count}
                          </td>
                          <td className="py-2.5 px-3 text-right tabular-nums">
                            <div className="flex flex-col items-end gap-0.5">
                              {conflicts > 0 ? (
                                <Badge variant="contradicted">{conflicts}</Badge>
                              ) : (
                                <span className="text-muted-foreground">0</span>
                              )}
                              {(agreements > 0 || supersessions > 0 || duplicates > 0 || temporal > 0) && (
                                <span className="text-[10px] text-muted-foreground whitespace-nowrap">
                                  {agreements > 0 ? `✓${agreements} ` : ""}
                                  {supersessions > 0 ? `↻${supersessions} ` : ""}
                                  {duplicates > 0 ? `≡${duplicates} ` : ""}
                                  {temporal > 0 ? `⏱${temporal}` : ""}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="py-2.5 pl-3">
                            <div className="flex items-center justify-end gap-1">
                              {canMutate && (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  onClick={() => triggerPipelineMutation.mutate(doc.document_id)}
                                  title="Run full pipeline"
                                >
                                  <Play className="h-3.5 w-3.5" />
                                </Button>
                              )}
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() =>
                                  void reportsApi.downloadReport("documents", doc.document_id, "pdf")
                                }
                                title="Export PDF dossier"
                              >
                                <Download className="h-3.5 w-3.5" />
                              </Button>
                              {canMutate && (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  onClick={() =>
                                    archiveMutation.mutate({
                                      id: doc.document_id,
                                      archived: !doc.is_archived,
                                    })
                                  }
                                  title={doc.is_archived ? "Restore document" : "Archive document"}
                                >
                                  {doc.is_archived ? (
                                    <ArchiveRestore className="h-3.5 w-3.5" />
                                  ) : (
                                    <Archive className="h-3.5 w-3.5" />
                                  )}
                                </Button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {total > pageSize && (
                <div className="flex items-center justify-between border-t pt-3 text-xs">
                  <span className="text-muted-foreground">
                    Showing {offset + 1}–{Math.min(offset + pageSize, total)} of {total}
                  </span>
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={offset === 0}
                      onClick={() => setOffset(Math.max(0, offset - pageSize))}
                    >
                      Previous
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={offset + pageSize >= total}
                      onClick={() => setOffset(offset + pageSize)}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
