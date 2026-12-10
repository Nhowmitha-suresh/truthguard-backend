import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiClient, setInMemoryAccessToken } from "@/lib/api";
import type {
  AuthTokenResponse,
  BootstrapStatusResponse,
  UserRole,
  UserSummary,
} from "@/types/api";

interface AuthContextValue {
  user: UserSummary | null;
  bootstrapStatus: BootstrapStatusResponse | null;
  loading: boolean;
  isAuthenticated: boolean;
  hasRole: (...roles: UserRole[]) => boolean;
  login: (identifier: string, password: string) => Promise<UserSummary>;
  register: (payload: {
    email: string;
    username: string;
    full_name?: string;
    password: string;
    isBootstrap?: boolean;
  }) => Promise<UserSummary>;
  logout: () => Promise<void>;
  refreshSession: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserSummary | null>(null);
  const [bootstrapStatus, setBootstrapStatus] = useState<BootstrapStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshSession = useCallback(async () => {
    setLoading(true);
    try {
      const statusRes = await apiClient.get<BootstrapStatusResponse>(
        "/api/v1/auth/bootstrap-status"
      );
      setBootstrapStatus(statusRes.data);

      try {
        const meRes = await apiClient.get<UserSummary>("/api/v1/auth/me");
        setUser(meRes.data);
      } catch {
        setInMemoryAccessToken(null);
        setUser(null);
      }
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshSession();
  }, [refreshSession]);

  const login = useCallback(async (identifier: string, password: string) => {
    const res = await apiClient.post<AuthTokenResponse>("/api/v1/auth/login", {
      identifier,
      password,
    });
    setInMemoryAccessToken(res.data.access_token);
    setUser(res.data.user);
    return res.data.user;
  }, []);

  const register = useCallback(
    async ({
      email,
      username,
      full_name,
      password,
      isBootstrap,
    }: {
      email: string;
      username: string;
      full_name?: string;
      password: string;
      isBootstrap?: boolean;
    }) => {
      const endpoint = isBootstrap ? "/api/v1/auth/bootstrap" : "/api/v1/auth/register";
      const res = await apiClient.post<AuthTokenResponse>(endpoint, {
        email,
        username,
        full_name: full_name || "",
        password,
      });
      setInMemoryAccessToken(res.data.access_token);
      setUser(res.data.user);
      const statusRes = await apiClient.get<BootstrapStatusResponse>(
        "/api/v1/auth/bootstrap-status"
      );
      setBootstrapStatus(statusRes.data);
      return res.data.user;
    },
    []
  );

  const logout = useCallback(async () => {
    try {
      await apiClient.post("/api/v1/auth/logout", {});
    } finally {
      setInMemoryAccessToken(null);
      setUser(null);
    }
  }, []);

  const hasRole = useCallback(
    (...roles: UserRole[]) => {
      if (!user) return false;
      return roles.includes(user.role);
    },
    [user]
  );

  return (
    <AuthContext.Provider
      value={{
        user,
        bootstrapStatus,
        loading,
        isAuthenticated: Boolean(user),
        hasRole,
        login,
        register,
        logout,
        refreshSession,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
