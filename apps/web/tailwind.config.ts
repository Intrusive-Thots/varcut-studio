import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./lib/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        studio: {
          bg: "#0c0e12",
          panel: "#13161c",
          elevated: "#191d24",
          inset: "#0e1116",
          border: "#252a34",
          borderStrong: "#343b48",
          text: "#e9edf2",
          muted: "#9aa3b2",
          dim: "#687283",
        },
        accent: {
          DEFAULT: "#f59e0b",
          hover: "#fbbf24",
          deep: "#d97706",
          muted: "rgba(245, 158, 11, 0.14)",
        },
      },
      fontFamily: {
        sans: ["var(--font-plus-jakarta)", "system-ui", "-apple-system", "sans-serif"],
        display: ["var(--font-space-grotesk)", "system-ui", "sans-serif"],
        mono: ["var(--font-jetbrains-mono)", "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};

export default config;
