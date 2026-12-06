// Resolve the design tokens to concrete colors at runtime so recharts (which
// needs literal color strings, not CSS vars) stays in sync with light/dark.

import { useMemo } from "react";
import { useThemeCtx } from "./theme-context";

function cssVar(name: string): string {
  const raw = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  // Tokens are stored as "R G B" triplets; recharts wants a usable color.
  if (/^\d+\s+\d+\s+\d+$/.test(raw)) {
    const [r, g, b] = raw.split(/\s+/).map((n) => parseInt(n, 10));
    return `rgb(${r}, ${g}, ${b})`;
  }
  return raw || "transparent";
}

export interface ChartColors {
  s1: string;
  s2: string;
  s3: string;
  s4: string;
  s5: string;
  s6: string;
  s7: string;
  s8: string;
  ink1: string;
  ink2: string;
  muted: string;
  hairline: string;
  surface: string;
}

export function chartColors(): ChartColors {
  return {
    s1: cssVar("--s1"),
    s2: cssVar("--s2"),
    s3: cssVar("--s3"),
    s4: cssVar("--s4"),
    s5: cssVar("--s5"),
    s6: cssVar("--s6"),
    s7: cssVar("--s7"),
    s8: cssVar("--s8"),
    ink1: cssVar("--ink-1"),
    ink2: cssVar("--ink-2"),
    muted: cssVar("--muted"),
    hairline: cssVar("--hairline"),
    surface: cssVar("--surface-1"),
  };
}

/** Ordered categorical ramp (s1..s8) for multi-series use. */
export function seriesRamp(c: ChartColors): string[] {
  return [c.s1, c.s2, c.s3, c.s4, c.s5, c.s6, c.s7, c.s8];
}

/**
 * Theme-aware colors for charts. Recharts bakes the strings it's given into SVG
 * attributes, so we re-resolve from the live CSS vars whenever the theme flips.
 */
export function useChartColors(): ChartColors {
  const { theme } = useThemeCtx();
  return useMemo(() => chartColors(), [theme]);
}
