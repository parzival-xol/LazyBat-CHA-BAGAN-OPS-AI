/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#0F1D17",
        surface: "#1F6F5F",
        raised: "#1F6F5F",
        line: "#B7D5C4",
        ink: "#E6F0E8",
        muted: "#D5E8DE",
        primary: "#5DB887",
        "primary-hover": "#7BCB9F",
        "on-primary": "#0B1510",
        gold: "#E3C26B",
        critical: "#FFE1DC",
        warn: "#FFE5AD",
        ok: "#D5F8E5",
        info: "#D3F0FF",
      },
      fontFamily: {
        sans: ["Rubik", "system-ui", "sans-serif"],
        mono: ["ui-monospace", "Roboto Mono", "monospace"],
      },
      borderWidth: { DEFAULT: "2px" },
      borderRadius: { panel: "16px", control: "10px" },
    },
  },
  plugins: [],
};
