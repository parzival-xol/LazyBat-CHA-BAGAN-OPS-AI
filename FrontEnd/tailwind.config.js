/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#0F1D17",
        surface: "#162A21",
        raised: "#1D3629",
        line: "#2C4A39",
        ink: "#E6F0E8",
        muted: "#9DB5A5",
        primary: "#5DB887",
        "primary-hover": "#7BCB9F",
        "on-primary": "#0B1510",
        gold: "#E3C26B",
        critical: "#F0645F",
        warn: "#F2B544",
        ok: "#8FE3B5",
        info: "#6BB8D6",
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
