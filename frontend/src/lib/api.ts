import axios, { AxiosError, InternalAxiosRequestConfig } from "axios";
import { getCookie } from "@/lib/utils";

const baseURL = import.meta.env.VITE_API_BASE_URL ?? "";

let accessTokenMemory: string | null = null;

export function setInMemoryAccessToken(token: string | null) {
  accessTokenMemory = token;
}

export function getInMemoryAccessToken(): string | null {
  return accessTokenMemory;
}

export const apiClient = axios.create({
  baseURL,
  withCredentials: true,
  timeout: 60_000,
});

apiClient.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  if (accessTokenMemory) {
    config.headers.Authorization = `Bearer ${accessTokenMemory}`;
  }
  const method = (config.method || "get").toUpperCase();
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const csrf = getCookie("truthguard_csrf");
    if (csrf) {
      config.headers["X-CSRF-Token"] = csrf;
    }
  }
  return config;
});

let refreshPromise: Promise<string | null> | null = null;

apiClient.interceptors.response.use(
  (response) => response,
  async (error: AxiosError<{ message?: string; error_code?: string }>) => {
    const original = error.config as
      | (InternalAxiosRequestConfig & { _retry?: boolean })
      | undefined;

    if (
      error.response?.status === 401 &&
      original &&
      !original._retry &&
      !original.url?.includes("/api/v1/auth/")
    ) {
      original._retry = true;
      try {
        if (!refreshPromise) {
          refreshPromise = axios
            .post<{ access_token: string }>(
              `${baseURL}/api/v1/auth/refresh`,
              {},
              { withCredentials: true }
            )
            .then((res) => {
              setInMemoryAccessToken(res.data.access_token);
              return res.data.access_token;
            })
            .catch(() => {
              setInMemoryAccessToken(null);
              return null;
            })
            .finally(() => {
              refreshPromise = null;
            });
        }
        const newToken = await refreshPromise;
        if (newToken) {
          original.headers.Authorization = `Bearer ${newToken}`;
          return apiClient(original);
        }
      } catch {
        setInMemoryAccessToken(null);
      }
    }
    return Promise.reject(error);
  }
);

export function extractApiErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const data = err.response?.data as
      | { message?: string; details?: { errors?: Array<{ msg?: string }> } }
      | undefined;
    if (data?.message) {
      if (data.details?.errors?.length && data.details.errors[0]?.msg) {
        return `${data.message} (${data.details.errors[0].msg})`;
      }
      return data.message;
    }
    return err.message || "Request failed";
  }
  if (err instanceof Error) return err.message;
  return "Unexpected error";
}
