import type { ReactNode } from "react";

interface Props {
  label: string;
  value: string;
  sub?: ReactNode;
  icon: ReactNode;
  /** Red-first accent variants */
  tone?: "brand" | "neutral" | "good" | "critical";
}

const TONE_ICON: Record<NonNullable<Props["tone"]>, string> = {
  brand: "bg-surface-tint text-brand border-brand/15",
  neutral: "bg-surface-2 text-ink-2 border-hairline",
  good: "bg-s6/10 text-s6 border-s6/20",
  critical: "bg-brand text-white border-brand",
};

export function StatCard({ label, value, sub, icon, tone = "brand" }: Props) {
  return (
    <div className="card p-5 transition-shadow hover:shadow-elevated">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-xs font-semibold uppercase tracking-wider text-muted">{label}</div>
          <div className="mt-2 truncate text-2xl font-bold tracking-tight text-ink tabular-nums sm:text-[28px]">
            {value}
          </div>
        </div>
        <span
          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border ${TONE_ICON[tone]}`}
        >
          {icon}
        </span>
      </div>
      {sub && <div className="mt-2.5 text-xs text-muted">{sub}</div>}
    </div>
  );
}
