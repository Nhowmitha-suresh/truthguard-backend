import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { UserPlus } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { extractApiErrorMessage } from "@/lib/api";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Input } from "@/components/ui/primitives";
import { AuthLandingShell } from "@/components/AuthLandingShell";

const registerSchema = z.object({
  email: z.string().email("Enter a valid email address"),
  username: z
    .string()
    .min(3, "Minimum 3 characters")
    .regex(/^[a-zA-Z0-9_.-]+$/, "Letters, numbers, ., _, - only"),
  full_name: z.string().max(150).optional(),
  password: z
    .string()
    .min(8, "Password must be at least 8 characters")
    .regex(/[a-zA-Z]/, "Must include a letter")
    .regex(/[0-9]/, "Must include a digit"),
});

type RegisterFormValues = z.infer<typeof registerSchema>;

export function RegisterPage() {
  const { isAuthenticated, bootstrapStatus, register: registerAccount } = useAuth();
  const navigate = useNavigate();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const needsBootstrap = bootstrapStatus ? !bootstrapStatus.initialized : false;

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<RegisterFormValues>({
    resolver: zodResolver(registerSchema),
  });

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />;
  }

  const onSubmit = async (values: RegisterFormValues) => {
    setErrorMsg(null);
    try {
      await registerAccount({ ...values, isBootstrap: needsBootstrap });
      navigate("/dashboard");
    } catch (err) {
      setErrorMsg(extractApiErrorMessage(err));
    }
  };

  return (
    <AuthLandingShell>
      <Card className="w-full border-[#AB6CE8]/35 bg-card p-1">
        <CardHeader className="space-y-2 pb-4">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#AB6CE8]/35 bg-secondaryBg px-2.5 py-0.5 text-[11px] font-medium text-[#7E3AF2] dark:text-[#B299EB]">
              <UserPlus className="h-3 w-3" />
              {needsBootstrap ? "Initial Bootstrap" : "Create Account"}
            </span>
            {!needsBootstrap && (
              <Link
                to="/login"
                className="text-xs font-medium text-[#7E3AF2] dark:text-[#B299EB] hover:text-[#03FF5A] transition-colors"
              >
                Sign in
              </Link>
            )}
          </div>
          <CardTitle className="text-xl text-foreground">
            {needsBootstrap ? "Initialize Administrator" : "Create TruthGuard Account"}
          </CardTitle>
          <CardDescription>
            {needsBootstrap
              ? "First-time setup: create the initial ADMIN account for this workspace."
              : "Self-registered users start with read-only VIEWER access."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit(onSubmit)} className="space-y-3.5">
            {errorMsg && (
              <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive">
                {errorMsg}
              </div>
            )}

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground" htmlFor="reg-email">
                Email
              </label>
              <Input id="reg-email" type="email" placeholder="you@company.com" {...register("email")} />
              {errors.email && <p className="text-xs text-destructive">{errors.email.message}</p>}
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground" htmlFor="reg-username">
                Username
              </label>
              <Input id="reg-username" placeholder="j.analyst" {...register("username")} />
              {errors.username && (
                <p className="text-xs text-destructive">{errors.username.message}</p>
              )}
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground" htmlFor="reg-fullname">
                Full Name (optional)
              </label>
              <Input id="reg-fullname" placeholder="Jordan Taylor" {...register("full_name")} />
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground" htmlFor="reg-password">
                Password
              </label>
              <Input
                id="reg-password"
                type="password"
                placeholder="Min 8 chars, letters + digits"
                {...register("password")}
              />
              {errors.password && (
                <p className="text-xs text-destructive">{errors.password.message}</p>
              )}
            </div>

            <Button type="submit" className="w-full" size="lg" disabled={isSubmitting}>
              {isSubmitting
                ? "Creating account..."
                : needsBootstrap
                ? "Create Admin Account"
                : "Register"}
            </Button>
          </form>

          {!needsBootstrap && (
            <div className="mt-5 pt-4 border-t border-border/60 text-center text-xs text-muted-foreground">
              Already registered?{" "}
              <Link
                to="/login"
                className="text-[#059669] dark:text-[#03FF5A] font-medium hover:underline"
              >
                Sign in
              </Link>
            </div>
          )}
        </CardContent>
      </Card>
    </AuthLandingShell>
  );
}
