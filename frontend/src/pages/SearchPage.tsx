import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { apiClient } from "@/lib/api";
import { formatDateTime } from "@/lib/utils";
import { Card, CardContent, Input } from "@/components/ui/primitives";
import { EmptyState, ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";

interface SearchHit {
  item_type: string;
  item_id: string;
  title: string;
  snippet: string;
  document_id: string | null;
  created_at: string | null;
}

export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") || "";

  const searchQuery = useQuery({
    queryKey: ["global-search", q],
    queryFn: async () => {
      const res = await apiClient.get<{ query: string; total: number; hits: SearchHit[] }>(
        "/api/v1/search",
        { params: { q: q.trim(), limit: 50 } }
      );
      return res.data;
    },
    enabled: q.trim().length > 0,
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Global Intelligence Search</h1>
        <p className="text-sm text-muted-foreground">
          Unified search across documents, evidence passages, claims, amendments, and verifications
        </p>
      </div>

      <div className="relative max-w-lg">
        <Search className="h-4 w-4 absolute left-3 top-2.5 text-muted-foreground" />
        <Input
          value={q}
          onChange={(e) => setParams(e.target.value ? { q: e.target.value } : {})}
          placeholder="Search across TruthGuard corpus..."
          className="pl-9"
        />
      </div>

      {!q.trim() ? (
        <EmptyState
          title="Enter a search query"
          description="Search keywords like clauses, entities, monetary figures, filenames, or verification questions."
        />
      ) : searchQuery.isLoading ? (
        <LoadingPanel />
      ) : searchQuery.error ? (
        <ErrorBanner error={searchQuery.error} />
      ) : !searchQuery.data?.hits.length ? (
        <EmptyState
          title={`No results found for “${q}”`}
          description="Try broadening your search terms."
        />
      ) : (
        <div className="space-y-3">
          <div className="text-xs text-muted-foreground">
            Found {searchQuery.data.total} matching item(s)
          </div>
          {searchQuery.data.hits.map((hit) => (
            <Card key={`${hit.item_type}-${hit.item_id}`}>
              <CardContent className="p-4 space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="rounded bg-secondary px-2 py-0.5 font-semibold uppercase">
                    {hit.item_type}
                  </span>
                  <span className="text-muted-foreground">{formatDateTime(hit.created_at)}</span>
                </div>
                <div className="font-semibold text-sm">{hit.title}</div>
                <p className="text-xs text-muted-foreground">{hit.snippet}</p>
                {hit.document_id && (
                  <Link
                    to={`/documents/${hit.document_id}`}
                    className="inline-block text-xs text-primary hover:underline pt-1"
                  >
                    Open Source Document
                  </Link>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
