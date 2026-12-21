import React, { useEffect, useRef, useState } from "react";
import { ChevronDown, X } from "lucide-react";
import { cn } from "@/lib/utils";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "default" | "secondary" | "outline" | "destructive" | "ghost";
  size?: "sm" | "md" | "lg";
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "default", size = "md", type = "button", ...props }, ref) => {
    const variants: Record<NonNullable<ButtonProps["variant"]>, string> = {
      default:
        "bg-[#03FF5A] text-[#0A0B14] font-semibold hover:bg-[#22FF6E] hover:shadow-[0_0_20px_rgba(3,255,90,0.34)] active:bg-[#00E550]",
      secondary:
        "border border-[#AB6CE8]/35 bg-elevated text-foreground hover:border-[#03FF5A]/55 hover:shadow-[0_0_16px_rgba(3,255,90,0.16)]",
      outline:
        "border border-[#AB6CE8]/40 bg-transparent text-foreground hover:border-[#03FF5A]/60 hover:bg-card/80 hover:shadow-[0_0_16px_rgba(3,255,90,0.16)]",
      destructive:
        "bg-[#EF4444]/90 text-[#FBF7F6] hover:bg-[#EF4444] hover:shadow-[0_0_14px_rgba(239,68,68,0.28)]",
      ghost:
        "bg-transparent text-foreground hover:bg-[#AB6CE8]/15 hover:text-foreground",
    };
    const sizes: Record<NonNullable<ButtonProps["size"]>, string> = {
      sm: "h-8 px-3 text-xs",
      md: "h-9 px-3.5 text-xs sm:text-sm",
      lg: "h-10 px-5 text-sm",
    };
    return (
      <button
        ref={ref}
        type={type}
        className={cn(
          "inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#AB6CE8] disabled:pointer-events-none disabled:opacity-75 dark:disabled:opacity-100 dark:disabled:bg-[#221D35] dark:disabled:text-[#8F86B5] dark:disabled:border-[#AB6CE8]/20 dark:disabled:shadow-none",
          variants[variant],
          sizes[size],
          className
        )}
        {...props}
      />
    );
  }
);
Button.displayName = "Button";

export function Card({
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "rounded-xl border border-border dark:border-[#AB6CE8]/22 bg-card text-card-foreground shadow-[0_10px_28px_rgba(4,5,12,0.12)] dark:shadow-[0_12px_32px_rgba(4,5,12,0.45)] transition-colors",
        className
      )}
      {...props}
    >
      {children}
    </div>
  );
}

export function CardHeader({
  className,
  children,
}: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex flex-col space-y-1 p-4 sm:p-5 pb-3", className)}>{children}</div>;
}

export function CardTitle({
  className,
  children,
}: React.HTMLAttributes<HTMLHeadingElement>) {
  return <h3 className={cn("text-sm sm:text-base font-semibold tracking-tight", className)}>{children}</h3>;
}

export function CardDescription({
  className,
  children,
}: React.HTMLAttributes<HTMLParagraphElement>) {
  return <p className={cn("text-xs text-muted-foreground leading-relaxed", className)}>{children}</p>;
}

export function CardContent({
  className,
  children,
}: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("p-4 sm:p-5 pt-2", className)}>{children}</div>;
}

export const Input = React.forwardRef<
  HTMLInputElement,
  React.InputHTMLAttributes<HTMLInputElement>
>(({ className, ...props }, ref) => (
  <input
    ref={ref}
    className={cn(
      "flex h-9 w-full rounded-lg border border-input dark:border-[#AB6CE8]/32 bg-background dark:bg-[#151520] px-3 py-1 text-sm text-foreground shadow-sm transition-colors placeholder:text-muted-foreground focus-visible:outline-none focus-visible:border-[#AB6CE8] focus-visible:ring-2 focus-visible:ring-[#AB6CE8]/35 disabled:opacity-50",
      className
    )}
    {...props}
  />
));
Input.displayName = "Input";

export const Textarea = React.forwardRef<
  HTMLTextAreaElement,
  React.TextareaHTMLAttributes<HTMLTextAreaElement>
>(({ className, ...props }, ref) => (
  <textarea
    ref={ref}
    className={cn(
      "flex min-h-[84px] w-full rounded-lg border border-input dark:border-[#AB6CE8]/32 bg-background dark:bg-[#151520] px-3 py-2 text-sm text-foreground shadow-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:border-[#AB6CE8] focus-visible:ring-2 focus-visible:ring-[#AB6CE8]/35 disabled:opacity-50",
      className
    )}
    {...props}
  />
));
Textarea.displayName = "Textarea";

export const Select = React.forwardRef<
  HTMLSelectElement,
  React.SelectHTMLAttributes<HTMLSelectElement>
>(({ className, ...props }, ref) => (
  <select
    ref={ref}
    className={cn(
      "flex h-9 w-full rounded-lg border border-input dark:border-[#AB6CE8]/32 bg-background dark:bg-[#151520] px-3 py-1 text-sm text-foreground shadow-sm focus-visible:outline-none focus-visible:border-[#AB6CE8] focus-visible:ring-2 focus-visible:ring-[#AB6CE8]/35 disabled:opacity-50",
      className
    )}
    {...props}
  />
));
Select.displayName = "Select";

export function Badge({
  children,
  variant = "neutral",
  className,
}: {
  children: React.ReactNode;
  variant?: "neutral" | "blue" | "cyan" | "violet" | "verified" | "contradicted" | "partial";
  className?: string;
}) {
  const map: Record<string, string> = {
    neutral: "border-border dark:border-[#AB6CE8]/25 bg-secondary text-secondary-foreground",
    blue: "border-[#AB6CE8]/35 bg-[#AB6CE8]/15 text-[#7E3AF2] dark:text-[#B299EB]",
    cyan: "border-[#67B8A1]/40 bg-[#67B8A1]/15 text-[#0F766E] dark:text-[#67B8A1]",
    violet: "border-[#AB6CE8]/40 bg-[#AB6CE8]/18 text-[#7E3AF2] dark:text-[#AB6CE8]",
    verified: "border-[#03FF5A]/40 bg-[#03FF5A]/12 text-[#15803D] dark:text-[#03FF5A]",
    contradicted: "border-[#EF4444]/40 bg-[#EF4444]/15 text-[#B91C1C] dark:text-[#F87171]",
    partial: "border-[#F59E0B]/40 bg-[#F59E0B]/15 text-[#B45309] dark:text-[#FBBF24]",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium",
        map[variant],
        className
      )}
    >
      {children}
    </span>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-md bg-muted/70", className)} />;
}

export function Tooltip({
  label,
  children,
  side = "right",
}: {
  label: string;
  children: React.ReactNode;
  side?: "top" | "right" | "bottom";
}) {
  const posClass =
    side === "right"
      ? "left-full top-1/2 -translate-y-1/2 ml-2"
      : side === "bottom"
        ? "top-full left-1/2 -translate-x-1/2 mt-1.5"
        : "bottom-full left-1/2 -translate-x-1/2 mb-1.5";
  return (
    <div className="group/tip relative inline-flex">
      {children}
      <span
        role="tooltip"
        className={cn(
          "pointer-events-none absolute z-50 whitespace-nowrap rounded-md border border-border bg-elevated px-2 py-1 text-[11px] font-medium text-foreground shadow-md opacity-0 transition-opacity group-hover/tip:opacity-100",
          posClass
        )}
      >
        {label}
      </span>
    </div>
  );
}

export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  maxWidthClass = "max-w-xl",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: React.ReactNode;
  maxWidthClass?: string;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={onClose}
    >
      <div
        className={cn(
          "w-full rounded-xl border border-border bg-card shadow-2xl overflow-hidden",
          maxWidthClass
        )}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4 border-b px-5 py-4">
          <div>
            <h2 className="text-base font-semibold">{title}</h2>
            {description && <p className="text-xs text-muted-foreground mt-0.5">{description}</p>}
          </div>
          <button
            onClick={onClose}
            className="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground"
            aria-label="Close modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="p-5 max-h-[75vh] overflow-y-auto">{children}</div>
      </div>
    </div>
  );
}

export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  children,
  widthClass = "max-w-xl",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  children: React.ReactNode;
  widthClass?: string;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/55 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={onClose}
    >
      <div
        className={cn(
          "h-full w-full bg-card border-l border-border shadow-2xl flex flex-col",
          widthClass
        )}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4 border-b px-5 py-4 shrink-0">
          <div className="min-w-0">
            <h2 className="text-base font-semibold truncate">{title}</h2>
            {subtitle && <p className="text-xs text-muted-foreground mt-0.5 truncate">{subtitle}</p>}
          </div>
          <button
            onClick={onClose}
            className="rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground"
            aria-label="Close drawer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}

export function Dropdown({
  trigger,
  children,
  align = "right",
}: {
  trigger: React.ReactNode;
  children: React.ReactNode;
  align?: "left" | "right";
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  return (
    <div ref={ref} className="relative inline-block">
      <div onClick={() => setOpen((o) => !o)}>{trigger}</div>
      {open && (
        <div
          onClick={() => setOpen(false)}
          className={cn(
            "absolute z-40 mt-2 min-w-[200px] rounded-lg border border-border bg-card p-1.5 shadow-xl",
            align === "right" ? "right-0" : "left-0"
          )}
        >
          {children}
        </div>
      )}
    </div>
  );
}

export function DropdownLabel({ label }: { label: string }) {
  return (
    <div className="inline-flex items-center gap-1 text-xs font-medium">
      <span>{label}</span>
      <ChevronDown className="h-3.5 w-3.5 opacity-60" />
    </div>
  );
}
