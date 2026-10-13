/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: { sans: ['"Inter"', "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"] },
      colors: {
        ink: "#1f2933",
        calm: { 50: "#f0f9f7", 100: "#d9f0ec", 600: "#0f766e", 700: "#0b5f58", 800: "#0a4a45" },
      },
    },
  },
  plugins: [],
};
