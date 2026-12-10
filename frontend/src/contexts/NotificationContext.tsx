import React, { createContext, useCallback, useContext, useState } from "react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";

export type NotificationTone = "info" | "success" | "warning" | "error";

export interface AppNotification {
  id: string;
  title: string;
  message?: string;
  tone: NotificationTone;
  createdAt: string;
  read: boolean;
}

interface NotificationContextValue {
  notifications: AppNotification[];
  unreadCount: number;
  notify: (input: { title: string; message?: string; tone?: NotificationTone }) => void;
  markAllRead: () => void;
  dismissToast: (id: string) => void;
  clearHistory: () => void;
}

const NotificationContext = createContext<NotificationContextValue | undefined>(undefined);

export function NotificationProvider({ children }: { children: React.ReactNode }) {
  const [notifications, setNotifications] = useState<AppNotification[]>([]);
  const [activeToasts, setActiveToasts] = useState<AppNotification[]>([]);

  const dismissToast = useCallback((id: string) => {
    setActiveToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const notify = useCallback(
    ({ title, message, tone = "info" }: { title: string; message?: string; tone?: NotificationTone }) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      const entry: AppNotification = {
        id,
        title,
        message,
        tone,
        createdAt: new Date().toISOString(),
        read: false,
      };
      setNotifications((prev) => [entry, ...prev].slice(0, 30));
      setActiveToasts((prev) => [entry, ...prev].slice(0, 4));
      window.setTimeout(() => {
        setActiveToasts((prev) => prev.filter((t) => t.id !== id));
      }, 4500);
    },
    []
  );

  const markAllRead = useCallback(() => {
    setNotifications((prev) => prev.map((n) => ({ ...n, read: true })));
  }, []);

  const clearHistory = useCallback(() => {
    setNotifications([]);
  }, []);

  const unreadCount = notifications.filter((n) => !n.read).length;

  return (
    <NotificationContext.Provider
      value={{ notifications, unreadCount, notify, markAllRead, dismissToast, clearHistory }}
    >
      {children}
      <div
        className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm w-full pointer-events-none px-4 sm:px-0"
        aria-live="polite"
      >
        {activeToasts.map((toast) => {
          const Icon =
            toast.tone === "success"
              ? CheckCircle2
              : toast.tone === "error"
                ? XCircle
                : toast.tone === "warning"
                  ? AlertTriangle
                  : Info;
          const borderTone =
            toast.tone === "success"
              ? "border-emerald-500/40"
              : toast.tone === "error"
                ? "border-rose-500/40"
                : toast.tone === "warning"
                  ? "border-amber-500/40"
                  : "border-primary/40";
          const iconTone =
            toast.tone === "success"
              ? "text-emerald-400"
              : toast.tone === "error"
                ? "text-rose-400"
                : toast.tone === "warning"
                  ? "text-amber-400"
                  : "text-brand-blue";

          return (
            <div
              key={toast.id}
              className={`pointer-events-auto flex items-start gap-3 rounded-lg border ${borderTone} bg-surface/95 backdrop-blur-md p-3.5 shadow-xl text-xs transition-all`}
            >
              <Icon className={`h-4 w-4 shrink-0 mt-0.5 ${iconTone}`} />
              <div className="flex-1 min-w-0">
                <p className="font-semibold text-foreground">{toast.title}</p>
                {toast.message && (
                  <p className="text-muted-foreground mt-0.5 break-words">{toast.message}</p>
                )}
              </div>
              <button
                onClick={() => dismissToast(toast.id)}
                className="text-muted-foreground hover:text-foreground"
                aria-label="Dismiss notification"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          );
        })}
      </div>
    </NotificationContext.Provider>
  );
}

export function useNotifications() {
  const ctx = useContext(NotificationContext);
  if (!ctx) {
    return {
      notifications: [] as AppNotification[],
      unreadCount: 0,
      notify: () => {},
      markAllRead: () => {},
      dismissToast: () => {},
      clearHistory: () => {},
    };
  }
  return ctx;
}
