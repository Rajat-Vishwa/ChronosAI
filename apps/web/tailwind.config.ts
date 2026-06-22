import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        chronos: {
          bg: "#080a0f",
          panel: "#10131b",
          panel2: "#151923",
          line: "#252b38",
          text: "#edf2f7",
          muted: "#9aa5b5",
          blue: "#2f8cff",
          teal: "#16c7b7",
          amber: "#f5b84b",
          rose: "#ff5d8f"
        }
      },
      borderRadius: {
        chronos: "8px"
      },
      boxShadow: {
        glow: "0 0 0 1px rgba(47,140,255,.22), 0 18px 80px rgba(0,0,0,.32)"
      }
    }
  },
  plugins: []
};

export default config;

