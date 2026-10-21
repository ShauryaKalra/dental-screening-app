/** Tailwind is only a utility layer here: every colour and font comes from our own tokens in src/index.css. */
/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    colors: {
      transparent: "transparent",
      current: "currentColor",
      bone: "var(--bone)",
      enamel: "var(--enamel)",
      ink: "var(--ink)",
      muted: "var(--muted)",
      gum: "var(--gum)",
      sage: "var(--sage)",
      persimmon: "var(--persimmon)",
      rule: "var(--rule)",
    },
    fontFamily: {
      display: ["var(--font-display)"],
      sans: ["var(--font-sans)"],
      mono: ["var(--font-mono)"],
    },
    borderRadius: { none: "0", sm: "3px", DEFAULT: "3px", full: "9999px" },
    extend: {},
  },
  plugins: [],
};
