import { Link } from "react-router-dom";
import {
  ArrowRight,
  CloudUpload,
  FileSearch,
  Files,
  GitCompare,
  History,
  MessageCircleQuestion,
  Network,
  Users,
} from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { Card, CardContent } from "@/components/ui/primitives";

const FEATURE_CARDS = [
  {
    title: "Upload Documents",
    description: "Upload permanent Knowledge Base documents (ADMIN/ANALYST) or use Ask TruthGuard for temporary uploads.",
    to: "/upload",
    icon: CloudUpload,
    accent: "text-[#AB6CE8] border-[#AB6CE8]/35 bg-[#AB6CE8]/10",
  },
  {
    title: "My Documents",
    description: "View and manage your uploaded documents.",
    to: "/documents",
    icon: Files,
    accent: "text-[#67B8A1] border-[#67B8A1]/35 bg-[#67B8A1]/10",
  },
  {
    title: "Ask TruthGuard",
    description: "Ask questions and receive answers based on your documents.",
    to: "/ask",
    icon: MessageCircleQuestion,
    accent: "text-[#03FF5A] border-[#03FF5A]/35 bg-[#03FF5A]/10",
  },
  {
    title: "Knowledge Graph",
    description: "Visualize how documents, claims, and evidence are connected.",
    to: "/graph",
    icon: Network,
    accent: "text-[#B299EB] border-[#B299EB]/35 bg-[#B299EB]/10",
  },
];

export function DashboardPage() {
  const { user, hasRole } = useAuth();
  const isAdmin = hasRole("ADMIN");
  const canAudit = hasRole("ADMIN", "REVIEWER");

  return (
    <div className="min-h-[calc(100vh-8rem)] flex flex-col items-center justify-center py-6 space-y-8">
      <div className="text-center space-y-2 max-w-xl">
        <h2 className="text-2xl sm:text-3xl font-bold tracking-tight text-foreground">
          {user?.full_name ? `Welcome, ${user.full_name}` : "TruthGuard Workspace"}
        </h2>
        <p className="text-sm text-muted-foreground">
          Choose a task below to upload policies, inspect documents, ask grounded questions, or explore connections.
        </p>
      </div>

      <div
        role="navigation"
        aria-label="Primary feature cards"
        className="grid w-full max-w-4xl grid-cols-1 gap-5 md:grid-cols-2"
      >
        {FEATURE_CARDS.map((card) => {
          const Icon = card.icon;
          return (
            <Link key={card.to} to={card.to} className="group block focus:outline-none">
              <Card className="h-full border-border/80 bg-card/90 transition-all duration-200 hover:border-[#AB6CE8]/60 hover:shadow-[0_0_28px_rgba(171,108,232,0.14)] group-focus-visible:ring-2 group-focus-visible:ring-[#AB6CE8]">
                <CardContent className="flex h-full flex-col justify-between p-6 space-y-5">
                  <div className="space-y-4">
                    <div
                      className={`inline-flex h-12 w-12 items-center justify-center rounded-xl border ${card.accent}`}
                    >
                      <Icon className="h-6 w-6" />
                    </div>
                    <div className="space-y-1.5">
                      <h3 className="text-lg font-semibold text-foreground group-hover:text-[#03FF5A] transition-colors">
                        {card.title}
                      </h3>
                      <p className="text-sm text-muted-foreground leading-relaxed">
                        {card.description}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 text-xs font-medium text-[#B299EB] group-hover:text-[#03FF5A] transition-colors">
                    <span>Open</span>
                    <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
                  </div>
                </CardContent>
              </Card>
            </Link>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center justify-center gap-4 text-xs text-muted-foreground">
        <Link
          to="/evidence-claims"
          className="inline-flex items-center gap-1.5 hover:text-foreground transition-colors"
        >
          <FileSearch className="h-3.5 w-3.5" />
          <span>Extracted Claims</span>
        </Link>
        <Link
          to="/conflicts"
          className="inline-flex items-center gap-1.5 hover:text-foreground transition-colors"
        >
          <GitCompare className="h-3.5 w-3.5" />
          <span>Conflict Detection</span>
        </Link>
        {canAudit && (
          <Link
            to="/audit-logs"
            className="inline-flex items-center gap-1.5 hover:text-foreground transition-colors"
          >
            <History className="h-3.5 w-3.5" />
            <span>Audit Trail</span>
          </Link>
        )}
        {isAdmin && (
          <Link
            to="/admin/users"
            className="inline-flex items-center gap-1.5 hover:text-foreground transition-colors"
          >
            <Users className="h-3.5 w-3.5" />
            <span>Users &amp; RBAC</span>
          </Link>
        )}
      </div>
    </div>
  );
}
