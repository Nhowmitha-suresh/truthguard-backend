import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Lock } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { extractApiErrorMessage } from "@/lib/api";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Input } from "@/components/ui/primitives";
import { AuthLandingShell } from "@/components/AuthLandingShell";

const loginSchema = z.object({
  identifier: z.string().min(2, "Enter your email or username"),
  password: z.string().min(1, "Enter your password"),
});

type LoginFormValues = z.infer<typeof loginSchema>;

export function LoginPage() {
  const { isAuthenticated, bootstrapStatus, login } = useAuth();
  const navigate = useNavigate();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginFormValues>({
    resolver: zodResolver(loginSchema),
  });

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />;
  }

  if (bootstrapStatus && !bootstrapStatus.initialized) {
    return <Navigate to="/register" replace />;
  }

  const onSubmit = async (values: LoginFormValues) => {
    setErrorMsg(null);
    try {
      await login(values.identifier, values.password);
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
              <Lock className="h-3 w-3" /> Workspace Access
            </span>
            <Link
              to="/register"
              className="text-xs font-medium text-[#7E3AF2] dark:text-[#B299EB] hover:text-[#03FF5A] transition-colors"
            >
              Sign up
            </Link>
          </div>
          <CardTitle className="text-xl text-foreground">Sign in to TruthGuard</CardTitle>
          <CardDescription>
            Cross-Document Evidence Verification &amp; Audit Intelligence
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
            {errorMsg && (
              <div className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive">
                {errorMsg}
              </div>
            )}

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground" htmlFor="login-identifier">
                Email or Username
              </label>
              <Input
                id="login-identifier"
                placeholder="name@organization.com"
                autoComplete="username"
                {...register("identifier")}
              />
              {errors.identifier && (
                <p className="text-xs text-destructive">{errors.identifier.message}</p>
              )}
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground" htmlFor="login-password">
                Password
              </label>
              <Input
                id="login-password"
                type="password"
                placeholder="••••••••"
                autoComplete="current-password"
                {...register("password")}
              />
              {errors.password && (
                <p className="text-xs text-destructive">{errors.password.message}</p>
              )}
            </div>

            <Button type="submit" className="w-full" size="lg" disabled={isSubmitting}>
              {isSubmitting ? "Signing in..." : "Sign In"}
            </Button>
          </form>

          <div className="mt-5 pt-4 border-t border-border/60 text-center text-xs text-muted-foreground">
            Need an account?{" "}
            <Link
              to="/register"
              className="text-[#059669] dark:text-[#03FF5A] font-medium hover:underline"
            >
              Create account
            </Link>
          </div>
        </CardContent>
      </Card>
    </AuthLandingShell>
  );
}
