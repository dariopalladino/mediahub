/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Surfaces & ink — light/dark via CSS vars (see index.css)
        surface: "rgb(var(--surface-1) / <alpha-value>)",
        "surface-2": "rgb(var(--surface-2) / <alpha-value>)",
        page: "rgb(var(--page) / <alpha-value>)",
        ink: "rgb(var(--ink-1) / <alpha-value>)",
        "ink-2": "rgb(var(--ink-2) / <alpha-value>)",
        muted: "rgb(var(--muted) / <alpha-value>)",
        hairline: "rgb(var(--hairline) / <alpha-value>)",
        // Categorical series (validated palette, light steps)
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
        sans: ["system-ui", "-apple-system", "Segoe UI", "sans-serif"],
      },
    },
  },
  plugins: [],
};
