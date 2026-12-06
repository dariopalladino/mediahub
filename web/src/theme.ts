import { useCallback, useEffect, useState } from "react";

export type Theme = "light" | "dark";
const KEY = "mediahub-theme";

function detect(): Theme {
  try {
    const stored = localStorage.getItem(KEY);
    if (stored === "light" || stored === "dark") return stored;
  } catch {
    /* storage unavailable */
  }
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

/** Apply the theme class to <html> immediately (synchronous, pre-paint). */
export function applyTheme(theme: Theme) {
  document.documentElement.classList.toggle("dark", theme === "dark");
}

/** Call once before first render so the initial paint uses the right theme. */
export function initTheme() {
  applyTheme(detect());
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(detect);

  // Keep the class in sync (covers external changes / first mount).
  useEffect(() => {
    applyTheme(theme);
    try {
      localStorage.setItem(KEY, theme);
    } catch {
      /* storage unavailable */
    }
  }, [theme]);

  const toggle = useCallback(() => {
    setTheme((t) => {
      const next: Theme = t === "dark" ? "light" : "dark";
      // Apply synchronously so the very next render reads fresh CSS vars.
      applyTheme(next);
      return next;
    });
  }, []);

  return { theme, toggle };
}
