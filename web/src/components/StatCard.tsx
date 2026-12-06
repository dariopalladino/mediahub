import type { ReactNode } from "react";

interface Props {
  label: string;
  value: string;
  sub?: ReactNode;
  icon: ReactNode;
  accent?: "s1" | "s3" | "s4" | "s8";
}

const ACCENT: Record<NonNullable<Props["accent"]>, string> = {
  s1: "bg-s1/12 text-s1",
  s3: "bg-s3/12 text-s3",
  s4: "bg-s4/15 text-s4",
  s8: "bg-s8/12 text-s8",
};

export function StatCard({ label, value, sub, icon, accent = "s1" }: Props) {
  return (
    <div className="rounded-xl border border-hairline bg-surface p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[13px] font-medium text-muted">{label}</div>
          <div className="mt-1 truncate text-[26px] font-semibold tracking-tight text-ink tabular-nums">
            {value}
          </div>
        </div>
        <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${ACCENT[accent]}`}>
          {icon}
        </span>
      </div>
      {sub && <div className="mt-2 text-xs text-muted">{sub}</div>}
    </div>
  );
}
