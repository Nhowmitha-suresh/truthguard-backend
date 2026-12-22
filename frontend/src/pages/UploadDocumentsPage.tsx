import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CloudUpload, FileWarning, Files, ShieldAlert } from "lucide-react";
import { apiClient, extractApiErrorMessage } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { useNotifications } from "@/contexts/NotificationContext";
import { formatBytes } from "@/lib/utils";
import type { DocumentUploadResponse } from "@/types/api";
import { Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/primitives";

const ACCEPTED_EXT = [".pdf", ".docx", ".txt"];

function simpleStatusLabel(status: string, isDuplicate: boolean): string {
  if (isDuplicate) return "Duplicate Skipped";
  const up = status.toUpperCase();
  if (up === "COMPLETED") return "Ready";
  if (up === "FAILED") return "Failed";
  if (up === "PROCESSING" || up === "PENDING") return "Processing";
  return "Uploaded";
}

export function UploadDocumentsPage() {
  const queryClient = useQueryClient();
  const { user, hasRole } = useAuth();
  const { notify } = useNotifications();
  const canMutate = hasRole("ADMIN", "ANALYST");

  const [dragActive, setDragActive] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<DocumentUploadResponse | null>(null);

  const addFiles = (incoming: FileList | File[]) => {
    setErrorMsg(null);
    const next: File[] = [];
    const rejected: string[] = [];
    Array.from(incoming).forEach((file) => {
      const lower = file.name.toLowerCase();
      const valid = ACCEPTED_EXT.some((ext) => lower.endsWith(ext));
      if (!valid) {
        rejected.push(file.name);
      } else {
        next.push(file);
      }
    });
    if (rejected.length > 0) {
      setErrorMsg(`Unsupported file format: ${rejected.join(", ")}. Allowed formats: PDF, DOCX, TXT.`);
    }
    if (next.length > 0) {
      setSelectedFiles((prev) => {
        const seen = new Set(prev.map((f) => `${f.name}:${f.size}`));
        return [...prev, ...next.filter((f) => !seen.has(`${f.name}:${f.size}`))];
      });
    }
  };

  const uploadMutation = useMutation({
    mutationFn: async (files: File[]) => {
      const formData = new FormData();
      files.forEach((f) => formData.append("files", f));
      const res = await apiClient.post<DocumentUploadResponse>(
        "/api/v1/documents/upload?auto_process=true",
        formData,
        {
          headers: { "Content-Type": "multipart/form-data" },
          onUploadProgress: (evt) => {
            if (evt.total) {
              setUploadProgress(Math.round((evt.loaded / evt.total) * 100));
            }
          },
        }
      );
      return res.data;
    },
    onSuccess: (data) => {
      setUploadProgress(null);
      setSelectedFiles([]);
      setResult(data);
      const dupCount =
        typeof data.duplicate_count === "number"
          ? data.duplicate_count
          : data.items.filter((i) => i.is_duplicate).length;
      if (dupCount > 0 && data.uploaded_count === 0) {
        notify({
          title: "Duplicate Document Detected",
          message: `${dupCount} duplicate file(s) already exist in TruthGuard.`,
          tone: "warning",
        });
      } else {
        notify({
          title: "Upload Complete",
          message: `${data.uploaded_count} uploaded, ${dupCount} duplicate, ${data.failed_count} failed.`,
          tone: data.failed_count > 0 ? "warning" : "success",
        });
      }
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    },
    onError: (err) => {
      setUploadProgress(null);
      setErrorMsg(extractApiErrorMessage(err));
    },
  });

  const duplicateCount = result
    ? typeof result.duplicate_count === "number"
      ? result.duplicate_count
      : result.items.filter((i) => i.is_duplicate).length
    : 0;

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center justify-between gap-2 text-lg">
            <span className="flex items-center gap-2">
              <CloudUpload className="h-5 w-5 text-[#AB6CE8]" />
              Permanent Knowledge Base Upload
            </span>
            {user?.role && (
              <Badge variant="neutral" className="text-[11px]">
                Role: {user.role}
              </Badge>
            )}
          </CardTitle>
          <CardDescription>
            Upload PDF, DOCX, or TXT policy documents into the shared Knowledge Base (ADMIN and ANALYST only). TruthGuard automatically checks for duplicates, extracts claims, and indexes evidence.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {!canMutate && (
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 shrink-0" />
                <span>
                  Permanent Knowledge Base uploads require ADMIN or ANALYST role. Your role ({user?.role ?? "VIEWER"}) can upload temporary documents inside Ask TruthGuard.
                </span>
              </div>
              <Link
                to="/ask"
                className="inline-flex items-center rounded-md border border-amber-400/50 bg-amber-400/15 px-2.5 py-1 font-medium text-amber-100 hover:bg-amber-400/25"
              >
                Open Ask TruthGuard Temporary Upload
              </Link>
            </div>
          )}

          {errorMsg && (
            <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive flex items-center gap-2">
              <FileWarning className="h-4 w-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          <div
            onDragOver={(e) => {
              e.preventDefault();
              if (canMutate) setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragActive(false);
              if (canMutate && e.dataTransfer.files?.length) {
                addFiles(e.dataTransfer.files);
              }
            }}
            className={`rounded-xl border-2 border-dashed p-8 text-center transition-colors ${
              dragActive
                ? "border-[#03FF5A] bg-[#03FF5A]/5"
                : "border-border hover:border-[#AB6CE8]/60 bg-muted/20"
            }`}
          >
            <CloudUpload className="h-8 w-8 mx-auto text-[#B299EB] mb-2" />
            <p className="text-sm font-medium text-foreground">
              Drag and drop PDF, DOCX, or TXT files here
            </p>
            <p className="text-xs text-muted-foreground mt-1">
              Supports multiple files at once
            </p>
            <div className="mt-4">
              <label className="inline-flex cursor-pointer items-center justify-center rounded-lg border border-[#AB6CE8]/40 bg-card px-4 py-2 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors">
                Choose Files
                <input
                  type="file"
                  multiple
                  accept=".pdf,.docx,.txt"
                  disabled={!canMutate}
                  className="sr-only"
                  onChange={(e) => {
                    if (e.target.files?.length) {
                      addFiles(e.target.files);
                    }
                    e.target.value = "";
                  }}
                />
              </label>
            </div>
          </div>

          {selectedFiles.length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-medium text-muted-foreground">
                Selected Files ({selectedFiles.length})
              </div>
              <div className="space-y-1.5 max-h-48 overflow-y-auto">
                {selectedFiles.map((f, idx) => (
                  <div
                    key={`${f.name}-${idx}`}
                    className="flex items-center justify-between rounded-lg border bg-card/60 px-3 py-2 text-xs"
                  >
                    <span className="truncate font-medium">{f.name}</span>
                    <div className="flex items-center gap-3 shrink-0">
                      <span className="text-muted-foreground">{formatBytes(f.size)}</span>
                      <button
                        type="button"
                        onClick={() =>
                          setSelectedFiles((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="text-muted-foreground hover:text-destructive"
                      >
                        Remove
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {uploadProgress !== null && (
            <div className="space-y-1">
              <div className="flex justify-between text-xs text-muted-foreground">
                <span>Uploading and starting ingestion...</span>
                <span>{uploadProgress}%</span>
              </div>
              <div className="h-2 w-full rounded-full bg-muted overflow-hidden">
                <div
                  className="h-full bg-[#03FF5A] transition-all"
                  style={{ width: `${uploadProgress}%` }}
                />
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <Link
              to="/documents"
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[#B299EB] hover:underline"
            >
              <Files className="h-3.5 w-3.5" />
              View My Documents
            </Link>
            <Button
              type="button"
              disabled={!canMutate || selectedFiles.length === 0 || uploadMutation.isPending}
              onClick={() => uploadMutation.mutate(selectedFiles)}
            >
              {uploadMutation.isPending ? "Uploading..." : `Upload ${selectedFiles.length || ""} Document${selectedFiles.length === 1 ? "" : "s"}`}
            </Button>
          </div>
        </CardContent>
      </Card>

      {result && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 text-[#03FF5A]" />
              Upload Summary
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="flex flex-wrap gap-2">
              <Badge variant="verified">Uploaded: {result.uploaded_count}</Badge>
              {duplicateCount > 0 && (
                <Badge variant="partial">Duplicates: {duplicateCount}</Badge>
              )}
              {result.failed_count > 0 && (
                <Badge variant="contradicted">Failed: {result.failed_count}</Badge>
              )}
            </div>

            {duplicateCount > 0 && (
              <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-amber-200">
                {duplicateCount} file(s) matched an existing document (SHA-256) and were skipped without creating duplicate records.
              </div>
            )}

            <div className="space-y-1.5">
              {result.items.map((item, idx) => (
                <div
                  key={`${item.filename}-${idx}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border bg-card/50 px-3 py-2"
                >
                  <span className="font-medium truncate">{item.filename}</span>
                  <div className="flex items-center gap-2">
                    <Badge
                      variant={
                        item.is_duplicate
                          ? "partial"
                          : item.status.toUpperCase() === "FAILED"
                            ? "contradicted"
                            : "verified"
                      }
                    >
                      {simpleStatusLabel(item.status, item.is_duplicate)}
                    </Badge>
                    {item.document_id && (
                      <Link
                        to={`/documents/${item.document_id}`}
                        className="text-[#B299EB] hover:underline"
                      >
                        Open
                      </Link>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
