import { Navigate, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "@/contexts/AuthContext";
import type { UserRole } from "@/types/api";
import { LoadingPanel } from "@/components/FeedbackStates";

export function ProtectedRoute({ allowedRoles }: { allowedRoles?: UserRole[] }) {
  const { user, loading, isAuthenticated, bootstrapStatus } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center p-8">
        <LoadingPanel label="Restoring verified session..." />
      </div>
    );
  }

  if (!isAuthenticated) {
    const target = bootstrapStatus && !bootstrapStatus.initialized ? "/register" : "/login";
    return <Navigate to={target} state={{ from: location }} replace />;
  }

  if (allowedRoles && user && !allowedRoles.includes(user.role)) {
    return (
      <div className="p-8 max-w-xl mx-auto text-center space-y-2">
        <h2 className="text-lg font-semibold">Access Restricted</h2>
        <p className="text-sm text-muted-foreground">
          Your role ({user.role}) does not grant access to this page.
        </p>
      </div>
    );
  }

  return <Outlet />;
}
