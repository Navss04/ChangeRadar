import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: ["class"],
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
    "./features/**/*.{ts,tsx}",
    "./providers/**/*.{ts,tsx}"
  ],
  theme: {
    extend: {
      colors: {
        border: "hsl(var(--border))",
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        surface: {
          DEFAULT: "hsl(var(--surface))",
          elevated: "hsl(var(--surface-elevated))"
        },
        primary: {
          DEFAULT: "hsl(var(--primary))",
          foreground: "hsl(var(--primary-foreground))",
          dim: "hsl(var(--primary-dim))"
        },
        secondary: {
          DEFAULT: "hsl(var(--secondary))",
          foreground: "hsl(var(--secondary-foreground))"
        },
        muted: {
          DEFAULT: "hsl(var(--muted))",
          foreground: "hsl(var(--muted-foreground))"
        },
        accent: {
          DEFAULT: "hsl(var(--accent))",
          foreground: "hsl(var(--accent-foreground))"
        },
        card: {
          DEFAULT: "hsl(var(--card))",
          foreground: "hsl(var(--card-foreground))"
        },
        popover: {
          DEFAULT: "hsl(var(--popover))",
          foreground: "hsl(var(--popover-foreground))"
        },
        destructive: {
          DEFAULT: "hsl(var(--destructive))",
          foreground: "hsl(var(--primary-foreground))"
        },
        warning: "hsl(var(--warning))",
        success: "hsl(var(--success))",
        /* ChangeRadar direct token classes */
        "cr-accent":       "var(--cr-accent)",
        "cr-accent-hover": "var(--cr-accent-hover)",
        "cr-accent-glow":  "var(--cr-accent-glow)",
        "cr-bg":           "var(--cr-bg)",
        "cr-sidebar":      "var(--cr-sidebar)",
        "cr-surface":      "var(--cr-surface)",
        "cr-surface-2":    "var(--cr-surface-2)",
        "cr-surface-3":    "var(--cr-surface-3)",
        "cr-border":       "var(--cr-border)",
        "cr-text":         "var(--cr-text)",
        "cr-text-2":       "var(--cr-text-2)",
        "cr-text-3":       "var(--cr-text-3)",
        "cr-success":      "var(--cr-success)",
        "cr-warning":      "var(--cr-warning)",
        "cr-critical":     "var(--cr-critical)",
        "cr-high":         "var(--cr-high)"
      },
      borderRadius: {
        lg: "8px",
        md: "6px",
        sm: "4px"
      },
      fontFamily: {
        sans: ["var(--font-sans)", "ui-sans-serif", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"]
      },
      boxShadow: {
        card: "inset 0 1px 0 0 rgba(255, 255, 255, 0.04), 0 1px 3px rgb(0 0 0 / 0.35)",
        "card-hover": "inset 0 1px 0 0 rgba(255, 255, 255, 0.07), 0 4px 16px rgb(0 0 0 / 0.45)",
        panel: "inset 0 1px 0 0 rgba(255, 255, 255, 0.04), 0 1px 2px rgb(0 0 0 / 0.4), 0 8px 24px rgb(0 0 0 / 0.25)",
        "panel-lg": "inset 0 1px 0 0 rgba(255, 255, 255, 0.06), 0 4px 6px rgb(0 0 0 / 0.4), 0 20px 48px rgb(0 0 0 / 0.35)",
        "glow-blue": "0 0 20px rgba(57, 139, 255, 0.2)",
        "glow-blue-sm": "0 0 10px rgba(57, 139, 255, 0.25)",
        "glow-green": "0 0 20px rgba(34, 197, 139, 0.15)"
      },
      animation: {
        "fade-up": "cr-fade-up 0.25s cubic-bezier(0.16, 1, 0.3, 1) both",
        "pulse-slow": "cr-pulse 1.6s ease-in-out infinite"
      },
      keyframes: {
        "cr-fade-up": {
          from: { opacity: "0", transform: "translateY(6px)" },
          to: { opacity: "1", transform: "translateY(0)" }
        },
        "cr-pulse": {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.4" }
        }
      }
    }
  },
  plugins: []
};

export default config;
