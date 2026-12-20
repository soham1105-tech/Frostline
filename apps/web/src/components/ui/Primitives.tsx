import type { ButtonHTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/utils";

/** Subtle Survey-of-India inspired topographic contour lines in Sepal Green L447 (#82856C). */
export function TopographicBackdrop({ className }: { className?: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 800 320"
      fill="none"
      preserveAspectRatio="xMidYMid slice"
      className={cn("pointer-events-none select-none", className)}
    >
      <g stroke="#82856C" strokeWidth="1" opacity="0.14">
        <path d="M-40 280 C 120 210, 230 250, 390 175 C 520 115, 650 160, 840 70" />
        <path d="M-40 245 C 130 175, 250 215, 405 140 C 540 75, 660 120, 840 35" />
        <path d="M-40 210 C 145 140, 265 180, 420 105 C 555 42, 680 85, 840 5" />
        <path d="M-40 175 C 160 105, 280 145, 435 72 C 570 12, 695 50, 840 -25" />
        <path d="M60 325 C 210 265, 330 290, 480 225 C 610 170, 720 205, 840 135" />
        <path d="M180 335 C 310 290, 415 305, 550 255 C 660 215, 750 235, 840 185" />
      </g>
    </svg>
  );
}

export function PrimaryButton({
  className,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...props}
      className={cn(
        "btn-press inline-flex min-h-[46px] items-center justify-center gap-2 rounded-xl bg-[#0D0F0E] px-5 text-sm font-semibold text-white hover:bg-[#232724] disabled:cursor-not-allowed disabled:opacity-45",
        className
      )}
    >
      {children}
    </button>
  );
}

export function SecondaryButton({
  className,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...props}
      className={cn(
        "btn-press inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl border border-canvas-border bg-white px-4 text-sm font-semibold text-ink-primary hover:border-sepal-rule hover:bg-sepal-soft/60 disabled:cursor-not-allowed disabled:opacity-45",
        className
      )}
    >
      {children}
    </button>
  );
}

export function SkeletonBlock({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn("skeleton-shimmer rounded-lg bg-canvas-subtle", className)} />;
}

export function DepletionBar({
  label,
  daysRemaining,
  status,
  unitSummary,
  freezeRisk,
}: {
  label: string;
  daysRemaining: number | null;
  status: string;
  unitSummary: string;
  freezeRisk?: boolean;
}) {
  const pct = daysRemaining === null ? 0 : Math.min(100, Math.round((daysRemaining / 14) * 100));
  const barColor =
    status === "critical"
      ? "bg-signal-critical"
      : status === "warning"
        ? "bg-amber-600"
        : status === "watch"
          ? "bg-sepal"
          : status === "adequate"
            ? "bg-emerald-700"
            : "bg-canvas-border";

  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="font-semibold capitalize text-ink-primary">
          {label.replace("_", " ")}
        </span>
        <span className="shrink-0 font-mono text-[11px] tabular-nums text-ink-secondary">
          {daysRemaining !== null ? `${daysRemaining.toFixed(1)}d` : "No stock data"}
        </span>
      </div>
      <div className="h-2 w-full overflow-hidden rounded-full bg-canvas-subtle">
        <div
          className={cn("h-full rounded-full transition-all duration-200", barColor)}
          style={{ width: `${pct}%` }}
        />
      </div>
      <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-ink-muted">
        <span>{unitSummary}</span>
        {freezeRisk && (
          <span className="rounded bg-signal-telemetryBg px-1.5 py-0.5 text-[10px] font-semibold text-signal-telemetry">
            Freeze Risk
          </span>
        )}
      </div>
    </div>
  );
}

export function EmptyInstrumentState({
  icon,
  title,
  description,
  action,
}: {
  icon: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-start gap-2 rounded-xl border border-dashed border-sepal-rule bg-canvas-ground/70 p-5 text-left">
      <div className="text-sepal-ink">{icon}</div>
      <p className="text-sm font-semibold text-ink-primary">{title}</p>
      <p className="max-w-md text-xs leading-relaxed text-ink-secondary">{description}</p>
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}
