import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { ShieldCheck } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { extractApiErrorMessage } from "@/lib/api";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Input } from "@/components/ui/primitives";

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
    <div className="min-h-screen flex items-center justify-center bg-muted/40 p-4">
      <Card className="w-full max-w-md shadow-lg">
        <CardHeader className="text-center items-center space-y-2">
          <div className="h-11 w-11 rounded-xl bg-primary text-primary-foreground flex items-center justify-center">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <CardTitle className="text-xl">
            {needsBootstrap ? "Initialize Administrator" : "Create TruthGuard Account"}
          </CardTitle>
          <CardDescription>
            {needsBootstrap
              ? "First-time setup: create the initial ADMIN account for this workspace."
              : "Self-registered users start with read-only VIEWER access."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
            {errorMsg && (
              <div className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive">
                {errorMsg}
              </div>
            )}

            <div className="space-y-1.5">
              <label className="text-xs font-medium" htmlFor="reg-email">
                Email
              </label>
              <Input id="reg-email" type="email" placeholder="you@company.com" {...register("email")} />
              {errors.email && <p className="text-xs text-destructive">{errors.email.message}</p>}
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium" htmlFor="reg-username">
                Username
              </label>
              <Input id="reg-username" placeholder="j.analyst" {...register("username")} />
              {errors.username && (
                <p className="text-xs text-destructive">{errors.username.message}</p>
              )}
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium" htmlFor="reg-fullname">
                Full Name (optional)
              </label>
              <Input id="reg-fullname" placeholder="Jordan Taylor" {...register("full_name")} />
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium" htmlFor="reg-password">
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

            <Button type="submit" className="w-full" disabled={isSubmitting}>
              {isSubmitting
                ? "Creating account..."
                : needsBootstrap
                ? "Create Admin Account"
                : "Register"}
            </Button>
          </form>

          {!needsBootstrap && (
            <div className="mt-5 text-center text-xs text-muted-foreground">
              Already registered?{" "}
              <Link to="/login" className="text-primary font-medium hover:underline">
                Sign in
              </Link>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
