/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Surfaces & ink — crisp red & white light default, charcoal & red dark mode
        surface: "rgb(var(--surface-1) / <alpha-value>)",
        "surface-2": "rgb(var(--surface-2) / <alpha-value>)",
        "surface-tint": "rgb(var(--surface-tint) / <alpha-value>)",
        page: "rgb(var(--page) / <alpha-value>)",
        ink: "rgb(var(--ink-1) / <alpha-value>)",
        "ink-2": "rgb(var(--ink-2) / <alpha-value>)",
        muted: "rgb(var(--muted) / <alpha-value>)",
        hairline: "rgb(var(--hairline) / <alpha-value>)",

        // Brand & semantic accents
        brand: "rgb(var(--brand) / <alpha-value>)",
        "brand-hover": "rgb(var(--brand-hover) / <alpha-value>)",
        "brand-soft": "rgb(var(--brand-soft) / <alpha-value>)",

        // Categorical & status tokens (used by charts & badges)
        s1: "rgb(var(--s1) / <alpha-value>)",
        s2: "rgb(var(--s2) / <alpha-value>)",
        s3: "rgb(var(--s3) / <alpha-value>)",
        s4: "rgb(var(--s4) / <alpha-value>)",
        s5: "rgb(var(--s5) / <alpha-value>)",
        s6: "rgb(var(--s6) / <alpha-value>)",
        s7: "rgb(var(--s7) / <alpha-value>)",
        s8: "rgb(var(--s8) / <alpha-value>)",
      },
      fontFamily: {
        sans: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "sans-serif",
        ],
        mono: [
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Monaco",
          "Consolas",
          "monospace",
        ],
      },
      boxShadow: {
        card: "0 1px 2px 0 rgb(15 15 16 / 0.04), 0 1px 3px 0 rgb(15 15 16 / 0.03)",
        elevated: "0 10px 30px -10px rgb(15 15 16 / 0.14), 0 4px 10px -4px rgb(15 15 16 / 0.06)",
      },
    },
  },
  plugins: [],
};
