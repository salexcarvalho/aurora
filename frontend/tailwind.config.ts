import type { Config } from "tailwindcss";

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Marca Aurora: navy e marfim como base; cobre apenas como acento.
        aurora: {
          navy: "#0b1530",
          "navy-soft": "#14234a",
          "navy-line": "#2a3b66",
          ivory: "#f6f1e7",
          "ivory-dim": "#c9c3b6",
          copper: "#c0763a",
        },
      },
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "monospace"],
        hud: ["Orbitron", "JetBrains Mono", "sans-serif"],
      },
      boxShadow: {
        glow: "0 0 20px -2px var(--tw-shadow-color)",
      },
      keyframes: {
        pulseGlow: {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.5" },
        },
      },
      animation: {
        pulseGlow: "pulseGlow 1.6s ease-in-out infinite",
      },
    },
  },
  plugins: [],
} satisfies Config;
