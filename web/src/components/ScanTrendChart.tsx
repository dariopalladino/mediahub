import { useMemo } from "react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useChartColors } from "../chart-colors";
import type { ActivityItem } from "../api";
import { formatNumber, formatRelative } from "../format";

interface Props {
  items: ActivityItem[];
}

interface Point {
  label: string;
  scanned: number;
  updated: number;
}

export function ScanTrendChart({ items }: Props) {
  const c = useChartColors();

  const points: Point[] = useMemo(() => {
    return [...items]
      .reverse()
      .map((it) => ({
        label: it.started_at ? formatRelative(it.started_at) : `#${it.id}`,
        scanned: it.files_scanned ?? 0,
        updated: it.files_updated ?? 0,
      }));
  }, [items]);

  if (points.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center rounded-xl border border-dashed border-hairline text-sm text-muted">
        No scan history yet
      </div>
    );
  }

  return (
    <div style={{ height: 220 }}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={points} margin={{ left: 4, right: 12, top: 8, bottom: 0 }}>
          <defs>
            <linearGradient id="scanTrendRed" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={c.s1} stopOpacity={0.28} />
              <stop offset="100%" stopColor={c.s1} stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke={c.hairline} vertical={false} />
          <XAxis
            dataKey="label"
            tickLine={false}
            axisLine={{ stroke: c.hairline }}
            tick={{ fill: c.muted, fontSize: 11 }}
            minTickGap={24}
          />
          <YAxis
            tickLine={false}
            axisLine={false}
            width={44}
            tick={{ fill: c.muted, fontSize: 11 }}
            tickFormatter={(v) => formatNumber(Number(v))}
          />
          <Tooltip
            contentStyle={{
              background: c.surface,
              border: `1px solid ${c.hairline}`,
              borderRadius: 12,
              fontSize: 12,
            }}
            labelStyle={{ color: c.ink1, fontWeight: 700 }}
            formatter={(value, name) => [
              formatNumber(Number(value)),
              name === "scanned" ? "files scanned" : "files updated",
            ]}
          />
          <Area
            type="monotone"
            dataKey="scanned"
            stroke={c.s1}
            strokeWidth={2.2}
            fill="url(#scanTrendRed)"
            isAnimationActive={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
