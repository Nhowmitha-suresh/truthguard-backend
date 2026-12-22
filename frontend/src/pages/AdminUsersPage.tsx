import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { ShieldCheck, Trash2, Unlock, UserPlus } from "lucide-react";
import { apiClient, extractApiErrorMessage } from "@/lib/api";
import { adminUsersApi, documentAccessApi, documentsApi } from "@/services/api";
import { formatDateTime } from "@/lib/utils";
import type { PaginatedResponse, UserRole, UserSummary } from "@/types/api";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Select,
} from "@/components/ui/primitives";
import { ErrorBanner, LoadingPanel } from "@/components/FeedbackStates";

const createUserSchema = z.object({
  email: z.string().email(),
  username: z.string().min(3),
  full_name: z.string().optional(),
  role: z.enum(["ADMIN", "ANALYST", "REVIEWER", "VIEWER"]),
  password: z
    .string()
    .min(8)
    .regex(/[a-zA-Z]/)
    .regex(/[0-9]/),
});

type CreateUserForm = z.infer<typeof createUserSchema>;

export function AdminUsersPage() {
  const queryClient = useQueryClient();
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [selectedDocId, setSelectedDocId] = useState<string>("");
  const [grantMode, setGrantMode] = useState<"user" | "role">("user");
  const [selectedUserId, setSelectedUserId] = useState<string>("");
  const [selectedRole, setSelectedRole] = useState<UserRole>("VIEWER");
  const [accessLevel, setAccessLevel] = useState<"READ" | "ANALYZE" | "MANAGE">("READ");
  const [inspectedUser, setInspectedUser] = useState<{ userId: string; username: string } | null>(
    null
  );

  const usersQuery = useQuery({
    queryKey: ["admin-users"],
    queryFn: async () => {
      const res = await apiClient.get<PaginatedResponse<UserSummary>>("/api/v1/users?limit=100");
      return res.data;
    },
  });

  const docsQuery = useQuery({
    queryKey: ["admin-access-documents"],
    queryFn: () => documentsApi.list({ limit: 100 }),
  });

  const policiesQuery = useQuery({
    queryKey: ["document-access-policies"],
    queryFn: () => documentAccessApi.listAll(),
  });

  const userAccessQuery = useQuery({
    queryKey: ["admin-user-access", inspectedUser?.userId],
    enabled: Boolean(inspectedUser?.userId),
    queryFn: ({ signal }) => adminUsersApi.getUserAccess(inspectedUser!.userId, signal),
  });

  const revokeSessionsMutation = useMutation({
    mutationFn: (userId: string) => adminUsersApi.revokeSessions(userId),
    onSuccess: () => {
      setErrMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const grantMutation = useMutation({
    mutationFn: async () => {
      if (!selectedDocId) throw new Error("Select a document first.");
      if (grantMode === "user" && !selectedUserId) throw new Error("Select a user first.");
      return documentAccessApi.grant(selectedDocId, {
        user_id: grantMode === "user" ? selectedUserId : null,
        role: grantMode === "role" ? selectedRole : null,
        access_level: accessLevel,
      });
    },
    onSuccess: () => {
      setErrMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["document-access-policies"] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const revokeMutation = useMutation({
    mutationFn: ({ documentId, policyId }: { documentId: string; policyId: string }) =>
      documentAccessApi.revoke(documentId, policyId),
    onSuccess: () => {
      setErrMsg(null);
      void queryClient.invalidateQueries({ queryKey: ["document-access-policies"] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<CreateUserForm>({
    resolver: zodResolver(createUserSchema),
    defaultValues: { role: "ANALYST" },
  });

  const createMutation = useMutation({
    mutationFn: async (vals: CreateUserForm) => {
      await apiClient.post("/api/v1/users", vals);
    },
    onSuccess: () => {
      setErrMsg(null);
      reset();
      void queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  const updateMutation = useMutation({
    mutationFn: async ({
      userId,
      body,
    }: {
      userId: string;
      body: { role?: UserRole; is_active?: boolean; unlock_account?: boolean };
    }) => {
      await apiClient.patch(`/api/v1/users/${userId}`, body);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err) => setErrMsg(extractApiErrorMessage(err)),
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Users &amp; Role-Based Access Control</h1>
        <p className="text-sm text-muted-foreground">
          Provision platform accounts, adjust least-privilege roles, and clear security lockouts
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Provision New Account</CardTitle>
          <CardDescription>Assign ADMIN, ANALYST, REVIEWER, or VIEWER role</CardDescription>
        </CardHeader>
        <CardContent>
          <form
            onSubmit={handleSubmit((vals) => createMutation.mutate(vals))}
            className="grid gap-3 md:grid-cols-6 items-end"
          >
            <Input placeholder="Email" type="email" {...register("email")} />
            <Input placeholder="Username" {...register("username")} />
            <Input placeholder="Full name" {...register("full_name")} />
            <Select {...register("role")} aria-label="Role">
              <option value="ANALYST">ANALYST</option>
              <option value="REVIEWER">REVIEWER</option>
              <option value="VIEWER">VIEWER</option>
              <option value="ADMIN">ADMIN</option>
            </Select>
            <Input placeholder="Password (min 8)" type="password" {...register("password")} />
            <Button type="submit" disabled={isSubmitting || createMutation.isPending}>
              <UserPlus className="h-4 w-4" /> Create
            </Button>
          </form>
          {Object.keys(errors).length > 0 && (
            <p className="text-xs text-destructive mt-2">
              Please fill valid email, username, and strong password (8+ chars, letters &amp; digits).
            </p>
          )}
          {errMsg && <ErrorBanner error={new Error(errMsg)} />}
        </CardContent>
      </Card>

      {usersQuery.isLoading ? (
        <LoadingPanel />
      ) : usersQuery.error ? (
        <ErrorBanner error={usersQuery.error} />
      ) : (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="border-b bg-muted/40 text-muted-foreground">
                <tr>
                  <th className="text-left p-3">User</th>
                  <th className="text-left p-3">Role</th>
                  <th className="text-left p-3">Status</th>
                  <th className="text-left p-3">Last Login</th>
                  <th className="text-right p-3">Controls</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {usersQuery.data?.items.map((u) => (
                  <tr key={u.user_id}>
                    <td className="p-3">
                      <div className="font-semibold">{u.username}</div>
                      <div className="text-muted-foreground">{u.email}</div>
                    </td>
                    <td className="p-3">
                      <Select
                        value={u.role}
                        onChange={(e) =>
                          updateMutation.mutate({
                            userId: u.user_id,
                            body: { role: e.target.value as UserRole },
                          })
                        }
                        className="h-7 w-32 text-xs"
                        aria-label={`Role for ${u.username}`}
                      >
                        <option value="ADMIN">ADMIN</option>
                        <option value="ANALYST">ANALYST</option>
                        <option value="REVIEWER">REVIEWER</option>
                        <option value="VIEWER">VIEWER</option>
                      </Select>
                    </td>
                    <td className="p-3">
                      {u.is_active ? "Active" : "Disabled"}
                      {u.locked_until ? " • Locked" : ""}
                    </td>
                    <td className="p-3 text-muted-foreground">{formatDateTime(u.last_login_at)}</td>
                    <td className="p-3 text-right space-x-2 whitespace-nowrap">
                      {(u.locked_until || u.failed_login_attempts > 0) && (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            updateMutation.mutate({
                              userId: u.user_id,
                              body: { unlock_account: true },
                            })
                          }
                        >
                          <Unlock className="h-3 w-3" /> Unlock
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() =>
                          setInspectedUser({ userId: u.user_id, username: u.username })
                        }
                      >
                        Docs
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => revokeSessionsMutation.mutate(u.user_id)}
                      >
                        Revoke Sessions
                      </Button>
                      <Button
                        size="sm"
                        variant={u.is_active ? "outline" : "default"}
                        onClick={() =>
                          updateMutation.mutate({
                            userId: u.user_id,
                            body: { is_active: !u.is_active },
                          })
                        }
                      >
                        {u.is_active ? "Disable" : "Enable"}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {inspectedUser && (
        <Card>
          <CardHeader className="flex flex-row items-center justify-between gap-2">
            <div>
              <CardTitle className="text-base">
                Authorized Documents for {inspectedUser.username}
              </CardTitle>
              <CardDescription>
                Effective user-level and role-based document access policies
              </CardDescription>
            </div>
            <Button size="sm" variant="outline" onClick={() => setInspectedUser(null)}>
              Close
            </Button>
          </CardHeader>
          <CardContent>
            {userAccessQuery.isLoading ? (
              <LoadingPanel label="Loading user access..." />
            ) : !(userAccessQuery.data?.items ?? []).length ? (
              <p className="text-xs text-muted-foreground">
                No explicit document access policies granted to this user.
              </p>
            ) : (
              <div className="space-y-1.5 text-xs">
                {(userAccessQuery.data?.items ?? []).map((p) => (
                  <div
                    key={p.policy_id}
                    className="flex items-center justify-between rounded border px-3 py-2"
                  >
                    <span className="font-medium">{p.filename ?? p.document_id}</span>
                    <span className="text-muted-foreground">
                      {p.access_level} ({p.user_id ? "Direct User" : `Role: ${p.role}`})
                    </span>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-[#03FF5A]" />
            Document Access Policies
          </CardTitle>
          <CardDescription>
            Grant or revoke per-document READ, ANALYZE, or MANAGE access for specific users or roles.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-5 gap-3 items-end">
            <div className="md:col-span-2">
              <label className="text-xs font-medium text-muted-foreground">Document</label>
              <Select
                aria-label="Policy Document"
                value={selectedDocId}
                onChange={(e) => setSelectedDocId(e.target.value)}
              >
                <option value="">Select a document...</option>
                {(docsQuery.data?.items ?? []).map((doc) => (
                  <option key={doc.document_id} value={doc.document_id}>
                    {doc.filename}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">Grant To</label>
              <Select
                aria-label="Grant Target Type"
                value={grantMode}
                onChange={(e) => setGrantMode(e.target.value as "user" | "role")}
              >
                <option value="user">Specific User</option>
                <option value="role">Role</option>
              </Select>
            </div>
            <div>
              <label className="text-xs font-medium text-muted-foreground">
                {grantMode === "user" ? "User" : "Role"}
              </label>
              {grantMode === "user" ? (
                <Select
                  aria-label="Target User"
                  value={selectedUserId}
                  onChange={(e) => setSelectedUserId(e.target.value)}
                >
                  <option value="">Select user...</option>
                  {(usersQuery.data?.items ?? []).map((u) => (
                    <option key={u.user_id} value={u.user_id}>
                      {u.username} ({u.role})
                    </option>
                  ))}
                </Select>
              ) : (
                <Select
                  aria-label="Target Role"
                  value={selectedRole}
                  onChange={(e) => setSelectedRole(e.target.value as UserRole)}
                >
                  <option value="ANALYST">ANALYST</option>
                  <option value="REVIEWER">REVIEWER</option>
                  <option value="VIEWER">VIEWER</option>
                </Select>
              )}
            </div>
            <div className="flex gap-2">
              <div className="flex-1">
                <label className="text-xs font-medium text-muted-foreground">Level</label>
                <Select
                  aria-label="Access Level"
                  value={accessLevel}
                  onChange={(e) =>
                    setAccessLevel(e.target.value as "READ" | "ANALYZE" | "MANAGE")
                  }
                >
                  <option value="READ">READ</option>
                  <option value="ANALYZE">ANALYZE</option>
                  <option value="MANAGE">MANAGE</option>
                </Select>
              </div>
              <Button
                type="button"
                className="self-end"
                disabled={!selectedDocId || (grantMode === "user" && !selectedUserId) || grantMutation.isPending}
                onClick={() => grantMutation.mutate()}
              >
                Grant
              </Button>
            </div>
          </div>

          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-xs">
              <thead className="bg-muted/50 border-b border-border text-muted-foreground">
                <tr>
                  <th className="p-2.5 text-left font-medium">Document</th>
                  <th className="p-2.5 text-left font-medium">Principal</th>
                  <th className="p-2.5 text-left font-medium">Access Level</th>
                  <th className="p-2.5 text-left font-medium">Granted</th>
                  <th className="p-2.5 text-right font-medium">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {(policiesQuery.data?.items ?? []).length === 0 ? (
                  <tr>
                    <td colSpan={5} className="p-4 text-center text-muted-foreground">
                      No explicit document access policies configured yet. Non-ADMIN users see only explicitly granted documents.
                    </td>
                  </tr>
                ) : (
                  (policiesQuery.data?.items ?? []).map((p) => (
                    <tr key={p.policy_id}>
                      <td className="p-2.5 font-medium">{p.filename ?? p.document_id}</td>
                      <td className="p-2.5">
                        {p.username ? `User: ${p.username}` : `Role: ${p.role ?? "—"}`}
                      </td>
                      <td className="p-2.5">{p.access_level}</td>
                      <td className="p-2.5 text-muted-foreground">{formatDateTime(p.created_at)}</td>
                      <td className="p-2.5 text-right">
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={revokeMutation.isPending}
                          onClick={() =>
                            revokeMutation.mutate({
                              documentId: p.document_id,
                              policyId: p.policy_id,
                            })
                          }
                        >
                          <Trash2 className="h-3 w-3" /> Revoke
                        </Button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
