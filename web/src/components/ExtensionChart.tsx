import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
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

/** Ranked horizontal bars in crimson red. Clicking a bar filters Files by that extension. */
export function ExtensionChart({ byExtension }: Props) {
  const c = useChartColors();
  const navigate = useNavigate();

  const rows: Row[] = useMemo(() => {
    const entries = Object.entries(byExtension).sort((a, b) => b[1] - a[1]);
    const top = entries.slice(0, TOP_N).map(([name, count]) => ({ name: name || "unknown", count }));
    const rest = entries.slice(TOP_N).reduce((sum, [, n]) => sum + n, 0);
    if (rest > 0) top.push({ name: "other", count: rest });
    return top;
  }, [byExtension]);

  if (rows.length === 0) {
    return (
      <div className="flex h-44 items-center justify-center rounded-xl border border-dashed border-hairline text-sm text-muted">
        No extension data yet
      </div>
    );
  }

  return (
    <div>
      <div style={{ height: Math.max(220, rows.length * 36) }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} layout="vertical" margin={{ left: 4, right: 56, top: 4, bottom: 0 }}>
            <XAxis type="number" hide />
            <YAxis
              type="category"
              dataKey="name"
              width={68}
              tickLine={false}
              axisLine={false}
              tick={{ fill: c.ink2, fontSize: 12, fontFamily: "ui-monospace, monospace" }}
            />
            <Tooltip
              cursor={{ fill: "rgba(220, 38, 38, 0.06)" }}
              contentStyle={{
                background: c.surface,
                border: `1px solid ${c.hairline}`,
                borderRadius: 12,
                fontSize: 12,
                boxShadow: "0 4px 12px rgba(0,0,0,0.08)",
              }}
              labelStyle={{ color: c.ink1, fontWeight: 700 }}
              formatter={(value) => [formatNumber(Number(value)), "files"]}
            />
            <Bar
              dataKey="count"
              radius={[0, 6, 6, 0]}
              barSize={20}
              isAnimationActive={false}
              className="cursor-pointer"
              onClick={(entry) => {
                const name = entry?.name;
                if (name && name !== "other" && name !== "unknown") {
                  navigate(`/files?ext=${encodeURIComponent(name)}`);
                }
              }}
            >
              {rows.map((r, i) => (
                <Cell
                  key={r.name}
                  fill={c.s1}
                  fillOpacity={r.name === "other" ? 0.35 : Math.max(0.45, 1 - i * 0.06)}
                />
              ))}
              <LabelList
                dataKey="count"
                position="right"
                formatter={(v: number | string) => formatNumber(Number(v))}
                style={{ fill: c.ink2, fontSize: 12, fontWeight: 500 }}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <p className="mt-2 text-right text-[11px] text-muted">
        Click any bar to filter files by extension
      </p>
    </div>
  );
}
