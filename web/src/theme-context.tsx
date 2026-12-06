import { createContext, useContext } from "react";
import type { ReactNode } from "react";
import { useTheme, type Theme } from "./theme";

interface ThemeValue {
  theme: Theme;
  toggle: () => void;
}

const Ctx = createContext<ThemeValue | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const value = useTheme();
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useThemeCtx(): ThemeValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useThemeCtx must be used within a ThemeProvider");
  return v;
}
