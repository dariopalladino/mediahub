import { useChartColors } from "../chart-colors";
import { formatBytes, formatNumber } from "../format";

interface Props {
  totalSize: number;
  duplicateSize: number;
}

/** Part-to-whole storage meter: unique vs recoverable duplicate bytes. */
export function StorageMeter({ totalSize, duplicateSize }: Props) {
  const c = useChartColors();
  const pct = totalSize > 0 ? Math.min(100, (duplicateSize / totalSize) * 100) : 0;
  const unique = Math.max(0, totalSize - duplicateSize);

  return (
    <div>
      <div className="flex h-3.5 w-full overflow-hidden rounded-full bg-surface-2">
        <div
          className="h-full transition-all"
          style={{ width: `${100 - pct}%`, background: c.ink2, opacity: 0.25 }}
        />
        {pct > 0 && <div className="h-full w-[2px] bg-surface" />}
        {pct > 0 && (
          <div className="h-full transition-all" style={{ width: `${pct}%`, background: c.s1 }} />
        )}
      </div>

      <div className="mt-4 space-y-2.5">
        <div className="flex items-center gap-2.5 text-sm">
          <span className="h-3 w-3 rounded-[4px] bg-ink-2/25" />
          <span className="text-ink-2">Unique content</span>
          <span className="ml-auto font-semibold tabular-nums text-ink">{formatBytes(unique)}</span>
        </div>
        <div className="flex items-center gap-2.5 text-sm">
          <span className="h-3 w-3 rounded-[4px] bg-brand" />
          <span className="text-ink-2">Duplicate copies</span>
          <span className="ml-auto font-semibold tabular-nums text-brand">
            {formatBytes(duplicateSize)}
          </span>
        </div>
      </div>

      <p className="mt-3 text-xs text-muted">
        <span className="font-semibold text-ink">
          {formatNumber(Math.round(pct * 10) / 10)}%
        </span>{" "}
        of indexed storage is duplicated
      </p>
    </div>
  );
}
