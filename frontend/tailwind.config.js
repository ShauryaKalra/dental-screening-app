/** Tailwind is only a utility layer here: every colour and font comes from our own tokens in src/index.css. */
/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    colors: {
      transparent: "transparent",
      current: "currentColor",
      page: "var(--page)",
      panel: "var(--panel)",
      raised: "var(--raised)",
      line: "var(--line)",
      edge: "var(--edge)",
      fg: "var(--fg)",
      muted: "var(--muted)",
      accent: "var(--accent)",
      "on-accent": "var(--on-accent)",
      ok: "var(--ok)",
      warn: "var(--warn)",
      alert: "var(--alert)",
    },
    fontFamily: {
      display: ["var(--font-display)"],
      sans: ["var(--font-sans)"],
      mono: ["var(--font-mono)"],
    },
    borderRadius: { none: "0", sm: "6px", DEFAULT: "10px", lg: "16px", full: "9999px" },
    extend: {},
  },
  plugins: [],
};
