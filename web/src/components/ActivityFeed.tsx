import type { ActivityItem } from "../api";
import { formatDate, formatNumber, formatRelative } from "../format";

interface Props {
  items: ActivityItem[];
}

export function ActivityFeed({ items }: Props) {
  if (items.length === 0) {
    return (
      <div className="flex h-36 items-center justify-center rounded-xl border border-dashed border-hairline text-sm text-muted">
        No scan runs recorded yet
      </div>
    );
  }

  return (
    <ul className="divide-y divide-hairline/70">
      {items.map((it) => {
        const hasErrors = (it.errors_count ?? 0) > 0;
        const finished = Boolean(it.completed_at);
        return (
          <li key={it.id} className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
            <span
              className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ring-4 ${
                hasErrors
                  ? "bg-brand ring-brand/15"
                  : finished
                    ? "bg-s6 ring-s6/15"
                    : "bg-s4 ring-s4/15"
              }`}
              aria-hidden="true"
            />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-semibold text-ink">Scan run #{it.id}</span>
                <span className="text-xs tabular-nums text-muted" title={formatDate(it.started_at)}>
                  {formatRelative(it.started_at)}
                </span>
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-2">
                <span className="tabular-nums">
                  <strong className="font-semibold text-ink">{formatNumber(it.files_scanned ?? 0)}</strong> scanned
                </span>
                <span className="tabular-nums">
                  <strong className="font-semibold text-ink">{formatNumber(it.files_updated ?? 0)}</strong> updated
                </span>
                {hasErrors && (
                  <span className="rounded-full bg-surface-tint px-2 py-0.5 font-semibold text-brand tabular-nums">
                    {formatNumber(it.errors_count)} errors
                  </span>
                )}
              </div>
            </div>
          </li>
        );
      })}
    </ul>
  );
}
