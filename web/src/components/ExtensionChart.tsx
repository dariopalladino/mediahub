import { useMemo } from "react";
import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useChartColors } from "../chart-colors";
import { formatNumber } from "../format";

interface Props {
  byExtension: Record<string, number>;
}

const TOP_N = 8;

interface Row {
  name: string;
  count: number;
}

/** Ranked horizontal bars, one hue (largest first). Tail folds into "Other". */
export function ExtensionChart({ byExtension }: Props) {
  const c = useChartColors();

  const rows: Row[] = useMemo(() => {
    const entries = Object.entries(byExtension).sort((a, b) => b[1] - a[1]);
    const top = entries.slice(0, TOP_N).map(([name, count]) => ({ name: name || "unknown", count }));
    const rest = entries.slice(TOP_N).reduce((sum, [, n]) => sum + n, 0);
    if (rest > 0) top.push({ name: "other", count: rest });
    return top;
  }, [byExtension]);

  if (rows.length === 0) {
    return <Empty />;
  }

  return (
    <div>
      <div style={{ height: Math.max(200, rows.length * 34) }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} layout="vertical" margin={{ left: 8, right: 56, top: 4, bottom: 0 }}>
            <XAxis type="number" hide />
            <YAxis
              type="category"
              dataKey="name"
              width={64}
              tickLine={false}
              axisLine={false}
              tick={{ fill: c.ink2, fontSize: 12 }}
            />
            <Tooltip
              cursor={{ fill: "rgba(128,128,128,0.08)" }}
              contentStyle={{
                background: c.surface,
                border: `1px solid ${c.hairline}`,
                borderRadius: 8,
                fontSize: 12,
              }}
              labelStyle={{ color: c.ink1, fontWeight: 600 }}
              formatter={(value) => [formatNumber(Number(value)), "files"]}
            />
            <Bar dataKey="count" radius={[0, 4, 4, 0]} barSize={18} isAnimationActive={false}>
              {rows.map((r) => (
                <Cell key={r.name} fill={c.s1} opacity={r.name === "other" ? 0.45 : 1} />
              ))}
              <LabelList
                dataKey="count"
                position="right"
                formatter={(v: number | string) => formatNumber(Number(v))}
                style={{ fill: c.ink2, fontSize: 12 }}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <p className="mt-1 text-right text-[11px] text-muted">top {TOP_N} extensions · one hue by rank</p>
    </div>
  );
}

function Empty() {
  return <div className="flex h-40 items-center justify-center text-sm text-muted">No extension data</div>;
}
