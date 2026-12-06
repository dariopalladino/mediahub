import type { ActivityItem } from "../api";
import { formatNumber, formatDate, formatRelative } from "../format";

interface Props {
  items: ActivityItem[];
}

export function ActivityFeed({ items }: Props) {
  if (items.length === 0) {
    return <div className="py-10 text-center text-sm text-muted">No scan activity recorded yet.</div>;
  }

  return (
    <ol className="relative space-y-4 before:absolute before:left-[7px] before:top-1.5 before:h-full before:w-px before:bg-hairline">
      {items.map((it) => (
        <li key={it.id} className="relative pl-6">
          {/* Node */}
          <span
            className={`absolute left-0 top-1 h-[15px] w-[15px] rounded-full border-2 border-surface ${
              (it.errors_count ?? 0) > 0 ? "bg-s8" : "bg-s3"
            }`}
          />
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-sm font-medium text-ink">Scan run #{it.id}</span>
            <span className="shrink-0 text-xs text-muted" title={formatDate(it.started_at)}>
              {formatRelative(it.started_at)}
            </span>
          </div>
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-muted">
            <span>
              {formatNumber(it.files_scanned)} scanned
            </span>
            <span>{formatNumber(it.files_updated)} updated</span>
            {(it.errors_count ?? 0) > 0 && <span className="text-s8">{formatNumber(it.errors_count)} errors</span>}
          </div>
        </li>
      ))}
    </ol>
  );
}
