import { useChartColors } from "../chart-colors";
import { formatBytes, formatNumber } from "../format";

interface Props {
  totalSize: number;
  duplicateSize: number;
}

/** Part-to-whole meter: how much of the indexed storage is duplicated. */
export function StorageMeter({ totalSize, duplicateSize }: Props) {
  const c = useChartColors();
  const pct = totalSize > 0 ? Math.min(100, (duplicateSize / totalSize) * 100) : 0;
  const unique = Math.max(0, totalSize - duplicateSize);

  return (
    <div>
      {/* Single stacked bar: unique (s1) + duplicate (s8), 2px surface gap */}
      <div className="flex h-4 w-full overflow-hidden rounded-full bg-surface-2">
        <div className="h-full" style={{ width: `${100 - pct}%`, background: c.s1 }} />
        {pct > 0 && <div className="h-full w-[2px] bg-surface" />}
        {pct > 0 && <div className="h-full" style={{ width: `${pct}%`, background: c.s8 }} />}
      </div>

      <div className="mt-3 space-y-2">
        <LegendRow color={c.s1} label="Unique" value={formatBytes(unique)} />
        <LegendRow color={c.s8} label="Duplicates" value={formatBytes(duplicateSize)} />
      </div>

      <p className="mt-3 text-xs text-muted">
        {formatNumber(Math.round(pct * 10) / 10)}% of indexed storage is duplicated
      </p>
    </div>
  );
}

function LegendRow({ color, label, value }: { color: string; label: string; value: string }) {
  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="h-3 w-3 rounded-[3px]" style={{ background: color }} />
      <span className="text-ink-2">{label}</span>
      <span className="ml-auto font-medium tabular-nums text-ink">{value}</span>
    </div>
  );
}
