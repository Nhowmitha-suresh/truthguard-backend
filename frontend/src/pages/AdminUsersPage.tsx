import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Unlock, UserPlus } from "lucide-react";
import { apiClient, extractApiErrorMessage } from "@/lib/api";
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

  const usersQuery = useQuery({
    queryKey: ["admin-users"],
    queryFn: async () => {
      const res = await apiClient.get<PaginatedResponse<UserSummary>>("/api/v1/users?limit=100");
      return res.data;
    },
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
                    <td className="p-3 text-right space-x-2">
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
    </div>
  );
}
