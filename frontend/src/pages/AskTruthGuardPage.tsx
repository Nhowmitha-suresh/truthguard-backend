import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bot,
  Calendar,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  FileUp,
  GitCompare,
  Lock,
  MessageSquareText,
  Pencil,
  Plus,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { extractApiErrorMessage } from "@/lib/api";
import { documentsApi, llmApi, tempSessionsApi } from "@/services/api";
import { useNotifications } from "@/contexts/NotificationContext";
import { InlineKnowledgeGraph } from "@/components/InlineKnowledgeGraph";
import type {
  ChatConversationSummary,
  ChatDocumentVersionItem,
  GraphResponseSchema,
  LLMChatMessage,
  LLMChatResponse,
  RelatedClaimItem,
  TempSessionAskResponse,
  TempSessionCompareResponse,
  TempSessionConflictItem,
  TempSessionListResponse,
  TempSessionResponse,
  TempSessionSourceEvidenceItem,
} from "@/types/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Textarea,
} from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";
import { StatusBadge } from "@/components/StatusBadge";

const QUICK_PROMPTS = [
  "What policy limit or rule applies right now?",
  "Are there any conflicting values across these documents?",
  "Which provisions were amended or superseded?",
];

const CHAT_QUICK_PROMPTS = [
  "What is the maximum work-from-home allowance?",
  "Explain how Graph RAG works.",
  "Explain the architecture of TruthGuard.",
  "What is the difference between semantic search and keyword search?",
];

const ASK_SESSION_STORAGE_KEY = "truthguard_ask_active_session_id";
const ASK_CONVERSATION_STORAGE_KEY = "truthguard_ask_active_conversation_id";
const ASK_WORKSPACE_MODE_KEY = "truthguard_ask_workspace_mode";

const _HIGHLIGHT_REGEX =
  /(\b\d+(?:\.\d+)?\s*(?:%|days?(?:\s+per\s+week)?|weeks?|months?|years?|hours?|km|kilometers?|calendar\s+days?)\b|\b(?:20\d{2}-\d{2}-\d{2}|(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+20\d{2})\b|\b(?:Monday[\u2013-]Thursday|Mon[\u2013-]Thu|Tuesday,\s*Wednesday,\s*and\s*Thursday)\b|\b(?:must|required|cannot|not\s+applicable|only\s+if|unless|upon\s+written\s+approval|written\s+CTO\s+approval|full-time|fulltime|exception|draft)\b)/gi;

function renderHighlightedAnswer(text: string) {
  const parts = text.split(_HIGHLIGHT_REGEX);
  return parts.map((part, idx) => {
    if (!part) return null;
    if (idx % 2 === 1) {
      const low = part.toLowerCase();
      const isWarning =
        low.includes("cannot") || low.includes("not ") || low.includes("draft") || low.includes("exception");
      return (
        <span
          key={idx}
          className={
            isWarning
              ? "font-semibold text-amber-300 bg-amber-500/10 px-1 rounded"
              : "font-semibold text-[#03FF5A] bg-[#03FF5A]/10 px-1 rounded"
          }
        >
          {part}
        </span>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

function getSimplePolicyStatus(msg: ChatTurn): {
  label: "Supported" | "Contradicted" | "Unresolved";
  variant: "verified" | "contradicted" | "partial";
} {
  if (msg.classification === "CONTRADICTED") {
    return { label: "Contradicted", variant: "contradicted" };
  }
  if (
    msg.mode_used === "POLICY_KB_ABSTAINED" ||
    msg.classification === "UNRESOLVED" ||
    msg.classification === "INSUFFICIENT_EVIDENCE" ||
    msg.classification === "TEMPORALLY_INVALID"
  ) {
    return { label: "Unresolved", variant: "partial" };
  }
  return { label: "Supported", variant: "verified" };
}

const EVIDENCE_GROUP_LABELS: Record<string, string> = {
  GOVERNING_RULE: "Governing Rules",
  APPLICABLE_AMENDMENTS: "Applicable Amendments",
  CONDITIONAL_EXCEPTIONS: "Conditional Exceptions",
  CONFLICTING_EVIDENCE: "Conflicting Evidence",
  SUPPORTING_CONTEXT: "Supporting Context",
};

function groupEvidenceByRole(items: TempSessionSourceEvidenceItem[]) {
  const groups = new Map<string, TempSessionSourceEvidenceItem[]>();
  for (const item of items) {
    const key = item.evidence_group || "SUPPORTING_CONTEXT";
    const bucket = groups.get(key) || [];
    bucket.push(item);
    groups.set(key, bucket);
  }
  const order = [
    "GOVERNING_RULE",
    "APPLICABLE_AMENDMENTS",
    "CONDITIONAL_EXCEPTIONS",
    "CONFLICTING_EVIDENCE",
    "SUPPORTING_CONTEXT",
  ];
  return order
    .filter((k) => (groups.get(k)?.length ?? 0) > 0)
    .map((k) => ({
      key: k,
      label: EVIDENCE_GROUP_LABELS[k] || k,
      items: groups.get(k) || [],
    }));
}

function renderStructuredAnalysisPanel(
  sa: NonNullable<TempSessionAskResponse["structured_analysis"]>,
) {
  const hasAny =
    Boolean(sa.general_rule) ||
    Boolean(sa.potential_exception) ||
    (sa.satisfied_conditions?.length ?? 0) > 0 ||
    (sa.confirmed_attributes?.length ?? 0) > 0 ||
    (sa.not_satisfied_conditions?.length ?? 0) > 0 ||
    (sa.unknown_attributes?.length ?? 0) > 0;
  if (!hasAny) return null;
  const excLabel =
    sa.exception_status === "NOT_APPLICABLE"
      ? "NOT APPLICABLE"
      : sa.exception_status === "APPLICABLE"
        ? "SATISFIED"
        : sa.exception_status === "UNRESOLVED"
          ? "UNKNOWN"
          : null;
  return (
    <div className="space-y-2 rounded-lg border border-[#AB6CE8]/25 bg-background/40 p-2.5 text-[11px]">
      {sa.general_rule && (
        <div className="flex flex-wrap items-start gap-1.5">
          <span className="rounded border border-[#03FF5A]/30 bg-[#03FF5A]/10 px-1.5 py-0.5 text-[10px] font-semibold text-[#03FF5A]">
            VERIFIED POLICY
          </span>
          <span className="font-semibold text-[#67B8A1]">General Policy Rule: </span>
          <span className="text-foreground">{sa.general_rule}</span>
        </div>
      )}
      {(sa.satisfied_conditions?.length ?? 0) > 0 && (
        <div className="flex flex-wrap gap-1.5 items-center">
          <span className="font-semibold text-muted-foreground">Satisfied Conditions:</span>
          {sa.satisfied_conditions!.map((cond) => (
            <span
              key={cond}
              className="rounded border border-[#03FF5A]/35 bg-[#03FF5A]/10 px-1.5 py-0.5 text-[#03FF5A]"
            >
              SATISFIED · {cond}
            </span>
          ))}
        </div>
      )}
      {(sa.confirmed_attributes?.length ?? 0) > 0 && (
        <div className="flex flex-wrap gap-1.5 items-center">
          <span className="font-semibold text-muted-foreground">Known Attributes:</span>
          {sa.confirmed_attributes!.map((attr) => (
            <span
              key={attr}
              className="rounded border border-[#67B8A1]/35 bg-[#67B8A1]/10 px-1.5 py-0.5 text-[#67B8A1]"
            >
              {attr}
            </span>
          ))}
        </div>
      )}
      {(sa.not_satisfied_conditions?.length ?? 0) > 0 && (
        <div className="flex flex-wrap gap-1.5 items-center">
          <span className="font-semibold text-muted-foreground">Not Applicable / Unmet:</span>
          {sa.not_satisfied_conditions!.map((cond) => (
            <span
              key={cond}
              className="rounded border border-border bg-muted/40 px-1.5 py-0.5 text-muted-foreground"
            >
              NOT APPLICABLE · {cond}
            </span>
          ))}
        </div>
      )}
      {sa.potential_exception && (
        <div className="flex flex-wrap items-start gap-1.5">
          {excLabel && (
            <span
              className={
                excLabel === "SATISFIED"
                  ? "rounded border border-[#03FF5A]/30 bg-[#03FF5A]/10 px-1.5 py-0.5 text-[10px] font-semibold text-[#03FF5A]"
                  : excLabel === "NOT APPLICABLE"
                    ? "rounded border border-border bg-muted/40 px-1.5 py-0.5 text-[10px] font-semibold text-muted-foreground"
                    : "rounded border border-amber-500/35 bg-amber-500/10 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300"
              }
            >
              {excLabel}
            </span>
          )}
          <span className="font-semibold text-amber-300">Conditional Exception: </span>
          <span className="text-foreground">{sa.potential_exception}</span>
        </div>
      )}
      {(sa.unknown_attributes?.length ?? 0) > 0 && (
        <div className="flex flex-wrap gap-1.5 items-center">
          <span className="font-semibold text-muted-foreground">Unknown (Confirmation Needed):</span>
          {sa.unknown_attributes!.map((attr) => (
            <span
              key={attr}
              className="rounded border border-amber-500/35 bg-amber-500/10 px-1.5 py-0.5 text-amber-300"
            >
              UNKNOWN · {attr}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function formatResponseTime(ms: number | null | undefined): string | null {
  if (typeof ms !== "number" || Number.isNaN(ms) || ms < 0) return null;
  return `${(ms / 1000).toFixed(2)} s`;
}

interface ChatTurn extends LLMChatMessage {
  id: string;
  provider?: string;
  model?: string;
  is_deterministic?: boolean;
  latency_ms?: number;
  response_time_ms?: number | null;
  mode_used?: "GENERAL_CHAT" | "POLICY_KB_GROUNDED" | "POLICY_KB_ABSTAINED";
  classification?: string | null;
  abstention_reason?: string | null;
  as_of_date?: string | null;
  citations?: TempSessionSourceEvidenceItem[];
  detected_conflicts?: TempSessionConflictItem[];
  decision?: string | null;
  answer_completeness?: "VERIFIED" | "PARTIALLY_VERIFIED" | "UNRESOLVED" | "CONTRADICTED" | null;
  short_answer?: string | null;
  detailed_explanation?: string | null;
  structured_analysis?: LLMChatResponse["structured_analysis"];
  selected_document_ids?: string[];
  related_claims?: RelatedClaimItem[];
  document_versions?: ChatDocumentVersionItem[];
  inline_graph?: GraphResponseSchema | null;
}

export function AskTruthGuardPage() {
  const queryClient = useQueryClient();
  const { notify } = useNotifications();
  const [workspaceMode, setWorkspaceMode] = useState<"document" | "chat">("chat");
  const hydratedConvIdRef = useRef<string>("");
  const failedSessionIdsRef = useRef<Set<string>>(new Set());
  const [activeConversationId, setActiveConversationId] = useState<string>(() => {
    try {
      return window.sessionStorage.getItem(ASK_CONVERSATION_STORAGE_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const [expandedEvidenceIds, setExpandedEvidenceIds] = useState<Record<string, boolean>>({});
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [historySearch, setHistorySearch] = useState("");
  const [chatInput, setChatInput] = useState("");
  const [chatMessages, setChatMessages] = useState<ChatTurn[]>([]);
  const [chatError, setChatError] = useState<string | null>(null);
  const [lastFailedPrompt, setLastFailedPrompt] = useState<string | null>(null);
  const [selectedLibraryDocIds, setSelectedLibraryDocIds] = useState<string[]>([]);
  const [showLibraryPicker, setShowLibraryPicker] = useState(false);
  const chatEndRef = useRef<HTMLDivElement | null>(null);
  const [activeSessionId, setActiveSessionId] = useState<string>(() => {
    try {
      return window.sessionStorage.getItem(ASK_SESSION_STORAGE_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const [question, setQuestion] = useState("");
  const [asOfDate, setAsOfDate] = useState("");
  const [showTrace, setShowTrace] = useState(false);
  const [showEvidence, setShowEvidence] = useState(false);
  const [showSessionArtifacts, setShowSessionArtifacts] = useState(false);
  const [askResult, setAskResult] = useState<TempSessionAskResponse | null>(null);
  const [compareResult, setCompareResult] = useState<TempSessionCompareResponse | null>(null);
  const [validationMsg, setValidationMsg] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [lastUploadReport, setLastUploadReport] = useState<string | null>(null);

  useEffect(() => {
    try {
      if (activeSessionId) {
        window.sessionStorage.setItem(ASK_SESSION_STORAGE_KEY, activeSessionId);
      } else {
        window.sessionStorage.removeItem(ASK_SESSION_STORAGE_KEY);
      }
    } catch {
      // Ignore storage errors in restricted environments
    }
  }, [activeSessionId]);

  useEffect(() => {
    try {
      window.sessionStorage.setItem(ASK_WORKSPACE_MODE_KEY, workspaceMode);
    } catch {
      // Ignore storage errors in restricted environments
    }
  }, [workspaceMode]);

  useEffect(() => {
    try {
      if (activeConversationId) {
        window.sessionStorage.setItem(ASK_CONVERSATION_STORAGE_KEY, activeConversationId);
      } else {
        window.sessionStorage.removeItem(ASK_CONVERSATION_STORAGE_KEY);
      }
    } catch {
      // Ignore storage errors in restricted environments
    }
  }, [activeConversationId]);

  const llmStatusQuery = useQuery({
    queryKey: ["llm-provider-status"],
    queryFn: ({ signal }) => llmApi.status(signal),
    retry: false,
  });

  const authorizedDocsQuery = useQuery({
    queryKey: ["authorized-library-documents"],
    queryFn: ({ signal }) => documentsApi.list({ limit: 100 }, signal),
    retry: false,
  });

  const conversationsQuery = useQuery({
    queryKey: ["llm-conversations"],
    queryFn: ({ signal }) => llmApi.listConversations(signal),
    retry: false,
  });

  const conversationDetailQuery = useQuery({
    queryKey: ["llm-conversation-detail", activeConversationId],
    queryFn: ({ signal }) => llmApi.getConversation(activeConversationId, signal),
    enabled: Boolean(activeConversationId),
    retry: false,
  });

  useEffect(() => {
    if (!activeConversationId || !conversationDetailQuery.data) return;
    if (hydratedConvIdRef.current === activeConversationId) return;
    hydratedConvIdRef.current = activeConversationId;
    const loaded: ChatTurn[] = conversationDetailQuery.data.messages.map((m) => {
      const meta = (m.metadata ?? {}) as Record<string, unknown>;
      return {
        id: m.message_id,
        role: m.role,
        content: m.content,
        provider: typeof meta.provider === "string" ? meta.provider : undefined,
        model: typeof meta.model === "string" ? meta.model : undefined,
        is_deterministic:
          typeof meta.is_deterministic === "boolean" ? meta.is_deterministic : undefined,
        latency_ms: typeof meta.latency_ms === "number" ? meta.latency_ms : undefined,
        response_time_ms:
          typeof m.response_time_ms === "number"
            ? m.response_time_ms
            : typeof meta.response_time_ms === "number"
              ? meta.response_time_ms
              : typeof meta.latency_ms === "number"
                ? meta.latency_ms
                : null,
        mode_used:
          meta.mode_used === "GENERAL_CHAT" ||
          meta.mode_used === "POLICY_KB_GROUNDED" ||
          meta.mode_used === "POLICY_KB_ABSTAINED"
            ? meta.mode_used
            : undefined,
        classification: m.verification_status ?? null,
        abstention_reason: m.abstention_reason ?? null,
        as_of_date: typeof meta.as_of_date === "string" ? meta.as_of_date : null,
        citations: Array.isArray(m.citations) ? m.citations : [],
        detected_conflicts: Array.isArray(meta.detected_conflicts)
          ? (meta.detected_conflicts as TempSessionConflictItem[])
          : [],
        decision: typeof meta.decision === "string" ? meta.decision : null,
        short_answer: typeof meta.short_answer === "string" ? meta.short_answer : null,
        detailed_explanation:
          typeof meta.detailed_explanation === "string" ? meta.detailed_explanation : null,
      };
    });
    setChatMessages(loaded);
  }, [activeConversationId, conversationDetailQuery.data]);

  const renameConversationMutation = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      llmApi.renameConversation(id, title),
    onSuccess: () => {
      setRenamingId(null);
      setRenameDraft("");
      void queryClient.invalidateQueries({ queryKey: ["llm-conversations"] });
    },
  });

  const deleteConversationMutation = useMutation({
    mutationFn: (conversationId: string) => llmApi.deleteConversation(conversationId),
    onSuccess: (_data, deletedId) => {
      setConfirmDeleteId(null);
      if (activeConversationId === deletedId) {
        setActiveConversationId("");
        setChatMessages([]);
      }
      void queryClient.invalidateQueries({ queryKey: ["llm-conversations"] });
    },
  });

  const chatMutation = useMutation({
    mutationFn: (messages: LLMChatMessage[]) =>
      llmApi.chat({
        messages,
        as_of_date: asOfDate || null,
        session_id: activeSessionId || null,
        conversation_id: activeConversationId || null,
        selected_document_ids:
          selectedLibraryDocIds.length > 0 ? selectedLibraryDocIds : null,
      }),
    onSuccess: (res: LLMChatResponse) => {
      setChatError(null);
      setLastFailedPrompt(null);
      if (res.conversation_id && res.conversation_id !== activeConversationId) {
        hydratedConvIdRef.current = res.conversation_id;
        setActiveConversationId(res.conversation_id);
      }
      setChatMessages((prev) => [
        ...prev,
        {
          id: res.message_id || `assistant-${Date.now()}`,
          role: "assistant",
          content: res.reply,
          provider: res.provider,
          model: res.model,
          is_deterministic: res.is_deterministic,
          latency_ms: res.latency_ms,
          response_time_ms: res.response_time_ms ?? res.latency_ms ?? null,
          mode_used: res.mode_used,
          classification: res.classification,
          abstention_reason: res.abstention_reason,
          as_of_date: res.as_of_date,
          citations: res.citations,
          detected_conflicts: res.detected_conflicts,
          decision: res.decision,
          answer_completeness: res.answer_completeness,
          short_answer: res.short_answer,
          detailed_explanation: res.detailed_explanation,
          structured_analysis: res.structured_analysis,
          selected_document_ids: res.selected_document_ids,
          related_claims: res.related_claims,
          document_versions: res.document_versions,
          inline_graph: res.inline_graph,
        },
      ]);
      void queryClient.invalidateQueries({ queryKey: ["llm-conversations"] });
      void llmStatusQuery.refetch();
    },
    onError: (err) => {
      console.error("[AskTruthGuard] General AI Chat failed:", err);
      setChatError(extractApiErrorMessage(err));
      void llmStatusQuery.refetch();
    },
  });

  useEffect(() => {
    if (typeof chatEndRef.current?.scrollIntoView === "function") {
      chatEndRef.current.scrollIntoView({ behavior: "smooth" });
    }
  }, [chatMessages, chatMutation.isPending]);

  function sendChatMessage(rawText?: string) {
    if (chatMutation.isPending) return;
    const text = (rawText ?? chatInput).trim();
    if (!text) return;
    const userTurn: ChatTurn = {
      id: `user-${Date.now()}`,
      role: "user",
      content: text,
    };
    const nextHistory = [...chatMessages, userTurn];
    setChatMessages(nextHistory);
    setChatInput("");
    setChatError(null);
    setLastFailedPrompt(text);
    chatMutation.mutate(nextHistory.map(({ role, content }) => ({ role, content })));
  }

  function handleRetryChat() {
    if (chatMutation.isPending || !lastFailedPrompt) return;
    const historyToSend = chatMessages.map(({ role, content }) => ({ role, content }));
    if (historyToSend.length === 0) {
      sendChatMessage(lastFailedPrompt);
      return;
    }
    setChatError(null);
    chatMutation.mutate(historyToSend);
  }

  function handleResetChat() {
    hydratedConvIdRef.current = "";
    setActiveConversationId("");
    setChatMessages([]);
    setChatInput("");
    setChatError(null);
    setLastFailedPrompt(null);
  }

  const sessionsQuery = useQuery({
    queryKey: ["temp-sessions"],
    queryFn: ({ signal }) => tempSessionsApi.list(signal),
    retry: false,
  });

  useEffect(() => {
    if (!activeSessionId && sessionsQuery.data?.items?.length) {
      const valid = sessionsQuery.data.items.find(
        (s) => !failedSessionIdsRef.current.has(s.session_id) && s.status === "ACTIVE"
      );
      if (valid) {
        setActiveSessionId(valid.session_id);
      }
    }
  }, [activeSessionId, sessionsQuery.data]);

  const activeSessionQuery = useQuery({
    queryKey: ["temp-session-detail", activeSessionId],
    queryFn: ({ signal }) => tempSessionsApi.get(activeSessionId, signal),
    enabled: Boolean(activeSessionId) && !failedSessionIdsRef.current.has(activeSessionId),
    retry: false,
  });

  useEffect(() => {
    if (activeSessionQuery.isError && activeSessionId) {
      const failedId = activeSessionId;
      failedSessionIdsRef.current.add(failedId);
      const msg = extractApiErrorMessage(activeSessionQuery.error);
      console.error("[AskTruthGuard] Failed to load session:", activeSessionQuery.error);
      queryClient.setQueryData<TempSessionListResponse | undefined>(
        ["temp-sessions"],
        (prev) =>
          prev
            ? {
                ...prev,
                items: prev.items.filter((s) => s.session_id !== failedId),
                total: Math.max(0, prev.total - 1),
              }
            : prev
      );
      setErrMsg(`Previous session could not be loaded (${msg}). Please create a new session or upload documents.`);
      setActiveSessionId("");
    }
  }, [activeSessionQuery.isError, activeSessionQuery.error, activeSessionId, queryClient]);

  const sessionEvidenceQuery = useQuery({
    queryKey: ["temp-session-evidence", activeSessionId],
    queryFn: ({ signal }) => tempSessionsApi.listEvidence(activeSessionId, { limit: 50 }, signal),
    enabled: Boolean(activeSessionId) && showSessionArtifacts,
    retry: false,
  });

  const sessionClaimsQuery = useQuery({
    queryKey: ["temp-session-claims", activeSessionId],
    queryFn: ({ signal }) => tempSessionsApi.listClaims(activeSessionId, { limit: 50 }, signal),
    enabled: Boolean(activeSessionId) && showSessionArtifacts,
    retry: false,
  });

  const createSessionMutation = useMutation({
    mutationFn: (title?: string) => tempSessionsApi.create({ title }),
    onSuccess: (created: TempSessionResponse) => {
      setActiveSessionId(created.session_id);
      setAskResult(null);
      setCompareResult(null);
      setLastUploadReport(null);
      setValidationMsg(null);
      setErrMsg(null);
      void sessionsQuery.refetch();
      notify({
        title: "Isolated session created",
        message: `Session ${created.session_id.slice(0, 8)} is completely isolated from the permanent knowledge base.`,
        tone: "success",
      });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const uploadMutation = useMutation({
    mutationFn: async (files: File[]) => {
      let sid = activeSessionId;
      if (!sid || failedSessionIdsRef.current.has(sid)) {
        const created = await tempSessionsApi.create({ title: "Ask TruthGuard Session" });
        sid = created.session_id;
      }
      return tempSessionsApi.upload(sid, files);
    },
    onSuccess: async (res) => {
      setValidationMsg(null);
      setErrMsg(null);
      setCompareResult(null);
      setLastUploadReport(
        `${res.uploaded_count} ingested · ${res.duplicate_count} duplicate(s) · ${res.failed_count} rejected`
      );
      await queryClient.cancelQueries({ queryKey: ["temp-session-detail", res.session.session_id] });
      queryClient.setQueryData(["temp-session-detail", res.session.session_id], res.session);
      setActiveSessionId(res.session.session_id);
      void queryClient.invalidateQueries({ queryKey: ["temp-sessions"] });
      notify({
        title: "Temporary session updated",
        message: `${res.uploaded_count} document(s) indexed inside isolated session ${res.session.session_id.slice(0, 8)}.`,
        tone: res.failed_count > 0 || res.duplicate_count > 0 ? "warning" : "success",
      });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const askMutation = useMutation({
    mutationFn: ({
      sessionId,
      prompt,
      date,
    }: {
      sessionId: string;
      prompt: string;
      date: string | null;
    }) =>
      tempSessionsApi.ask(sessionId, {
        question: prompt,
        as_of_date: date,
      }),
    onSuccess: (res) => {
      setValidationMsg(null);
      setErrMsg(null);
      setAskResult(res);
    },
    onError: (err) => {
      console.error("[AskTruthGuard] Question submission failed:", err);
      setErrMsg(extractApiErrorMessage(err));
    },
  });

  const compareMutation = useMutation({
    mutationFn: () => tempSessionsApi.compare(activeSessionId, asOfDate || null),
    onSuccess: (res) => {
      setErrMsg(null);
      setCompareResult(res);
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const clearMutation = useMutation({
    mutationFn: () => tempSessionsApi.clear(activeSessionId),
    onSuccess: (res) => {
      setErrMsg(null);
      setAskResult(null);
      setCompareResult(null);
      setLastUploadReport(null);
      queryClient.setQueryData<TempSessionListResponse>(["temp-sessions"], (prev) =>
        prev
          ? {
              items: prev.items.filter((s) => s.session_id !== res.session_id),
              total: Math.max(0, prev.total - 1),
            }
          : { items: [], total: 0 }
      );
      queryClient.removeQueries({ queryKey: ["temp-session-detail", res.session_id] });
      setActiveSessionId("");
      void queryClient.invalidateQueries({ queryKey: ["temp-sessions"] });
      notify({
        title: "Temporary session cleared",
        message: res.message,
        tone: "success",
      });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const session = activeSessionQuery.data;

  function handleAskSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (askMutation.isPending) {
      return;
    }
    const trimmed = question.trim();
    if (!activeSessionId || !session?.documents?.length) {
      setValidationMsg(
        "Upload at least one document to this session before asking an evidence-grounded question."
      );
      return;
    }
    if (trimmed.length < 2) {
      setValidationMsg("Please enter a question of at least 2 characters.");
      return;
    }
    setValidationMsg(null);
    setErrMsg(null);
    askMutation.mutate({
      sessionId: activeSessionId,
      prompt: trimmed,
      date: asOfDate || null,
    });
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl sm:text-2xl font-bold tracking-tight">Ask TruthGuard</h1>
            {workspaceMode === "document" && (
              <>
                <Badge variant="cyan" className="gap-1">
                  <Lock className="h-3 w-3" />
                  Isolated Session Sandbox
                </Badge>
                {llmStatusQuery.data && (
                  <Badge
                    variant={
                      llmStatusQuery.data.connection_status === "ERROR"
                        ? "contradicted"
                        : llmStatusQuery.data.connection_status === "CONNECTED"
                          ? "verified"
                          : "neutral"
                    }
                  >
                    {llmStatusQuery.data.active_provider} · {llmStatusQuery.data.configured_model} (
                    {llmStatusQuery.data.connection_status})
                  </Badge>
                )}
              </>
            )}
          </div>
          <p className="text-xs sm:text-sm text-muted-foreground mt-1">
            {workspaceMode === "chat"
              ? "Ask policy questions and get clear, evidence-backed answers."
              : "Upload temporary PDF, DOCX, or TXT files and ask evidence-grounded questions with point-in-time rules—without adding files to the permanent Knowledge Base."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {workspaceMode === "document" && (
            <>
              <Button
                size="sm"
                variant="outline"
                onClick={() => createSessionMutation.mutate("Ask TruthGuard Session")}
                disabled={createSessionMutation.isPending}
              >
                <Plus className="h-3.5 w-3.5" /> New Session
              </Button>
              {activeSessionId && (
                <Button
                  size="sm"
                  variant="outline"
                  className="border-destructive/40 text-destructive hover:bg-destructive/10"
                  onClick={() => clearMutation.mutate()}
                  disabled={clearMutation.isPending}
                >
                  <Trash2 className="h-3.5 w-3.5" />{" "}
                  {clearMutation.isPending ? "Clearing..." : "Clear Session"}
                </Button>
              )}
            </>
          )}
        </div>
      </div>

      {/* Explicit Mode Switcher: Document Intelligence vs General AI Chat */}
      <div className="inline-flex rounded-xl border border-border bg-card/60 p-1 gap-1" role="tablist" aria-label="Ask TruthGuard modes">
        <button
          type="button"
          role="tab"
          aria-selected={workspaceMode === "document"}
          onClick={() => setWorkspaceMode("document")}
          className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors ${
            workspaceMode === "document"
              ? "bg-[#03FF5A] text-[#0A0B14]"
              : "text-muted-foreground hover:text-foreground"
          }`}
        >
          <Lock className="h-3.5 w-3.5" />
          Document Intelligence
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={workspaceMode === "chat"}
          onClick={() => setWorkspaceMode("chat")}
          className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors ${
            workspaceMode === "chat"
              ? "bg-[#03FF5A] text-[#0A0B14]"
              : "text-muted-foreground hover:text-foreground"
          }`}
        >
          <Bot className="h-3.5 w-3.5" />
          General AI Chat
        </button>
      </div>

      {workspaceMode === "chat" ? (
        <div className="flex flex-col lg:flex-row gap-4 w-full items-start">
          {/* Conversation History Sidebar */}
          <Card className="w-full lg:w-72 shrink-0 border-[#AB6CE8]/35 flex flex-col">
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="text-sm flex items-center gap-1.5">
                  <MessageSquareText className="h-4 w-4 text-[#AB6CE8]" />
                  Conversations
                </CardTitle>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={handleResetChat}
                  aria-label="New Chat"
                >
                  <Plus className="h-3.5 w-3.5" /> New Chat
                </Button>
              </div>
              <CardDescription className="text-[11px]">
                Previous conversations are saved and restored automatically.
              </CardDescription>
              <Input
                value={historySearch}
                onChange={(e) => setHistorySearch(e.target.value)}
                placeholder="Search chat history..."
                aria-label="Search chat history"
                className="h-8 text-xs mt-1.5"
              />
            </CardHeader>
            <CardContent className="flex-1 overflow-y-auto max-h-[520px] space-y-1.5 pt-0">
              {conversationsQuery.isLoading ? (
                <p className="text-xs text-muted-foreground py-2">Loading history...</p>
              ) : (conversationsQuery.data?.items?.length ?? 0) === 0 ? (
                <p className="text-xs text-muted-foreground py-2">
                  No saved conversations yet. Send a message to start.
                </p>
              ) : (
                conversationsQuery.data?.items
                  .filter((conv: ChatConversationSummary) =>
                    !historySearch.trim() ||
                    conv.title.toLowerCase().includes(historySearch.trim().toLowerCase()),
                  )
                  .map((conv: ChatConversationSummary) => {
                  const isActive = conv.conversation_id === activeConversationId;
                  return (
                    <div
                      key={conv.conversation_id}
                      className={`group flex items-center justify-between gap-1.5 rounded-lg border px-2.5 py-2 text-xs transition-colors ${
                        isActive
                          ? "border-[#03FF5A]/60 bg-[#03FF5A]/10 text-foreground"
                          : "border-border/60 bg-muted/20 text-muted-foreground hover:text-foreground hover:border-[#AB6CE8]/40"
                      }`}
                    >
                      {renamingId === conv.conversation_id ? (
                        <div className="flex flex-1 items-center gap-1">
                          <Input
                            value={renameDraft}
                            onChange={(e) => setRenameDraft(e.target.value)}
                            aria-label="Rename conversation title"
                            className="h-7 text-xs px-2"
                          />
                          <button
                            type="button"
                            onClick={() => {
                              const trimmed = renameDraft.trim();
                              if (trimmed) {
                                renameConversationMutation.mutate({
                                  id: conv.conversation_id,
                                  title: trimmed,
                                });
                              }
                            }}
                            aria-label="Save conversation title"
                            className="p-1 text-[#03FF5A] hover:opacity-80"
                          >
                            <Check className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setRenamingId(null);
                              setRenameDraft("");
                            }}
                            aria-label="Cancel rename"
                            className="p-1 text-muted-foreground hover:text-foreground"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ) : confirmDeleteId === conv.conversation_id ? (
                        <div className="flex flex-1 items-center justify-between gap-1">
                          <span className="text-[11px] text-amber-300 truncate">Delete chat?</span>
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => deleteConversationMutation.mutate(conv.conversation_id)}
                              disabled={deleteConversationMutation.isPending}
                              aria-label={`Confirm delete ${conv.title}`}
                              className="rounded px-1.5 py-0.5 text-[10px] font-semibold bg-destructive text-destructive-foreground"
                            >
                              Confirm
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(null)}
                              aria-label="Cancel delete"
                              className="rounded px-1.5 py-0.5 text-[10px] text-muted-foreground hover:text-foreground"
                            >
                              Cancel
                            </button>
                          </div>
                        </div>
                      ) : (
                        <>
                          <button
                            type="button"
                            onClick={() => {
                              hydratedConvIdRef.current = "";
                              setChatError(null);
                              setLastFailedPrompt(null);
                              setActiveConversationId(conv.conversation_id);
                            }}
                            className="flex-1 text-left truncate"
                            title={conv.title}
                          >
                            <div className="font-medium truncate">{conv.title}</div>
                            <div className="text-[10px] text-muted-foreground">
                              {conv.message_count} msg{conv.message_count === 1 ? "" : "s"}
                            </div>
                          </button>
                          <div className="flex items-center gap-0.5">
                            <button
                              type="button"
                              onClick={() => {
                                setConfirmDeleteId(null);
                                setRenamingId(conv.conversation_id);
                                setRenameDraft(conv.title);
                              }}
                              aria-label={`Rename conversation ${conv.title}`}
                              className="opacity-60 hover:opacity-100 text-muted-foreground hover:text-foreground p-1"
                            >
                              <Pencil className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setRenamingId(null);
                                setConfirmDeleteId(conv.conversation_id);
                              }}
                              aria-label={`Delete conversation ${conv.title}`}
                              className="opacity-60 hover:opacity-100 text-muted-foreground hover:text-destructive p-1"
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                  );
                })
              )}
            </CardContent>
          </Card>

          {/* Main Continuous Chat Panel */}
          <Card className="w-full flex-1 min-w-0 border-[#AB6CE8]/35">
            <CardHeader className="pb-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
                  <Bot className="h-4 w-4 text-[#03FF5A]" />
                  General AI Chat (Direct LLM Conversation)
                </CardTitle>
                <div className="flex items-center gap-2">
                  {selectedLibraryDocIds.length > 0 && (
                    <Badge variant="neutral" className="text-[11px]">
                      Scoped to {selectedLibraryDocIds.length} selected document(s)
                    </Badge>
                  )}
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => setShowLibraryPicker((prev) => !prev)}
                  >
                    {showLibraryPicker ? "Hide Shared Library" : "Shared Knowledge Library"} (
                    {authorizedDocsQuery.data?.items?.length ?? 0})
                  </Button>
                </div>
              </div>
              {showLibraryPicker && (
                <div className="mt-3 rounded-lg border border-border/70 bg-muted/20 p-3 space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-foreground">
                      Select Authorized Shared Documents (optional multi-document scope)
                    </span>
                    {selectedLibraryDocIds.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setSelectedLibraryDocIds([])}
                        className="text-[11px] text-[#B299EB] hover:text-foreground"
                      >
                        Clear Selection
                      </button>
                    )}
                  </div>
                  {(authorizedDocsQuery.data?.items ?? []).length === 0 ? (
                    <p className="text-[11px] text-muted-foreground">
                      No shared Knowledge Base documents are currently authorized for your account. Ask an Admin to grant access or upload temporary files in Document Intelligence.
                    </p>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 max-h-40 overflow-y-auto pr-1">
                      {(authorizedDocsQuery.data?.items ?? []).map((doc) => {
                        const checked = selectedLibraryDocIds.includes(doc.document_id);
                        return (
                          <label
                            key={doc.document_id}
                            className={`flex items-center gap-2 rounded border px-2.5 py-1.5 text-xs cursor-pointer transition-colors ${
                              checked
                                ? "border-[#03FF5A]/60 bg-[#03FF5A]/10 text-foreground"
                                : "border-border/60 bg-card/50 text-muted-foreground hover:text-foreground"
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() =>
                                setSelectedLibraryDocIds((prev) =>
                                  checked
                                    ? prev.filter((id) => id !== doc.document_id)
                                    : [...prev, doc.document_id]
                                )
                              }
                            />
                            <span className="truncate font-medium">{doc.filename}</span>
                            <span className="ml-auto text-[10px] opacity-75 shrink-0">
                              {doc.document_type}
                            </span>
                          </label>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </CardHeader>
            <CardContent className="space-y-4">
              {chatError && (
                <div className="space-y-2">
                  <ErrorBanner error={new Error(chatError)} />
                  {lastFailedPrompt && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={handleRetryChat}
                      disabled={chatMutation.isPending}
                    >
                      <RefreshCw className="h-3.5 w-3.5" /> Retry Last Message
                    </Button>
                  )}
                </div>
              )}

              <div className="rounded-xl border border-border/70 bg-muted/20 p-4 min-h-[320px] max-h-[500px] overflow-y-auto space-y-3">
                {conversationDetailQuery.isLoading && activeConversationId && chatMessages.length === 0 ? (
                  <p className="text-xs text-muted-foreground text-center py-8">
                    Restoring conversation history...
                  </p>
                ) : chatMessages.length === 0 ? (
                  <div className="text-center py-8 space-y-3">
                    <Sparkles className="h-7 w-7 text-[#AB6CE8] mx-auto" />
                    <p className="text-sm font-medium">Start a policy or general conversation</p>
                    <p className="text-xs text-muted-foreground max-w-md mx-auto">
                      Ask a policy question, then follow up naturally. TruthGuard retrieves active rules, tracks amendments, and saves your thread.
                    </p>
                    <div className="flex flex-wrap justify-center gap-2 pt-2">
                      {CHAT_QUICK_PROMPTS.map((preset) => (
                        <button
                          key={preset}
                          type="button"
                          onClick={() => sendChatMessage(preset)}
                          className="rounded-full border border-[#AB6CE8]/35 px-3 py-1.5 text-xs text-muted-foreground hover:text-foreground hover:border-[#03FF5A]/60 transition-colors"
                        >
                          {preset}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : (
                  chatMessages.map((msg) => {
                    const isWhyExpanded = Boolean(expandedEvidenceIds[msg.id]);
                    const hasWhyDetails =
                      Boolean(msg.detailed_explanation) ||
                      Boolean(msg.structured_analysis) ||
                      Boolean(msg.abstention_reason) ||
                      Boolean(msg.detected_conflicts && msg.detected_conflicts.length > 0) ||
                      Boolean(msg.citations && msg.citations.length > 0) ||
                      Boolean(msg.related_claims && msg.related_claims.length > 0) ||
                      Boolean(msg.document_versions && msg.document_versions.length > 0) ||
                      Boolean(msg.inline_graph);
                    const simpleStatus = msg.role === "assistant" ? getSimplePolicyStatus(msg) : null;
                    const leadCitation = msg.citations?.[0];
                    const displayAnswer =
                      msg.role === "assistant" ? (msg.short_answer || msg.content) : msg.content;
                    return (
                      <div
                        key={msg.id}
                        className={`flex flex-col gap-2 rounded-xl px-4 py-3 text-sm ${
                          msg.role === "user"
                            ? "ml-auto max-w-[82%] bg-[#AB6CE8]/20 border border-[#AB6CE8]/40 text-foreground"
                            : "mr-auto max-w-[92%] bg-card border border-border text-foreground"
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
                          <span className="font-semibold uppercase tracking-wide">
                            {msg.role === "user" ? "You" : "TruthGuard"}
                          </span>
                          {simpleStatus && (
                            <Badge variant={simpleStatus.variant}>{simpleStatus.label}</Badge>
                          )}
                        </div>

                        {msg.role === "assistant" &&
                          msg.selected_document_ids &&
                          msg.selected_document_ids.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <Badge variant="neutral" className="text-[10px]">
                                Scoped to {msg.selected_document_ids.length} selected document(s)
                              </Badge>
                            </div>
                          )}

                        {/* Layer 1: Completeness + Decision + Short Answer */}
                        {msg.role === "assistant" && (msg.answer_completeness || msg.decision) && (
                          <div className="flex flex-wrap items-center gap-2">
                            <span
                              className={
                                msg.answer_completeness === "PARTIALLY_VERIFIED"
                                  ? "text-xs font-bold tracking-wider uppercase text-[#22D3EE]"
                                  : msg.answer_completeness === "CONTRADICTED" || msg.decision === "CONTRADICTED"
                                    ? "text-xs font-bold tracking-wider uppercase text-[#EF4444]"
                                    : "text-xs font-bold tracking-wider uppercase text-[#03FF5A]"
                              }
                            >
                              {msg.answer_completeness === "PARTIALLY_VERIFIED"
                                ? "PARTIALLY VERIFIED"
                                : msg.answer_completeness === "VERIFIED"
                                  ? "VERIFIED POLICY"
                                  : msg.decision}
                            </span>
                            {msg.answer_completeness === "PARTIALLY_VERIFIED" && msg.decision && (
                              <span className="text-[11px] text-amber-300 border border-amber-500/30 bg-amber-500/10 rounded px-1.5 py-0.5">
                                Individual Applicability: {msg.decision}
                              </span>
                            )}
                          </div>
                        )}
                        <div className="whitespace-pre-wrap leading-relaxed">
                          {msg.role === "assistant"
                            ? renderHighlightedAnswer(displayAnswer)
                            : displayAnswer}
                        </div>
                        {msg.role === "assistant" &&
                          msg.answer_completeness === "PARTIALLY_VERIFIED" &&
                          msg.structured_analysis &&
                          renderStructuredAnalysisPanel(msg.structured_analysis)}

                        {msg.role === "assistant" && (() => {
                          const rt = formatResponseTime(msg.response_time_ms ?? msg.latency_ms);
                          if (!rt) return null;
                          return (
                            <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                              <Clock className="h-3 w-3 shrink-0" />
                              <span>Response time: {rt}</span>
                            </div>
                          );
                        })()}

                        {/* Collapsible "Why this answer?" button (hidden by default) */}
                        {msg.role === "assistant" && hasWhyDetails && (
                          <div className="pt-1">
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedEvidenceIds((prev) => ({
                                  ...prev,
                                  [msg.id]: !prev[msg.id],
                                }))
                              }
                              className="inline-flex items-center gap-1.5 rounded-md border border-[#AB6CE8]/35 bg-muted/25 px-2.5 py-1 text-xs font-medium text-[#B299EB] hover:border-[#03FF5A]/50 hover:text-foreground transition-colors"
                            >
                              {isWhyExpanded ? (
                                <ChevronUp className="h-3.5 w-3.5" />
                              ) : (
                                <ChevronDown className="h-3.5 w-3.5" />
                              )}
                              Why this answer?
                            </button>

                            {isWhyExpanded && (
                              <div className="mt-2.5 space-y-2.5 rounded-lg border border-border/70 bg-muted/20 p-3 text-xs">
                                {msg.detailed_explanation && (
                                  <div className="space-y-0.5">
                                    <div className="font-semibold text-foreground text-[11px]">
                                      Why this decision?
                                    </div>
                                    <p className="text-muted-foreground leading-relaxed">
                                      {msg.detailed_explanation}
                                    </p>
                                  </div>
                                )}
                                {msg.structured_analysis &&
                                  renderStructuredAnalysisPanel(msg.structured_analysis)}
                                {leadCitation && (
                                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
                                    <span>
                                      <strong className="text-foreground">Policy:</strong>{" "}
                                      {leadCitation.filename} (p.{leadCitation.page_number ?? 1})
                                    </span>
                                    <span>
                                      <strong className="text-foreground">Effective:</strong>{" "}
                                      {leadCitation.effective_date || "Not specified"}
                                    </span>
                                    {msg.as_of_date && (
                                      <span>
                                        <strong className="text-foreground">Evaluated as of:</strong>{" "}
                                        {msg.as_of_date}
                                      </span>
                                    )}
                                  </div>
                                )}

                                {msg.abstention_reason && (
                                  <div className="rounded border border-amber-500/35 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-200">
                                    <strong>Condition / Clarification:</strong>{" "}
                                    <span className="font-mono">{msg.abstention_reason}</span>
                                  </div>
                                )}

                                {msg.detected_conflicts && msg.detected_conflicts.length > 0 && (
                                  <div className="space-y-1">
                                    <div className="font-semibold text-amber-300 text-[11px]">
                                      Conflicting / Superseded Provisions
                                    </div>
                                    {msg.detected_conflicts.map((rel) => (
                                      <div
                                        key={rel.relationship_id}
                                        className="rounded border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px]"
                                      >
                                        <span className="font-semibold text-amber-400">
                                          [{rel.relationship_type}]
                                        </span>{" "}
                                        {rel.source_filename} → {rel.target_filename}:{" "}
                                        {rel.explanation}
                                      </div>
                                    ))}
                                  </div>
                                )}

                                {msg.citations && msg.citations.length > 0 && (
                                  <div className="space-y-2">
                                    {groupEvidenceByRole(msg.citations).map((grp) => (
                                      <div key={grp.key} className="space-y-1">
                                        <div className="font-semibold text-[#67B8A1] text-[11px]">
                                          {grp.label} ({grp.items.length})
                                        </div>
                                        <div className="overflow-x-auto rounded-lg border border-border/60">
                                          <table className="w-full text-left text-[11px]">
                                            <thead className="bg-muted/40 text-muted-foreground">
                                              <tr>
                                                <th className="px-2 py-1.5 font-medium">Source</th>
                                                <th className="px-2 py-1.5 font-medium">Page</th>
                                                <th className="px-2 py-1.5 font-medium">Rule</th>
                                                <th className="px-2 py-1.5 font-medium">Effective</th>
                                              </tr>
                                            </thead>
                                            <tbody className="divide-y divide-border/50">
                                              {grp.items.map((ev) => (
                                                <tr key={ev.evidence_id} className="bg-muted/15">
                                                  <td className="px-2 py-1.5 font-medium text-foreground whitespace-nowrap">
                                                    {ev.filename}
                                                  </td>
                                                  <td className="px-2 py-1.5 text-muted-foreground whitespace-nowrap">
                                                    p.{ev.page_number ?? 1}
                                                  </td>
                                                  <td className="px-2 py-1.5 text-muted-foreground italic">
                                                    "{ev.quote}"
                                                  </td>
                                                  <td className="px-2 py-1.5 text-muted-foreground whitespace-nowrap">
                                                    {ev.effective_date || "N/A"}
                                                  </td>
                                                </tr>
                                              ))}
                                            </tbody>
                                          </table>
                                        </div>
                                      </div>
                                    ))}
                                  </div>
                                )}

                                {((msg.document_versions && msg.document_versions.length > 0) ||
                                  (msg.related_claims && msg.related_claims.length > 0)) && (
                                  <div className="space-y-2 rounded-lg border border-border/60 bg-card/50 p-2.5">
                                    <div className="font-semibold text-[#B299EB] text-[11px]">
                                      Related Claims &amp; Document Versions
                                    </div>
                                    {msg.document_versions && msg.document_versions.length > 0 && (
                                      <div className="space-y-1">
                                        <div className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                                          Document Versions ({msg.document_versions.length})
                                        </div>
                                        <div className="flex flex-wrap gap-1.5">
                                          {msg.document_versions.map((ver) => (
                                            <span
                                              key={`${ver.document_id}-${ver.version_id}`}
                                              className="rounded border border-[#AB6CE8]/35 bg-[#AB6CE8]/10 px-2 py-0.5 text-[11px] text-foreground"
                                            >
                                              {ver.filename || ver.document_id} · {ver.version_label}
                                              {ver.effective_date ? ` (${ver.effective_date})` : ""}
                                            </span>
                                          ))}
                                        </div>
                                      </div>
                                    )}
                                    {msg.related_claims && msg.related_claims.length > 0 && (
                                      <div className="space-y-1">
                                        <div className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                                          Related Claims ({msg.related_claims.length})
                                        </div>
                                        <div className="space-y-1 max-h-40 overflow-y-auto">
                                          {msg.related_claims.slice(0, 6).map((cl) => (
                                            <div
                                              key={cl.claim_id}
                                              className="rounded border border-border/50 bg-muted/25 px-2 py-1 text-[11px]"
                                            >
                                              <span className="font-medium text-foreground">
                                                {cl.claim_text}
                                              </span>
                                              <span className="ml-2 text-[10px] text-muted-foreground">
                                                [{cl.filename}
                                                {cl.effective_date ? ` · ${cl.effective_date}` : ""}]
                                              </span>
                                            </div>
                                          ))}
                                        </div>
                                      </div>
                                    )}
                                  </div>
                                )}

                                {msg.inline_graph && (
                                  <InlineKnowledgeGraph
                                    graph={msg.inline_graph}
                                    selectedDocumentIds={msg.selected_document_ids}
                                  />
                                )}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
                {chatMutation.isPending && (
                  <div className="mr-auto max-w-[80%] rounded-xl bg-card border border-border px-3.5 py-2.5 text-xs text-muted-foreground flex items-center gap-2">
                    <Clock className="h-3.5 w-3.5 animate-pulse" />
                    <span>Generating answer...</span>
                  </div>
                )}
                <div ref={chatEndRef} />
              </div>

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  sendChatMessage();
                }}
                className="flex flex-col sm:flex-row gap-2"
              >
                <Textarea
                  rows={2}
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      sendChatMessage();
                    }
                  }}
                  placeholder="Ask a general question or policy follow-up (Press Enter to send, Shift+Enter for new line)..."
                  className="flex-1"
                />
                <Button
                  type="submit"
                  disabled={chatMutation.isPending || !chatInput.trim()}
                  className="sm:self-end"
                >
                  <Send className="h-4 w-4" />
                  {chatMutation.isPending ? "Sending..." : "Send"}
                </Button>
              </form>
            </CardContent>
          </Card>
        </div>
      ) : (
        <>

      {errMsg && <ErrorBanner error={new Error(errMsg)} />}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left: Isolated Upload & Document Inventory */}
        <Card className="lg:col-span-5">
          <CardHeader>
            <CardTitle className="flex items-center justify-between text-base">
              <span>1. Session Documents</span>
              {session && (
                <Badge variant="neutral">
                  {session.documents.length} file{session.documents.length === 1 ? "" : "s"}
                </Badge>
              )}
            </CardTitle>
            <CardDescription>
              Files stay private to your session and never appear in Documents, Dashboard, or Knowledge Graph.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <label className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[#AB6CE8]/35 bg-secondaryBg p-5 text-center cursor-pointer hover:border-[#03FF5A]/60 transition-colors">
              <FileUp className="h-7 w-7 text-[#AB6CE8] mb-2" />
              <span className="text-xs font-medium">
                {uploadMutation.isPending
                  ? "Extracting claims & checking conflicts..."
                  : "Drop or choose PDF, DOCX, or TXT files for this session"}
              </span>
              <span className="text-[11px] text-muted-foreground mt-1">
                Multi-file upload automatically checks supersessions &amp; contradictions
              </span>
              <input
                type="file"
                multiple
                className="sr-only"
                accept=".pdf,.docx,.txt,application/pdf,text/plain"
                onChange={(e) => {
                  const chosen = Array.from(e.target.files ?? []);
                  if (chosen.length > 0) {
                    uploadMutation.mutate(chosen);
                  }
                  e.target.value = "";
                }}
              />
            </label>

            {lastUploadReport && (
              <div className="rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
                Upload summary: <span className="font-medium text-foreground">{lastUploadReport}</span>
              </div>
            )}

            {Boolean(activeSessionId) && activeSessionQuery.isLoading && !activeSessionQuery.isError ? (
              <LoadingPanel label="Loading session documents..." />
            ) : !session?.documents?.length ? (
              <EmptyState
                title="Session is empty"
                description="Upload at least one temporary document above to begin asking grounded questions."
              />
            ) : (
              <div className="space-y-2">
                {session.documents.map((d) => (
                  <div
                    key={d.document_id}
                    className="rounded-lg border bg-card/60 px-3 py-2.5 text-xs space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium truncate">{d.filename}</span>
                      <Badge variant="neutral">{d.document_type}</Badge>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                      <span>Rank {d.authority_rank}</span>
                      <span>·</span>
                      <span>Eff: {d.effective_date || "Unspecified"}</span>
                      <span>·</span>
                      <span>{d.claim_count} claims</span>
                      {d.injection_flagged && (
                        <Badge variant="contradicted" className="text-[10px]">
                          Injection Flagged
                        </Badge>
                      )}
                    </div>
                  </div>
                ))}

                {session.documents.length >= 2 && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="w-full mt-2"
                    disabled={compareMutation.isPending}
                    onClick={() => compareMutation.mutate()}
                  >
                    <GitCompare className="h-3.5 w-3.5" />
                    {compareMutation.isPending
                      ? "Comparing Session Docs..."
                      : `Inspect Cross-Document Conflicts (${session.conflict_count})`}
                  </Button>
                )}

                <Button
                  size="sm"
                  variant="ghost"
                  className="w-full"
                  onClick={() => setShowSessionArtifacts((v) => !v)}
                >
                  {showSessionArtifacts
                    ? "Hide Extracted Claims & Evidence"
                    : "View Temporary Claims & Evidence"}
                </Button>

                {showSessionArtifacts && (
                  <div className="space-y-3 rounded-lg border bg-muted/20 p-3 text-xs">
                    <div>
                      <div className="font-semibold text-foreground mb-1">
                        Temporary Claims ({sessionClaimsQuery.data?.total ?? 0})
                      </div>
                      {(sessionClaimsQuery.data?.items ?? []).length === 0 ? (
                        <div className="text-muted-foreground">No claims extracted yet.</div>
                      ) : (
                        <div className="space-y-1.5 max-h-40 overflow-y-auto">
                          {(sessionClaimsQuery.data?.items ?? []).map((cl) => (
                            <div key={cl.claim_id} className="rounded border bg-card/70 px-2 py-1.5">
                              <span className="font-medium">
                                {cl.subject} · {cl.predicate}:
                              </span>{" "}
                              {cl.object_value}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                    <div>
                      <div className="font-semibold text-foreground mb-1">
                        Temporary Evidence Spans ({sessionEvidenceQuery.data?.total ?? 0})
                      </div>
                      {(sessionEvidenceQuery.data?.items ?? []).length === 0 ? (
                        <div className="text-muted-foreground">No evidence extracted yet.</div>
                      ) : (
                        <div className="space-y-1.5 max-h-40 overflow-y-auto">
                          {(sessionEvidenceQuery.data?.items ?? []).map((ev) => (
                            <div key={ev.evidence_id} className="rounded border bg-card/70 px-2 py-1.5">
                              <span className="text-[10px] font-mono text-[#22D3EE]">
                                [{ev.evidence_category} · p.{ev.page_number ?? 1}]
                              </span>{" "}
                              {ev.evidence_text}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Right: Ask TruthGuard & Answer-First Results */}
        <div className="lg:col-span-7 space-y-5">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">2. Ask a Question (Current or Historical)</CardTitle>
              <CardDescription>
                Specify an optional historical or future date to see which rules were active at that point in time.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleAskSubmit} className="space-y-3" noValidate>
                <Textarea
                  rows={3}
                  value={question}
                  onChange={(e) => {
                    setQuestion(e.target.value);
                    if (validationMsg) setValidationMsg(null);
                  }}
                  placeholder="Ask what a policy requires, whether two drafts conflict, or what limit applied on a past date..."
                />

                <div className="flex flex-wrap gap-1.5">
                  {QUICK_PROMPTS.map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => {
                        setQuestion(preset);
                        if (validationMsg) setValidationMsg(null);
                      }}
                      className="rounded-full border px-2.5 py-1 text-[11px] text-muted-foreground hover:text-foreground hover:bg-muted/40 transition-colors"
                    >
                      {preset}
                    </button>
                  ))}
                </div>

                {validationMsg && (
                  <div
                    role="alert"
                    className="flex items-start gap-2 rounded-lg border border-[#F59E0B]/45 bg-[#F59E0B]/10 px-3 py-2 text-xs text-[#F59E0B]"
                  >
                    <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                    <span>{validationMsg}</span>
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  <div className="flex items-center gap-2">
                    <Calendar className="h-4 w-4 text-muted-foreground" />
                    <Input
                      type="date"
                      value={asOfDate}
                      onChange={(e) => setAsOfDate(e.target.value)}
                      className="w-44"
                      aria-label="As-of date"
                    />
                    <Badge variant="neutral">
                      {asOfDate ? `Point-in-time: ${asOfDate}` : "Current active rules"}
                    </Badge>
                  </div>

                  <Button type="submit" disabled={askMutation.isPending}>
                    <MessageSquareText className="h-4 w-4" />
                    {askMutation.isPending ? "Verifying Evidence..." : "Ask TruthGuard"}
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>

          {askMutation.isPending && (
            <Card className="border-border/70">
              <CardContent className="p-4 flex items-center gap-2 text-xs text-muted-foreground">
                <Clock className="h-3.5 w-3.5 animate-pulse" />
                <span>Generating answer...</span>
              </CardContent>
            </Card>
          )}

          {!askMutation.isPending && askResult && (
            <Card className="border-[#AB6CE8]/40">
              <CardHeader className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Sparkles className="h-4 w-4 text-[#03FF5A]" />
                    <CardTitle className="text-base">Grounded Answer</CardTitle>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge value={askResult.classification} />
                  </div>
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                {(askResult.answer_completeness || askResult.decision) && (
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={
                        askResult.answer_completeness === "PARTIALLY_VERIFIED"
                          ? "text-xs font-bold tracking-wider uppercase text-[#22D3EE]"
                          : askResult.answer_completeness === "CONTRADICTED" || askResult.decision === "CONTRADICTED"
                            ? "text-xs font-bold tracking-wider uppercase text-[#EF4444]"
                            : "text-xs font-bold tracking-wider uppercase text-[#03FF5A]"
                      }
                    >
                      {askResult.answer_completeness === "PARTIALLY_VERIFIED"
                        ? "PARTIALLY VERIFIED"
                        : askResult.answer_completeness === "VERIFIED"
                          ? "VERIFIED POLICY"
                          : askResult.decision}
                    </span>
                    {askResult.answer_completeness === "PARTIALLY_VERIFIED" && askResult.decision && (
                      <span className="text-[11px] text-amber-300 border border-amber-500/30 bg-amber-500/10 rounded px-1.5 py-0.5">
                        Individual Applicability: {askResult.decision}
                      </span>
                    )}
                  </div>
                )}
                <div className="rounded-lg border bg-muted/30 p-4 text-base leading-relaxed">
                  {renderHighlightedAnswer(askResult.short_answer || askResult.answer)}
                </div>
                {(() => {
                  const rt = formatResponseTime(askResult.response_time_ms);
                  if (!rt) return null;
                  return (
                    <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                      <Clock className="h-3 w-3 shrink-0" />
                      <span>Response time: {rt}</span>
                    </div>
                  );
                })()}
                {askResult.answer_completeness === "PARTIALLY_VERIFIED" &&
                  askResult.structured_analysis &&
                  renderStructuredAnalysisPanel(askResult.structured_analysis)}

                <div>
                  <button
                    type="button"
                    onClick={() => setShowEvidence((v) => !v)}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[#AB6CE8]/35 bg-muted/25 px-2.5 py-1 text-xs font-medium text-[#B299EB] hover:border-[#03FF5A]/50 hover:text-foreground transition-colors"
                  >
                    {showEvidence ? (
                      <ChevronUp className="h-3.5 w-3.5" />
                    ) : (
                      <ChevronDown className="h-3.5 w-3.5" />
                    )}
                    Why this answer?
                  </button>
                </div>

                {showEvidence && (
                  <div className="space-y-3 rounded-lg border border-border/70 bg-muted/20 p-3 text-xs">
                    {askResult.detailed_explanation && (
                      <div className="space-y-1">
                        <div className="font-semibold text-foreground">Why this decision?</div>
                        <p className="text-muted-foreground leading-relaxed">
                          {askResult.detailed_explanation}
                        </p>
                      </div>
                    )}

                    {askResult.active_rule_summary && (
                      <p className="text-xs text-[#22C55E]">
                        Active Source: {askResult.active_rule_summary}
                      </p>
                    )}

                    <div className="flex items-start gap-2 rounded-lg border border-border/60 bg-card/50 px-3 py-2 text-xs text-muted-foreground">
                      {askResult.abstention_reason ? (
                        <ShieldAlert className="h-4 w-4 text-[#F59E0B] shrink-0 mt-0.5" />
                      ) : (
                        <ShieldCheck className="h-4 w-4 text-[#22C55E] shrink-0 mt-0.5" />
                      )}
                      <div>
                        <span className="font-medium text-foreground">Verification Note: </span>
                        {askResult.uncertainty_explanation}
                        {askResult.abstention_reason && (
                          <span className="ml-1.5 font-mono text-[11px] text-[#F59E0B]">
                            [{askResult.abstention_reason}]
                          </span>
                        )}
                      </div>
                    </div>

                    {askResult.contradicting_evidence.length > 0 && (
                      <div className="space-y-2">
                        <div className="text-xs font-semibold text-[#EF4444] flex items-center gap-1.5">
                          <AlertTriangle className="h-3.5 w-3.5" /> Conflicting Source Spans
                        </div>
                        {askResult.contradicting_evidence.map((ev) => (
                          <div
                            key={ev.evidence_id}
                            className="rounded-lg border border-[#EF4444]/30 bg-[#EF4444]/5 p-2.5 text-xs space-y-1"
                          >
                            <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                              <span className="font-medium text-foreground">
                                {ev.filename} · p.{ev.page_number ?? 1}
                              </span>
                              <span>
                                Rank {ev.authority_rank} · Eff {ev.effective_date || "N/A"}
                              </span>
                            </div>
                            <p className="italic">"{ev.quote}"</p>
                          </div>
                        ))}
                      </div>
                    )}

                    {askResult.structured_analysis &&
                      renderStructuredAnalysisPanel(askResult.structured_analysis)}

                    {askResult.supporting_evidence.length > 0 && (
                      <div className="space-y-3">
                        {groupEvidenceByRole(askResult.supporting_evidence).map((grp) => (
                          <div key={grp.key} className="space-y-2">
                            <div className="font-semibold text-[#67B8A1]">
                              {grp.label} ({grp.items.length})
                            </div>
                            {grp.items.map((ev) => (
                              <div
                                key={ev.evidence_id}
                                className="rounded-lg border bg-card/60 p-2.5 text-xs space-y-1"
                              >
                                <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                                  <span className="font-medium text-foreground">
                                    {ev.filename} · p.{ev.page_number ?? 1}
                                    {ev.effective_date ? ` · Eff ${ev.effective_date}` : ""}
                                  </span>
                                  <Badge variant={ev.stance === "SUPERSEDED" ? "partial" : "neutral"}>
                                    {ev.stance} · Rank {ev.authority_rank}
                                  </Badge>
                                </div>
                                <p className="italic">"{ev.quote}"</p>
                              </div>
                            ))}
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="border-t pt-2">
                      <button
                        type="button"
                        onClick={() => setShowTrace((v) => !v)}
                        className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground"
                      >
                        {showTrace ? (
                          <ChevronUp className="h-3.5 w-3.5" />
                        ) : (
                          <ChevronDown className="h-3.5 w-3.5" />
                        )}
                        {showTrace ? "Hide Reasoning Trace" : "Inspect Deterministic Reasoning Trace"}
                      </button>
                      {showTrace && (
                        <div className="mt-2 space-y-1.5">
                          {askResult.reasoning_trace.map((step) => (
                            <div
                          key={step.step_order}
                          className="flex items-start justify-between gap-2 rounded border bg-muted/20 px-2.5 py-1.5 text-xs"
                        >
                          <div>
                            <span className="font-semibold">
                              {step.step_order}. {step.stage}:
                            </span>{" "}
                            <span className="text-muted-foreground">{step.summary}</span>
                          </div>
                          <Badge variant={step.status === "FLAGGED" ? "partial" : "verified"}>
                            {step.status}
                          </Badge>
                        </div>
                      ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {compareResult && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">
                  Session Cross-Document Relationship Comparison
                </CardTitle>
                <CardDescription>
                  {compareResult.document_count} docs · {compareResult.conflict_count} conflict(s) ·{" "}
                  {compareResult.supersession_count} supersession(s) ·{" "}
                  {compareResult.duplicate_count} duplicate(s)
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                {compareResult.relationships.length === 0 ? (
                  <EmptyState
                    title="No cross-document conflicts detected"
                    description="Uploaded temporary documents do not exhibit contradictory rules."
                  />
                ) : (
                  compareResult.relationships.map((rel) => (
                    <div
                      key={rel.relationship_id}
                      className="rounded-lg border p-2.5 text-xs space-y-1"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium">
                          {rel.source_filename || "Doc A"} → {rel.target_filename || "Doc B"}
                        </span>
                        <Badge
                          variant={
                            rel.relationship_type.includes("CONTRADICT")
                              ? "contradicted"
                              : "partial"
                          }
                        >
                          {rel.relationship_type}
                        </Badge>
                      </div>
                      <p className="text-muted-foreground">{rel.explanation}</p>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>
          )}
        </div>
      </div>
        </>
      )}
    </div>
  );
}
