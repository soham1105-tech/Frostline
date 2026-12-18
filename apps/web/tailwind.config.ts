import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // ALPINE FIELD INTELLIGENCE — LIGHT THEME ONLY
        // Verified Tikkurila Sepal Green L447: #82856C / RGB(130, 133, 108)
        sepal: {
          DEFAULT: "#82856C",
          soft: "#EFF0E9",
          mist: "#E4E6DC",
          rule: "#C8CCB8",
          ink: "#404334",
        },
        canvas: {
          ground: "#F7F6F2",
          card: "#FFFFFF",
          rail: "#F1F0EA",
          subtle: "#ECEBE4",
          border: "#E2E0D8",
        },
        ink: {
          primary: "#141715",
          secondary: "#4A524C",
          muted: "#646D66",
        },
        signal: {
          critical: "#B42318",
          criticalBg: "#FEF3F2",
          criticalBorder: "#FECDCA",
          amber: "#9A3412",
          amberBg: "#FFF7ED",
          amberBorder: "#FED7AA",
          telemetry: "#075985",
          telemetryBg: "#F0F9FF",
          telemetryBorder: "#BAE6FD",
          verified: "#166534",
          verifiedBg: "#F0FDF4",
          verifiedBorder: "#BBF7D0",
          synthetic: "#334155",
          syntheticBg: "#F1F5F9",
          syntheticBorder: "#CBD5E1",
        },
      },
      fontFamily: {
        serif: ['"Newsreader"', "Georgia", "serif"],
        sans: [
          '"Plus Jakarta Sans"',
          '"Noto Sans Devanagari"',
          '"Noto Sans Bengali"',
          "-apple-system",
          "BlinkMacSystemFont",
          "system-ui",
          "sans-serif",
        ],
        mono: ['"JetBrains Mono"', "ui-monospace", "monospace"],
      },
      boxShadow: {
        instrument: "0 1px 2px rgba(20, 23, 21, 0.04), 0 6px 20px rgba(20, 23, 21, 0.03)",
        floating: "0 2px 6px rgba(20, 23, 21, 0.06), 0 12px 28px rgba(20, 23, 21, 0.06)",
      },
    },
  },
  plugins: [],
};

export default config;
