/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ["class"],
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        border: "hsl(var(--border))",
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        secondaryBg: "hsl(var(--bg-secondary))",
        surface: "hsl(var(--surface))",
        elevated: "hsl(var(--surface-elevated))",
        primary: {
          DEFAULT: "hsl(var(--primary))",
          foreground: "hsl(var(--primary-foreground))",
        },
        secondary: {
          DEFAULT: "hsl(var(--secondary))",
          foreground: "hsl(var(--secondary-foreground))",
        },
        destructive: {
          DEFAULT: "hsl(var(--destructive))",
          foreground: "hsl(var(--destructive-foreground))",
        },
        muted: {
          DEFAULT: "hsl(var(--muted))",
          foreground: "hsl(var(--muted-foreground))",
        },
        accent: {
          DEFAULT: "hsl(var(--accent))",
          foreground: "hsl(var(--accent-foreground))",
        },
        card: {
          DEFAULT: "hsl(var(--card))",
          foreground: "hsl(var(--card-foreground))",
        },
        brand: {
          blue: "#AB6CE8",
          cyan: "#67B8A1",
          violet: "#B299EB",
          purple: "#AB6CE8",
          lavender: "#B299EB",
          green: "#03FF5A",
          teal: "#67B8A1",
        },
        tg: {
          bg: "#0A0B14",
          panel: "#191927",
          secondary: "#151520",
          raised: "#1A1A28",
          purple: "#AB6CE8",
          lavender: "#B299EB",
          green: "#03FF5A",
          teal: "#67B8A1",
          text: "#FBF7F6",
        },
        semantic: {
          verified: "#03FF5A",
          contradicted: "#EF4444",
          partial: "#F59E0B",
          abstained: "#B299EB",
          pending: "#7A7499",
        },
      },
      borderRadius: {
        lg: "var(--radius)",
        md: "calc(var(--radius) - 2px)",
        sm: "calc(var(--radius) - 4px)",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "BlinkMacSystemFont", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};
